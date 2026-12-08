"""Triagem de vagas declarada pelo perfil: o motor executa o criterio.

O contrato e' ``ScoringSpec`` (``aya/control/scoring.py``) publicado em
``Capability.scoring_specs``. Estes testes exercitam o mecanismo sem dominio:
o scheduler resolve a spec antes do registry de metodos e delega a
``executar()``, que busca, filtra, pontua, guarda o estado e entrega.

O vocabulario (cargos, requisitos, pesos) e' do perfil; aqui e' um especime
de mentira -- o repo publico nao tem rubrica de ninguem.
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
from aya.control.scoring import ScoringSpec, executar, load_state
from aya.controller.scheduler import SchedulerMixin
from aya.memory.store import MemoryStore

NOW = datetime(2026, 12, 7, 9, 30).astimezone()


class _TelegramFake:
    enabled = True

    def __init__(self) -> None:
        self.mensagens: list[str] = []

    async def send_message(self, texto: str) -> None:
        self.mensagens.append(texto)


class _MotorStub:
    """So o que o servico de triagem toca (mesmo padrao do briefing)."""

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
        self.logger = logging.getLogger("test.scoring")
        self.telegram = _TelegramFake()
        self._busy = False
        self._recording = False
        self._listening = False
        self._retry_plan: dict[str, tuple[float, int]] = {}

    def _user_name(self) -> str:
        return "Ana"

    async def _notify_automation_failure(
        self, item: Automation, resultado: dict[str, Any], now: datetime, *, final: bool
    ) -> None:  # pragma: no cover - nao e' o alvo destes testes
        pass


def _item() -> Automation:
    return Automation(
        id="triagem:teste",
        skill="triagem",
        name="Triagem de teste",
        days=(0, 1, 2, 3, 4, 5, 6),
        at="08:00",
        until="12:00",
        delivery="telegram",
        claim_prefix="triagem:{day}",
    )


def _job(title: str, company: str, *, salario: str = "", remoto: bool = True) -> dict[str, Any]:
    return {
        "title": title,
        "company": company,
        "url": f"https://exemplo.test/{company.lower()}",
        "source": "teste",
        "location": "Worldwide" if remoto else "Lisboa",
        "salary": salario,
        "remote": remoto,
    }


def _spec(
    *,
    jobs: list[dict[str, Any]] | None = None,
    falhas: list[str] | None = None,
    enabled: bool = True,
    deve_enviar: Any = None,
) -> ScoringSpec:
    """Spec de mentira: pontua por "analista" no titulo e filtra "vendedor"."""

    async def fetch(_motor: Any):
        return list(jobs or []), list(falhas or [])

    def reject(job: dict[str, Any]) -> str:
        return "fora do alvo" if "vendedor" in str(job.get("title", "")).lower() else ""

    def score(job: dict[str, Any], _known: set[tuple[str, str]]) -> dict[str, Any]:
        titulo = str(job.get("title", "")).lower()
        pontos = 80 if "analista" in titulo else 40
        return {"score": pontos, "reasons": ("analista" if pontos == 80 else "adjacente",)}

    def compose(state, result, dia: date, limite: int) -> str:
        pendentes = [
            item for item in state.get("vagas") or [] if item.get("entrega") != "entregue"
        ]
        linhas = [f"Triagem {dia:%d/%m}: {len(pendentes)} vagas"]
        linhas.extend(f"- {item['cargo']} @ {item['empresa']}" for item in pendentes[:limite])
        return "\n".join(linhas)

    return ScoringSpec(
        fetch=fetch,
        reject=reject,
        score=score,
        compose=compose,
        enabled=lambda _cfg: enabled,
        pasta_estado="triagem",
        deve_enviar=deve_enviar,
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
            Capability(id="teste_scoring", scoring_specs={"triagem:teste": fabrica})
        )

    yield instalar
    capabilities.clear()


def _estado_do_motor(motor: _MotorStub) -> dict[str, Any]:
    from aya.control.scoring import state_path

    return load_state(state_path(motor.cfg.resolved_data_dir(), "triagem"))


async def test_scheduler_executa_spec_e_entrega(motor, com_spec):
    """A spec e' resolvida antes do registry e o estado e' gravado."""
    com_spec(
        lambda _cfg: _spec(
            jobs=[_job("Analista de Suporte", "Acme"), _job("Vendedor", "Loja")]
        )
    )
    item = _item()

    ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, item, NOW, trigger="schedule", attempt=1
    )

    assert ok is True
    assert len(motor.telegram.mensagens) == 1
    assert "Analista de Suporte @ Acme" in motor.telegram.mensagens[0]
    assert "Vendedor" not in motor.telegram.mensagens[0]
    estado = _estado_do_motor(motor)
    assert [vaga["cargo"] for vaga in estado["vagas"]] == ["Analista de Suporte"]
    assert estado["vagas"][0]["entrega"] == "entregue"
    assert estado["vagas"][0]["score"] == 80
    linha = motor.store.last_run("triagem", "triagem:teste")
    assert linha is not None
    assert linha["status"] == "completed"


async def test_gate_desligado_nao_entrega_nem_grava_run(motor, com_spec):
    com_spec(lambda _cfg: _spec(enabled=False, jobs=[_job("Analista", "Acme")]))

    ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, _item(), NOW, trigger="schedule", attempt=1
    )

    assert ok is False
    assert motor.telegram.mensagens == []
    assert motor.store.last_run("triagem", "triagem:teste") is None


async def test_claim_impede_entrega_dupla_no_mesmo_dia(motor, com_spec):
    com_spec(lambda _cfg: _spec(jobs=[_job("Analista", "Acme")]))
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


async def test_deve_enviar_falso_sem_pendencia_nao_entrega(motor, com_spec):
    """Fontes mudas e nada pendente: a spec segura a rodada para o retry."""
    com_spec(lambda _cfg: _spec(jobs=[], deve_enviar=lambda _r: False))

    ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, _item(), NOW, trigger="schedule", attempt=1
    )

    assert ok is False
    assert motor.telegram.mensagens == []
    assert "fontes nao responderam" in str(motor.store.last_run("triagem", "triagem:teste"))


async def test_pendencia_entra_na_rodada_seguinte_quando_o_canal_falha(motor, com_spec):
    """Grava antes de enviar: a vaga nao se perde se o Telegram falhar."""
    com_spec(lambda _cfg: _spec(jobs=[_job("Analista", "Acme")]))

    class _Falha(_TelegramFake):
        async def send_message(self, texto: str) -> None:
            raise RuntimeError("502")

    motor.telegram = _Falha()
    ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
        motor, _item(), NOW, trigger="schedule", attempt=1
    )

    assert ok is False
    estado = _estado_do_motor(motor)
    # Gravada, mas continua pendente (a entrega nao foi marcada).
    assert len(estado["vagas"]) == 1
    assert estado["vagas"][0]["entrega"] == "pendente"
    run = motor.store.last_run("triagem", "triagem:teste")
    assert run is not None
    assert run["status"] == "failed"
    assert run["error_kind"] == "network"


async def test_sem_spec_cai_no_registry_e_loga_sem_handler(motor, com_spec, caplog):
    """Sem spec e sem metodo, o scheduler segue o caminho de hoje (aviso)."""
    item = _item()
    item.id = "triagem:inexistente"

    with caplog.at_level(logging.WARNING, logger="test.scoring"):
        ok = await SchedulerMixin._run_automation(  # type: ignore[arg-type]
            motor, item, NOW, trigger="schedule", attempt=1
        )

    assert ok is False
    assert "sem handler" in caplog.text


def test_spec_publicada_ponta_a_ponta_com_perfil_registrado(com_spec):
    """O acessor do registro devolve a fabrica do perfil (mecanismo do boot)."""
    from aya.control.scoring import spec_do_perfil

    com_spec(lambda _cfg: _spec())
    spec = spec_do_perfil(Config(), "triagem:teste")
    assert spec is not None
    assert spec.pasta_estado == "triagem"
    assert spec_do_perfil(Config(), "outro") is None


async def test_executar_direto_marca_entregue_e_ignora_conhecida(motor, com_spec):
    """A segunda rodada nao re-registra o que ja esta no estado."""
    com_spec(lambda _cfg: _spec(jobs=[_job("Analista", "Acme")]))
    item = _item()

    await executar(_spec(jobs=[_job("Analista", "Acme")]), motor, item, NOW)
    estado = _estado_do_motor(motor)
    assert len(estado["vagas"]) == 1

    # Outro dia, mesma vaga: dedupe por (empresa, cargo), nao por link.
    outro_dia = NOW.replace(day=8)
    resultado = await executar(
        _spec(jobs=[_job("Analista", "Acme")]), motor, item, outro_dia
    )
    assert resultado.enviado is True
    estado = _estado_do_motor(motor)
    assert len(estado["vagas"]) == 1
    assert "0 vagas" in motor.telegram.mensagens[-1]
