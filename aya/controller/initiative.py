"""Iniciativa proativa: saudacoes, lembretes e check-in de ociosidade.

Era um mixin do ``Orchestrator``. Virou colaborador (F4.2): recebe no
``__init__`` so' o que usa, declarado no ``Protocol`` abaixo. O
``Orchestrator`` cria o servico e delega os metodos com o nome antigo, para
os outros mixins e o perfil nao precisarem mudar.

O que depende de dados de uma pessoa (Agenda, estudos, foco, pagina de
tarefas) vive no perfil (`aya_personal/mixin_initiative.py`); o laco so
percorre o registry de rotinas e chama o handler que estiver registrado.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import re
import time
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from typing import Any, Protocol

from aya.agent import AgentClient
from aya.config import Config
from aya.control import routines as routines_mod
from aya.controller.goals import GoalTracker
from aya.controller.modes import Persona
from aya.controller.proactive import ReminderSpec, greeting_for, in_quiet_hours
from aya.controller.prompt import humor_directive
from aya.memory.store import MemoryStore
from aya.secondbrain.notes import SecondBrain
from aya.telegram.client import TelegramClient
from aya.tts.manager import TTSManager


class IniciativaDeps(Protocol):
    """O que a iniciativa le do motor (nada alem disso)."""

    cfg: Config
    store: MemoryStore
    # `Any`: importar TerminalUI aqui quebraria a direcao das camadas.
    ui: Any
    tts: TTSManager
    brain: SecondBrain
    logger: logging.Logger
    client: AgentClient
    telegram: TelegramClient
    goals: GoalTracker
    persona: Persona
    #: Canal de origem (cli, telegram, serve) e se este e' o dono do poller:
    #: juntos decidem se a proatividade vai para o chat ou para o alto-falante.
    channel: str
    owns_telegram: bool
    # Estado compartilhado: outros mixins (voz, laco) e testes leem/gravam.
    _busy: bool
    _recording: bool
    _listening: bool
    _voice_mode: bool
    _last_activity: float
    _proactive_task: asyncio.Task[None] | None
    # `_agenda_pending_names` nao entra: so' o perfil o cria (declarado no
    # contrato dele) e aqui ele e' lido por `getattr`, com default vazio.

    async def _speak(self, text: str) -> None: ...

    def _routine_overrides(self) -> dict[str, bool]: ...

    def _routine_handler(self, routine_id: str) -> Any: ...

    async def _run_routine(
        self,
        routine_id: str,
        handler: Callable[..., Awaitable[Any]],
        now: datetime,
        *,
        overrides: dict[str, bool] | None = None,
    ) -> None: ...


class InitiativeService:
    """Saudacao, lembretes e check-in, sem herdar o contrato do orquestrador."""

    def __init__(self, deps: IniciativaDeps) -> None:
        self.deps = deps
        # Estado que so' este servico le: antes morava no ``__init__`` do motor.
        self._user_name_cache: str | None = None
        self._proactive_count = 0
        self._proactive_day = datetime.now().astimezone().date()
        self._last_proactive = 0.0
        self._last_idle_message = ""
        self._initiative_session_id: str | None = None

    def mark_activity(self) -> None:
        self.deps._last_activity = time.monotonic()

    def user_name(self) -> str:
        """Nome de quem usa: ``interface.user_name`` e, se vazio, o Second Brain.

        O repo nao carrega nome de ninguem: o TOML manda; a nota de
        preferencias do Second Brain ("Nome preferido: ...") continua valendo
        como fallback de quem ja tinha isso escrito.
        """
        deps = self.deps
        if self._user_name_cache is None:
            nome = str(getattr(deps.cfg.interface, "user_name", "") or "").strip()
            if not nome:
                preferences = deps.brain.load_preferences()
                match = re.search(r"Nome preferido:\s*([^\n.]+)", preferences, re.IGNORECASE)
                nome = match.group(1).strip() if match else ""
            self._user_name_cache = nome
        return self._user_name_cache

    async def handle_reminder(self, spec: ReminderSpec) -> None:
        deps = self.deps
        reminder_id = deps.store.add_reminder(
            spec.label, spec.due.isoformat(timespec="seconds")
        )
        when = spec.due.strftime("%d/%m às %H:%M")
        deps.ui.success(f"lembrete #{reminder_id} para {when}: {spec.label}")
        await deps._speak(f"Combinado. Vou te lembrar de {spec.label} {when}.")

    def toggle_continuous(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            deps.cfg.audio.continuous = arg == "on"
        else:
            deps.cfg.audio.continuous = not deps.cfg.audio.continuous
        deps._voice_mode = deps.cfg.audio.continuous
        if deps.cfg.audio.continuous:
            # No modo voz a resposta também é falada; o texto volta a ser mudo.
            deps.tts.enabled = True
            deps.ui.success("modo voz ativado; fale à vontade e ouça a resposta")
        else:
            deps.tts.stop()
            deps.tts.enabled = False
            deps.ui.success("modo texto ativado; respostas sem voz")

    def toggle_proactive(self, argument: str) -> None:
        deps = self.deps
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            deps.cfg.proactive.enabled = arg == "on"
        else:
            deps.cfg.proactive.enabled = not deps.cfg.proactive.enabled
        if deps.cfg.proactive.enabled:
            if deps._proactive_task is None or deps._proactive_task.done():
                deps._proactive_task = asyncio.create_task(self.proactive_loop(greet=False))
            deps.ui.success("iniciativa proativa ativada")
        else:
            deps.ui.success("iniciativa proativa desativada (lembretes já criados ficam salvos)")

    async def proactive_loop(self, greet: bool = True) -> None:
        deps = self.deps
        cfg = deps.cfg.proactive
        if not cfg.enabled:
            return
        await asyncio.sleep(1.0)
        if greet and cfg.startup_greeting:
            await self.startup_greeting()
        while True:
            await asyncio.sleep(max(5.0, cfg.check_interval_seconds))
            if not deps.cfg.proactive.enabled:
                continue
            if deps._busy or deps._recording or deps._listening:
                continue
            now = datetime.now().astimezone()
            if in_quiet_hours(now, cfg.quiet_hours):
                continue
            try:
                await self.proactive_tick(now)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover
                deps.logger.warning("falha na rotina proativa: %s", exc, exc_info=True)

    async def proactive_tick(self, now: datetime) -> None:
        """Um ciclo da iniciativa: cada rotina passa pelo gate do painel.

        Separado do laco para o gate ser testavel sem ``sleep`` e para a tela
        listar exatamente o que roda aqui. A leitura da tabela ``routines`` e
        uma so por ciclo (``_routine_overrides``), nao uma por rotina.

        O nucleo **nao** conhece as rotinas: percorre o registry
        (``loop_routines``) e resolve o corpo pelo ``_routine_handler``. Quem
        acrescenta uma rotina de laco (inclusive o perfil) so registra o
        ``Routine`` e o handler — nao existe ``if`` aqui.
        """
        deps = self.deps
        overrides = deps._routine_overrides()
        for item in routines_mod.loop_routines():
            handler = deps._routine_handler(item.id)
            if handler is None:
                continue
            await deps._run_routine(item.id, handler, now, overrides=overrides)

    async def idle_checkin(self, now: datetime) -> None:
        """Check-in de ociosidade (o corpo que vivia inline no laco)."""
        deps = self.deps
        cfg = deps.cfg.proactive
        idle_for = (time.monotonic() - deps._last_activity) / 60.0
        if idle_for >= cfg.idle_minutes and self.can_idle_checkin(now):
            await self.say_proactive(await self.generate_initiative_message())
            deps._last_activity = time.monotonic()

    async def fire_due_reminders(self) -> None:
        deps = self.deps
        if not deps.cfg.proactive.reminders:
            return
        now = datetime.now().astimezone()
        if in_quiet_hours(now, deps.cfg.proactive.quiet_hours):
            return
        grace = deps.cfg.proactive.reminder_grace_hours
        cutoff = (now - timedelta(hours=grace)).isoformat(timespec="seconds")
        recentes, perdidos = deps.store.due_reminders_split(
            now.isoformat(timespec="seconds"), cutoff
        )
        # O que venceu agora toca primeiro; o que ficou perdido sai depois,
        # num resumo so', para nao falar cinco vezes seguidas.
        for row in recentes:
            await self.say_proactive(f"Lembrete: {row['text']}", count=False)
            deps.store.mark_reminder_spoken(int(row["id"]))
        if perdidos:
            await self.say_proactive(self.resumo_perdidos(perdidos), count=False)
            for row in perdidos:
                deps.store.mark_reminder_spoken(int(row["id"]))

    @staticmethod
    def resumo_perdidos(perdidos: Sequence[Any]) -> str:
        """Uma frase para os lembretes que venceram enquanto a Aya estava fora."""
        itens = [
            f"{row['text']} ({datetime.fromisoformat(str(row['due_at'])).strftime('%d/%m às %H:%M')})"
            for row in perdidos[:5]
        ]
        if len(perdidos) == 1:
            return f"Enquanto eu estava fora, venceu este lembrete: {itens[0]}."
        texto = f"Enquanto eu estava fora, venceram {len(perdidos)} lembretes: "
        texto += ", ".join(itens)
        if len(perdidos) > 5:
            texto += f" e mais {len(perdidos) - 5}"
        return texto + "."

    def can_idle_checkin(self, now: datetime) -> bool:
        deps = self.deps
        cfg = deps.cfg.proactive
        if self._proactive_day != now.date():
            self._proactive_day = now.date()
            self._proactive_count = 0
        if self._proactive_count >= cfg.daily_max:
            return False
        elapsed = (time.monotonic() - self._last_proactive) / 60.0
        return elapsed >= cfg.min_interval_minutes

    async def say_proactive(self, text: str, count: bool = True) -> None:
        deps = self.deps
        deps.ui.proactive(text)
        if count:
            self._proactive_count += 1
            self._last_proactive = time.monotonic()
        # O dono do poller entrega no chat, independente do nome do canal: no
        # `aya serve` o channel e "serve" mas quem fala com a pessoa e o
        # Telegram (o TTS do mini nao tem alto-falante para onde ir).
        if deps.channel == "telegram" or deps.owns_telegram:
            await self._notify_telegram(text)
            return
        await deps._speak(text)

    async def _notify_telegram(self, text: str) -> None:
        """Entrega proativa no chat. Falha de rede nao pode matar o laco."""
        deps = self.deps
        if not getattr(deps.telegram, "enabled", False):
            return
        try:
            await deps.telegram.send_message(text)
        except Exception as exc:
            deps.logger.warning("proativo: falha ao enviar no Telegram: %s", exc)

    def idle_message(self) -> str:
        options = [
            "Ainda estou por aqui. Quer continuar de onde paramos?",
            "Se quiser, posso resumir o que fizemos até agora.",
            "Quer retomar algum projeto ou revisar suas metas?",
            "Estou disponível se quiser pensar em algo junto.",
            "Como está seu ânimo agora?",
            "Quer só conversar um pouco?",
            "Posso te ajudar a destravar alguma coisa?",
            "O que está ocupando sua cabeça agora?",
            "Quer um café e uma pausa?",
            "Tô por aqui, sem pressa.",
            "Como foi seu dia até agora?",
        ]
        choices = [option for option in options if option != self._last_idle_message]
        message = random.choice(choices or options)
        self._last_idle_message = message
        return message

    async def generate_initiative_message(self, greeting: bool = False) -> str:
        deps = self.deps
        now = datetime.now().astimezone()
        hora = now.strftime("%H:%M")
        pending = deps.store.pending_reminders()
        # Nomes das tarefas da Agenda: so' o perfil os enche (nao moram aqui).
        # O `getattr` cobre o motor so' de nucleo, onde o atributo pode faltar.
        nomes = getattr(deps, "_agenda_pending_names", ()) or ()
        agenda = ", ".join(nomes[:5]) or "nenhuma"
        metas = ", ".join(goal.label for goal in deps.goals.all()) or "nenhuma"
        last = self._last_idle_message or "(nenhuma)"
        nome = self.user_name()
        if greeting:
            instruction = (
                "É a primeira mensagem do dia. Cumprimente a pessoa de forma "
                "carinhosa, acolhedora e espontânea."
            )
        else:
            instruction = (
                "Inicie uma conversa com a pessoa de forma carinhosa, acolhedora "
                "e espontânea, como quem está por perto."
            )
        prompt = (
            f"Contexto: agora são {hora} ({greeting_for(now)}). "
            f"Modo ativo: {deps.persona.name}. "
            f"Lembretes pendentes: {len(pending)}. "
            f"Tarefas pendentes na agenda: {agenda}. "
            f"Metas: {metas}. "
            f"Última mensagem de iniciativa: {last}.\n\n"
            "Pode mencionar metas ou tarefas quando for genuinamente relevante ou "
            "houver algo novo/urgente. Evite repetir pendências por hábito.\n\n"
            f"{instruction} Responda APENAS com a frase, em português do Brasil, "
            "com no máximo 25 palavras. Não use listas, emojis ou aspas. Não diga "
            "que é uma IA e não repita a última mensagem. Não precisa usar o nome "
            "dela toda vez."
        )
        system = (
            "Você é a Aya, assistente pessoal. Seja calorosa, "
            "carinhosa e espontânea, sem exageros."
            + (f" A pessoa se chama {nome}." if nome else "")
        )
        humor = humor_directive(deps.cfg.interface.humor)
        if humor:
            system = f"{system} {humor}"
        try:
            if not self._initiative_session_id:
                session = await deps.client.create_session(
                    title="Aya — iniciativa", model=deps.client.model
                )
                self._initiative_session_id = session.id
            response = await asyncio.wait_for(
                deps.client.prompt_sync(
                    self._initiative_session_id, prompt, system=system
                ),
                timeout=20.0,
            )
            text = " ".join(response.text.split()).strip().strip('"').strip("'")
            if text:
                self._last_idle_message = text
                return text
        except Exception as exc:  # pragma: no cover - depende do modelo/rede
            deps.logger.warning("iniciativa via LLM falhou: %s", exc)
            if self._initiative_session_id:
                with contextlib.suppress(Exception):
                    await deps.client.abort(self._initiative_session_id)
        return self.idle_message()

    async def startup_greeting(self) -> None:
        deps = self.deps
        now = datetime.now().astimezone()
        pending = deps.store.pending_reminders()
        if deps.cfg.proactive.greeting_via_llm:
            message = await self.generate_initiative_message(greeting=True)
        else:
            message = self.local_greeting(now)
        if pending:
            message += f" Você tem {len(pending)} lembrete(s) pendente(s)."
        if in_quiet_hours(now, deps.cfg.proactive.quiet_hours):
            deps.ui.proactive(message)
            return
        await self.say_proactive(message, count=False)

    def local_greeting(self, now: datetime) -> str:
        greet = greeting_for(now)
        nome = self.user_name()
        base = f"{greet}{', ' + nome if nome else ''}!"
        pendentes = getattr(self.deps, "_agenda_pending_names", ()) or ()
        if pendentes:
            shown = ", ".join(pendentes[:3])
            return f"{base} Hoje você tem: {shown}."
        return f"{base} Como posso ajudar?"


__all__ = ["IniciativaDeps", "InitiativeService"]
