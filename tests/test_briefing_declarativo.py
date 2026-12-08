"""Briefing declarado pelo perfil: o motor executa o conteudo, o perfil so declara.

O contrato e' ``BriefingSpec`` (``aya/control/briefing.py``) publicado em
``Capability.briefing_specs``. Estes testes exercitam o mecanismo sem mixin:
o scheduler resolve a spec antes do registry de metodos e delega a
``executar()``, que compoe, entrega no canal e registra o run.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any

import pytest

from aya import capabilities
from aya.capabilities import Capability
from aya.config import Config
from aya.control.automations import Automation
from aya.control.briefing import BriefingSpec
from aya.controller.scheduler import SchedulerMixin
from aya.memory.store import MemoryStore

NOW = datetime(2026, 12, 7, 8, 30).astimezone()


class _TelegramFake:
    enabled = True

    def __init__(self) -> None:
        self.mensagens: list[str] = []

    async def send_message(self, texto: str) -> None:
        self.mensagens.append(texto)


class _MotorStub:
    """So o que o servico de briefing toca (mesmo padrao dos outros testes).

    O mixin nao e' abstrato so' por heranca: no teste ele e' ligado a um stub
    que carrega os helpers usados (`test_routines_gate.py` faz o mesmo).
    """

    _briefing_spec = SchedulerMixin._briefing_spec
    _scoring_spec = SchedulerMixin._scoring_spec
    _spec_declarada = SchedulerMixin._spec_declarada
    _intervalo_da_spec = SchedulerMixin._intervalo_da_spec
    _handler_de_spec = SchedulerMixin._handler_de_spec
    _automation_handler = SchedulerMixin._automation_handler
    _reset_attempt_clock = SchedulerMixin._reset_attempt_clock
    _automation_result = SchedulerMixin._automation_result

    def __init__(self, cfg: Config, store: MemoryStore) -> None:
        self.cfg = cfg
        self.store = store
        self.logger = logging.getLogger("test.briefing")
        self.telegram = _TelegramFake()
        self._busy = False
        self._recording = False
        self._listening = False
        self._retry_plan: dict[str, tuple[float, int]] = {}
        self._briefing_last_attempt = 0.0

    def _user_name(self) -> str:
        return "Ana"

    async def _notify_automation_failure(
        self, item: Automation, resultado: dict[str, Any], now: datetime, *, final: bool
    ) -> None:  # pragma: no cover - nao e' o alvo destes testes
        pass


def _item(slot: str = "morning", *, enabled_path: str = "") -> Automation:
    return Automation(
        id="briefing:teste",
        skill="briefing",
        name="Briefing de teste",
        days=(0, 1, 2, 3, 4, 5, 6),
        at="08:00",
        until="12:00",
        delivery="telegram",
        claim_prefix="briefing:{day}",
        slot=slot,
        enabled_path=enabled_path,
    )


def _spec(*, enabled: bool = True, com_rodape: bool = True) -> BriefingSpec:
    async def tarefas(_motor: Any):
        return "Tarefas do dia", ["☐ comprar pao", "☐ revisar PR"]

    async def rodape(_motor: Any, _dia: date):
        return ["Feito 1/3"]

    return BriefingSpec(
        abertura=lambda nome, _dia: f"Bom dia, {nome}!",
        secoes=(tarefas,) if com_rodape else (),
        rodape=rodape if com_rodape else None,
        enabled=lambda _cfg: enabled,
        relogio="_briefing_last_attempt",
    )


@pytest.fixture
def motor(tmp_path, cfg):
    banco = MemoryStore(tmp_path / "aya.db")
    try:
        yield _MotorStub(cfg, banco)
    finally:
        banco.close()


@pytest.fixture
def com_spec():
    capabilities.clear()

    def instalar(fabrica):
        capabilities.register(
            Capability(id="teste_briefing", briefing_specs={"briefing:teste": fabrica})
        )

    yield instalar
    capabilities.clear()


async def test_scheduler_executa_spec_e_entrega(motor, com_spec):
    """A spec e' resolvida antes do registry e o texto sai composto."""
    com_spec(lambda _cfg: _spec())
    item = _item()

    ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, item, NOW, trigger="schedule", attempt=1
    )

    assert ok is True
    assert len(motor.telegram.mensagens) == 1
    texto = motor.telegram.mensagens[0]
    assert texto.splitlines()[0] == "Bom dia, Ana!"
    assert "Tarefas do dia" in texto
    assert "☐ comprar pao" in texto
    assert texto.rstrip().endswith("Feito 1/3")
    # O run foi gravado pelo servico, com kind/automation do item.
    linha = motor.store.last_run("briefing", "briefing:teste")
    assert linha is not None
    assert linha["status"] == "completed"


async def test_gate_desligado_nao_entrega_nem_grava_run(motor, com_spec):
    com_spec(lambda _cfg: _spec(enabled=False))
    item = _item()

    ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, item, NOW, trigger="schedule", attempt=1
    )

    assert ok is False
    assert motor.telegram.mensagens == []
    assert motor.store.last_run("briefing", "briefing:teste") is None


async def test_claim_impede_entrega_dupla_no_mesmo_dia(motor, com_spec):
    com_spec(lambda _cfg: _spec())
    item = _item()

    primeira = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, item, NOW, trigger="schedule", attempt=1
    )
    segunda = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, item, NOW, trigger="schedule", attempt=1
    )

    assert primeira is True
    assert segunda is False
    assert len(motor.telegram.mensagens) == 1


async def test_sem_spec_cai_no_registry_e_loga_sem_handler(motor, com_spec, caplog):
    """Sem spec e sem metodo, o scheduler segue o caminho de hoje (aviso)."""
    item = _item(slot="")
    item.id = "briefing:inexistente"

    with caplog.at_level(logging.WARNING, logger="test.briefing"):
        ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
            motor, item, NOW, trigger="schedule", attempt=1
        )

    assert ok is False
    assert "sem handler" in caplog.text


def test_spec_publicada_ponta_a_ponta_com_perfil_registrado(com_spec):
    """O acessor do registro devolve a fabrica do perfil (mecanismo do boot)."""
    from aya.control.briefing import spec_do_perfil

    com_spec(lambda _cfg: _spec())
    spec = spec_do_perfil(Config(), "briefing:teste")
    assert spec is not None
    assert spec.abertura("Ana", date(2026, 12, 7)) == "Bom dia, Ana!"
    assert spec_do_perfil(Config(), "outro") is None
