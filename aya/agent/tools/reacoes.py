"""Ferramenta ``reagir``: a Aya marca a mensagem da pessoa com um emoji.

A reacao e um gesto do canal, nao uma acao destrutiva: ``requires_approval``
fica desligado (o mesmo criterio de ``read``), porque ela nao altera arquivo,
config nem historico — e reversivel com uma chamada sem emoji.

Quem entrega e o canal: a ferramenta so repassa o emoji para
``ToolContext.reaction_watch``. Cada canal decide como pintar:

* Telegram: ``setMessageReaction`` na mensagem que acabou de ser respondida;
* web: evento ``reaction`` (SSE) que a tela cola na bolha da mensagem.

Sem canal (sem ``reaction_watch``) a ferramenta nem entra no ToolSet — a TUI e
o ``ask`` nao tem mensagem para reagir.

Quando reagir e decisao do modelo, guiada pela descricao abaixo: o pedido e
"ela reage quando quiser e achar pertinente", nunca um emoji por mensagem.
Qualquer emoji vale: quem valida e o canal (o Telegram so aceita a lista dele e
recusa com 400; o web pinta o que vier).
"""

from __future__ import annotations

import unicodedata
from typing import Any

from aya.agent.tools.base import Tool, ToolContext, ToolResult, schema, string

# Reacoes que a API do Telegram aceita em qualquer chat (o dono do chat pode
# ampliar a lista, mas nao encolher abaixo destas). O web nao usa esta lista:
# la qualquer emoji e desenhado.
ALLOWED_REACTIONS: frozenset[str] = frozenset(
    {
        "👍",
        "👎",
        "❤",
        "❤️",
        "🔥",
        "🥰",
        "👏",
        "😁",
        "🤔",
        "🤯",
        "😱",
        "🤬",
        "😢",
        "🎉",
        "🤩",
        "🤮",
        "💩",
        "🙏",
        "👌",
        "🕊",
        "🕊️",
        "🤡",
        "🥱",
        "🥴",
        "😍",
        "🐳",
        "❤️‍🔥",
        "🌚",
        "🌭",
        "💯",
        "🤣",
        "⚡",
        "🍌",
        "🏆",
        "💔",
        "🤨",
        "😐",
        "🍓",
        "🍾",
        "💋",
        "🖕",
        "😈",
        "😴",
        "😭",
        "🤓",
        "👻",
        "👨‍💻",
        "👀",
        "🎃",
        "🙈",
        "😇",
        "😨",
        "🤝",
        "✍",
        "✍️",
        "🤗",
        "🫡",
        "🎅",
        "🎄",
        "☃",
        "☃️",
        "💅",
        "🤪",
        "🗿",
        "🆒",
        "💘",
        "🙉",
        "🦄",
        "😘",
        "💊",
        "🙊",
        "😎",
        "👾",
        "🤷",
        "🤷‍♂️",
        "🤷‍♀️",
        "😡",
    }
)

# Teto de caracteres de uma reacao. Um emoji com ZWJ/modificador fica em ~8
# (`👨‍💻`, `🤷‍♀️`, `❤️‍🔥`); acima disso nao e emoji, e sim texto colado.
_MAX_REACTION = 16
_SELECTORES = {"\ufe0f", "\u200d", "\u20e3"}


def _bases(valor: str) -> list[str]:
    """Caracteres de base do emoji (sem ZWJ, seletor, tom de pele, espaco)."""
    bases: list[str] = []
    for char in valor:
        if char.isspace() or char in _SELECTORES:
            continue
        codigo = ord(char)
        if 0xFE00 <= codigo <= 0xFE0F:  # variation selector
            continue
        if 0x1F3FB <= codigo <= 0x1F3FF:  # tom de pele
            continue
        bases.append(char)
    return bases


def _so_emoji(valor: str) -> bool:
    """True quando nao ha letra, digito nem pontuacao: so simbolo/emoji."""
    for char in valor:
        if char.isspace():
            continue
        if unicodedata.category(char)[0] in {"L", "N", "P"}:
            return False
    return bool(valor.strip())


def _um_emoji(valor: str) -> bool:
    """Um emoji so — `😄`, `❤️`, `👨‍💻`, `👍🏽` e bandeira passam; `😂😂` nao."""
    if "\u200d" in valor:
        # Sequencia ZWJ (👨‍💻, ❤️‍🔥, familia 👨‍👩‍👧): as partes coladas por
        # ZWJ sao UM emoji na tela, nao varios.
        partes = [parte for parte in valor.split("\u200d") if parte.strip()]
        if not partes or len(partes) > 4:
            return False
        return all(len(_bases(parte)) == 1 for parte in partes)
    bases = _bases(valor)
    if len(bases) == 1:
        return True
    # Bandeira: dois indicadores regionais (🇧🇷).
    return len(bases) == 2 and all(0x1F1E6 <= ord(char) <= 0x1F1FF for char in bases)


def reagir(arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Entrega o emoji ao canal; sem canal, diz que nao da para reagir."""
    watch = getattr(ctx, "reaction_watch", None)
    if not callable(watch):
        return ToolResult.failure(
            "este canal nao tem mensagem para reagir (so o Telegram e o web reagem)"
        )
    emoji = str(arguments.get("emoji") or "").strip()
    if not emoji:
        return ToolResult.failure(
            "emoji vazio: mande o emoji que traduz a reacao (ex.: 🔥), ou "
            "string vazia em `remover=true` para tirar a reacao"
        )
    if len(emoji) > _MAX_REACTION:
        return ToolResult.failure(
            f"reacao longa demais ({len(emoji)} caracteres): mande um emoji so"
        )
    if not _so_emoji(emoji):
        return ToolResult.failure(
            f"reacao invalida: {emoji!r} tem texto; mande so o emoji"
        )
    if not _um_emoji(emoji):
        return ToolResult.failure(
            f"reacao {emoji!r} tem mais de um emoji: mande um so"
        )
    try:
        watch(emoji)
    except Exception as exc:  # o canal ja reclamou; nao derruba o turno
        return ToolResult.failure(f"nao consegui reagir: {exc}")
    return ToolResult.success(f"reagi com {emoji}")


REACTION_TOOLS: tuple[dict[str, Any], ...] = (
    dict(
        name="reagir",
        description=(
            "Reage a mensagem que a pessoa acabou de mandar, com um emoji. "
            "Use por conta própria, quando fizer sentido: algo que te deu "
            "risada (😂 🤣), notícia boa (🎉 🔥), carinho (🥰 ❤️), espanto "
            "(🤯 😱), cansaço (😴 🥱), aprovação (👏 💯 🫡), crítica de "
            "brincadeira (🤨 🗿) — o emoji é seu. NÃO reaja em toda mensagem: "
            "a graça é ser raro e pertinente; conversa técnica, corrida ou "
            "triste pede só a resposta. Reagir não substitui responder: "
            "responda normalmente e, quando quiser, use a reação para marcar o "
            "tom — ou reaja sozinha quando a mensagem não pede resposta."
        ),
        parameters=schema(
            {
                "emoji": string(
                    "O emoji da reação, sozinho (ex.: 🔥, 😂, 🥰, 🤯, 👏). "
                    "Qualquer emoji vale; use `remover=true` para tirar."
                ),
            },
            ["emoji"],
        ),
        handler=reagir,
        requires_approval=False,
    ),
)


def build_reaction_tools() -> tuple[Tool, ...]:
    return tuple(Tool(**spec) for spec in REACTION_TOOLS)


__all__ = [
    "ALLOWED_REACTIONS",
    "REACTION_TOOLS",
    "build_reaction_tools",
    "reagir",
]
