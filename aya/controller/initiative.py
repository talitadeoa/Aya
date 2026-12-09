"""Iniciativa proativa: saudacoes, lembretes e check-in de ociosidade.

O que depende de dados de uma pessoa (Agenda, estudos, foco, pagina de
tarefas) vive no perfil (`aya_personal/mixin_initiative.py`); o laco so
percorre o registry de rotinas e chama o handler que estiver registrado.
"""

from __future__ import annotations

import asyncio
import contextlib
import random
import re
import time
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from aya.control import routines as routines_mod
from aya.controller.contract import OrchestratorContract
from aya.controller.proactive import ReminderSpec, greeting_for, in_quiet_hours
from aya.controller.prompt import humor_directive


class InitiativeMixin(OrchestratorContract):
    # Nomes de tarefa da Agenda no cumprimento/check-in. So' o perfil os
    # enche (`handlers`/mixin), mas o leitor e' do motor: sem o default aqui
    # uma instancia so' do nucleo levanta `AttributeError` na saudacao.
    # Tupla (imutavel) como default: o leitor so' fatia/junta, e o perfil
    # substitui pelo atributo de instancia ao ler as tarefas.
    _agenda_pending_names: Sequence[str] = ()

    def _mark_activity(self) -> None:
        self._last_activity = time.monotonic()

    def _user_name(self) -> str:
        """Nome de quem usa: ``interface.user_name`` e, se vazio, o Second Brain.

        O repo nao carrega nome de ninguem: o TOML manda; a nota de
        preferencias do Second Brain ("Nome preferido: ...") continua valendo
        como fallback de quem ja tinha isso escrito.
        """
        if self._user_name_cache is None:
            nome = str(getattr(self.cfg.interface, "user_name", "") or "").strip()
            if not nome:
                preferences = self.brain.load_preferences()
                match = re.search(r"Nome preferido:\s*([^\n.]+)", preferences, re.IGNORECASE)
                nome = match.group(1).strip() if match else ""
            self._user_name_cache = nome
        return self._user_name_cache

    async def _handle_reminder(self, spec: ReminderSpec) -> None:
        reminder_id = self.store.add_reminder(spec.label, spec.due.isoformat(timespec="seconds"))
        when = spec.due.strftime("%d/%m às %H:%M")
        self.ui.success(f"lembrete #{reminder_id} para {when}: {spec.label}")
        await self._speak(f"Combinado. Vou te lembrar de {spec.label} {when}.")

    def _toggle_continuous(self, argument: str) -> None:
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            self.cfg.audio.continuous = arg == "on"
        else:
            self.cfg.audio.continuous = not self.cfg.audio.continuous
        self._voice_mode = self.cfg.audio.continuous
        if self.cfg.audio.continuous:
            # No modo voz a resposta também é falada; o texto volta a ser mudo.
            self.tts.enabled = True
            self.ui.success("modo voz ativado; fale à vontade e ouça a resposta")
        else:
            self.tts.stop()
            self.tts.enabled = False
            self.ui.success("modo texto ativado; respostas sem voz")

    def _toggle_proactive(self, argument: str) -> None:
        arg = argument.lower().strip()
        if arg in {"on", "off"}:
            self.cfg.proactive.enabled = arg == "on"
        else:
            self.cfg.proactive.enabled = not self.cfg.proactive.enabled
        if self.cfg.proactive.enabled:
            if self._proactive_task is None or self._proactive_task.done():
                self._proactive_task = asyncio.create_task(self._proactive_loop(greet=False))
            self.ui.success("iniciativa proativa ativada")
        else:
            self.ui.success("iniciativa proativa desativada (lembretes já criados ficam salvos)")

    async def _proactive_loop(self, greet: bool = True) -> None:
        cfg = self.cfg.proactive
        if not cfg.enabled:
            return
        await asyncio.sleep(1.0)
        if greet and cfg.startup_greeting:
            await self._startup_greeting()
        while True:
            await asyncio.sleep(max(5.0, cfg.check_interval_seconds))
            if not self.cfg.proactive.enabled:
                continue
            if self._busy or self._recording or self._listening:
                continue
            now = datetime.now().astimezone()
            if in_quiet_hours(now, cfg.quiet_hours):
                continue
            try:
                await self._proactive_tick(now)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover
                self.logger.warning("falha na rotina proativa: %s", exc, exc_info=True)

    async def _proactive_tick(self, now: datetime) -> None:
        """Um ciclo da iniciativa: cada rotina passa pelo gate do painel.

        Separado do laco para o gate ser testavel sem ``sleep`` e para a tela
        listar exatamente o que roda aqui. A leitura da tabela ``routines`` e
        uma so por ciclo (``_routine_overrides``), nao uma por rotina.

        O nucleo **nao** conhece as rotinas: percorre o registry
        (``loop_routines``) e resolve o corpo pelo ``_routine_handler``. Quem
        acrescenta uma rotina de laco (inclusive o perfil) so registra o
        ``Routine`` e o handler — nao existe ``if`` aqui.
        """
        overrides = self._routine_overrides()
        for item in routines_mod.loop_routines():
            handler = self._routine_handler(item.id)
            if handler is None:
                continue
            await self._run_routine(item.id, handler, now, overrides=overrides)

    async def _idle_checkin(self, now: datetime) -> None:
        """Check-in de ociosidade (o corpo que vivia inline no laco)."""
        cfg = self.cfg.proactive
        idle_for = (time.monotonic() - self._last_activity) / 60.0
        if idle_for >= cfg.idle_minutes and self._can_idle_checkin(now):
            await self._say_proactive(await self._generate_initiative_message())
            self._last_activity = time.monotonic()

    async def _fire_due_reminders(self) -> None:
        if not self.cfg.proactive.reminders:
            return
        now = datetime.now().astimezone()
        if in_quiet_hours(now, self.cfg.proactive.quiet_hours):
            return
        grace = self.cfg.proactive.reminder_grace_hours
        cutoff = (now - timedelta(hours=grace)).isoformat(timespec="seconds")
        recentes, perdidos = self.store.due_reminders_split(
            now.isoformat(timespec="seconds"), cutoff
        )
        # O que venceu agora toca primeiro; o que ficou perdido sai depois,
        # num resumo so', para nao falar cinco vezes seguidas.
        for row in recentes:
            await self._say_proactive(f"Lembrete: {row['text']}", count=False)
            self.store.mark_reminder_spoken(int(row["id"]))
        if perdidos:
            await self._say_proactive(self._resumo_perdidos(perdidos), count=False)
            for row in perdidos:
                self.store.mark_reminder_spoken(int(row["id"]))

    @staticmethod
    def _resumo_perdidos(perdidos: Sequence[Any]) -> str:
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

    def _can_idle_checkin(self, now: datetime) -> bool:
        cfg = self.cfg.proactive
        if self._proactive_day != now.date():
            self._proactive_day = now.date()
            self._proactive_count = 0
        if self._proactive_count >= cfg.daily_max:
            return False
        elapsed = (time.monotonic() - self._last_proactive) / 60.0
        return elapsed >= cfg.min_interval_minutes

    async def _say_proactive(self, text: str, count: bool = True) -> None:
        self.ui.proactive(text)
        if count:
            self._proactive_count += 1
            self._last_proactive = time.monotonic()
        # O dono do poller entrega no chat, independente do nome do canal: no
        # `aya serve` o channel e "serve" mas quem fala com a pessoa e o
        # Telegram (o TTS do mini nao tem alto-falante para onde ir).
        if self.channel == "telegram" or self.owns_telegram:
            await self._notify_telegram(text)
            return
        await self._speak(text)

    async def _notify_telegram(self, text: str) -> None:
        """Entrega proativa no chat. Falha de rede nao pode matar o laco."""
        if not getattr(self.telegram, "enabled", False):
            return
        try:
            await self.telegram.send_message(text)
        except Exception as exc:
            self.logger.warning("proativo: falha ao enviar no Telegram: %s", exc)

    def _idle_message(self) -> str:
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

    async def _generate_initiative_message(self, greeting: bool = False) -> str:
        now = datetime.now().astimezone()
        hora = now.strftime("%H:%M")
        pending = self.store.pending_reminders()
        agenda = ", ".join(self._agenda_pending_names[:5]) or "nenhuma"
        metas = ", ".join(goal.label for goal in self.goals.all()) or "nenhuma"
        last = self._last_idle_message or "(nenhuma)"
        nome = self._user_name()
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
            f"Modo ativo: {self.persona.name}. "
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
        humor = humor_directive(self.cfg.interface.humor)
        if humor:
            system = f"{system} {humor}"
        try:
            if not self._initiative_session_id:
                session = await self.client.create_session(
                    title="Aya — iniciativa", model=self.client.model
                )
                self._initiative_session_id = session.id
            response = await asyncio.wait_for(
                self.client.prompt_sync(
                    self._initiative_session_id, prompt, system=system
                ),
                timeout=20.0,
            )
            text = " ".join(response.text.split()).strip().strip('"').strip("'")
            if text:
                self._last_idle_message = text
                return text
        except Exception as exc:  # pragma: no cover - depende do modelo/rede
            self.logger.warning("iniciativa via LLM falhou: %s", exc)
            if self._initiative_session_id:
                with contextlib.suppress(Exception):
                    await self.client.abort(self._initiative_session_id)
        return self._idle_message()

    async def _startup_greeting(self) -> None:
        now = datetime.now().astimezone()
        pending = self.store.pending_reminders()
        if self.cfg.proactive.greeting_via_llm:
            message = await self._generate_initiative_message(greeting=True)
        else:
            message = self._local_greeting(now)
        if pending:
            message += f" Você tem {len(pending)} lembrete(s) pendente(s)."
        if in_quiet_hours(now, self.cfg.proactive.quiet_hours):
            self.ui.proactive(message)
            return
        await self._say_proactive(message, count=False)

    def _local_greeting(self, now: datetime) -> str:
        greet = greeting_for(now)
        nome = self._user_name()
        base = f"{greet}{', ' + nome if nome else ''}!"
        if self._agenda_pending_names:
            shown = ", ".join(self._agenda_pending_names[:3])
            return f"{base} Hoje você tem: {shown}."
        return f"{base} Como posso ajudar?"
