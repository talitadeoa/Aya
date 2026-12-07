"""Guarda de camadas: falha quando `aya/` importa na direcao errada.

O `AGENTS.md` diz em prosa que o nucleo e generico e que o transporte, o
dominio e a UI nao invadem as camadas de baixo. Prosa nao quebra CI; este
script quebra.

O grafo vem do `ast` e inclui **import tardio** (dentro de funcao): e
exatamente ali que o ciclo mora hoje (``aya.memory.consolidation`` importando
``aya.controller.modes`` no meio de uma funcao "para evitar ciclo").

Uso::

    python scripts/checar_camadas.py          # lista e sai 1 se houver violacao
    python scripts/checar_camadas.py --listar # so lista (sempre sai 0)

O mesmo codigo roda em `tests/test_camadas.py`, para o erro aparecer no pytest
alem do CI. Excecao e explicita e exige motivo — sem isso qualquer import novo
"passa" e o guarda vira enfeite.
"""

from __future__ import annotations

import ast
import sys
from dataclasses import dataclass
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PACOTE = RAIZ / "aya"
PERFIL = "aya_personal"


@dataclass(frozen=True)
class Regra:
    """Uma camada que nao pode importar outra."""

    origem: str
    proibidos: tuple[str, ...]
    motivo: str


# Cada regra existe por um motivo concreto no AGENTS.md; a mensagem de erro
# repete o motivo para quem esbarrar nela saber o caminho.
REGRAS: tuple[Regra, ...] = (
    Regra(
        "aya.config",
        ("aya.agent", "aya.controller", "aya.serve", "aya.interface"),
        "config e a camada mais baixa: le TOML e ambiente, nao conhece motor",
    ),
    Regra(
        "aya.memory",
        ("aya.controller", "aya.serve", "aya.interface"),
        "memoria e persistencia: quem orquestra le o banco, nunca o contrario",
    ),
    Regra(
        "aya.agent",
        ("aya.controller", "aya.serve", "aya.interface"),
        "o agente fala com o provedor e as ferramentas; nao conhece o motor",
    ),
    Regra(
        "aya.audio",
        ("aya.controller", "aya.serve"),
        "captura de audio nao conhece orquestrador nem HTTP",
    ),
    Regra(
        "aya.stt",
        ("aya.controller", "aya.serve"),
        "transcricao nao conhece orquestrador nem HTTP",
    ),
    Regra(
        "aya.tts",
        ("aya.controller", "aya.serve"),
        "sintese de voz nao conhece orquestrador nem HTTP",
    ),
)

# Excecoes documentadas: (origem, destino) -> por que ela ainda existe. A
# comparacao e por prefixo de modulo, entao `aya.interface.terminal.TerminalUI`
# casa com `aya.interface.terminal`.
EXCECOES: dict[tuple[str, str], str] = {
    (
        "aya.controller.contract",
        "aya.interface.terminal",
    ): "o contrato dos mixins declara o tipo do `ui`; sai junto com contract.py",
    (
        "aya.controller.speech",
        "aya.interface.markdown_text",
    ): "funcao pura de markdown usada para limpar a fala antes do TTS",
    (
        "aya.agent.tools.automations",
        "aya.controller.automation_builder",
    ): "import tardio: o builder e do motor e a tool e do agente; mover o builder e F4/F6",
    (
        "aya.config.migrate",
        "aya.agent.providers",
    ): "import tardio para migrar `[opencode]` e slug antigo: o preset e a fonte do nome do provedor",
    (
        "aya.controller.orchestrator",
        "aya.interface.terminal",
    ): "anotacao `ui: TerminalUI`; o motor recebe a UI pronta, nao a instancia",
    (
        "aya.memory.consolidation",
        "aya.controller.modes",
    ): (
        "import tardio em `_mode_label`: o resumo do dia traduz a chave do modo "
        "para o nome da persona. Injetar custa passar um tradutor por "
        "`DailyMemory`, que e criado em `controller/memory.py` — memo camada, "
        "mas o import so roda quando ha consolidacao. Sai quando as personas "
        "virarem dado do perfil (v2/E2)"
    ),
}

# Quem pode importar `aya.interface`: quem monta a interface (CLI) ou serve o
# transporte, mais os dois pontos acima (excecoes). A lista e branca porque o
# desenho tambem e: so essas bordas conhecem uma tela concreta.
PODEM_IMPORTAR_INTERFACE = (
    "aya.cli",
    "aya.cli_commands",
    "aya.cli_integrations",
    "aya.cli_parser",
    "aya.cli_runtime",
    "aya.cli_serve",
    "aya.cli_integrations",
    "aya.cli_mcp",
    "aya.serve",
    "aya.client.remote_client",
)


