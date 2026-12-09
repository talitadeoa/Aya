"""Fala e streaming de texto (TTS) do orquestrador.

Era um mixin do ``Orchestrator`` (``SpeechMixin``). Virou colaborador
(F4.5): recebe no ``__init__`` o motor e le so' o que usa, declarado no
``Protocol`` abaixo. O ``Orchestrator`` cria o servico e delega os metodos
com o nome antigo, para os outros mixins e o perfil nao precisarem mudar.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from pathlib import Path
from typing import Protocol

from aya.audio.recorder import ContinuousListener
from aya.config import Config
from aya.interface.markdown_text import strip_markdown
from aya.tts.base import TTSBackend
from aya.tts.manager import TTSManager, clean_for_speech

# Fim de frase para falar o texto conforme ele chega (pontuacao + espaco/fim).
_SENTENCE_END = re.compile(r"[.!?\n](\s+|$)")


class FalaDeps(Protocol):
    """O que o servico de fala le do motor (nada alem disso)."""

    cfg: Config
    tts: TTSManager
    logger: logging.Logger
    #: Canal de origem: no Telegram/serve a voz local nao toca.
    channel: str
    _listener: ContinuousListener | None
    _mic_muted: bool
    _recording: bool
    _speaking_event: asyncio.Event
    _last_listen_at: float


class SpeechService:
    """Streaming de texto para a tela e fala (TTS) por frases."""

    def __init__(self, deps: FalaDeps) -> None:
        self.deps = deps
        self._tts_lock = asyncio.Lock()
        self.speech_active = False
        self._speech_buffer = ""
        self._speech_pending = ""
        self._speech_queue: asyncio.Queue[str | None] | None = None
        self._speech_task: asyncio.Task[None] | None = None
        self._speech_fed_chars = 0
        # Texto ja' recebido do turno e ainda nao exibido; o streaming da tela
        # corta em frases/linhas conforme chega.
        self.answer_buffer = ""

    # ------------------------------------------------------------ fala
    def start_speech_streaming(self) -> bool:
        """Fala a resposta por frases conforme o texto faz streaming."""
        deps = self.deps
        if not deps.tts.enabled:
            return False
        self._speech_buffer = ""
        self._speech_pending = ""
        self._speech_fed_chars = 0
        self.speech_active = True
        self._speech_queue = asyncio.Queue()
        self._speech_task = asyncio.create_task(self.speech_worker())
        return True

    def feed_speech(self, text: str) -> None:
        if not self.speech_active or not text:
            return
        self._speech_buffer += text
        for sentence in self.flush_sentences():
            clean = clean_for_speech(sentence)
            if clean:
                self._speech_fed_chars += len(clean)
                self.enqueue_speech(clean)

    def enqueue_speech(self, text: str) -> None:
        self._speech_pending = ""
        if self._speech_queue is not None and text:
            self._speech_queue.put_nowait(text)

    def flush_sentences(self) -> list[str]:
        buf = self._speech_buffer
        out: list[str] = []
        while True:
            match = _SENTENCE_END.search(buf)
            if match is None:
                break
            sentence = buf[: match.start() + 1].strip()
            buf = buf[match.end() :]
            if sentence:
                out.append(sentence)
        self._speech_buffer = buf
        return out

    async def speech_worker(self) -> None:
        queue = self._speech_queue
        if queue is None:
            return
        chunk = await queue.get()
        prepared = await self.prepare_speech(chunk)
        play_task: asyncio.Task | None = None
        try:
            while chunk is not None:
                play_task = asyncio.create_task(self.play_prepared(prepared))
                nxt = await queue.get()
                prepared_next = await self.prepare_speech(nxt)
                await play_task
                play_task = None
                if nxt is not None and self.deps.cfg.tts.sentence_pause_ms > 0:
                    await asyncio.sleep(
                        self.deps.cfg.tts.sentence_pause_ms / 1000.0
                    )
                chunk = nxt
                prepared = prepared_next
        finally:
            if play_task is not None and not play_task.done():
                play_task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await play_task

    async def prepare_speech(self, chunk: str | None) -> tuple[TTSBackend, Path] | None:
        if chunk is None:
            return None
        deps = self.deps
        try:
            return await deps.tts.prepare(chunk)
        except (KeyboardInterrupt, asyncio.CancelledError):
            deps.tts.stop()
            raise
        except Exception as exc:  # pragma: no cover
            deps.logger.warning("falha no TTS: %s", exc)
            return None

    async def play_prepared(
        self, prepared: tuple[TTSBackend, Path] | None
    ) -> None:
        if prepared is None:
            return
        deps = self.deps
        async with self._tts_lock:
            deps._speaking_event.clear()
            try:
                await deps.tts.play_prepared(prepared)
            except (KeyboardInterrupt, asyncio.CancelledError):
                deps.tts.stop()
                raise
            except Exception as exc:  # pragma: no cover
                deps.logger.warning("falha na reproducao do TTS: %s", exc)
            finally:
                deps._speaking_event.set()

    async def finish_speech_streaming(self, fallback: str) -> None:
        if not self.speech_active:
            return
        tail = self._speech_buffer.strip()
        clean_tail = clean_for_speech(tail) if tail else ""
        if clean_tail:
            self._speech_fed_chars += len(clean_tail)
            self._speech_pending = f"{self._speech_pending} {clean_tail}".strip()
        if self._speech_fed_chars == 0 and fallback:
            clean_tail = clean_for_speech(fallback)
            self._speech_fed_chars += len(clean_tail)
            self._speech_pending = f"{self._speech_pending} {clean_tail}".strip()
        queue = self._speech_queue
        if queue is not None:
            if self._speech_pending:
                await queue.put(self._speech_pending)
                self._speech_pending = ""
            await queue.put(None)
            task = self._speech_task
            if task is not None:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        self.speech_active = False
        self._speech_task = None
        self._speech_queue = None
        self._speech_buffer = ""
        self._speech_pending = ""

    async def stop_speech_streaming(self) -> None:
        if not self.speech_active:
            return
        self.speech_active = False
        self.deps.tts.stop()
        task = self._speech_task
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        self._speech_task = None
        self._speech_queue = None
        self._speech_buffer = ""
        self._speech_pending = ""

    async def speak(self, text: str) -> None:
        # No canal Telegram a voz ja e feita pelo bot (voice_replies) e a maquina
        # pode nao ter saida de audio. No `serve` (headless no mini) o TTS local
        # tambem nao tem para onde ir; quem entrega no chat e owns_telegram.
        deps = self.deps
        if deps.channel in {"telegram", "serve"}:
            return
        if not deps.tts.enabled:
            return
        listener = deps._listener
        resume_after = False
        if (
            listener is not None
            and not deps._mic_muted
            and not deps._recording
            and not listener.is_paused()
        ):
            listener.pause()
            resume_after = True
        try:
            async with self._tts_lock:
                deps._speaking_event.clear()
                try:
                    await deps.tts.speak(text)
                except (KeyboardInterrupt, asyncio.CancelledError):
                    deps.tts.stop()
                    raise
                except Exception as exc:  # pragma: no cover
                    deps.logger.warning("falha no TTS: %s", exc)
                finally:
                    deps._speaking_event.set()
        finally:
            if resume_after and listener is not None and not deps._mic_muted:
                listener.resume()
                deps._last_listen_at = time.monotonic()

    # ------------------------------------------------------------ display
    def take_display_units(self, force: bool = False) -> list[str]:
        """Separa o texto ja exibivel em frases/linhas (preserva quebras)."""
        buf = self.answer_buffer
        units: list[str] = []
        while True:
            match = _SENTENCE_END.search(buf)
            if match is None:
                break
            end = match.end()
            units.append(buf[:end])
            buf = buf[end:]
        if force:
            if buf.strip():
                units.append(buf)
            buf = ""
        elif len(buf) > 240:
            cut = buf.rfind(" ", 0, 240)
            if cut <= 0:
                cut = 240
            units.append(buf[: cut + 1])
            buf = buf[cut + 1 :]
        self.answer_buffer = buf
        return units

    def feed_display(self, delta: str) -> list[str]:
        self.answer_buffer += delta
        cleaned: list[str] = []
        for unit in self.take_display_units():
            text = strip_markdown(unit)
            if text.strip():
                cleaned.append(text)
        return cleaned

    def flush_display(self) -> list[str]:
        cleaned: list[str] = []
        for unit in self.take_display_units(force=True):
            text = strip_markdown(unit)
            if text.strip():
                cleaned.append(text)
        return cleaned


__all__ = ["FalaDeps", "SpeechService"]
