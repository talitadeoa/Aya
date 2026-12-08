"""A doc aponta para arquivos que existem.

`AGENTS.md` e a fonte de verdade para quem mexe no repo, mas caminho citado a
mao envelhece em silencio (arquivo renomeado, modulo que saiu). Este teste
varre `AGENTS.md` e `docs/README.md` por referencias entre crases que comecam
com uma raiz do repo (`aya/...`, `tests/...`, `.github/...`, `scripts/...`...) e
falha se alguma nao existir no disco.

Nao valida o texto nem a semantica, so o que e mecanico: o caminho existe?
Numero de schema e contagem de teste nao entram aqui -- esses saem do codigo
(`SCHEMA_VERSION`), nunca da prosa.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent

# Raizes de caminho citadas na doc que sao arquivo/dir do repo.
_PREFIXOS = ("aya/", "tests/", ".github/", "scripts/", "docs/", "packaging/")

# Conteudo entre crases simples, ex.: ``aya/serve/server.py``.
_CRASE = re.compile(r"`([^`\n]+)`")


def _caminhos_citados(texto: str) -> set[str]:
    """Caminhos de repositorio citados entre crases (sem bloco de codigo)."""
    # Blocos ``` descrevem comandos de shell, nao caminhos: ficam de fora.
    texto = re.sub(r"```.*?```", "", texto, flags=re.DOTALL)
    caminhos: set[str] = set()
    for bruto in _CRASE.findall(texto):
        candidato = bruto.strip().strip("()[]{}<>").rstrip(".,;:")
        if not candidato.startswith(_PREFIXOS):
            continue
        # `aya/` (dir) e `aya/serve/server.py` (arquivo) valem; o que ainda
        # tem `*`/`{`/espaco e prosa ou comando, nao caminho.
        if any(c in candidato for c in "*{}<>| "):
            continue
        caminhos.add(candidato)
    return caminhos


def _simbolo_existe(arquivo: Path, simbolo: str) -> bool:
    """A doc cita `arquivo.py::Nome`; o Nome tem de existir no modulo."""
    try:
        arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    except (OSError, SyntaxError):
        return False
    for node in ast.walk(arvore):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name == simbolo:
                return True
        if isinstance(node, ast.Name) and node.id == simbolo:
            return True
    return False


def _faltando(pagina: Path) -> list[str]:
    if not pagina.exists():
        return []
    texto = pagina.read_text(encoding="utf-8")
    # Secao que registra doc REMOVIDA de proposito (o link existiu e nao
    # existe mais): registrar o que saiu e o proposito da secao, nao erro.
    texto = texto.split("## Onde foi parar o resto", 1)[0]
    faltando: list[str] = []
    for citado in sorted(_caminhos_citados(texto)):
        caminho, _, simbolo = citado.partition("::")
        alvo = RAIZ / caminho
        if not alvo.exists():
            faltando.append(citado)
        elif simbolo and alvo.suffix == ".py" and not _simbolo_existe(alvo, simbolo):
            faltando.append(citado)
    return faltando


def test_agents_md_nao_cita_caminho_inexistente():
    faltando = _faltando(RAIZ / "AGENTS.md")
    assert not faltando, "AGENTS.md cita caminhos que nao existem:\n" + "\n".join(faltando)


def test_docs_index_nao_aponta_para_arquivo_inexistente():
    faltando = _faltando(RAIZ / "docs" / "README.md")
    assert not faltando, (
        "docs/README.md cita caminhos que nao existem:\n" + "\n".join(faltando)
    )
