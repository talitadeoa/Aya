"""Orquestrador da Aya: voz -> STT -> contexto -> agente -> resposta/voz.

O comportamento concreto vive em mixins coesos (fala, turnos, voz, comandos,
registro e iniciativa). Esta classe mantem o estado compartilhado, o ciclo de
vida (bootstrap/shutdown) e a sessao/conversa ativa.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from abc import ABCMeta
from datetime import datetime
from pathlib import Path
from typing import Any, Protocol

from aya.agent import AgentClient, AgentError
from aya.agent.types import SessionInfo
from aya.audio.recorder import ContinuousListener, Recorder
from aya.config import Config
from aya.controller.commands import CommandService
from aya.controller.goals import GoalTracker
from aya.controller.initiative import InitiativeService
from aya.controller.memory import MemoryService
from aya.controller.modes import Persona, all_personas, get_persona, resolve_mode
from aya.controller.pendencias import PendenciasService
from aya.controller.registration import RegistrationService
from aya.controller.routines import RoutineService
from aya.controller.scheduler import Scheduler
from aya.controller.speech import SpeechService
from aya.controller.turns import TurnService
from aya.controller.voice import VoiceService
from aya.focus import FocusStore, focus_path
from aya.identity import user_name
from aya.interface.terminal import TerminalUI
from aya.memory.store import MemoryStore
from aya.secondbrain.index import SecondBrainIndex
from aya.secondbrain.notes import SecondBrain
from aya.stt.faster_whisper import WhisperTranscriber
from aya.telegram.client import TelegramClient
from aya.tts.manager import TTSManager


class StreamSink(Protocol):
    """Destino de streaming consumido durante um turno."""

    def token(self, text: str) -> None: ...

    def reasoning(self, text: str) -> None: ...

    def tool(self, name: str, detail: str = "") -> None: ...

    def diff(self, filename: str, patch: str) -> None: ...

# Nome antigo -> (servico no motor, metodo no servico). A tabela e' a unica
# fonte da fachada: tirar um mixin deixa de exigir apagar metodos da classe.
_SERVICOS: dict[str, tuple[str, str]] = {
    # F4.1 registro
    "_handle_pending": ("_registration", "handle_pending"),
    "_handle_preference": ("_registration", "handle_preference"),
    "_handle_register": ("_registration", "handle_register"),
    "_preferences_block": ("_registration", "preferences_block"),
    # F4.5 fala/streaming
    "_start_speech_streaming": ("_speech", "start_speech_streaming"),
    "_feed_speech": ("_speech", "feed_speech"),
    "_feed_display": ("_speech", "feed_display"),
    "_flush_display": ("_speech", "flush_display"),
    "_finish_speech_streaming": ("_speech", "finish_speech_streaming"),
    "_stop_speech_streaming": ("_speech", "stop_speech_streaming"),
    "_speak": ("_speech", "speak"),
    # F4.8 voz
    "_voice_available": ("_voice", "voice_available"),
    "_return_to_text": ("_voice", "return_to_text"),
    "_continuous_loop": ("_voice", "continuous_loop"),
    "_read_user_input": ("_voice", "read_user_input"),
    # F4.4 agendador
    "start_scheduler": ("_scheduler", "start"),
    "run_automation_now": ("_scheduler", "run_now"),
    # F4.6 comandos
    "_handle_command": ("_commands", "_handle_command"),
    "_switch_mode": ("_commands", "_switch_mode"),
    "_show_dashboard": ("_commands", "_show_dashboard"),
    "_new_session": ("_commands", "_new_session"),
    "model_messages": ("_commands", "model_messages"),
    "show_model_options": ("_commands", "show_model_options"),
    "switch_provider": ("_commands", "switch_provider"),
    "select_thinking": ("_commands", "select_thinking"),
    "translate_echo": ("_commands", "translate_echo"),
    "translate_zh": ("_commands", "translate_zh"),
    "_switch_model": ("_commands", "_switch_model"),
    # F4.7 turnos
    "_dispatch": ("_turns", "_dispatch"),
    "_dispatch_silent": ("_turns", "_dispatch_silent"),
    "_handle_task_impl": ("_turns", "_handle_task_impl"),
    "_run_turn": ("_turns", "_run_turn"),
    "_turn_impl": ("_turns", "_turn_impl"),
    "_quick_reply": ("_turns", "_quick_reply"),
    "_is_short_prompt": ("_turns", "_is_short_prompt"),
    "_project_context": ("_turns", "_project_context"),
    # F4.2 iniciativa
    "_user_name": ("_initiative", "user_name"),
    "_mark_activity": ("_initiative", "mark_activity"),
    "_idle_message": ("_initiative", "idle_message"),
    "_say_proactive": ("_initiative", "say_proactive"),
    "_handle_reminder": ("_initiative", "handle_reminder"),
    "_toggle_continuous": ("_initiative", "toggle_continuous"),
    "_toggle_proactive": ("_initiative", "toggle_proactive"),
    "_proactive_loop": ("_initiative", "proactive_loop"),
    "_proactive_tick": ("_initiative", "proactive_tick"),
    "_idle_checkin": ("_initiative", "idle_checkin"),
    "_fire_due_reminders": ("_initiative", "fire_due_reminders"),
    "_generate_initiative_message": ("_initiative", "generate_initiative_message"),
    "_startup_greeting": ("_initiative", "startup_greeting"),
    "_local_greeting": ("_initiative", "local_greeting"),
    # F4.3 memoria
    "consolidate_day": ("_memory", "consolidate_day"),
    "dream_day": ("_memory", "dream_day"),
    "discard_dream": ("_memory", "discard_dream"),
    "_maybe_consolidate": ("_memory", "_maybe_consolidate"),
    "_maybe_dream": ("_memory", "_maybe_dream"),
    "_maybe_dream_report": ("_memory", "_maybe_dream_report"),
    "_dream_catch_up": ("_memory", "_dream_catch_up"),
    "_consolidate_previous_day": ("_memory", "_consolidate_previous_day"),
    "_start_memory_worker": ("_memory", "start"),
    "_automation_memory": ("_memory", "_automation_memory"),
    "_automation_dream": ("_memory", "_automation_dream"),
    "_handle_consolidate": ("_memory", "_handle_consolidate"),
    "_handle_dream": ("_memory", "_handle_dream"),
    # F4.9 rotinas (gate + disparo manual)
    "_routine_on": ("_routines", "_routine_on"),
    "_routine_overrides": ("_routines", "_routine_overrides"),
    "_run_routine": ("_routines", "_run_routine"),
    "_routine_handler": ("_routines", "_routine_handler"),
    "_call_routine_handler": ("_routines", "_call_routine_handler"),
    "run_routine_now": ("_routines", "run_routine_now"),
}


class _MetaColaboradores(ABCMeta):
    """Faz `hasattr(Orchestrator, "_startup_greeting")` responder True.

    O registry de rotinas confere o handler na **classe**; o metodo real mora
    no servico. Devolve um repasse de classe que funciona tambem ligado.
    """

    def __getattr__(cls, nome: str) -> Any:
        alvo = _SERVICOS.get(nome)
        if alvo is None:
            raise AttributeError(f"{cls.__name__!r} object has no attribute {nome!r}")
        servico, metodo = alvo

        def delegado(self: Any, *args: Any, **kwargs: Any) -> Any:
            return getattr(getattr(self, servico), metodo)(*args, **kwargs)

        delegado.__name__ = nome
        delegado.__qualname__ = f"{cls.__name__}.{nome}"
        return delegado


class Orchestrator(metaclass=_MetaColaboradores):
    """Motor do nucleo: nada de Agenda, estudos, foco ou carteira.

    Tudo isso vem do perfil, que compoe esta classe por
    ``capabilities.orchestrator_base(Orchestrator)``. Sem perfil, o motor sobe
    generico — e o e o mesmo caminho que o repo publico usa.
    """

    # Sink de streaming do turno (declarado para o mypy; instanciado abaixo).
    _stream_sink: StreamSink | None

    def __init__(
        self,
        cfg: Config,
        logger: logging.Logger,
        ui: TerminalUI,
        store: MemoryStore,
        index: SecondBrainIndex,
        brain: SecondBrain,
        tts: TTSManager,
        transcriber: WhisperTranscriber,
        recorder: Recorder,
        client: AgentClient,
        channel: str = "cli",
    ):
        self.cfg = cfg
        self.logger = logger
        self.ui = ui
        self.store = store
        self.index = index
        self.brain = brain
        self.tts = tts
        self.transcriber = transcriber
        self.recorder = recorder
        self.client = client
        self.telegram = TelegramClient(cfg.telegram)
        self.directory = cfg.project_directory()
        # Canal de origem (cli, telegram, ...). Cada canal tem conversas e
        # historico proprios: mesma pasta + mesmo modo nao basta para dividir
        # o fio, senao o terminal e o Telegram conversam entre si.
        self.channel = channel
        # Quem e dono do poller do Telegram entrega a proatividade no chat.
        # Sem isso, o `aya serve` (channel="serve") mandava lembrete para o
        # TTS de uma maquina headless e ninguem recebia nada.
        self.owns_telegram = channel == "telegram"
        self._adopt_legacy_history()
        self.persona = resolve_mode(
            store.get_meta(self._mode_meta_key()) or cfg.interface.default_mode, cfg
        )

        self.conversation_id: int | None = None
        self.session_id: str = ""
        self._last_activity = time.monotonic()
        self._busy = False
        self._restart_requested = False
        self._last_error = ""
        self._recording = False
        self._listening = False
        self._voice_mode = bool(cfg.audio.continuous)
        self._pending_input = ""
        self._stream_sink = None
        self._mic_muted = False
        self._permission_active = False
        self._last_listen_at = time.monotonic()
        self._listener: ContinuousListener | None = None
        self._speaking_event = asyncio.Event()
        self._speaking_event.set()
        self._proactive_task: asyncio.Task | None = None
        self._memory_task: asyncio.Task[None] | None = None
        self._market_last_attempt = 0.0
        self._dream_report_last_attempt = 0.0
        self._career_task: asyncio.Task[None] | None = None
        self._career_last_attempt = 0.0
        # Pendencias (card do web): projetos/tarefas + fila de um item por
        # vez. Servico do motor desde a v14 — nao e' mais mixin de perfil.
        self.pendencias = PendenciasService(
            cfg, store, directory=getattr(self, "directory", None)
        )
        # O aviso de tela (`change_watch`) nasce no canal, nao aqui. Como o
        # servico e' do boot e escuta a UI, o evento sai tanto do turno quanto
        # da rota HTTP: ferramenta e card gravam pelo mesmo servico.
        self._ligar_aviso_de_pendencias()
        # Registro (notas, preferencias, atalho das pendencias): colaborador
        # desde a F4.1. Os metodos publicos com o nome antigo ficam abaixo,
        # delegando -- outros mixins e o perfil chamam por eles.
        # --- colaboradores (F4) ---
        # Cada mixin antigo virou um servico com dependencias explicitas; o
        # motor mantem as fachadas abaixo com os nomes antigos. A declaracao
        # dos tipos mora no `contract.py`, que encolheu junto com os mixins.
        self._registration = RegistrationService(self)
        self._speech = SpeechService(self)
        self._memory = MemoryService(self)
        self._initiative = InitiativeService(self)
        self._scheduler = Scheduler(self)
        self._commands = CommandService(self)
        self._turns = TurnService(self)
        self._voice = VoiceService(self)
        self._routines = RoutineService(self)
        self.focus = FocusStore(focus_path(cfg))  # estado do motor; lua e' do perfil
        self._task_session_id: str | None = None
        self._echo_sessions: dict[str, str] = {}
        self._echo_cache: dict[str, dict[str, str]] = {}
        self.goals = GoalTracker()
        self._audiobook_lock = asyncio.Lock()
        self._warmup_task: asyncio.Task | None = None
        self._turn_reasoning = ""
        self._last_turn_reasoning = ""
        self._session_dirty = False
        self._last_assistant_message_id: str | None = None
        # O turno terminou por interrupcao (botao parar, Escape, /interromper)?
        # Quem consome a resposta de um turno cancelado precisa distinguir
        # "resposta vazia" de "abortado": o texto devolvido e' o mesmo nos dois.
        self._last_turn_interrupted = False
        # Serializa troca de modo/conversa/sessao. Sem isso, dois workers do TUI
        # podem intercalar os awaits e gravar a sessao de um modo na conversa
        # de outro.
        self._transition_lock = asyncio.Lock()
        # Historico local reinjetado no proximo turno quando a sessao antiga
        # nao existe mais (a conversa continua, o contexto do provedor nao).
        self._resume_context = ""

    def _mode_meta_key(self) -> str:
        """Chave do meta onde o modo ativo fica salvo, por canal."""
        return "mode" if self.channel == "cli" else f"mode@{self.channel}"

    # --- fachada dos colaboradores (F4) ---
    # Cada mixin virou servico; o motor mantem os nomes antigos como atributos
    # delegados: `self._speak` existe e chama `self._speech.speak`. Um metodo
    # de repasse por nome nao cabe em `def` (assinaturas diferentes), entao a
    # tabela abaixo e' a unica fonte e o `__getattr__` monta o callable.
    # Testes e o perfil continuam chamando pelos nomes antigos; `monkeypatch`
    # de instancia (linha do `__dict__`) tem precedencia, como antes.
    def __getattr__(self, nome: str) -> Any:
        alvo = _SERVICOS.get(nome)
        if alvo is None:
            raise AttributeError(
                f"{type(self).__name__!r} object has no attribute {nome!r}"
            )
        servico, metodo = alvo
        return getattr(getattr(self, servico), metodo)

    @property
    def _echo_key(self) -> str:
        return self._commands._echo_key

    @property
    def scheduler_task(self) -> asyncio.Task[None] | None:
        """A tarefa do laco (o painel a observa por `scheduler.task`)."""
        return self._scheduler.task

    # Nome antigo do atributo: o painel e os testes o leem direto.
    @property
    def _scheduler_task(self) -> asyncio.Task[None] | None:
        return self._scheduler.task

    def _adopt_legacy_history(self) -> None:
        """Traz conversas do nome antigo do repositório (zora) para o atual."""
        legacy = self.directory.parent / "zora"
        if legacy == self.directory:
            return
        try:
            if self.store.project_has_turns(str(self.directory)):
                return
            if not self.store.project_has_turns(str(legacy)):
                return
            moved = self.store.rehome_conversations(str(legacy), str(self.directory))
            if not moved:
                return
            self.logger.info(
                "histórico de %s adotado em %s (%d conversas)",
                legacy,
                self.directory,
                moved,
            )
            mode = self.store.richest_mode(str(self.directory), self.channel)
            if mode:
                self.store.set_meta(self._mode_meta_key(), mode)
        except Exception:
            self.logger.exception("falha ao adotar o histórico antigo")

    async def _bootstrap(self) -> None:
        await self.client.ensure_ready()
        # A ferramenta `criar_automacao` precisa do banco e da config do
        # processo: o AgentClient nasce antes do store no bootstrap, entao a
        # ligacao acontece aqui (uma vez, idempotente).
        ligar = getattr(self.client, "set_memory_store", None)
        if callable(ligar):
            ligar(self.store)
        # `anotar_pendencia` (so' existe com perfil) chama o motor: mesma
        # ligacao idempotente, feita aqui e nao no clique.
        ligar_motor = getattr(self.client, "set_canal", None)
        if callable(ligar_motor):
            ligar_motor(orchestrator=self)
        if self.cfg.agent.auto_approve:
            self.ui.warning(
                "auto-aprovação de ferramentas do agente está ATIVA (agent.auto_approve=true)"
            )
        self._prepare_conversation()
        assert self.conversation_id is not None
        await self._activate_conversation(self.conversation_id, self.persona)
        await self._seed_last_message_id()
        self._refresh_index_on_start()
        if self._voice_available():
            self._warmup_task = asyncio.create_task(self._warmup_stt())

    def _ligar_aviso_de_pendencias(self) -> None:
        """Ponte servico de pendencias -> UI do canal (SSE).

        O servico nao conhece UI: aqui ele recebe um callback que emite no
        ``ui`` **quando ele tem** ``emit`` (o ``RemoteUI`` do serve/TUI remota).
        No terminal/TUI comum ``emit`` nao existe e o aviso e' silencio, que e'
        o certo: quem esta no terminal ve a linha do proprio comando/turno.
        """
        emitir = getattr(self.ui, "emit", None)
        if not callable(emitir):
            return

        def avisar(tipo: str, dados: dict[str, Any]) -> None:
            # `tipo` e' o canal da tela (`backlog`); o assunto vai no payload,
            # porque o `RemoteUI.emit` reserva o envelope (`type` vira `event`).
            corpo = {chave: valor for chave, valor in (dados or {}).items() if valor != ""}
            emitir(str(tipo or "backlog"), **corpo)

        self.pendencias.set_watch(avisar)

    def _start_background_workers(self) -> None:
        self._start_memory_worker()
        # Briefing, carteira, vagas, memoria e sonho obedecem a agenda da
        # tabela `automations`; quem dispara e o agendador unico.
        self.start_scheduler()
        # Fila das pendencias: liga no boot (nao no clique), para um item
        # enfileirado antes do restart continuar depois dele.
        self.pendencias.start()
        # Trabalho de fundo do perfil: o nucleo chama o gancho, quem existe do
        # outro lado e ele.
        self._start_profile_workers()

    def _start_profile_workers(self) -> None:
        """Gancho dos workers de fundo do perfil (vazio no nucleo)."""

    async def _stop_profile_workers(self) -> None:
        """Gancho de parada dos workers do perfil (vazio no nucleo)."""

    def start_memory(self) -> None:
        """Liga consolidacao e sonho sem depender de uma mensagem recebida.

        No servico do Telegram os workers so subiam no primeiro ``answer_once``:
        um mini reiniciado a noite ficava sem consolidar as 23:00 e sem sonhar
        as 02:00 ate alguem falar com a Aya.
        """
        self._start_memory_worker()

    def start_career(self) -> None:
        """Liga a rotina de vagas sem depender do bootstrap do agente.

        A hora e o gate (`career.enabled`, `telegram.enabled`) sao da
        automacao ``career:weekly`` na tabela, e quem a executa e o agendador
        unico. O nucleo nao precisa de gancho do perfil aqui: o mesmo
        ``start_scheduler`` que liga briefing, carteira e memoria liga vagas.
        """
        iniciar = getattr(self, "_start_career_worker", None)
        if iniciar is not None:
            # Compatibilidade com perfis antigos que ainda definem o gancho.
            iniciar()
            return
        self.start_scheduler()

    def start_automations(self) -> None:
        """Liga o agendador unico (briefing, carteira, vagas, memoria, sonho)."""
        self.start_scheduler()

    def start_proactive(self) -> None:
        """Liga lembretes, agenda e foco sem a TUI (servico do Telegram).

        Sem isso o servico responde mas nunca dispara um lembrete: o laco
        proativo so era criado em ``run()``, que a TUI usa.
        """
        if not self.cfg.proactive.enabled:
            return
        if self._proactive_task is None or self._proactive_task.done():
            self._proactive_task = asyncio.create_task(self._proactive_loop(greet=False))

    def set_proactive_enabled(self, enabled: bool) -> bool:
        """Liga/desliga a iniciativa proativa no processo (tela de automacoes).

        O `/proativo` da TUI e o checkbox do web precisam do mesmo efeito:
        desligar para o laco agora (sem esperar o proximo ciclo) e religar
        criando a tarefa de novo. Devolve se o laco esta rodando depois da
        chamada; **precisa** ser chamado no loop do motor (create_task).
        """
        self.cfg.proactive.enabled = bool(enabled)
        if not enabled:
            tarefa = self._proactive_task
            self._proactive_task = None
            if tarefa is not None:
                tarefa.cancel()
            return False
        if self._proactive_task is None or self._proactive_task.done():
            self._proactive_task = asyncio.create_task(
                self._proactive_loop(greet=False)
            )
        return True

    async def _warmup_stt(self) -> None:
        try:
            await asyncio.to_thread(self.transcriber.warmup)
        except Exception as exc:  # pragma: no cover
            # Um modelo indisponivel nao deve passar despercebido: sem isso o
            # primeiro 'falar' cai num generico "nao entendi".
            self.logger.warning("STT indisponivel: %s", exc)

    async def _shutdown(self) -> None:
        if self._memory_task is not None:
            if not self._memory_task.done():
                try:
                    await asyncio.wait_for(
                        asyncio.shield(self._memory_task), timeout=15.0
                    )
                except Exception:
                    self._memory_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError, Exception):
                        await self._memory_task
            self._memory_task = None
        await self._stop_profile_workers()
        await self._scheduler.stop()
        if self._career_task is not None:
            self._career_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._career_task
            self._career_task = None
        if (
            self.cfg.memory.enabled
            and self.cfg.memory.on_exit
            and datetime.now().astimezone().strftime("%H:%M") >= self.cfg.memory.at
        ):
            try:
                await asyncio.wait_for(
                    self.consolidate_day(
                        datetime.now().astimezone().date(), timeout_seconds=20.0
                    ),
                    timeout=25.0,
                )
            except Exception as exc:  # pragma: no cover - depende do provedor
                self.logger.warning("consolidacao ao sair falhou: %s", exc)
        if self._warmup_task is not None:
            self._warmup_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._warmup_task
            self._warmup_task = None
        await self._stop_speech_streaming()
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
        if self._proactive_task is not None:
            self._proactive_task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._proactive_task
            self._proactive_task = None
        self.tts.stop()
        self.ui.close()
        await self.telegram.aclose()
        await self.client.aclose()

    async def run_once(self, text: str) -> None:
        """Executa uma unica instrucao (util para `aya ask`)."""
        await self._bootstrap()
        try:
            raw = text.strip()
            if not raw:
                return
            if raw.startswith("/"):
                await self._commands._handle_command(raw)
                return
            assert self.conversation_id is not None
            self.store.add_turn(self.conversation_id, "user", raw)
            await self._dispatch(raw)
        finally:
            await self._shutdown()

    async def answer_once(
        self, text: str, speak: bool = False, close: bool = True
    ) -> str:
        """Responde uma instrução externa (ex.: Telegram) e devolve o texto.

        Comando de barra devolve a propria saida (o que ele escreveu em
        ``ui.*`` quando o canal usa uma UI que captura texto, como
        ``PlainTextUI``), nao ``""``: quem chamou e um chat e precisa do texto.
        """
        if not close:
            self._start_background_workers()
        if not self.session_id:
            await self._bootstrap()
        try:
            raw = text.strip()
            if not raw:
                return ""
            if raw.startswith("/"):
                await self._commands._handle_command(raw)
                drenar = getattr(self.ui, "drain", None)
                return str(drenar() or "") if callable(drenar) else ""
            assert self.conversation_id is not None
            self.store.add_turn(self.conversation_id, "user", raw)
            return (
                await self._turns._dispatch(raw)
                if speak
                else await self._turns._dispatch_silent(raw)
            )
        finally:
            if close:
                await self._shutdown()

    @property
    def restart_requested(self) -> bool:
        return self._restart_requested

    @property
    def last_error(self) -> str:
        """Ultimo erro do turno; o Telegram mostra isso em vez de 'Concluido.'."""
        return self._last_error

    @property
    def last_turn_interrupted(self) -> bool:
        """O ultimo turno terminou cancelado? (o `serve` fecha como `aborted`)"""
        return self._last_turn_interrupted

    async def prepare(self) -> None:
        """Sobe servidor/sessão antes do primeiro uso (aquece a TUI)."""
        if not self.session_id:
            await self._bootstrap()
        self._start_background_workers()

    async def answer_stream(self, text: str, sink: StreamSink | None) -> str:
        """Como answer_once, mas envia tokens/eventos para um sink de UI."""
        self._stream_sink = sink
        try:
            return await self.answer_once(text, speak=False, close=False)
        finally:
            self._stream_sink = None

    async def speak_text(self, text: str) -> None:
        await self._speak(text)

    async def aclose(self) -> None:
        await self._shutdown()

    async def start_services(self) -> None:
        """Sobe tudo menos o loop interativo.

        `aya serve` usa isto: o motor (bootstrap, workers de memória, briefing,
        carreira, proatividade) precisa rodar sem ninguém lendo teclado. A TUI
        chama `start()`, que é isto mais o `_loop()`.
        """
        await self._bootstrap()

        if self.cfg.interface.show_banner:
            self.ui.banner(
                project=self.directory,
                session_id=self.session_id,
                model=self.cfg.agent.model_slug(),
                sb_notes=self.index.count(),
                voice=self.tts.provider,
                tts_enabled=self.tts.enabled,
            )
        else:
            self.ui.status(
                self.directory,
                self.session_id,
                self.cfg.agent.model_slug(),
                self.index.count(),
                self.tts.provider,
            )

        if self.cfg.interface.show_metas_on_start:
            try:
                await self._show_dashboard()
            except Exception as exc:  # pragma: no cover
                self.logger.warning("painel de metas: %s", exc, exc_info=True)

        if self.cfg.proactive.enabled and self.cfg.proactive.startup_greeting:
            if self._routine_on("initiative:greeting"):
                try:
                    await self._startup_greeting()
                except Exception as exc:  # pragma: no cover
                    self.logger.warning(
                        "falha na saudação inicial: %s", exc, exc_info=True
                    )

        if self.cfg.proactive.enabled:
            self._proactive_task = asyncio.create_task(self._proactive_loop(greet=False))

        self._start_background_workers()

        # Rotina de boot do perfil (foco/lua): o handler so existe quando ele
        # registrou a rotina. Sem handler, nada acontece — nao ha `if` de
        # dominio aqui.
        if self._routine_on("initiative:focus"):
            handler = self._routine_handler("initiative:focus")
            if handler is not None:
                try:
                    await handler(datetime.now().astimezone())
                except Exception as exc:  # pragma: no cover
                    self.logger.warning("falha na rotina de boot: %s", exc, exc_info=True)

    async def start(self) -> None:
        await self.start_services()

        if not (self.cfg.audio.continuous and self._voice_available()):
            self.ui.hint(
                "Digite para texto · Enter vazio ou /fala volta à voz · "
                "/ajuda · Ctrl+C interrompe"
            )

        try:
            await self._loop()
        finally:
            await self._shutdown()

    def _prepare_conversation(self) -> None:
        conv = self.store.get_or_create_conversation(
            str(self.directory), self.persona.key, self.channel
        )
        self.conversation_id = int(conv["id"])

    def _refresh_index_on_start(self) -> None:
        if not self.cfg.secondbrain.path:
            return
        if not self.brain.root.exists():
            self.ui.warning(
                f"Second Brain não encontrado em {self.brain.root} (use /indexar após configurar)"
            )
            return
        if not (self.cfg.secondbrain.reindex_on_start or self.index.count() == 0):
            return
        try:
            stats = self.index.reindex()
            if stats["indexed"] or stats["removed"]:
                self.ui.info(
                    f"Second Brain indexado: {stats['indexed']} nova(s), "
                    f"{stats['removed']} removida(s), {stats['total']} no total"
                )
        except Exception as exc:  # pragma: no cover - depende do FS
            self.logger.warning("falha ao indexar Second Brain: %s", exc, exc_info=True)
            self.ui.warning(f"não foi possível indexar o Second Brain: {exc}")

    async def _open_session(
        self, conversation_id: int, persona: Persona
    ) -> tuple[str, bool]:
        """Retoma a sessao da conversa ou cria uma nova.

        Devolve ``(session_id, criada)``. O segundo item diz se a sessao
        anterior sumiu (ou nunca existiu), para que o chamador possa reinjetar
        o historico local no proximo turno.
        """
        conv = self.store.get_conversation(conversation_id)
        sid = conv["agent_session_id"]
        if self.cfg.agent.resume_session and sid:
            existing = await self.client.get_session(sid)
            if existing and self._session_in_directory(existing):
                return sid, False
            if existing:
                self.logger.warning(
                    "sessao %s da conversa %s pertence a %s, nao a %s; abrindo nova",
                    sid,
                    conversation_id,
                    existing.directory or "?",
                    self.directory,
                )
                self.ui.warning(
                    "a conversa apontava para uma sessão de outro diretório; abrindo nova"
                )
            else:
                self.logger.warning(
                    "sessao %s da conversa %s nao existe mais; abrindo nova",
                    sid,
                    conversation_id,
                )
        session = await self.client.create_session(
            title=f"Aya — {self.directory.name} · {persona.name}",
            model=self.client.model,
        )
        self.store.set_session(conversation_id, session.id)
        return session.id, True

    def _session_in_directory(self, session: SessionInfo) -> bool:
        """A API retoma sessao de qualquer diretorio; prompt so funciona no dono."""
        if not session.directory:
            return True
        try:
            return Path(session.directory).resolve() == self.directory.resolve()
        except OSError:
            return False

    async def _ensure_session(self) -> str:
        """Mantido para compatibilidade; le o estado atual."""
        assert self.conversation_id is not None
        sid, _created = await self._open_session(self.conversation_id, self.persona)
        return sid

    async def _activate_conversation(
        self,
        conversation_id: int,
        persona: Persona,
        *,
        seed_history: bool = True,
    ) -> None:
        """Troca conversa+persona+sessao como uma unica operacao.

        Tudo o que depende de await acontece antes; o estado compartilhado so e
        alterado no fim, já com a sessao certa. Assim duas trocas simultaneas
        nao se cruzam.
        """
        async with self._transition_lock:
            sid, created = await self._open_session(conversation_id, persona)
            if created and seed_history:
                context = self._history_context(conversation_id)
                if context:
                    self._resume_context = context
                    self.logger.info(
                        "historico da conversa %s sera reinjetado no proximo turno",
                        conversation_id,
                    )
            self.persona = persona
            self.conversation_id = conversation_id
            self.session_id = sid
            self._last_assistant_message_id = None
            self.store.set_meta(self._mode_meta_key(), persona.key)
            await self._clear_stale_session(sid)

    def _history_context(self, conversation_id: int, limit: int = 12) -> str:
        """Resume os ultimos turnos locais para reconstruir o contexto."""
        nome = user_name(self.cfg)
        lines: list[str] = []
        for row in self.store.turns(conversation_id, limit=limit):
            role = str(row["role"])
            if role not in {"user", "assistant"}:
                continue
            text = " ".join(str(row["text"]).split())
            if not text:
                continue
            if len(text) > 400:
                text = text[:400].rstrip() + "…"
            lines.append(f"{nome if role == 'user' else 'Aya'}: {text}")
        if not lines:
            return ""
        body = "\n".join(lines)
        if len(body) > 3000:
            body = body[-3000:].split("\n", 1)[-1]
        return (
            "[Contexto de continuidade — histórico local recuperado porque a "
            "sessão anterior não estava disponível. Use apenas quando for "
            "relevante.]\n" + body
        )

    def _take_resume_context(self) -> str:
        context, self._resume_context = self._resume_context, ""
        return context

    async def _clear_stale_session(self, session_id: str | None = None) -> None:
        """Aborta uma execucao presa (sessao em busy) antes de iniciar outra."""
        sid = session_id or self.session_id
        if not sid:
            return
        try:
            status = await self.client.session_status(sid)
        except AgentError:
            return
        if status and isinstance(status, dict) and status.get("type") != "idle":
            self.logger.warning("sessao presa (%s); abortando antes do proximo turno", status)
            self.ui.warning("liberando uma execução anterior presa…")
            await self.client.abort(sid)
            await asyncio.sleep(0.2)

    async def _seed_last_message_id(self) -> None:
        """Cacheia o id da ultima resposta para evitar um GET a cada turno."""
        try:
            message = await self.client.latest_assistant(self.session_id)
        except AgentError:
            return
        if message and message.id:
            self._last_assistant_message_id = message.id

    async def _loop(self) -> None:
        while True:
            if self._voice_mode and self._voice_available():
                quit_app = await self._voice.continuous_loop()
                if quit_app:
                    return
                continue

            try:
                text = await self._voice.read_user_input()
            except EOFError:
                self.ui.info("até logo.")
                return
            except KeyboardInterrupt:
                self.ui.info("")
                continue

            if text is None:
                continue
            self._mark_activity()
            text = text.strip()
            if not text:
                if self._voice_available():
                    self._voice_mode = True
                    self.cfg.audio.continuous = True
                continue

            self._voice_mode = False
            self.cfg.audio.continuous = False

            width = max(20, self.ui.console.width)
            rotulo = f"{user_name(self.cfg)}: "
            lines = max(1, (len(rotulo) + len(text) + width - 1) // width)
            self.ui.erase_input_line(lines)
            if text.startswith("/"):
                if await self._commands._handle_command(text):
                    return
                continue

            self.ui.print_user(text)
            assert self.conversation_id is not None
            self.store.add_turn(self.conversation_id, "user", text)

            try:
                await self._turns._dispatch(text)
            except (KeyboardInterrupt, asyncio.CancelledError):
                self.tts.stop()
                self.ui.warning("interrompido")
                continue

    def modes(self) -> list[Persona]:
        return list(all_personas(self.cfg).values())

    @property
    def mode_key(self) -> str:
        return self.persona.key

    @property
    def mode_name(self) -> str:
        return self.persona.name

    def sessions(self) -> list[dict[str, Any]]:
        rows = self.store.list_conversations(
            str(self.directory), self.persona.key, self.channel
        )
        result: list[dict[str, Any]] = []
        for row in rows:
            result.append(
                {
                    "id": int(row["id"]),
                    "title": row["title"] or "Sem título",
                    "updated_at": row["updated_at"],
                    "turns": int(row["turn_count"]),
                    "session_id": row["agent_session_id"] or "",
                    "current": int(row["id"]) == self.conversation_id,
                }
            )
        return result

    def history(self) -> list[dict[str, Any]]:
        """Turnos da conversa ativa, com o raciocinio de cada resposta.

        O raciocinio fica no banco (schema v12) para a tela redesenhar o
        historico -- nao so o turno que acabou de rodar.
        """
        if self.conversation_id is None:
            return []
        turnos: list[dict[str, Any]] = []
        for row in self.store.turns(self.conversation_id, limit=200):
            raciocinio = ""
            try:
                raciocinio = str(row["reasoning"] or "")
            except (IndexError, KeyError):
                raciocinio = ""
            turnos.append(
                {
                    "role": row["role"],
                    "text": row["text"],
                    "reasoning": raciocinio,
                }
            )
        return turnos

    async def select_mode(self, key: str) -> None:
        persona = get_persona(key, self.cfg)
        if persona is None:
            return
        conv = self.store.get_or_create_conversation(
            str(self.directory), persona.key, self.channel
        )
        await self._activate_conversation(int(conv["id"]), persona)

    async def select_conversation(self, conversation_id: int) -> None:
        try:
            conv = self.store.get_conversation(conversation_id)
        except KeyError:
            return
        persona = resolve_mode(conv["mode"])
        self.store.set_current(conversation_id)
        await self._activate_conversation(conversation_id, persona)

    async def new_session(self) -> None:
        await self._commands._new_session()

    def mark_session_dirty(self) -> None:
        """Pede uma checagem de sessão presa no próximo turno (ex.: após abortar)."""
        self._session_dirty = True
