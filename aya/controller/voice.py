"""Entrada por voz: escuta continua, transcricao e controle de teclado.

Era um mixin do ``Orchestrator`` (``VoiceMixin``). Virou colaborador (F4.8):
recebe no ``__init__`` o motor e le so' o que usa, declarado no ``Protocol``
abaixo. O ``Orchestrator`` cria o servico e delega os metodos com o nome
antigo, para os outros mixins e o perfil nao precisarem mudar.

O estado que os outros mixins leem (``_voice_mode``, ``_mic_muted``,
``_recording``, ``_listening``, ``_last_listen_at``, ``_listener``,
``_speaking_event``, ``_pending_input``, ``_permission_active``) continua no
motor: o servico le/grava por ``self.deps``. So' o que ninguem de fora usa
(cache do microfone, trava do STT, ultima parcial, dica ja' mostrada) mora
aqui.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import select
import signal
import sys
import threading
import time
from datetime import datetime
from typing import Any, Protocol

from aya.audio.recorder import AudioError, ContinuousListener, Recorder
from aya.config import Config
from aya.controller.proactive import classify_voice_control
from aya.memory.store import MemoryStore
from aya.stt.faster_whisper import STTError, WhisperTranscriber
from aya.tts.manager import TTSManager


class VozDeps(Protocol):
    """O que o servico de voz le do motor (nada alem disso)."""

    cfg: Config
    logger: logging.Logger
    store: MemoryStore
    tts: TTSManager
    recorder: Recorder
    transcriber: WhisperTranscriber
    #: UI do canal. `Any` de proposito: importar `TerminalUI` aqui quebraria a
    #: direcao das camadas (so' o CLI e o serve montam a interface).
    ui: Any
    conversation_id: int | None

    #: Estado de execucao compartilhado com os outros mixins. Mora no motor.
    _busy: bool
    _recording: bool
    _listening: bool
    _voice_mode: bool
    _mic_muted: bool
    _last_listen_at: float
    _listener: ContinuousListener | None
    _speaking_event: asyncio.Event
    _pending_input: str
    _permission_active: bool

    async def _dispatch(self, text: str) -> str: ...

    async def _fire_due_reminders(self) -> None: ...

    def _mark_activity(self) -> None: ...

    def _user_name(self) -> str: ...


class VoiceService:
    """Escuta continua, transcricao e o teclado do terminal (Enter/M/Esc)."""

    def __init__(self, deps: VozDeps) -> None:
        self.deps = deps
        # Cache do microfone: depois da primeira checagem, nao reabre o
        # dispositivo a cada chamada (nem repete o aviso).
        self._voice_ok: bool | None = None
        self._voice_msg = ""
        # Uma transcricao por vez: parcial e final disputariam o Whisper.
        self._stt_lock = asyncio.Lock()
        # Ultima parcial exibida, para nao repetir o texto na tela.
        self._partial_last = ""
        # A dica do modo voz so' aparece uma vez por processo.
        self._continuous_hint_shown = False

    async def continuous_loop(self) -> bool:
        """Escuta continua real: microfone aberto + segmentacao por VAD/Enter."""
        deps = self.deps
        listener = ContinuousListener(deps.cfg.audio)
        try:
            listener.start()
        except AudioError as exc:
            deps.ui.error(f"microfone: {exc}")
            deps.cfg.audio.continuous = False
            return False

        deps._listener = listener
        deps._listening = True
        deps._voice_mode = True
        deps.tts.enabled = True
        deps._mic_muted = False
        deps._last_listen_at = time.monotonic()
        deps._mark_activity()
        monitor_stop = threading.Event()
        monitor = threading.Thread(
            target=self._enter_monitor,
            args=(listener, monitor_stop),
            daemon=True,
        )
        monitor.start()
        if not self._continuous_hint_shown:
            deps.ui.hint(
                "Modo voz: fale à vontade · [Enter] ou [T] volta ao texto e "
                "desliga a voz · [M] mudo · [Esc] interrompe · "
                "o mic desliga no silêncio · 'sair' encerra"
            )
            self._continuous_hint_shown = True
        deps.ui.set_status("● ouvindo…")
        partial_task: asyncio.Task | None = None
        last_partial_at = 0.0
        try:
            while deps.cfg.audio.continuous:
                now = datetime.now().astimezone()
                if deps.cfg.proactive.reminders and deps.store.due_reminders(now.isoformat()):
                    listener.pause()
                    try:
                        await deps._fire_due_reminders()
                    finally:
                        if not deps._mic_muted:
                            listener.resume()

                try:
                    utterance = await asyncio.to_thread(listener.next_utterance, 0.5)
                except (KeyboardInterrupt, asyncio.CancelledError):
                    deps.ui.clear_status()
                    self.return_to_text("escuta contínua pausada; voz desligada e pode digitar.")
                    return False

                if utterance is None:
                    self._update_idle_status(listener)
                    self._maybe_auto_mute(listener)
                    if (
                        deps.cfg.stt.partial_transcription
                        and listener.is_capturing()
                        and (partial_task is None or partial_task.done())
                        and time.monotonic() - last_partial_at
                        >= deps.cfg.stt.partial_interval_seconds
                    ):
                        snapshot = listener.snapshot(deps.cfg.stt.partial_window_seconds)
                        minimum = int(deps.cfg.audio.sample_rate * 0.7)
                        if snapshot is not None and len(snapshot) >= minimum:
                            last_partial_at = time.monotonic()
                            partial_task = asyncio.create_task(self._partial_transcribe(snapshot))
                    continue

                if partial_task is not None and not partial_task.done():
                    with contextlib.suppress(Exception):
                        await partial_task
                partial_task = None
                self._partial_last = ""
                deps._last_listen_at = time.monotonic()

                listener.pause()
                deps._recording = True
                try:
                    text = await self.transcribe_audio(utterance)
                    if not text:
                        continue
                    control = classify_voice_control(text)
                    if control == "stop":
                        self.return_to_text(
                            "modo contínuo encerrado; voz desligada e pode digitar."
                        )
                        return False
                    if control == "quit":
                        deps.ui.info("até logo.")
                        return True
                    deps._mark_activity()
                    assert deps.conversation_id is not None
                    deps.store.add_turn(deps.conversation_id, "user", text)
                    try:
                        await deps._dispatch(text)
                    except (KeyboardInterrupt, asyncio.CancelledError):
                        deps.tts.stop()
                        deps.ui.warning("interrompido")
                finally:
                    deps._recording = False
                    if not deps._mic_muted:
                        listener.resume()
                        deps._last_listen_at = time.monotonic()
        finally:
            deps.ui.clear_status()
            if partial_task is not None and not partial_task.done():
                with contextlib.suppress(Exception):
                    await partial_task
            monitor_stop.set()
            monitor.join(timeout=0.6)
            deps._listening = False
            deps._mic_muted = False
            deps._voice_mode = False
            deps.tts.enabled = False
            listener.stop()
            deps._listener = None
        return False

    def return_to_text(self, message: str = "") -> None:
        """Sai do modo voz: para a escuta e cala as respostas."""
        deps = self.deps
        deps._voice_mode = False
        deps.cfg.audio.continuous = False
        deps.tts.stop()
        deps.tts.enabled = False
        if message:
            deps.ui.info(message)

    def _enter_monitor(
        self,
        listener: ContinuousListener,
        stop: threading.Event,
    ) -> None:
        """Le teclas no terminal: Enter controla a fala e M pausa/retoma o mic."""
        deps = self.deps
        try:
            fd = sys.stdin.fileno()
        except (AttributeError, ValueError):
            return
        use_raw = sys.stdin.isatty()
        saved: list | None = None
        raw_active = False

        def enable_raw() -> None:
            nonlocal saved, raw_active
            if raw_active or not use_raw:
                return
            try:
                import termios
                import tty

                saved = termios.tcgetattr(fd)
                tty.setcbreak(fd)
                raw_active = True
            except Exception:
                saved = None
                raw_active = False

        def disable_raw() -> None:
            nonlocal saved, raw_active
            if not raw_active or saved is None:
                return
            try:
                import termios

                termios.tcsetattr(fd, termios.TCSADRAIN, saved)
            except Exception as exc:
                deps.logger.debug("falha ao restaurar o terminal: %s", exc)
            saved = None
            raw_active = False

        try:
            while not stop.is_set():
                speaking = not deps._speaking_event.is_set()
                if (
                    deps._recording
                    or deps._permission_active
                    or (deps._busy and not speaking)
                    or (listener.is_paused() and not deps._mic_muted and not speaking)
                ):
                    # Durante um turno o stdin pode estar em uso por um prompt
                    # de permissao: devolve o terminal ao modo normal.
                    disable_raw()
                    time.sleep(0.05)
                    continue
                enable_raw()
                try:
                    ready, _, _ = select.select([fd], [], [], 0.1)
                except (OSError, ValueError):
                    return
                if not ready:
                    continue
                try:
                    data = os.read(fd, 1)
                except (OSError, ValueError):
                    return
                if not data:
                    return
                char = data.decode("utf-8", "ignore")
                if char == "\x1b":
                    try:
                        more, _, _ = select.select([fd], [], [], 0.01)
                    except (OSError, ValueError):
                        more = []
                    if more:
                        # sequencia de seta ou tecla especial: ignora
                        try:
                            os.read(fd, 8)
                        except (OSError, ValueError):
                            pass
                        continue
                    self.interrupt_current()
                    continue
                if char in {"m", "M"}:
                    self._toggle_mute(listener)
                    continue
                if char in {"t", "T"}:
                    self.return_to_text("voltando ao modo texto; voz desligada.")
                    return
                if char in {"\r", "\n"}:
                    self.return_to_text("voltando ao modo texto; voz desligada.")
                    return
                if char.strip():
                    self.return_to_text()
                    deps._pending_input = char
                    return
        finally:
            disable_raw()

    def _toggle_mute(self, listener: ContinuousListener) -> None:
        deps = self.deps
        if deps._mic_muted:
            deps._mic_muted = False
            listener.resume()
            deps._last_listen_at = time.monotonic()
            deps.ui.success("escuta retomada")
            deps.ui.set_status("● ouvindo…")
            return
        deps._mic_muted = True
        listener.pause()
        deps.ui.success("escuta pausada")
        deps.ui.set_status("⏸ escuta pausada", "pressione M para voltar a ouvir")

    def interrupt_current(self) -> None:
        """Esc: interrompe a fala e a execucao atual, voltando a ouvir."""
        deps = self.deps
        if not deps._busy:
            deps.tts.stop()
            return
        deps.ui.info("interrompendo…")
        deps.tts.stop()
        try:
            os.kill(os.getpid(), signal.SIGINT)
        except OSError:
            pass

    async def read_user_input(self) -> str | None:
        # Se estamos pedindo texto, o modo voz fica desligado ate uma acao explicita.
        deps = self.deps
        deps._voice_mode = False
        deps.cfg.audio.continuous = False
        prefix = deps._pending_input
        deps._pending_input = ""
        readline = None
        if prefix:
            try:
                import readline as _readline

                _readline.set_startup_hook(lambda: _readline.insert_text(prefix))
                readline = _readline
            except Exception:
                readline = None
        try:
            raw = await asyncio.to_thread(deps.ui.prompt, deps._user_name() or "você")
        finally:
            if readline is not None:
                try:
                    readline.set_startup_hook()
                except Exception as exc:
                    deps.logger.debug("falha ao limpar o readline: %s", exc)
        return raw.strip()

    def voice_available(self) -> bool:
        deps = self.deps
        if self._voice_ok is None:
            ok, msg = Recorder.available()
            self._voice_ok = ok
            self._voice_msg = msg
            if not ok:
                deps.ui.warning(f"voz indisponível: {msg}")
        return bool(self._voice_ok)

    def _maybe_auto_mute(self, listener: ContinuousListener) -> None:
        deps = self.deps
        seconds = deps.cfg.audio.auto_mute_seconds
        if seconds <= 0 or deps._mic_muted or deps._busy or deps._recording:
            return
        if not deps._speaking_event.is_set() or listener.is_capturing():
            return
        if time.monotonic() - deps._last_listen_at < seconds:
            return
        deps._mic_muted = True
        listener.pause()
        deps.ui.info(
            f"microfone desligado após {int(seconds)}s de silêncio; aperte M para retomar"
        )
        deps.ui.set_status("⏸ microfone desligado", "M para retomar")

    def _update_idle_status(self, listener: ContinuousListener) -> None:
        deps = self.deps
        if deps._mic_muted:
            return
        if listener.is_capturing():
            if self._partial_last:
                return
            deps.ui.set_status("● ouvindo…", "fala detectada")
        else:
            deps.ui.set_status("● ouvindo…")

    async def transcribe_audio(self, audio) -> str | None:
        deps = self.deps
        deps.ui.set_status("◐ transcrevendo…")
        async with self._stt_lock:
            try:
                text = await asyncio.to_thread(deps.transcriber.transcribe, audio)
            except STTError as exc:
                deps.ui.clear_status()
                deps.ui.error(str(exc))
                return None
        if not text:
            deps.ui.clear_status()
            return None
        deps.ui.clear_status()
        deps.ui.print_transcript(text)
        return text

    async def _partial_transcribe(self, audio) -> None:
        deps = self.deps
        async with self._stt_lock:
            try:
                text = await asyncio.to_thread(deps.transcriber.transcribe, audio, False)
            except Exception as exc:  # pragma: no cover
                deps.logger.debug("transcricao parcial falhou: %s", exc)
                return
        if text and text != self._partial_last:
            self._partial_last = text
            deps.ui.partial(text)

    async def capture_voice(self, announce: bool = True) -> str | None:
        deps = self.deps
        await deps._speaking_event.wait()
        deps._recording = True
        try:
            if announce:
                deps.ui.set_status("● ouvindo…", "fale e faça uma pausa para encerrar")
            try:
                audio = await asyncio.to_thread(deps.recorder.record_until_silence)
            except AudioError as exc:
                deps.ui.clear_status()
                deps.ui.error(f"microfone: {exc}")
                return None
            except (KeyboardInterrupt, asyncio.CancelledError):
                deps.recorder.stop()
                deps.ui.clear_status()
                raise
            if audio is None or len(audio) == 0:
                deps.ui.clear_status()
                return None
            return await self.transcribe_audio(audio)
        finally:
            deps._recording = False
            deps.ui.clear_status()

    async def voice_input(self) -> str | None:
        deps = self.deps
        text = await self.capture_voice(announce=True)
        if text is None:
            return None
        if not deps.cfg.stt.confirm_transcript:
            return text
        try:
            correction = await asyncio.to_thread(deps.ui.prompt, "Enter aceitar / correção")
        except EOFError:
            correction = ""
        if correction.strip():
            return correction.strip()
        return text


__all__ = ["VoiceService", "VozDeps"]