@dataclass(frozen=True)
class Violacao:
    origem: str
    destino: str
    regra: str

    def linha(self) -> str:
        return f"{self.origem} -> {self.destino}: {self.regra}"


def modulo_de(caminho: Path, raiz: Path = RAIZ) -> str:
    """`aya/memory/store.py` -> `aya.memory.store` (sem `__init__`)."""
    partes = list(caminho.relative_to(raiz).with_suffix("").parts)
    if partes and partes[-1] == "__init__":
        partes.pop()
    return ".".join(partes)


def _imports(node: ast.Import | ast.ImportFrom, atual: str) -> list[str]:
    """Modulos e nomes importados, com import relativo resolvido."""
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    base = node.module or ""
    if node.level:
        partes = atual.split(".")
        # level=1 e o proprio pacote; level=2 sobe um diretorio.
        pacote = partes[: len(partes) - node.level + 1] if node.level > 1 else partes[:-1]
        base = ".".join([*pacote, *([base] if base else [])])
    destinos = [base]
    for alias in node.names:
        if alias.name != "*":
            destinos.append(f"{base}.{alias.name}" if base else alias.name)
    return destinos


def grafo_imports(pacote: Path = PACOTE, raiz: Path = RAIZ) -> dict[str, list[str]]:
    """origem -> destinos (todos, inclusive import tardio)."""
    grafo: dict[str, list[str]] = {}
    for caminho in sorted(pacote.rglob("*.py")):
        atual = modulo_de(caminho, raiz)
        arvore = ast.parse(caminho.read_text(encoding="utf-8"))
        destinos: set[str] = set()
        for node in ast.walk(arvore):
            if isinstance(node, ast.Import | ast.ImportFrom):
                destinos.update(_imports(node, atual))
        grafo[atual] = sorted(destinos)
    return grafo


def _casa(modulo: str, prefixo: str) -> bool:
    return modulo == prefixo or modulo.startswith(f"{prefixo}.")


def _raiz(modulo: str) -> str:
    """`aya.interface.textual_app` -> `aya.interface`."""
    partes = modulo.split(".")
    return ".".join(partes[:2]) if len(partes) > 1 else modulo


def _coberto_por_excecao(origem: str, destino: str) -> bool:
    return any(
        _casa(origem, de) and _casa(destino, para) for de, para in EXCECOES
    )


def _motivo_interface(origem: str) -> str | None:
    """None quando a origem pode importar `aya.interface`."""
    if any(_casa(origem, item) for item in PODEM_IMPORTAR_INTERFACE):
        return None
    return "so o CLI e o serve montam a interface (o resto recebe a UI pronta)"


def verificar(grafo: dict[str, list[str]] | None = None) -> list[Violacao]:
    """Lista as violacoes atuais (vazio = camadas limpas)."""
    grafo = grafo_imports() if grafo is None else grafo
    violacoes: list[Violacao] = []
    for origem, destinos in sorted(grafo.items()):
        for destino in destinos:
            if _coberto_por_excecao(origem, destino):
                continue
            # A seta proibida mais importante: o nucleo nunca importa o perfil.
            if _casa(destino, PERFIL):
                violacoes.append(
                    Violacao(origem, destino, "o nucleo nunca importa o perfil")
                )
                continue
            # Import dentro da propria camada (ou do proprio pacote) nao e
            # violacao: a regra fala de atravessar, nao de organizar.
            if _raiz(origem) == _raiz(destino):
                continue
            for regra in REGRAS:
                if not _casa(origem, regra.origem):
                    continue
                if any(_casa(destino, alvo) for alvo in regra.proibidos):
                    violacoes.append(Violacao(origem, destino, regra.motivo))
                    break
            else:
                if _casa(destino, "aya.interface"):
                    motivo = _motivo_interface(origem)
                    if motivo:
                        violacoes.append(Violacao(origem, destino, motivo))
    return unicas(violacoes)


def unicas(violacoes: list[Violacao]) -> list[Violacao]:
    """Uma linha por trio origem/destino/regra (import de simbolo repete)."""
    vistos: set[tuple[str, str, str]] = set()
    saida: list[Violacao] = []
    for violacao in violacoes:
        chave = (violacao.origem, violacao.destino, violacao.regra)
        if chave in vistos:
            continue
        vistos.add(chave)
        saida.append(violacao)
    return saida


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    violacoes = verificar()
    if not violacoes:
        print("camadas ok")
        return 0
    print(f"{len(violacoes)} violacao(oes) de camada:")
    for violacao in violacoes:
        print(f"  {violacao.linha()}")
    print(
        "\nCorrija o import (ou receba o objeto pronto de fora). Se a excecao "
        "for legitima, registre em EXCECOES com o motivo."
    )
    return 0 if "--listar" in argv else 1


if __name__ == "__main__":
    raise SystemExit(main())
