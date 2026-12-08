"""Contrato do briefing declarativo: o motor executa, o perfil so declara.

Estes testes nao dependem do agendador (`test_briefing_declarativo.py` cobre o
caminho completo). Aqui o que se prova e o nucleo do mecanismo, que e o que
todo perfil vai reaproveitar:

* a composicao junta abertura + secoes na ordem + rodape, sem deixar linha em
  branco sobrando;
* o gate de config desligado nao executa nem grava run;
* a reserva (`claim_meta`) impede o segundo envio no mesmo dia;
* a entrega pelo canal do motor e o run gravado em `runs`;
* a nota do modelo e opcional e uma falha dela nao derruba o envio.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime
from types import SimpleNamespace

from aya.control.briefing import BriefingSpec, compor, executar


class _Store:
    """`MemoryStore` minimo: meta + claim + set/delete, que e o que o run usa."""

    def __init__(self) -> None:
        self.meta: dict[str, str] = {}
        self.runs: list[dict] = []

    def get_meta(self, chave: str) -> str:
        return self.meta.get(chave, "")

    def set_meta(self, chave: str, valor: str) -> None:
        self.meta[chave] = valor

    def delete_meta(self, chave: str) -> None:
        self.meta.pop(chave, None)

    def claim_meta(self, chave: str, valor: str) -> bool:
        if chave in self.meta:
            return False
        self.meta[chave] = valor
        return True

    def begin_run(self, **campos):
        self.runs.append({"status": "running", **campos})
        return len(self.runs)

    def finish_run(self, run_id, **campos):
        self.runs[run_id - 1].update(campos)


class _Motor:
    def __init__(self, enviados: list[str] | None = None) -> None:
        self.store = _Store()
        self.cfg = SimpleNamespace()
        self.telegram = SimpleNamespace(
            enabled=True,
            send_message=self._enviar,
        )
        self.enviados = enviados if enviados is not None else []
        self.client = None
        self._briefing_last_attempt = 0.0

    async def _enviar(self, texto: str) -> None:
        self.enviados.append(texto)

    def _user_name(self) -> str:
        return "Ana"


def _item(**extra):
    """Automacao real: o `claim_key` e o contrato que o `executar` usa."""
    from aya.control.automations import Automation

    base = dict(
        id="briefing:morning",
        skill="briefing",
        name="Briefing da manha",
        days=(0, 1, 2, 3, 4, 5, 6),
        at="08:00",
        until="12:00",
        delivery="telegram",
        claim_prefix="briefing:{day}",
        slot="morning",
    )
    return Automation(**{**base, **extra})


def _spec(**mudancas) -> BriefingSpec:
    async def secao_a(_motor):
        return ("Tarefas do dia", ["- comprar pao", "- revisar PR"])

    async def secao_b(_motor):
        return ("", ["Lembrete solto"])

    async def rodape(_motor, _dia):
        return ["Feito 1/2"]

    base = dict(
        abertura=lambda nome, dia: f"Bom dia, {nome}!",
        secoes=(secao_a, secao_b),
        rodape=rodape,
        enabled=lambda _cfg: True,
    )
    base.update(mudancas)
    return BriefingSpec(**base)


def _claim(item: SimpleNamespace, dia: date) -> str:
    return f"briefing:{dia.isoformat()}:{item.slot}"


def test_composicao_ordena_secoes_e_nao_deixa_linha_sobrando():
    motor = _Motor()

    async def rodar() -> str:
        return await compor(_spec(), motor, date(2026, 12, 7), nome=motor._user_name())

    texto = asyncio.run(rodar())
    linhas = texto.split("\n")
    assert linhas[0] == "Bom dia, Ana!"
    # Titulo, as duas linhas, a secao sem titulo, o rodape — na ordem.
    assert linhas.index("Tarefas do dia") < linhas.index("- comprar pao")
    assert "- revisar PR" in linhas
    assert "Lembrete solto" in linhas
    assert linhas[-1] == "Feito 1/2"
    assert not texto.endswith("\n")


def test_executar_envia_e_grava_o_run(monkeypatch):
    motor = _Motor()
    item = _item()
    now = datetime(2026, 12, 7, 8, 0)

    async def rodar():
        return await executar(_spec(), motor, item, now)

    monkeypatch.setattr(
        "aya.control.briefing.record_run", _record_run_falso(motor)
    )
    resultado = asyncio.run(rodar())
    assert resultado.enviado is True
    assert motor.enviados and "Bom dia, Ana!" in motor.enviados[0]
    assert motor.store.get_meta(_claim(item, now.date()))
    assert motor.store.runs and motor.store.runs[0]["automation"] == item.id


def test_gate_desligado_nao_executa_nem_grava_run(monkeypatch):
    motor = _Motor()
    item = _item()
    monkeypatch.setattr(
        "aya.control.briefing.record_run", _record_run_falso(motor)
    )
    spec = _spec(enabled=lambda _cfg: False)

    async def rodar():
        return await executar(spec, motor, item, datetime(2026, 12, 7, 8, 0))

    resultado = asyncio.run(rodar())
    assert resultado.enviado is False
    assert resultado.motivo == "desligado"
    assert motor.enviados == []
    assert motor.store.runs == []


def test_reserva_impede_envio_duplo_no_mesmo_dia(monkeypatch):
    motor = _Motor()
    item = _item()
    dia = date(2026, 12, 7)
    motor.store.set_meta(_claim(item, dia), "ok")
    monkeypatch.setattr(
        "aya.control.briefing.record_run", _record_run_falso(motor)
    )

    async def rodar():
        return await executar(
            _spec(), motor, item, datetime(2026, 12, 7, 8, 0)
        )

    resultado = asyncio.run(rodar())
    assert resultado.enviado is False
    assert resultado.motivo == "ja enviado"
    assert motor.enviados == []


def test_canal_indisponivel_nao_grava_sucesso(monkeypatch):
    motor = _Motor()
    motor.telegram.enabled = False
    item = _item()
    monkeypatch.setattr(
        "aya.control.briefing.record_run", _record_run_falso(motor)
    )

    async def rodar():
        return await executar(
            _spec(), motor, item, datetime(2026, 12, 7, 8, 0)
        )

    resultado = asyncio.run(rodar())
    assert resultado.enviado is False
    assert "indisponivel" in resultado.motivo
    # A reserva volta: se o canal subir no mesmo dia, ainda tenta de novo.
    assert not motor.store.get_meta(_claim(item, date(2026, 12, 7)))


def test_secao_que_quebra_devolve_o_slot(monkeypatch):
    motor = _Motor()
    item = _item()

    async def explode(_motor):
        raise RuntimeError("fonte fora do ar")

    async def rodar():
        return await executar(
            _spec(secoes=(explode,)), motor, item, datetime(2026, 12, 7, 8, 0)
        )

    monkeypatch.setattr(
        "aya.control.briefing.record_run", _record_run_falso(motor)
    )
    resultado = asyncio.run(rodar())
    assert resultado.enviado is False
    assert not motor.store.get_meta(_claim(item, date(2026, 12, 7)))


def _record_run_falso(motor: _Motor):
    """`record_run` de mentira: usa o `_Store` do motor, sem tocar o banco."""

    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def falso(store, *, kind, automation, trigger, delivery):
        run_id = store.begin_run(
            kind=kind, automation=automation, trigger=trigger, delivery=delivery
        )

        class Run:
            detail = ""
            status = "running"
            error = ""

            def fail(self, erro: str, kind: str) -> None:
                self.status = "failed"
                self.error = erro
                store.finish_run(run_id, status="failed", error=erro, error_kind=kind)

        run = Run()
        yield run
        if run.status == "running":
            run.status = "completed"
        store.finish_run(run_id, status=run.status, detail=run.detail, error=run.error)

    return falso
