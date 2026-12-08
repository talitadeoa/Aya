"""Agendador unico: a agenda da tabela manda, o worker so obedece.

Antes da fase C cada worker decidia sozinho a hora (``if career_due(...)``) e
``aya/control/automations.py`` descrevia a mesma agenda em paralelo para o
painel — duas fontes de verdade que divergiam em silencio. Aqui existe **um**
laco: a cada N segundos le as automacoes da tabela, calcula ``due()`` e chama o
handler da skill.

Nada de APScheduler, cron do sistema ou segundo banco: continua sendo o
``Orchestrator``, o dono unico do ``aya.db`` e dos workers.

Duas barreiras contra entrega dupla, de proposito:

1. ``claim_meta("scheduler:<id>:<dia>:<slot>")`` — o tick nao dispara duas
   vezes a mesma janela;
2. ``claim_meta`` dentro da propria rotina (``career:<dia>``,
   ``briefing:<dia>:<slot>``) — intacta desde antes da fase C, cobre o caso de
   dois processos/canais.

Retry (C.5): so ``network`` e ``unknown``, com backoff e teto ``retry_max``.
``auth`` e ``config`` nao repetem — insistir so esconde o erro de quem precisa
agir. Falha final com ``delivery="telegram"`` avisa uma vez no chat (D8).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import datetime
from typing import Any

from aya.control import automations as automations_mod
from aya.control import briefing as briefing_mod
from aya.control import scoring as scoring_mod
from aya.control.runs import record_run
from aya.controller.contract import OrchestratorContract

# id da automacao -> metodo que executa o corpo da rotina.
# Nucleo: so a memoria. As automacoes de dominio (briefing, carteira, vagas)
# entram por `register_automation_methods`, chamado pelo perfil no boot.
_AUTOMATION_METHODS: dict[str, str] = {
    "memory:daily": "_automation_memory",
    "memory:dream": "_automation_dream",
}

# Metodo (str) ou funcao de modulo ``(motor, item, now, ...)`` que executa a
# automacao, e os relogios que o "rodar agora" zera.
_EXTRA_AUTOMATION_METHODS: dict[str, Any] = {}
_EXTRA_ATTEMPT_CLOCKS: dict[str, tuple[str, ...]] = {}

# Relogio de intervalo entre tentativas por automacao do nucleo (vazio hoje).
_ATTEMPT_CLOCKS: dict[str, tuple[str, ...]] = {}

# Intervalo de checagem declarado pelo perfil: id -> funcao do config, porque
# o valor mora em `Config.extras` (o nucleo nao le mais
# `briefing.check_interval_seconds`/`career.check_interval_seconds`).
_EXTRA_INTERVALS: dict[str, Callable[[Any], float]] = {}


def register_automation_methods(
    methods: dict[str, Any],
    clocks: dict[str, tuple[str, ...]] | None = None,
    *,
    intervals: dict[str, Callable[[Any], float]] | None = None,
) -> None:
    """Instala as automacoes do perfil (substitui pelo id).

    Cada valor e' o nome de um metodo do orquestrador (forma antiga) ou uma
    funcao ``async def (motor, item, now, *, trigger, attempt) -> bool``
    (forma declarativa, sem mixin).

    ``intervals`` e o ritmo de cada rotina do perfil (id -> funcao do config):
    o agendador usa o menor para nao chegar atrasado a nenhuma janela.
    """
    _EXTRA_AUTOMATION_METHODS.update(methods)
    if clocks:
        _EXTRA_ATTEMPT_CLOCKS.update(clocks)
    if intervals:
        _EXTRA_INTERVALS.update(intervals)


def clear_extra() -> None:
    """Remove o que veio do perfil (testes e troca de perfil)."""
    _EXTRA_AUTOMATION_METHODS.clear()
    _EXTRA_ATTEMPT_CLOCKS.clear()
    _EXTRA_INTERVALS.clear()


def automation_method(automation_id: str) -> str | Any | None:
    """Metodo ou funcao que executa a automacao (nucleo primeiro, depois o perfil)."""
    return _AUTOMATION_METHODS.get(automation_id) or _EXTRA_AUTOMATION_METHODS.get(
        automation_id
    )


def attempt_clocks(automation_id: str) -> tuple[str, ...]:
    return _ATTEMPT_CLOCKS.get(automation_id) or _EXTRA_ATTEMPT_CLOCKS.get(
        automation_id, ()
    )

# Automacoes criadas pelo chat (id ``user:*``) nao vem do registry: o handler
# sai da coluna ``skill`` da tabela. Este mapa e a ponte skill -> metodo.
# Skill de automacao criada pelo chat -> metodo que a executa. O perfil
# acrescenta as dele em `register_user_skill_methods` (e a lista fechada do
# `criar_automacao` vem de `automation_builder`, tambem estendida por ele).
USER_SKILL_METHODS: dict[str, str] = {
    "reminder": "_user_automation_reminder",
}

_EXTRA_USER_SKILLS: dict[str, Any] = {}


def register_user_skill_methods(methods: dict[str, Any]) -> None:
    _EXTRA_USER_SKILLS.update(methods)


def clear_extra_user_skills() -> None:
    _EXTRA_USER_SKILLS.clear()


def user_skill_method(skill: str) -> str | Any | None:
    return USER_SKILL_METHODS.get(skill) or _EXTRA_USER_SKILLS.get(skill)

USER_AUTOMATION_PREFIX = "user:"


class SchedulerMixin(OrchestratorContract):
    # --------------------------------------------------------------- ciclo
    def start_scheduler(self) -> None:
        """Liga o agendador unico (idempotente)."""
        if self._scheduler_task is not None and not self._scheduler_task.done():
            return
        automations_mod.seed(self.cfg, self.store)
        self._scheduler_task = asyncio.create_task(self._scheduler_loop())
        self.logger.info("agendador iniciado (%d automacao(oes))", len(
            automations_mod.load(self.cfg, self.store)
        ))

    def _scheduler_interval(self) -> float:
        """Intervalo de checagem, no minimo 5s.

        O nucleo nao tem mais as secoes de briefing/vagas (elas moram em
        ``Config.extras``, do perfil): o valor vem do perfil por
        ``automation_interval``, e sem ele o padrao e 30s -- o mesmo que os
        workers antigos usavam.
        """
        valores = [
            float(funcao(self.cfg) or 30.0) for funcao in _EXTRA_INTERVALS.values()
        ]
        if not valores:
            return 30.0
        return max(5.0, min(valores))

    async def _scheduler_loop(self) -> None:
        await asyncio.sleep(3.0)
        while True:
            await asyncio.sleep(self._scheduler_interval())
            try:
                await self._scheduler_tick(datetime.now().astimezone())
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # pragma: no cover - defensivo
                self.logger.warning(
                    "agendador: falha no tick: %s", exc, exc_info=True
                )

    async def _scheduler_tick(self, now: datetime) -> None:
        """Um ciclo: retries vencidos, depois automacoes devidas."""
        await self._run_due_retries(now)
        # Motor ocupado: nada de rotina competindo com o turno da pessoa.
        if self._busy or self._recording or self._listening:
            return
        for item in automations_mod.load(self.cfg, self.store):
            if not automations_mod.due(item, self.cfg, now, self.store):
                continue
            if not automations_mod.claim(item, self.store, now):
                continue
            await self._run_automation(item, now, trigger="schedule", attempt=1)

    # ------------------------------------------------------------- execucao
    def _automation_handler(self, item: automations_mod.Automation):
        # 1) Spec declarativa: o perfil publica o CONTEUDO (briefing ou
        #    triagem de vagas) e o motor executa (reserva, composicao, entrega
        #    e run). Este caminho vem antes do registry de metodos porque um
        #    perfil pode declarar o corpo sem mixin nenhum.
        if not item.id.startswith(USER_AUTOMATION_PREFIX):
            spec = self._spec_declarada(item.id)
            if spec is not None:
                return self._handler_de_spec(item, spec)
        # 2) `user:*` e despachado pela SKILL (a mesma automacao pode ser
        #    criada varias vezes com horarios diferentes); o resto vem do
        #    registry de metodos.
        if item.id.startswith(USER_AUTOMATION_PREFIX):
            alvo = user_skill_method(item.skill)
        else:
            alvo = automation_method(item.id)
        if alvo is None:
            return None
        if not isinstance(alvo, str):
            # Funcao de modulo declarada pelo perfil: recebe o motor como
            # primeiro argumento, sem precisar de mixin na classe.
            return self._handler_de_funcao(alvo)
        return getattr(self, alvo, None)

    def _handler_de_funcao(self, funcao: Any):
        """Liga uma funcao ``(motor, item, now, ...)`` a este orquestrador.

        O scheduler continua chamando ``handler(item, now, trigger=...,
        attempt=...)``; a funcao declarada so' ganha o motor na frente.
        """

        async def handler(
            item_atual: automations_mod.Automation,
            now: datetime,
            *,
            trigger: str = "schedule",
            attempt: int = 1,
        ) -> bool:
            return bool(
                await funcao(self, item_atual, now, trigger=trigger, attempt=attempt)
            )

        return handler

    def _briefing_spec(self, automation_id: str) -> briefing_mod.BriefingSpec | None:
        """Spec de briefing declarada pelo perfil (``None`` = nao ha)."""
        return briefing_mod.spec_do_perfil(self.cfg, automation_id)

    def _scoring_spec(self, automation_id: str) -> scoring_mod.ScoringSpec | None:
        """Spec de triagem de vagas declarada pelo perfil (``None`` = nao ha)."""
        return scoring_mod.spec_do_perfil(self.cfg, automation_id)

    def _spec_declarada(
        self, automation_id: str
    ) -> briefing_mod.BriefingSpec | scoring_mod.ScoringSpec | None:
        """Qualquer spec declarada para a automacao: briefing ou triagem."""
        if automation_id.startswith(USER_AUTOMATION_PREFIX):
            return None
        spec = self._briefing_spec(automation_id)
        if spec is not None:
            return spec
        return self._scoring_spec(automation_id)

    def _intervalo_da_spec(self, automation_id: str) -> float:
        """Intervalo entre tentativas declarado pelo perfil (padrao 10 min)."""
        funcao = _EXTRA_INTERVALS.get(automation_id)
        if funcao is None:
            return 10.0
        try:
            return float(funcao(self.cfg) or 10.0)
        except Exception:  # config quebrada nao vira crash no agendador
            return 10.0

    def _handler_de_spec(
        self,
        item: automations_mod.Automation,
        spec: briefing_mod.BriefingSpec | scoring_mod.ScoringSpec,
    ):
        """Coroutine que delega a spec ao executor do motor.

        O scheduler nao muda: ele continua chamando ``handler(item, now,
        trigger=..., attempt=...)`` e esperando ``bool``. O run e' gravado
        dentro de ``executar`` da spec; aqui so' traduzimos o resultado.
        """
        executar = (
            scoring_mod.executar
            if isinstance(spec, scoring_mod.ScoringSpec)
            else briefing_mod.executar
        )

        async def handler(
            item_atual: automations_mod.Automation,
            now: datetime,
            *,
            trigger: str = "schedule",
            attempt: int = 1,
        ) -> bool:
            resultado = await executar(
                spec,  # type: ignore[arg-type]
                self,
                item_atual,
                now,
                trigger=trigger,
                interval_minutes=self._intervalo_da_spec(item_atual.id),
            )
            return bool(resultado.enviado)

        return handler

    async def _run_automation(
        self,
        item: automations_mod.Automation,
        now: datetime,
        *,
        trigger: str = "schedule",
        attempt: int = 1,
    ) -> bool:
        """Executa um handler e decide retry/notificacao pelo resultado real."""
        spec = self._spec_declarada(item.id)
        handler = (
            self._handler_de_spec(item, spec)
            if spec is not None
            else self._automation_handler(item)
        )
        if handler is None:
            self.logger.warning("agendador: sem handler para %s", item.id)
            automations_mod.release(item, self.store, now)
            return False
        if trigger == "manual":
            self._preparar_disparo_manual(item, spec, now)
        # O resultado tem de ser o run DESTA execucao: ``last_run`` sozinho
        # confunde uma falha de hoje com o sucesso de ontem (e vice-versa).
        anterior = self._automation_result(item).get("id")
        try:
            ok = bool(
                await handler(item, now, trigger=trigger, attempt=attempt)
            )
        except asyncio.CancelledError:
            automations_mod.release(item, self.store, now)
            raise
        except Exception as exc:  # a rotina ja registra o run; so loga aqui
            self.logger.warning(
                "agendador: %s falhou: %s", item.id, exc, exc_info=True
            )
            ok = False

        resultado = self._automation_result(item)
        if not resultado or resultado.get("id") == anterior:
            # Nada executou: a skill esta desligada na config (ex.: Telegram
            # off) ou nao havia o que fazer. Nao e falha, nao gera retry nem
            # aviso — o run e a prova de execucao real.
            self._retry_plan.pop(item.id, None)
            # Devolve a janela: se a config for ligada durante o dia (ex.:
            # Telegram subiu depois do horario), o proximo tick ainda tenta.
            automations_mod.release(item, self.store, now)
            return ok
        if ok or str(resultado.get("status")) == "completed":
            self._retry_plan.pop(item.id, None)
            return ok

        error_kind = str(resultado.get("error_kind") or "unknown")
        if automations_mod.retry_allowed(error_kind, attempt, item):
            espera = automations_mod.backoff_seconds(item, attempt)
            self._retry_plan[item.id] = (time.monotonic() + espera, attempt + 1)
            self.logger.warning(
                "agendador: %s sera tentada de novo em %.0fs (tentativa %d, %s)",
                item.id,
                espera,
                attempt + 1,
                error_kind,
            )
            await self._notify_automation_failure(item, resultado, now, final=False)
            return False

        self._retry_plan.pop(item.id, None)
        await self._notify_automation_failure(item, resultado, now, final=True)
        return False

    def _automation_result(self, item: automations_mod.Automation) -> dict[str, Any]:
        linha = self.store.last_run(item.skill, item.id)
        return dict(linha or {})

    # ---------------------------------------------- automacoes do chat (v1)
    async def _user_automation_reminder(
        self,
        item: automations_mod.Automation,
        now: datetime,
        *,
        trigger: str = "schedule",
        attempt: int = 1,
    ) -> bool:
        """Lembrete criado pelo chat: entrega o texto na hora marcada.

        Nao passa por ``_fire_due_reminders``: esse laco le a tabela
        ``reminders`` (prazo unico) e aqui a recorrencia e da automacao. O run
        registra a execucao real; a reserva da janela e do agendador.
        """
        if not self.cfg.proactive.reminders:
            return False
        texto = str(item.params.get("text") or "").strip() or item.name
        async with record_run(
            self.store,
            kind="reminder",
            automation=item.id,
            trigger=trigger,
            delivery=item.delivery,
            attempt=attempt,
        ) as run:
            await self._say_proactive(f"Lembrete: {texto}", count=False)
            run.detail = f"lembrete entregue ({item.delivery})"
        return True

    def _preparar_disparo_manual(
        self,
        item: automations_mod.Automation,
        spec: briefing_mod.BriefingSpec | scoring_mod.ScoringSpec | None,
        now: datetime,
    ) -> None:
        """Zera o que impedia a rotina de rodar: pedido explicito vence.

        Vale mais que o intervalo entre tentativas e que a reserva do dia (a
        conclusao real continua protegida). O relogio da spec (declarado pelo
        perfil) tambem e' zerado aqui.
        """
        self._reset_attempt_clock(item)
        if spec is not None and spec.relogio:
            setattr(self, spec.relogio, 0.0)
        chave = item.claim_key(now)
        if chave:
            self.store.delete_meta(chave)

    def _reset_attempt_clock(self, item: automations_mod.Automation) -> None:
        """Zera o intervalo entre tentativas da rotina (so no disparo manual)."""
        for atributo in attempt_clocks(item.id):
            setattr(self, atributo, 0.0)

    async def _run_due_retries(self, now: datetime) -> None:
        for automation_id, (prazo, tentativa) in list(self._retry_plan.items()):
            if time.monotonic() < prazo:
                continue
            item = automations_mod.find_loaded(self.cfg, self.store, automation_id)
            self._retry_plan.pop(automation_id, None)
            if item is None:
                continue
            if self._busy or self._recording or self._listening:
                # Motor ocupado: devolve a tentativa para o proximo tick.
                self._retry_plan[automation_id] = (time.monotonic(), tentativa)
                continue
            await self._run_automation(item, now, trigger="retry", attempt=tentativa)

    async def _notify_automation_failure(
        self,
        item: automations_mod.Automation,
        resultado: dict[str, Any],
        now: datetime,
        *,
        final: bool,
    ) -> None:
        """Avisa no chat uma vez por falha (D8), e so para entrega telegram.

        ``claim_meta`` garante que um restart nao repita o aviso; falha local
        (memoria/sonho) fica so no Error Center.
        """
        if item.delivery != "telegram":
            return
        if not getattr(self.telegram, "enabled", False):
            return
        chave = f"automation_failed:{item.id}:{now.date().isoformat()}"
        if not self.store.claim_meta(chave, now.isoformat(timespec="seconds")):
            return
        motivo = str(resultado.get("error") or "erro sem detalhe").strip()
        tipo = str(resultado.get("error_kind") or "unknown")
        sufixo = "" if final else " Vou tentar de novo."
        texto = f"{item.name} falhou ({tipo}): {motivo[:200]}.{sufixo}"
        try:
            await self.telegram.send_message(texto)
        except Exception as exc:  # aviso nao pode derrubar o agendador
            self.logger.warning(
                "agendador: falha ao avisar sobre %s: %s", item.id, exc
            )

    # ------------------------------------------------------- disparo manual
    async def run_automation_now(self, automation_id: str) -> dict[str, Any]:
        """Executa agora (trigger=manual) e devolve o run registrado.

        Levanta ``KeyError`` para id desconhecido e ``RuntimeError`` quando o
        motor esta ocupado (o transporte traduz em 409).
        """
        item = automations_mod.find_loaded(self.cfg, self.store, automation_id)
        if item is None:
            raise KeyError(automation_id)
        if self._busy or self._recording or self._listening:
            raise RuntimeError("motor ocupado; tente quando o turno terminar")
        now = datetime.now().astimezone()
        await self._run_automation(item, now, trigger="manual")
        resultado = self._automation_result(item)
        return {
            "id": automation_id,
            "trigger": "manual",
            "status": str(resultado.get("status") or "unknown"),
            "detail": str(resultado.get("detail") or ""),
            "error": str(resultado.get("error") or ""),
            "error_kind": str(resultado.get("error_kind") or ""),
            "attempt": int(resultado.get("attempt") or 1),
        }


__all__ = ["SchedulerMixin"]
