"""O `Target` do serve delega o que esta' em `CAPACIDADES` (F3).

A tabela em `aya/serve/target.py` e' a fonte unica dos repasses: se um nome
dela some do motor, a rota vira 503 em silencio. Este teste prova os dois
lados: que o `OrchestratorTarget` responde pelos nomes da tabela e que um nome
fora dela continua `AttributeError` (o `Ctx.alvo` traduz em 503).
"""

from __future__ import annotations

from typing import Any

import pytest

from aya.serve.app import OrchestratorTarget
from aya.serve.target import CAPACIDADES, Assinatura, resolver


class _Servico:
    """Servico de pendencias falso: registra chamadas e devolve dict."""

    def __init__(self) -> None:
        self.chamadas: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    async def sync_async(self) -> dict[str, Any]:
        self.chamadas.append(("sync_async", (), {}))
        return {"ok": True}

    def __getattr__(self, nome: str):
        def metodo(*args: Any, **kwargs: Any) -> dict[str, Any]:
            self.chamadas.append((nome, args, kwargs))
            return {"metodo": nome, "args": args}

        return metodo


class _Orc:
    def __init__(self) -> None:
        self.pendencias = _Servico()
        self.cfg = None


class _UI:
    def __init__(self) -> None:
        self.run = ""


def _alvo() -> OrchestratorTarget:
    return OrchestratorTarget(_Orc(), _UI())  # type: ignore[arg-type]


def test_capacidades_todas_no_motor():
    """Todo caminho da tabela resolve no motor (servico de pendencias aqui)."""
    orc = _Orc()
    for nome, assinatura in CAPACIDADES.items():
        assert callable(resolver(orc, assinatura.atributo)), nome


def test_repasses_de_pendencia_chegam_ao_servico():
    alvo = _alvo()
    assert alvo.pendencias_snapshot() == {"metodo": "snapshot", "args": ()}
    assert alvo.pendencias_add("comprar", "casa")["args"] == ("comprar", "casa")
    assert alvo.pendencias_concluir(7)["args"] == (7,)
    assert alvo.pendencias_remove(7)["args"] == (7,)
    servico = alvo.orch.pendencias
    assert ("concluir", (7,), {}) in servico.chamadas
    assert ("remove", (7,), {}) in servico.chamadas


async def test_sync_devolve_awaitable_do_servico():
    alvo = _alvo()
    resultado = alvo.pendencias_sync()
    assert await resultado == {"ok": True}
    assert ("sync_async", (), {}) in alvo.orch.pendencias.chamadas


def test_nome_fora_da_tabela_e_attributeerror():
    alvo = _alvo()
    with pytest.raises(AttributeError):
        _ = alvo.nao_existe_no_target


def test_assinatura_declara_o_caminho():
    assert Assinatura("pendencias.snapshot").atributo == "pendencias.snapshot"
    assert CAPACIDADES["pendencias_sync"].assincrono is True
    assert CAPACIDADES["pendencias_snapshot"].assincrono is False
