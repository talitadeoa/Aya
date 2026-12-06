"""Guarda de camadas no pytest: o mesmo erro do CI, mas no `pytest`.

O script (`scripts/checar_camadas.py`) roda no job de lint; aqui ele roda na
suite para quem quebrar a direcao de um import ver na hora, e nao no PR.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "checar_camadas.py"


def _modulo():
    spec = importlib.util.spec_from_file_location("checar_camadas", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    # Sem registrar em `sys.modules` o `dataclass` do script nao resolve as
    # anotacoes e explode na importacao.
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def test_nenhuma_camada_importa_a_de_cima():
    modulo = _modulo()
    violacoes = modulo.verificar()
    assert violacoes == [], "\n".join(
        f"{v.origem} -> {v.destino}: {v.regra}" for v in violacoes
    )


def test_nucleo_nao_importa_o_perfil():
    """A seta unica: `aya/` nunca importa `aya_personal`."""
    modulo = _modulo()
    grafo = modulo.grafo_imports()
    setas = [
        f"{origem} -> {destino}"
        for origem, destinos in grafo.items()
        for destino in destinos
        if destino == modulo.PERFIL or destino.startswith(f"{modulo.PERFIL}.")
    ]
    assert setas == []


def test_regra_pega_import_tardio():
    """Import dentro de funcao tambem conta: e onde o ciclo se esconde."""
    modulo = _modulo()
    grafo = {
        "aya.memory.store": ["aya.controller.commands"],
    }
    violacoes = modulo.verificar(grafo)
    assert [(v.origem, v.destino) for v in violacoes] == [
        ("aya.memory.store", "aya.controller.commands")
    ]


def test_excecao_documentada_nao_vira_violacao():
    modulo = _modulo()
    grafo = {"aya.config.migrate": ["aya.agent.providers.normalize_provider"]}
    assert modulo.verificar(grafo) == []


def test_import_dentro_da_mesma_camada_nao_e_violacao():
    """`aya.serve.server` importar `aya.serve.web` e organizacao, nao desvio."""
    modulo = _modulo()
    grafo = {"aya.serve.server": ["aya.serve.web", "aya.serve.session"]}
    assert modulo.verificar(grafo) == []


def test_cli_pode_montar_a_interface():
    modulo = _modulo()
    assert modulo.verificar({"aya.cli": ["aya.interface.terminal"]}) == []
    assert modulo.verificar({"aya.memory.store": ["aya.interface.terminal"]})


def test_script_lista_e_sai_um(monkeypatch, capsys):
    modulo = _modulo()
    monkeypatch.setattr(
        modulo,
        "verificar",
        lambda *_: [modulo.Violacao("aya.a", "aya.b", "motivo")],
    )
    assert modulo.main([]) == 1
    saida = capsys.readouterr().out
    assert "aya.a -> aya.b: motivo" in saida


def test_script_verde_sai_zero(monkeypatch, capsys):
    modulo = _modulo()
    monkeypatch.setattr(modulo, "verificar", lambda *_: [])
    assert modulo.main([]) == 0
    assert "camadas ok" in capsys.readouterr().out
