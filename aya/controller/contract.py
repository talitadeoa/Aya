"""Contrato explicito compartilhado entre os mixins do Orchestrator.

Os mixins (fala, turnos, voz, comandos, registro e iniciativa) operam sobre o
mesmo objeto e acessam estado criado em ``Orchestrator.__init__`` alem de
metodos definidos em outros mixins. Sem uma declaracao comum, o mypy analisa
cada classe isoladamente e nao enxerga esse acoplamento.

Esta classe apenas declara os atributos e os metodos cruzados, sem valores e
sem implementacao. Nunca deve ser instanciada; a base concreta continua sendo
o ``Orchestrator``.
"""

from __future__ import annotations

import asyncio
import logging
from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

from aya.agent import AgentClient
from aya.audio.recorder import ContinuousListener, Recorder
from aya.config import Config
from aya.controller.commands import CommandService
from aya.controller.goals import GoalTracker
from aya.controller.initiative import InitiativeService
from aya.controller.memory import MemoryService
from aya.controller.modes import Persona
from aya.controller.registration import RegistrationService
from aya.controller.scheduler import Scheduler
from aya.controller.speech import SpeechService
from aya.controller.turns import TurnService
from aya.controller.voice import VoiceService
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


class OrchestratorContract(ABC):
    # --- servicos e contexto ---
    cfg: Config
    logger: logging.Logger
    ui: TerminalUI
    store: MemoryStore
    index: SecondBrainIndex
    brain: SecondBrain
    tts: TTSManager
    transcriber: WhisperTranscriber
    recorder: Recorder
    client: AgentClient
    telegram: TelegramClient
    directory: Path
    persona: Persona
    conversation_id: int | None
    session_id: str
    # Canal de origem (cli, telegram, ...): separa historico e modo por canal.
    channel: str
    # Este processo e o dono do poller do Telegram? Muda o destino da
    # proatividade: dono entrega no chat, os demais nao falam (nem em audio).
    owns_telegram: bool

    goals: GoalTracker
    # Servicos de dominio (Agenda, estudos, tarefas, carteira): o perfil
    # instala os mixins dele, que declaram os tipos. Aqui ficam `Any` para o
    # nucleo nao conhecer os clientes.
    watchlist: Any
    # Foco e' do motor (`aya.focus.FocusStore`, criado no `__init__`): a
    # astronomia e' que mora no perfil. `Any` porque quem le pode ser mixin
    # de dominio.
    focus: Any
    tasks: Any
    agenda: Any
    estudos: Any

    # --- colaboradores (F4) ---
    # Cada mixin que vira servico deixa de declarar os metodos aqui e passa a
    # expor o colaborador. A declaracao do atributo e' o que o mypy usa nos
    # pontos que ainda chamam pelo motor durante a transicao; ela some junto
    # com o arquivo na F4.8.
    _registration: RegistrationService
    _speech: SpeechService
    _memory: MemoryService
    _voice: VoiceService
    _initiative: InitiativeService
    _scheduler: Scheduler
    _commands: CommandService
    _turns: TurnService

    # --- estado de execucao ---
    _prefs_cache: str
    _prefs_mtime: float
    _last_activity: float
    _busy: bool
    _restart_requested: bool
    _last_error: str
    #: O ultimo turno terminou cancelado (botao parar, Escape, /interromper).
    _last_turn_interrupted: bool
    _recording: bool
    _listening: bool
    _voice_mode: bool
    _pending_input: str
    _stream_sink: StreamSink | None
    _mic_muted: bool
    _permission_active: bool
    _last_listen_at: float
    _listener: ContinuousListener | None
    _speaking_event: asyncio.Event

    # --- iniciativa/agenda ---
    # Briefing nao e' estado do nucleo: o relogio e' atributo declarado pelo
    # perfil em `BriefingSpec.relogio` e mora no motor (criado pelo servico
    # `aya/control/briefing.py` no primeiro uso). `_briefing_task` e
    # `_briefing_last_attempt` sairam do contrato junto com o mixin.
    _proactive_task: asyncio.Task[None] | None
    _memory_task: asyncio.Task[None] | None
    _market_last_attempt: float
    _dream_report_last_attempt: float
    _career_task: asyncio.Task[None] | None
    _career_last_attempt: float
    # Servico de pendencias (motor): o card e o chat chamam por ele.
    pendencias: Any
    # `pending_create`/`pending_edit` NAO entram aqui de proposito: o nucleo
    # acessa por `getattr(motor, ...)` em `agent/tools/pendencias.py`, porque o
    # corpo e' do perfil (`Capability.pending_label`). Declarar o metodo do
    # nada — anotacao que ninguem le no nucleo — ainda colidia com o do perfil
    # no mypy (`Cannot determine type`).
    _task_session_id: str | None
    _echo_sessions: dict[str, str]
    _echo_cache: dict[str, dict[str, str]]
    _tasks_next_check: float
    _task_page_updated_at: str | None
    _agenda_next_check: float
    _agenda_seen: set[str]
    _agenda_day: date | None
    _estudos_next_check: float

    # --- fala/streaming ---
    _warmup_task: asyncio.Task[None] | None
    # Raciocinio acumulado do turno atual e do ultimo turno concluido.
    _turn_reasoning: str
    _last_turn_reasoning: str
    _session_dirty: bool
    _last_assistant_message_id: str | None
    _transition_lock: asyncio.Lock
    _resume_context: str
    _audiobook_lock: asyncio.Lock

    # --- memoria diaria ---
    # --- rotinas continuas (mixin proprio, chamado pelos lacos) ---
    @abstractmethod
    def _routine_on(
        self, routine_id: str, overrides: dict[str, bool] | None = None
    ) -> bool:
        ...

    @abstractmethod
    def _routine_overrides(self) -> dict[str, bool]:
        ...

    @abstractmethod
    def _routine_handler(self, routine_id: str) -> Any:
        ...

    @abstractmethod
    async def _run_routine(
        self,
        routine_id: str,
        handler: Callable[..., Awaitable[Any]],
        now: datetime,
        *,
        overrides: dict[str, bool] | None = None,
    ) -> None:
        ...

    @abstractmethod
    async def _call_routine_handler(self, handler: Any, now: datetime) -> None:
        ...

    @abstractmethod
    async def run_routine_now(self, routine_id: str) -> dict[str, Any]:
        ...

    # --- metodos que um mixin chama de outro (implementados no motor) ---
    @abstractmethod
    def _mode_meta_key(self) -> str:
        ...

    @abstractmethod
    async def _clear_stale_session(self, session_id: str | None = None) -> None:
        ...

    @abstractmethod
    def _take_resume_context(self) -> str:
        ...

    @abstractmethod
    async def select_mode(self, key: str) -> None:
        ...

    # --- agendador (fase C) e handlers das automacoes ---
