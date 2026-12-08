"""Baseline de tamanho: o passivo atual fica congelado, o resto nao cresce.

O plano de refatoracao quer arquivo < 500 linhas e funcao < 60; o repo esta
longe disso. Exigir a meta hoje travaria o trabalho; deixar livre deixa o
proximo `do_POST` nascer com 400 linhas. Entao: um **baseline** medido por
`ast`, no mesmo formato de um `ruff`/`mypy` — quem esta acima do limite fica
registrado com o tamanho de hoje, e:

* arquivo/funcao que **cresce** acima do baseline falha;
* arquivo/funcao que **encolhe** pede `--atualizar` (o baseline tem de
  acompanhar a melhoria, senao o ganho vira credito para crescer de novo);
* arquivo/funcao novo nasce abaixo do limite (sem baseline para ele).

O `--atualizar` **so baixa teto**: funcao congelada que cresceu continua no
teto antigo, e o script sai 1 avisando. Subir teto e' decisao explicita
(`--atualizar --aceitar-crescimento`), ligada uma vez quando o passivo e'
remedido de proposito -- nunca efeito colateral.

Uso::

    python scripts/checar_tamanho.py                          # verifica (sai 1 se regrediu)
    python scripts/checar_tamanho.py --atualizar              # rebaixa teto do que encolheu
    python scripts/checar_tamanho.py --atualizar --aceitar-crescimento  # re-baseline explicito
    python scripts/checar_tamanho.py --listar                 # mostra o estado atual

`tests/test_tamanho.py` roda a mesma verificacao, e o CI roda o script.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "aya"
BASELINE = RAIZ / "scripts" / "baseline-tamanho.toml"

# Limites do plano (docs/refatoracao.md). O baseline so guarda o que passa.
LIMITES = {"arquivo": 500, "funcao": 60, "metodos_por_classe": 40}


@dataclass(frozen=True)
class Medida:
    """Uma linha medida: `caminho::nome` -> tamanho."""

    chave: str
    tamanho: int
    limite: int

    @property
    def tipo(self) -> str:
        """`metodos`: a classe tem muitos metodos (nao e funcao grande)."""
        return "metodos" if self.chave.endswith("::metodos") else "funcao"


def _funcoes(arvore: ast.Module) -> list[tuple[str, int]]:
    """Funcoes do modulo e metodos como `classe.metodo`, com as linhas do corpo.

    A classe aparece uma vez so: `Classe.metodo` no topo e nao tambem
    `metodo` solto (duas chaves para a mesma funcao escondem regressao).
    """
    medidas: list[tuple[str, int]] = []
    for node in arvore.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            medidas.append((node.name, _tamanho(node)))
        elif isinstance(node, ast.ClassDef):
            medidas.extend(_metodos(node))
        else:
            # `if`/`try` no topo: as funcoes la dentro tambem contam.
            for interno in ast.walk(node):
                if isinstance(interno, ast.FunctionDef | ast.AsyncFunctionDef):
                    medidas.append((interno.name, _tamanho(interno)))
    return medidas


def _metodos(classe: ast.ClassDef) -> list[tuple[str, int]]:
    return [
        (f"{classe.name}.{item.name}", _tamanho(item))
        for item in classe.body
        if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
    ]


def _tamanho(node: ast.AST) -> int:
    return int(getattr(node, "end_lineno", node.lineno)) - int(node.lineno) + 1


def medir(pacote: Path = PACOTE, raiz: Path | None = None) -> list[Medida]:
    """Tudo o que passa de algum limite (o que precisa de baseline).

    ``raiz`` e so para o teste medir um pacote temporario com o mesmo codigo.
    """
    raiz = RAIZ if raiz is None else raiz
    medidas: list[Medida] = []
    for caminho in sorted(pacote.rglob("*.py")):
        rel = caminho.relative_to(raiz).as_posix()
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
        linhas = int(getattr(arvore, "end_lineno", 0) or 0)
        if linhas > LIMITES["arquivo"]:
            medidas.append(Medida(rel, linhas, LIMITES["arquivo"]))
        for nome, tamanho in _funcoes(arvore):
            if tamanho > LIMITES["funcao"]:
                medidas.append(
                    Medida(f"{rel}::{nome}", tamanho, LIMITES["funcao"])
                )
        for node in ast.walk(arvore):
            if not isinstance(node, ast.ClassDef):
                continue
            metodos = [
                item
                for item in node.body
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
            ]
            if len(metodos) > LIMITES["metodos_por_classe"]:
                medidas.append(
                    Medida(
                        f"{rel}::{node.name}::metodos",
                        len(metodos),
                        LIMITES["metodos_por_classe"],
                    )
                )
    return medidas


def carregar_baseline(caminho: Path = BASELINE) -> dict[str, int]:
    """Le o TOML a mao: `chave = tamanho` dentro de `[tamanho]`."""
    if not caminho.is_file():
        return {}
    dados: dict[str, int] = {}
    secao = ""
    for bruta in caminho.read_text(encoding="utf-8").splitlines():
        linha = bruta.split("#", 1)[0].strip()
        if not linha:
            continue
        if linha.startswith("[") and linha.endswith("]"):
            secao = linha[1:-1].strip()
            continue
        if secao != "tamanho" or "=" not in linha:
            continue
        chave, _, valor = linha.partition("=")
        chave = chave.strip().strip('"')
        try:
            dados[chave] = int(valor.strip())
        except ValueError:
            continue
    return dados


def gravar_baseline(medidas: list[Medida], caminho: Path = BASELINE) -> None:
    """Reescreve o baseline inteiro, ordenado (o diff fica legivel)."""
    linhas = [
        "# Congelado por scripts/checar_tamanho.py --atualizar.",
        "# Regra: nao cresce; quando encolhe, atualize na mesma mudanca.",
        "# Limite do plano: arquivo 500, funcao 60, metodos por classe 40.",
        "[tamanho]",
    ]
    for medida in sorted(medidas, key=lambda item: (-item.tamanho, item.chave)):
        linhas.append(f'"{medida.chave}" = {medida.tamanho}')
    caminho.write_text("\n".join(linhas) + "\n", encoding="utf-8")


def regressoes(
    medidas: list[Medida], baseline: dict[str, int] | None = None
) -> tuple[list[str], list[str]]:
    """(problemas, atualizacoes): cresceu acima do baseline / encolheu dele."""
    baseline = carregar_baseline() if baseline is None else baseline
    atuais = {medida.chave: medida for medida in medidas}
    problemas: list[str] = []
    atualizacoes: list[str] = []
    for chave, medida in atuais.items():
        teto = baseline.get(chave)
        if teto is None:
            unidade = (
                "metodos"
                if medida.tipo == "metodos"
                else "linhas"
            )
            problemas.append(
                f"{chave}: {medida.tamanho} {unidade}, acima do limite "
                f"{medida.limite} e sem baseline (quebre em partes)"
            )
        elif medida.tamanho > teto:
            problemas.append(
                f"{chave}: {medida.tamanho} > {teto} do baseline (cresceu)"
            )
        elif medida.tamanho < teto:
            atualizacoes.append(
                f"{chave}: {medida.tamanho} < {teto} do baseline (encolheu)"
            )
    for chave in sorted(set(baseline) - set(atuais)):
        atualizacoes.append(f"{chave}: saiu da lista (sumiu ou ficou abaixo do limite)")
    return problemas, atualizacoes


def _medidas_para_gravar(
    medidas: list[Medida], baseline: dict[str, int], *, aceitar_crescimento: bool
) -> tuple[list[Medida], list[str]]:
    """Medidas que vao para o baseline e as que cresceram (ficam de fora).

    O baseline so pode **baixar**: funcao que encolheu atualiza o teto, e
    funcao que ja estava congelada fica no teto antigo mesmo que hoje esteja
    maior. Subir teto e' decisao explicita (`--aceitar-crescimento`), nunca
    efeito colateral de rodar o script.
    """
    if aceitar_crescimento:
        return medidas, []
    gravaveis: list[Medida] = []
    cresceram: list[str] = []
    for medida in medidas:
        teto = baseline.get(medida.chave)
        if teto is not None and medida.tamanho > teto:
            cresceram.append(f"{medida.chave}: {medida.tamanho} > {teto} (mantido no teto)")
            gravaveis.append(Medida(medida.chave, teto, medida.limite))
        else:
            gravaveis.append(medida)
    return gravaveis, cresceram


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    medidas = medir()
    if "--atualizar" in argv:
        aceitar = "--aceitar-crescimento" in argv
        gravaveis, cresceram = _medidas_para_gravar(
            medidas, carregar_baseline(), aceitar_crescimento=aceitar
        )
        gravar_baseline(gravaveis)
        print(f"baseline atualizado: {len(gravaveis)} item(ns) em {BASELINE}")
        if cresceram:
            for linha in cresceram:
                print(f"ERRO {linha}")
            print("\nCrescimento nao entra no baseline: reduza a funcao.")
            return 1
        return 0
    if "--listar" in argv:
        for medida in sorted(medidas, key=lambda item: -item.tamanho):
            print(f"{medida.tamanho:>5}  {medida.chave}")
        return 0
    problemas, atualizacoes = regressoes(medidas)
    if problemas:
        for problema in problemas:
            print(f"ERRO {problema}")
    if atualizacoes:
        for atualizacao in atualizacoes:
            print(f"AVISO {atualizacao}")
    if problemas or atualizacoes:
        print("\nRode `python scripts/checar_tamanho.py --atualizar` depois de revisar.")
        return 1 if problemas else 0
    print(f"tamanho ok ({len(medidas)} item(ns) no baseline)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
