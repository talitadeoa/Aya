"""Execucao de turnos: roteamento de intencoes e conversa com o agente.

Era um mixin do ``Orchestrator`` (``TurnMixin``). Virou colaborador (F4.7):
recebe no ``__init__`` o motor e le so' o que usa, declarado no ``Protocol``
abaixo. O ``Orchestrator`` cria o servico e delega os metodos com o nome
antigo, para as UIs, os outros mixins e o perfil nao precisarem mudar.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import signal
import time
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Protocol

from aya.agent.errors import AgentError
from aya.agent.events import (
    ModelFallback,
    PermissionAsked,
    ReasoningDelta,
    TextDelta,
    ToolFinished,
    ToolStarted,
    TurnCancelled,
    TurnCompleted,
    TurnFailed,
    TurnStarted,
)
from aya.agent.providers.factory import normalize_provider
from aya.agent.types import ModelRef
from aya.config import Config
from aya.controller.goals import GoalTracker, goal_block
from aya.controller.intents import (
    format_context,
    needs_second_brain_context,
    parse_pending_intent,
    parse_preference,
    parse_register,
)
from aya.controller.modes import Persona, parse_mode_switch
from aya.controller.proactive import ReminderSpec, parse_reminder
from aya.controller.prompt import (
    compose_system,
    route_model,
)
from aya.controller.registration import RegistrationService
from aya.controller.smalltalk import fast_reply
from aya.controller.speech import SpeechService
from aya.identity import user_name
from aya.memory.store import MemoryStore
from aya.roles import adaptive_section
from aya.secondbrain.index import SecondBrainIndex
from aya.tts.manager import TTSManager

if TYPE_CHECKING:
    # So' para o mypy. Em runtime o motor e' um objeto qualquer: o
    # `Orchestrator` passa a si mesmo e o servico le pelos nomes declarados.
    from aya.agent import AgentClient


class TurnInterrupted(Exception):
    """Interrupcao solicitada pelo usuario durante um turno."""


TOOL_LABELS = {
    "read": "lendo",
    "edit": "editando",
    "write": "escrevendo",
    "bash": "executando",
    "shell": "executando",
    "grep": "buscando",
    "glob": "listando",
    "webfetch": "consultando web",
    "task": "delegando",
    "todowrite": "planejando",
    "criar_skill": "guardando skill",
    "ler_skill": "lendo skill",
    "listar_skills": "listando skills",
    "criar_automacao": "criando automação",
    "reagir": "reagindo",
}


class TurnoDeps(Protocol):
    """O que o servico de turnos le do motor (nada alem disso)."""

    cfg: Config
    store: MemoryStore
    index: SecondBrainIndex
    client: AgentClient
    #: UI do canal. `Any` de proposito: importar `TerminalUI` aqui quebraria a
    #: direcao das camadas (so' o CLI e o serve montam a interface).
    ui: Any
    logger: logging.Logger
    tts: TTSManager
    goals: GoalTracker
    persona: Persona
    conversation_id: int | None
    session_id: str
    #: Estado de execucao que outros mixins tambem leem (fala, voz, comandos):
    #: o dono do atributo continua sendo o motor, o servico so' le/grava.
    _busy: bool
    _last_error: str
    _last_turn_interrupted: bool
    _session_dirty: bool
    _last_assistant_message_id: str | None
    _permission_active: bool
    #: Sink de streaming da UI (`StreamSink`); `Any` para nao importar
    #: `contract.py` daqui (o contrato importa este modulo).
    _stream_sink: Any
    _turn_reasoning: str
    _last_turn_reasoning: str
    #: Colaboradores do motor: registro (F4.1) e fala (F4.5).
    _registration: RegistrationService
    _speech: SpeechService

    def _user_name(self) -> str: ...

    def _take_resume_context(self) -> str: ...

    async def _clear_stale_session(self, session_id: str | None = None) -> None: ...

    async def _switch_mode(self, argument: str) -> None: ...

    async def _handle_reminder(self, spec: ReminderSpec) -> None: ...

    def _start_speech_streaming(self) -> bool: ...

    def _feed_display(self, delta: str) -> list[str]: ...

    def _flush_display(self) -> list[str]: ...

    def _feed_speech(self, text: str) -> None: ...

    async def _finish_speech_streaming(self, fallback: str) -> None: ...

    async def _stop_speech_streaming(self) -> None: ...

    async def _speak(self, text: str) -> None: ...

    # Chamados pela fachada do motor: passar por ``deps`` preserva o override
    # do perfil (e o `monkeypatch` dos testes) no ponto de entrada.
    async def _run_turn(
        self,
        text: str,
        system: str | None = None,
        session_id: str | None = None,
        *,
        cache_prefix: str = "",
        model: ModelRef | None = None,
        tool_names: tuple[str, ...] | None = None,
        history_text: str | None = None,
    ) -> str: ...

    async def _turn_impl(
        self,
        text: str,
        system: str | None = None,
        session_id: str | None = None,
        *,
        cache_prefix: str = "",
        model: ModelRef | None = None,
        tool_names: tuple[str, ...] | None = None,
        history_text: str | None = None,
    ) -> str: ...


class TurnService:
    """Roteamento de intencoes e a conversa com o agente."""

    def __init__(self, deps: TurnoDeps) -> None:
        self.deps = deps

    def _project_context(self) -> str:
        """Contexto de projeto de quem usa: texto do config ou de um arquivo.

        Vazio por padrao: o repo publico nao embute contexto de ninguem. O
        perfil aponta ``interface.project_context_file`` para o texto dele.
        """
        interface = self.deps.cfg.interface
        caminho = str(getattr(interface, "project_context_file", "") or "").strip()
        if caminho:
            from pathlib import Path as _Path

            try:
                return _Path(caminho).expanduser().read_text(encoding="utf-8")
            except OSError:
                return ""
        return str(getattr(interface, "project_context", "") or "")

    async def _dispatch_silent(self, text: str) -> str:
        deps = self.deps
        quick = self._quick_reply(text)
        if quick is not None:
            return await self._emit_quick_reply(quick, speak=False)
        mode = parse_mode_switch(text, deps.cfg)
        if mode:
            await deps._switch_mode(mode)
            return f"Modo {deps.persona.name} ativado."
        pendencia = parse_pending_intent(text)
        if pendencia is not None:
            return await deps._registration.handle_pending(pendencia)
        preference = parse_preference(text)
        if preference is not None:
            await deps._registration.handle_preference(preference)
            return ""
        reminder = parse_reminder(text)
        if reminder is not None:
            await deps._handle_reminder(reminder)
            return ""
        intent = parse_register(text)
        if intent is not None:
            await deps._registration.handle_register(intent, original=text)
            return ""
        return await self._handle_task_impl(text, speak=False)

    async def _dispatch(self, text: str) -> str:
        deps = self.deps
        quick = self._quick_reply(text)
        if quick is not None:
            return await self._emit_quick_reply(quick, speak=True)
        pendencia = parse_pending_intent(text)
        if pendencia is not None:
            return await deps._registration.handle_pending(pendencia)
        preference = parse_preference(text)
        if preference is not None:
            await deps._registration.handle_preference(preference)
            return ""
        reminder = parse_reminder(text)
        if reminder is not None:
            await deps._handle_reminder(reminder)
            return ""
        intent = parse_register(text)
        if intent is not None:
            await deps._registration.handle_register(intent, original=text)
            return ""
        return await self._handle_task(text)

    def _quick_reply(self, text: str) -> str | None:
        """Small talk responde localmente, sem abrir turno no modelo."""
        if not self.deps.cfg.interface.fast_smalltalk:
            return None
        return fast_reply(text, name=self.deps._user_name())

    def _skill_catalog(self) -> str:
        """Catalogo curto das skills aprendidas, para o prefixo estavel.

        Le do ``AgentClient`` (que tem o ``SkillStore``): o orquestrador nao
        conhece disco. Falha aqui nao pode derrubar o turno -- um arquivo
        ilegivel so significa catalogo vazio.
        """
        catalogo = getattr(self.deps.client, "skill_catalog", None)
        if not callable(catalogo):
            return ""
        try:
            return str(catalogo() or "")
        except Exception:  # pragma: no cover - depende do disco
            self.deps.logger.warning("catalogo de skills indisponivel", exc_info=True)
            return ""

    @staticmethod
    def _is_short_prompt(text: str) -> bool:
        """Pedidos curtos ganham um empurrão para o modelo não divagar."""
        return "\n" not in text and len(text.split()) <= 10

    async def _emit_quick_reply(self, text: str, speak: bool) -> str:
        deps = self.deps
        assert deps.conversation_id is not None
        deps.store.add_turn(deps.conversation_id, "assistant", text)
        if speak:
            deps.ui.print_markdown(text)
            await deps._speak(text)
        return text

    async def _handle_task(self, text: str) -> str:
        deps = self.deps
        deps._busy = True
        try:
            return await self._handle_task_impl(text)
        finally:
            deps._busy = False

    async def _handle_task_impl(self, text: str, speak: bool = True) -> str:
        deps = self.deps
        mode = parse_mode_switch(text, deps.cfg)
        if mode:
            await deps._switch_mode(mode)
            message = f"Modo {deps.persona.name} ativado."
            if speak:
                await deps._speak(message)
            return message
        assert deps.conversation_id is not None
        deps._last_error = ""
        # Cada turno comeca "nao interrompido": a marca e' por turno, senao um
        # abort antigo faria o turno seguinte (que deu certo) fechar como abort.
        deps._last_turn_interrupted = False
        if deps._session_dirty:
            await deps._clear_stale_session()
            deps._session_dirty = False
        # Fotografa o par conversa+sessao: uma troca de modo no meio do turno
        # nao pode desviar o prompt nem gravar a resposta na conversa nova.
        conversation_id = deps.conversation_id
        session_id = deps.session_id
        deps.ui.set_status("◐ pensando…")
        fast = deps.cfg.interface.fast
        hits = []
        if (
            not fast
            and deps.cfg.secondbrain.auto_context
            and needs_second_brain_context(text)
        ):
            deps.ui.info("Consultando Second Brain...")
            try:
                hits = await asyncio.to_thread(
                    deps.index.search, text, deps.cfg.secondbrain.context_results
                )
            except Exception as exc:  # pragma: no cover
                deps.logger.warning("busca no Second Brain falhou: %s", exc)
            if hits:
                deps.ui.context_hits(hits)
                deps.store.add_turn(
                    conversation_id,
                    "context",
                    "Notas usadas: " + ", ".join(hit.rel_path for hit in hits),
                )

        prompt = text
        resume = deps._take_resume_context()
        if resume:
            prompt = f"{resume}\n\n---\n\n{prompt}"
        if hits:
            context = format_context(
                hits,
                max_chars=deps.cfg.secondbrain.context_chars,
                max_total_chars=deps.cfg.secondbrain.context_max_chars,
                max_items=deps.cfg.secondbrain.context_results,
            )
            prompt = (
                f"{context}\n\n---\n\n"
                f"Pedido do usuário: {text}\n\n"
                "Responda em português do Brasil, de forma concisa e direta. "
                "Use o contexto acima somente quando for relevante. "
                "Não leia nem edite arquivos do Second Brain para esta resposta: "
                "o contexto já foi fornecido pela Aya."
            )
        if not fast:
            goals = deps.goals.detect(text)
            if goals:
                prompt = goal_block(goals) + "\n\n---\n\n" + prompt
                deps.store.add_turn(
                    conversation_id,
                    "context",
                    "Metas relacionadas: " + ", ".join(goal.label for goal in goals),
                )

        composed = compose_system(
            deps.persona,
            deps._registration.preferences_block(),
            concise=deps.cfg.interface.concise,
            humor=deps.cfg.interface.humor,
            short_prompt=self._is_short_prompt(text),
            fast=fast,
            now=datetime.now().astimezone(),
            user_name=user_name(deps.cfg),
            installed=adaptive_section(deps.cfg),
            project_context=self._project_context(),
            skills=self._skill_catalog(),
        )
        model = route_model(
            text,
            deps.cfg.agent.fast_model,
            normalize_provider(deps.cfg.agent.provider),
        )
        # Sem filtro por turno: ``None`` significa "todo o catalogo", que o
        # runtime resolve para as ferramentas registradas. A capacidade nao
        # varia por modo nem por verbo de acao.
        tool_names = None
        # Tudo que muda por turno (hora, pedido curto, modo rápido) vai no fim
        # da mensagem do usuário. O system fica 100% estável para o cache.
        if composed.dynamic:
            prompt = (
                f"{prompt}\n\n---\n\n"
                "[Contexto do turno — não é um pedido]\n"
                f"{composed.dynamic}"
            )

        streaming = deps._start_speech_streaming() if speak else False
        try:
            answer = await deps._run_turn(
                prompt,
                system=composed.static,
                session_id=session_id,
                cache_prefix=composed.static,
                model=model,
                tool_names=tool_names,
                history_text=text,
            )
        except TurnInterrupted:
            deps._session_dirty = True
            deps._last_turn_interrupted = True
            deps.ui.clear_status()
            deps.ui.warning("execução interrompida; a sessão foi preservada")
            await deps._stop_speech_streaming()
            return ""
        except (KeyboardInterrupt, asyncio.CancelledError):
            deps._session_dirty = True
            deps._last_turn_interrupted = True
            deps.ui.clear_status()
            await deps.client.abort(session_id)
            deps.tts.stop()
            deps.ui.warning("execução interrompida")
            await deps._stop_speech_streaming()
            return ""
        except AgentError as exc:
            deps._session_dirty = True
            deps._last_error = str(exc)
            deps.ui.clear_status()
            deps.ui.error(str(exc))
            if exc.body:
                deps.logger.debug("corpo do erro: %s", exc.body)
            await deps._stop_speech_streaming()
            return ""

        if not answer:
            deps.ui.clear_status()
            deps.ui.warning("o agente não retornou texto.")
            await deps._stop_speech_streaming()
            return ""

        # O raciocinio do turno vai junto do turno: e ele que o historico
        # (web/TUI) redesenha recolhido embaixo da resposta.
        deps.store.add_turn(
            conversation_id, "assistant", answer, reasoning=deps._turn_reasoning
        )
        deps._last_turn_reasoning = deps._turn_reasoning
        if streaming:
            deps.ui.set_status("▶ falando…")
            await deps._finish_speech_streaming(answer)
        elif speak:
            if deps.tts.enabled:
                deps.ui.set_status("▶ falando…")
            await deps._speak(answer)
        deps.ui.clear_status()
        return answer

    async def _run_turn(
        self,
        text: str,
        system: str | None = None,
        session_id: str | None = None,
        *,
        cache_prefix: str = "",
        model: ModelRef | None = None,
        tool_names: tuple[str, ...] | None = None,
        history_text: str | None = None,
    ) -> str:
        """Executa o turno com Ctrl+C escopado: aborta e devolve o controle."""
        deps = self.deps
        sid = session_id or deps.session_id
        loop = asyncio.get_running_loop()
        interrupt = asyncio.Event()

        def on_sigint(signum, frame):
            loop.call_soon_threadsafe(interrupt.set)

        previous = None
        try:
            previous = signal.getsignal(signal.SIGINT)
            signal.signal(signal.SIGINT, on_sigint)
        except (ValueError, OSError):
            previous = None

        turn_task = asyncio.create_task(
            deps._turn_impl(
                text,
                system,
                sid,
                cache_prefix=cache_prefix,
                model=model,
                tool_names=tool_names,
                history_text=history_text,
            )
        )
        interrupt_task = asyncio.create_task(interrupt.wait())
        try:
            done, _pending = await asyncio.wait(
                {turn_task, interrupt_task}, return_when=asyncio.FIRST_COMPLETED
            )
            if turn_task in done:
                return turn_task.result()

            deps.tts.stop()
            await deps.client.abort(sid)
            turn_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await turn_task
            raise TurnInterrupted()
        finally:
            interrupt_task.cancel()
            if previous is not None:
                try:
                    signal.signal(signal.SIGINT, previous)
                except (ValueError, OSError):
                    pass

    async def _turn_impl(
        self,
        text: str,
        system: str | None = None,
        session_id: str | None = None,
        *,
        cache_prefix: str = "",
        model: ModelRef | None = None,
        tool_names: tuple[str, ...] | None = None,
        history_text: str | None = None,
    ) -> str:
        deps = self.deps
        assert deps.conversation_id is not None
        sid = session_id or deps.session_id
        # Raciocinio deste turno: acumulado mesmo com `show_reasoning` off --
        # a tela e a persistencia sao decisoes diferentes.
        deps._turn_reasoning = ""

        queue: asyncio.Queue[Any] = asyncio.Queue()
        stop = asyncio.Event()

        async def pump() -> None:
            try:
                async for event in deps.client.stream_events(stop=stop):
                    if getattr(event, "session_id", "") == sid:
                        await queue.put(event)
            except asyncio.CancelledError:
                return
            except Exception as exc:  # pragma: no cover
                deps.logger.warning("stream de eventos caiu: %s", exc, exc_info=True)

        pump_task = asyncio.create_task(pump())
        user_message_id = "msg_z" + uuid.uuid4().hex[:24]
        try:
            await deps.client.prompt_async(
                sid,
                text,
                model=model,
                system=system,
                message_id=user_message_id,
                cache_prefix=cache_prefix,
                tool_names=tool_names,
                history_text=history_text,
            )
            return await self._consume_events(queue, ignore_message_id=user_message_id)
        finally:
            stop.set()
            pump_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await pump_task

    async def _consume_events(
        self,
        queue: asyncio.Queue[Any],
        ignore_message_id: str | None = None,
    ) -> str:
        deps = self.deps
        started = time.monotonic()
        last_event_ts = started
        collected: list[str] = []
        reasoning_text = ""
        wrote_stream = False
        tool_running = False
        deps._speech.answer_buffer = ""

        def emit_text(delta: str) -> None:
            nonlocal wrote_stream
            if not delta:
                return
            collected.append(delta)
            for chunk in deps._feed_display(delta):
                if not wrote_stream:
                    deps.ui.begin_stream()
                    wrote_stream = True
                deps.ui.token(chunk)
                if deps._stream_sink is not None:
                    deps._stream_sink.token(chunk)
            deps._feed_speech(delta)

        try:
            while True:
                elapsed = time.monotonic() - started
                limite = float(deps.cfg.agent.request_timeout or 0)
                # 0 = sem teto de duracao: quem para o turno e a pessoa
                # (Ctrl+C) ou o `stall_timeout` (agente sem emitir evento).
                if limite > 0 and elapsed > limite:
                    deps.ui.warning("tempo limite da execução atingido")
                    break

                try:
                    event = await asyncio.wait_for(queue.get(), timeout=0.5)
                except TimeoutError:
                    if (
                        not tool_running
                        and time.monotonic() - last_event_ts
                        > deps.cfg.agent.stall_timeout
                    ):
                        deps.ui.warning("o agente parou de responder; abortando a execução")
                        await deps.client.abort(deps.session_id)
                        raise AgentError(
                            "o agente ficou sem responder (timeout de inatividade)"
                        ) from None
                    continue

                last_event_ts = time.monotonic()
                if isinstance(event, TurnStarted):
                    continue
                if isinstance(event, TextDelta):
                    if ignore_message_id and event.message_id == ignore_message_id:
                        continue
                    emit_text(event.text)
                elif isinstance(event, ReasoningDelta):
                    reasoning_text += event.text
                    deps._turn_reasoning = reasoning_text
                    if deps.cfg.interface.show_reasoning:
                        deps.ui.reasoning(reasoning_text)
                    sink = deps._stream_sink
                    if sink is not None and (
                        deps.cfg.interface.show_reasoning
                        or getattr(sink, "wants_reasoning", False)
                    ):
                        sink.reasoning(reasoning_text)
                elif isinstance(event, ToolStarted):
                    tool_running = True
                    label = TOOL_LABELS.get(event.name, event.name)
                    deps.ui.tool(label, event.detail)
                    if deps._stream_sink is not None:
                        deps._stream_sink.tool(label, event.detail)
                elif isinstance(event, ToolFinished):
                    tool_running = False
                    if event.diff and deps.cfg.interface.show_diffs:
                        filename = event.diff_name or "arquivo"
                        deps.ui.diff(filename, event.diff)
                        if deps._stream_sink is not None:
                            deps._stream_sink.diff(filename, event.diff)
                    if event.status == "error" and event.error:
                        deps.logger.debug(
                            "ferramenta %s falhou: %s", event.name, event.error
                        )
                elif isinstance(event, PermissionAsked):
                    await self._handle_permission(event)
                elif isinstance(event, TurnCompleted):
                    if event.message_id:
                        deps._last_assistant_message_id = event.message_id
                    if event.usage:
                        deps.logger.debug("tokens do turno: %s", event.usage)
                    if not collected and event.text:
                        emit_text(event.text)
                    break
                elif isinstance(event, TurnFailed):
                    raise AgentError(event.message)
                elif isinstance(event, TurnCancelled):
                    # Quem pediu o abort (botao parar, Escape, /interromper)
                    # espera o turno terminar aqui: sem marcar a sessao, o
                    # proximo turno so' destravaria depois do `stall_timeout`.
                    deps._session_dirty = True
                    raise TurnInterrupted()
                elif isinstance(event, ModelFallback):
                    # O turno seguiu noutro modelo por credencial recusada. A
                    # pessoa precisa saber: a resposta nao veio do modelo que
                    # ela configurou, e o problema (saldo/chave) continua la.
                    deps.logger.warning(
                        "fallback de modelo: %s -> %s (%s)",
                        event.from_slug,
                        event.to_slug,
                        event.reason,
                    )
                    deps.ui.warning(
                        f"modelo {event.from_slug} recusou a credencial "
                        f"({event.status_code}); seguindo com {event.to_slug}"
                    )
        finally:
            for chunk in deps._flush_display():
                if not wrote_stream:
                    deps.ui.begin_stream()
                    wrote_stream = True
                deps.ui.token(chunk)
                if deps._stream_sink is not None:
                    deps._stream_sink.token(chunk)
            if wrote_stream:
                deps.ui.end_stream()

        return "".join(collected).strip()

    async def _handle_permission(self, event: PermissionAsked) -> None:
        deps = self.deps
        if not event.request_id:
            return
        if deps.cfg.agent.auto_approve:
            answer = "once"
            deps.logger.info(
                "auto-aprovando permissao %s (%s)", event.request_id, event.tool
            )
        else:
            deps._permission_active = True
            try:
                answer = await asyncio.to_thread(
                    deps.ui.permission,
                    event.tool,
                    list(event.resources),
                    request_id=event.request_id,
                )
            finally:
                deps._permission_active = False
        try:
            await deps.client.reply_permission(
                deps.session_id, event.request_id, answer
            )
        except (AgentError, ValueError) as exc:
            deps.logger.warning(
                "falha ao responder permissao %s: %s", event.request_id, exc
            )
            deps.ui.warning(
                "não foi possível responder à permissão (ela pode ter expirado)."
            )


__all__ = ["TOOL_LABELS", "TurnInterrupted", "TurnService", "TurnoDeps"]
