"""Gate e disparo das rotinas continuas (o que roda sem horario declarado).

Duas responsabilidades so:

* ``_routine_on`` — o ponto unico que responde "esta rotina deve rodar agora?".
  Cruza a pausa da pessoa (tabela ``routines``) com os gates de config do
  registry (``aya/control/routines.py``). Sem ele cada laco repetiria o mesmo
  ``if`` e um deles ficaria de fora — foi assim que a fase C nasceu.
* ``run_routine_now`` — "rodar agora" da tela, com ``trigger=manual`` e run
  registrado (o disparo automatico **nao** grava run: o laco roda a cada 30 s e
  inundaria a tabela).

Os lacos continuam nos servicos donos (``InitiativeService``, ``MemoryService``):
o que muda aqui e que a chamada passa por ``_run_routine``.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping
from datetime import datetime
from typing import Any, Protocol

from aya.control import routines as routines_mod
from aya.control import runs as runs_mod

# id da rotina -> metodo que executa o corpo (so os `runnable` do registry).
_ROUTINE_HANDLERS: dict[str, str] = {
    "initiative:greeting": "_startup_greeting",
    "initiative:reminders": "_fire_due_reminders",
    "memory:previous_day": "_consolidate_previous_day",
    "memory:dream_catch_up": "_dream_catch_up",
    "memory:dream_report": "_maybe_dream_report",
}

# Relogios internos que o disparo manual precisa zerar: sem isso "rodar agora"
# nao faz nada quando o throttle do laco acabou de rodar (mesma ideia do
# ``_reset_attempt_clock`` das automacoes).
_ROUTINE_CLOCKS: dict[str, tuple[str, ...]] = {
    "memory:dream_report": ("_dream_report_last_attempt",),
}

# Corpo de uma rotina declarada pelo perfil: ``async def (motor, now)``. A
# funcao de modulo existe para o perfil nao precisar injetar um mixin na classe
# do ``Orchestrator`` so para dar corpo a uma rotina.
RoutineHandler = Callable[[Any, datetime], Awaitable[Any]]

# Rotinas do perfil: id -> metodo (str) ou funcao de modulo, e os relogios que
# o "rodar agora" zera. O perfil instala os seus em `register_handlers`.
_EXTRA_HANDLERS: dict[str, str | RoutineHandler] = {}
_EXTRA_CLOCKS: dict[str, tuple[str, ...]] = {}


def register_handlers(
    handlers: Mapping[str, str | RoutineHandler],
    clocks: dict[str, tuple[str, ...]] | None = None,
) -> None:
    """Instala os handlers das rotinas do perfil (substitui pelo id).

    Cada valor e' o nome de um metodo do orquestrador (forma antiga) ou uma
    funcao ``async def (motor, now)`` (forma declarativa, sem mixin). O motor
    resolve as duas do mesmo jeito.
    """
    _EXTRA_HANDLERS.update(handlers)
    if clocks:
        _EXTRA_CLOCKS.update(clocks)


def clear_extra() -> None:
    """Remove o que veio do perfil (testes e troca de perfil)."""
    _EXTRA_HANDLERS.clear()
    _EXTRA_CLOCKS.clear()


def handler_name(routine_id: str) -> str | None:
    """Metodo que executa a rotina (nucleo primeiro, depois o perfil).

    ``None`` tambem quando o perfil declarou uma funcao de modulo: ela nao
    mora no orquestrador e e' resolvida por :func:`handler_callable`.
    """
    handler = _EXTRA_HANDLERS.get(routine_id)
    if handler is not None and not isinstance(handler, str):
        return None
    return _ROUTINE_HANDLERS.get(routine_id) or handler


def handler_callable(routine_id: str) -> RoutineHandler | None:
    """Funcao de modulo declarada pelo perfil para esta rotina (ou ``None``)."""
    handler = _EXTRA_HANDLERS.get(routine_id)
    return handler if handler is not None and not isinstance(handler, str) else None


def clocks_for(routine_id: str) -> tuple[str, ...]:
    return _ROUTINE_CLOCKS.get(routine_id) or _EXTRA_CLOCKS.get(routine_id, ())


class RotinaDeps(Protocol):
    """O que o gate/disparo das rotinas le do motor (nada alem disso)."""

    cfg: Any
    store: Any
    logger: Any
    #: Estado de execucao: rotina nao compete com o turno da pessoa.
    _busy: bool
    _recording: bool
    _listening: bool

    # Os handlers das rotinas do nucleo sao atributos do motor (tabela
    # `_SERVICOS`); os do perfil chegam por nome ou funcao de modulo.
    def _routine_handler(self, routine_id: str) -> Any: ...


class RoutineService:
    """Gate e disparo das rotinas continuas (o que roda sem horario)."""

    def __init__(self, deps: RotinaDeps) -> None:
        self.deps = deps

    # ------------------------------------------------------------------ gate
    def _routine_on(
        self, routine_id: str, overrides: dict[str, bool] | None = None
    ) -> bool:
        """A rotina deve rodar? (pausa do painel + gates de config)

        Id desconhecido roda: uma rotina removida do registry num deploy nao
        pode congelar em silencio um laco que ainda a chama.
        """
        item = routines_mod.find(routine_id)
        if item is None:
            return True
        if not routines_mod.config_enabled(self.deps.cfg, item):
            return False
        return routines_mod.is_enabled(self.deps.store, routine_id, overrides)

    def _routine_overrides(self) -> dict[str, bool]:
        """Leitura unica por ciclo do laco (nao uma query por rotina)."""
        return routines_mod.enabled_map(self.deps.store)

    async def _run_routine(
        self,
        routine_id: str,
        handler: Callable[..., Awaitable[Any]],
        now: datetime,
        *,
        overrides: dict[str, bool] | None = None,
    ) -> None:
        """Executa a rotina se o gate permitir (disparo automatico, sem run)."""
        if not self._routine_on(routine_id, overrides):
            return
        await self._call_routine_handler(handler, now)

    # --------------------------------------------------------- disparo manual
    def _routine_handler(self, routine_id: str) -> Any:
        funcao = handler_callable(routine_id)
        if funcao is not None:
            # Funcao de modulo recebe o motor; aqui ela vira um handler ligado
            # a este orquestrador, com a mesma assinatura do metodo.
            async def declarado(now: datetime) -> Any:
                # O motor, nao o servico: a funcao de modulo do perfil espera
                # o objeto que o boot compoe.
                return await funcao(self.deps, now)

            return declarado
        nome = handler_name(routine_id)
        if nome is None:
            return None
        return getattr(self.deps, nome, None)

    async def _call_routine_handler(self, handler: Any, now: datetime) -> None:
        """Chama o handler com ``now`` so quando ele aceita.

        Metade das rotinas recebe o instante (``_check_agenda(now)``) e metade
        nao (``_fire_due_reminders()``, ``_consolidate_previous_day()``).
        Uniformizar as assinaturas quebraria os testes e os chamadores que ja
        existem; a inspecao resolve sem inventar ``lambda`` para cada uma.
        """
        parametros = inspect.signature(handler).parameters
        if parametros:
            await handler(now)
        else:
            await handler()

    def _reset_routine_clock(self, routine_id: str) -> None:
        for atributo in clocks_for(routine_id):
            setattr(self.deps, atributo, 0.0)

    async def run_routine_now(self, routine_id: str) -> dict[str, Any]:
        """Roda a rotina agora (``trigger=manual``) e devolve o run registrado.

        Levanta ``KeyError`` para id desconhecido ou rotina sem handler (o
        transporte traduz em 404) e ``RuntimeError`` quando o motor esta num
        turno (409). A pausa do painel **nao** bloqueia: o clique e explicito.
        """
        # A validacao vem antes do "ocupado": um id que nunca vai existir nao
        # deve responder 409 e mandar tentar de novo depois.
        item = routines_mod.find(routine_id)
        handler = self._routine_handler(routine_id)
        if item is None or handler is None:
            raise KeyError(routine_id)
        if self.deps._busy or self.deps._recording or self.deps._listening:
            raise RuntimeError("motor ocupado; tente quando o turno terminar")
        self._reset_routine_clock(routine_id)
        now = datetime.now().astimezone()
        async with runs_mod.record_run(
            self.deps.store,
            kind=item.skill,
            automation=item.id,
            trigger="manual",
            delivery="local",
        ) as run:
            await self._call_routine_handler(handler, now)
            run.detail = f"{item.name} executada a mao"
        return {
            "id": item.id,
            "trigger": "manual",
            "status": run.status,
            "detail": run.detail,
            "error": run.error,
            "error_kind": run.error_kind,
            "attempt": run.attempt,
        }


__all__ = ["RotinaDeps", "RoutineService"]
