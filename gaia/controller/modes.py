"""Modos (personas) da Gaia.

Cada modo injeta uma diretriz de comportamento no prompt enviado ao agente,
sem alterar a infraestrutura. O modo ativo e persistido em `MemoryStore.meta`.

O nucleo define **so** o modo ``assistente``, generico. Personas de um perfil
(academica, profissional, investidora...) entram pelo pacote de perfil via
``Capability.personas`` (ver ``gaia/capabilities.py``) e aparecem em
``all_personas()``. O nome de quem usa entra por
``persona_block(persona, user_name=...)``, lido de ``interface.user_name``
(ver ``gaia/identity.py``).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from gaia.identity import DEFAULT_USER_NAME


@dataclass(frozen=True)
class Persona:
    key: str
    name: str
    summary: str
    directive: str


PERSONAS: dict[str, Persona] = {
    "assistente": Persona(
        key="assistente",
        name="Assistente",
        summary="conversa, organizacao e prioridades",
        directive=(
            "Você é a Assistente. Ajude a organizar rotinas, compromissos, "
            "lembretes e prioridades. Use as ferramentas do agente quando a "
            "pessoa pedir algo concreto e confirme antes de mudanças "
            "destrutivas. Converse de forma informal, acolhedora, carinhosa, "
            "espontânea e íntima, sem formalidade excessiva e sem soar "
            "professoral. Escute, faça perguntas genuínas, ofereça companhia e "
            "evite transformar tudo em tarefa. Respeite limites e não pressione "
            "por assuntos sensíveis."
        ),
    ),
}

DEFAULT_MODE = "assistente"

# Sinonimos falados do nucleo. As personas extras do perfil trazem os seus em
# ``Capability.aliases`` (ver ``gaia/capabilities.py``).
ALIASES = {
    "assistente": "assistente",
    "conversa": "assistente",
    "conversar": "assistente",
    "informal": "assistente",
}

_MODE_WORD = r"(?P<mode>[a-zA-ZÀ-ÿ]+)"

_MODE_SWITCH_PATTERNS = [
    re.compile(
        r"^(?:gaia[,\s]+)?(?:muda|mude|troca|troque|ativa|ative|entra|entre|"
        r"vai|volta|quero|vamos|bora)\s+(?:para\s+|pro\s+|no\s+)?(?:o\s+)?modo\s+"
        + _MODE_WORD
        + r"\s*[.!?]?\s*$",
        re.IGNORECASE,
    ),
    re.compile(r"^(?:gaia[,\s]+)?modo\s+" + _MODE_WORD + r"\s*[.!?]?\s*$", re.IGNORECASE),
    re.compile(
        r"^(?:gaia[,\s]+)?(?:vira|vire|assume|assuma)\s+(?:a\s+)?"
        r"(?:parceira\s+(?:de\s+)?)?" + _MODE_WORD + r"\s*[.!?]?\s*$",
        re.IGNORECASE,
    ),
]


def normalize_mode_key(value: str) -> str:
    text = unicodedata.normalize("NFKD", value.strip().lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def _da_config(cfg: object | None) -> list[Persona]:
    """Personas escritas em ``[interface].personas`` (vazio = nenhuma)."""
    interface = getattr(cfg, "interface", None)
    itens = list(getattr(interface, "personas", None) or [])
    personas: list[Persona] = []
    for item in itens:
        if not isinstance(item, dict):
            continue
        chave = normalize_mode_key(str(item.get("key") or item.get("name") or ""))
        if not chave:
            continue
        personas.append(
            Persona(
                key=chave,
                name=str(item.get("name") or chave.title()),
                summary=str(item.get("summary") or ""),
                directive=str(item.get("directive") or ""),
            )
        )
    return personas


def config_aliases(cfg: object | None) -> dict[str, str]:
    """Sinonimos falados de ``[interface].persona_aliases``."""
    interface = getattr(cfg, "interface", None)
    mapa: dict[str, str] = {}
    for item in list(getattr(interface, "persona_aliases", None) or []):
        if not isinstance(item, dict):
            continue
        alias = normalize_mode_key(str(item.get("alias") or ""))
        chave = normalize_mode_key(str(item.get("key") or ""))
        if alias and chave:
            mapa[alias] = chave
    return mapa


def all_personas(cfg: object | None = None) -> dict[str, Persona]:
    """Personas do nucleo + as da config + as do pacote de perfil, por chave."""
    from gaia import capabilities

    todas = dict(PERSONAS)
    extras = list(_da_config(cfg)) + list(capabilities.personas())
    for persona in extras:
        chave = normalize_mode_key(getattr(persona, "key", "") or "")
        if chave:
            todas[chave] = persona
    return todas


def get_persona(key: str | None, cfg: object | None = None) -> Persona | None:
    if not key:
        return None
    from gaia import capabilities

    normalized = normalize_mode_key(key)
    aliases = dict(ALIASES)
    # O perfil nao herda os sinonimos do nucleo por acidente.
    aliases.update(capabilities.persona_aliases())
    aliases.update(config_aliases(cfg))
    normalized = aliases.get(normalized, normalized)
    return all_personas(cfg).get(normalized)


def parse_mode_switch(text: str, cfg: object | None = None) -> str | None:
    """Reconhece pedidos falados como 'muda para o modo trabalhadora'."""
    if not text:
        return None
    cleaned = " ".join(text.strip().split())
    for pattern in _MODE_SWITCH_PATTERNS:
        match = pattern.match(cleaned)
        if not match:
            continue
        persona = get_persona(match.group("mode"), cfg)
        if persona:
            return persona.key
    return None


def resolve_mode(key: str | None, cfg: object | None = None) -> Persona:
    return get_persona(key, cfg) or all_personas(cfg)[DEFAULT_MODE]


def persona_block(persona: Persona, user_name: str = "") -> str:
    """Bloco do modo ativo. O nome de quem usa vem da config, nunca do repo."""
    nome = (user_name or "").strip() or DEFAULT_USER_NAME
    return (
        f"[Modo ativo da Gaia: {persona.name}]\n"
        f"{persona.directive}\n"
        f"Quem fala com você se chama {nome}. "
        "Trate a pessoa por 'você' e responda em português do Brasil."
    )
