"""Guarda de tamanho no pytest: o mesmo baseline do CI, mas na suite.

O script (`scripts/checar_tamanho.py`) roda no job de lint e aqui roda na suite:
quem inflar uma funcao que ja esta no baseline ve a falha no `pytest`, e nao no
PR. O baseline (`scripts/baseline-tamanho.toml`) e' o passivo congelado; a
verificacao e' a mesma funcao `regressoes` que o `main()` usa.

Distincao que o script faz e este teste honra: item que **cresceu** (ou funcao
nova acima do limite) e' `problemas` e sai 1; item que **encolheu** e' `AVISO`,
exige `--atualizar` na mesma mudanca, mas nao e' regressao. Aqui falha so o que
o CI falharia: o passivo crescer fora do congelado.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SCRIPT = RAIZ / "scripts" / "checar_tamanho.py"


def _modulo():
    spec = importlib.util.spec_from_file_location("checar_tamanho", SCRIPT)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    # Sem registrar em `sys.modules` o `dataclass` do script nao resolve as
    # anotacoes e explode na importacao (mesmo motivo de `test_camadas.py`).
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def test_nada_cresceu_acima_do_baseline():
    """O que esta congelado nao cresce; funcao nova nasce abaixo do limite."""
    modulo = _modulo()
    problemas, _atualizacoes = modulo.regressoes(modulo.medir())
    assert problemas == [], "\n".join(problemas)


def test_baseline_nao_cita_arquivo_que_nao_existe():
    """Chave de baseline com arquivo sumido envelhece em silencio.

    Funcao que encolheu ou ficou abaixo do limite continua com o arquivo no
    disco: isso e' o caso "saiu da lista" que `--atualizar` limpa, nao orfa.
    """
    modulo = _modulo()
    orfas = [
        chave
        for chave in modulo.carregar_baseline()
        if not (modulo.RAIZ / chave.split("::", 1)[0]).is_file()
    ]
    assert orfas == [], "rode `checar_tamanho.py --atualizar`:\n" + "\n".join(orfas)


def test_regressao_de_funcao_conhecida_e_pega(monkeypatch):
    """Um tamanho acima do baseline tem de virar problema, nao aviso."""
    modulo = _modulo()
    medidas = modulo.medir()
    maior = max(medidas, key=lambda item: item.tamanho)
    baseline = {maior.chave: maior.tamanho - 1}
    problemas, atualizacoes = modulo.regressoes(medidas, baseline)
    assert problemas
    assert any(maior.chave in problema and "cresceu" in problema for problema in problemas)
    assert atualizacoes == []


def test_funcao_nova_acima_do_limite_e_pega():
    """Sem baseline, passar do limite ja e' erro (nada de funcao nova catedral)."""
    modulo = _modulo()
    medida = modulo.Medida("aya/x.py::gigante", 61, modulo.LIMITES["funcao"])
    problemas, _ = modulo.regressoes([medida], {})
    assert problemas == [
        "aya/x.py::gigante: 61 linhas, acima do limite 60 e sem baseline "
        "(quebre em partes)"
    ]


def test_atualizar_so_baixa_teto_nunca_sobe():
    """Re-baseline nao pode esconder regressao: crescer exige decisao explicita."""
    modulo = _modulo()
    medidas = [
        modulo.Medida("a.py::encolheu", 10, modulo.LIMITES["funcao"]),
        modulo.Medida("a.py::cresceu", 80, modulo.LIMITES["funcao"]),
    ]
    base = {"a.py::encolheu": 12, "a.py::cresceu": 70}
    gravadas, cresceram = modulo._medidas_para_gravar(
        medidas, base, aceitar_crescimento=False
    )
    assert dict((m.chave, m.tamanho) for m in gravadas) == {
        "a.py::encolheu": 10,
        "a.py::cresceu": 70,
    }
    assert cresceram and "a.py::cresceu" in cresceram[0]
    # Com a decisao explicita, o teto sobe.
    aceitas, nada = modulo._medidas_para_gravar(medidas, base, aceitar_crescimento=True)
    assert nada == []
    assert dict((m.chave, m.tamanho) for m in aceitas)["a.py::cresceu"] == 80


def test_encolher_pede_atualizar_mas_nao_e_regressao():
    """O baseline tem de acompanhar a melhoria, senao o ganho vira credito."""
    modulo = _modulo()
    medida = modulo.Medida("aya/x.py::curta", 10, modulo.LIMITES["funcao"])
    problemas, atualizacoes = modulo.regressoes([medida], {"aya/x.py::curta": 12})
    assert problemas == []
    assert atualizacoes == ["aya/x.py::curta: 10 < 12 do baseline (encolheu)"]
