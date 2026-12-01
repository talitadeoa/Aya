"""Normalizacao de texto compartilhada (sem acento, sem hashtag).

Estas funcoes nasceram na composicao do briefing, mas o nucleo tambem precisa
delas: a ferramenta de planilhas compara nomes de aba pelo texto normalizado e
a proatividade decide se uma nota da Agenda tem texto util. Ficam aqui para o
nucleo nao depender de ``gaia_personal``.
"""

from __future__ import annotations

import re
import unicodedata

# Mesma regra da Agenda: hashtag no texto, sem confundir fragmento de URL.
_TAG = re.compile(r"(?<![\w/\\=&?%#-])#[\w][\w-]*", re.UNICODE)


def normalize(text: object) -> str:
    value = unicodedata.normalize("NFKD", str(text or ""))
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    return " ".join(value.casefold().split())


def strip_tags(text: object) -> str:
    """Texto da tarefa sem hashtags, para avisos e listas da Gaia."""
    value = _TAG.sub("", str(text or ""))
    value = re.sub(r"[ \t]{2,}", " ", value)
    value = re.sub(r"\s+([,.;:!?])", r"\1", value)
    value = re.sub(r"^[,.;:!?]+\s*", "", value)
    return value.strip()


def has_text(note: dict) -> bool:
    """Nota com texto util. A Agenda deixa sobras em branco no banco."""
    return bool(strip_tags(note.get("text")))
