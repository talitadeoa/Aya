"""Baseline de tamanho no pytest: o passivo congela, o resto nao cresce.

O script (`scripts/checar_tamanho.py`) roda no job de lint; aqui ele roda na
suite para o erro aparecer na hora de quem escreveu o arquivo grande.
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
    sys.modules[spec.name] = modulo
    spec.loader.exec_module(modulo)
    return modulo


def test_baseline_acompanha_o_codigo():
    """Sem crescimento e sem credito: baseline == medicao de hoje."""
    modulo = _modulo()
    problemas, atualizacoes = modulo.regressoes(modulo.medir())
    assert problemas == [], "\n".join(problemas)
    assert atualizacoes == [], "\n".join(atualizacoes)


def test_baseline_tem_formato_legivel():
    modulo = _modulo()
    texto = modulo.BASELINE.read_text(encoding="utf-8")
    assert "[tamanho]" in texto
    assert "426" not in texto  # nada de tamanho inventado/monolitico aqui
    dados = modulo.carregar_baseline()
    assert dados, "baseline vazio: rode --atualizar"
    assert all(isinstance(valor, int) for valor in dados.values())


def test_crescimento_do_arquivo_falha(tmp_path):
    modulo = _modulo()
    medida = modulo.Medida("aya/x.py", 501, 500)
    problemas, _ = modulo.regressoes([medida], {"aya/x.py": 500})
    assert problemas and "cresceu" in problemas[0]


def test_arquivo_novo_acima_do_limite_falha():
    modulo = _modulo()
    medida = modulo.Medida("aya/novo.py", 501, 500)
    problemas, _ = modulo.regressoes([medida], {})
    assert problemas and "sem baseline" in problemas[0]


def test_arquivo_que_encolhe_pede_atualizacao():
    """O ganho nao pode virar credito para crescer de novo amanha."""
    modulo = _modulo()
    medida = modulo.Medida("aya/x.py", 400, 500)
    problemas, atualizacoes = modulo.regressoes([medida], {"aya/x.py": 450})
    assert problemas == []
    assert atualizacoes and "encolheu" in atualizacoes[0]


def test_medir_conta_metodo_uma_vez_por_classe(tmp_path):
    modulo = _modulo()
    pacote = tmp_path / "aya"
    pacote.mkdir()
    (pacote / "x.py").write_text(
        "class C:\n"
        "    def a(self):\n        pass\n"
        "    def b(self):\n        pass\n"
    )
    chaves = [medida.chave for medida in modulo.medir(pacote, raiz=tmp_path)]
    assert chaves == []  # nada passa do limite; o nome nao repete
    # `_funcoes` nao pode devolver `a` solto e `C.a` para a mesma funcao.
    import ast

    arvore = ast.parse((pacote / "x.py").read_text())
    assert sorted(nome for nome, _ in modulo._funcoes(arvore)) == ["C.a", "C.b"]
