"""Montagem do prompt com prefixo estavel e blocos dinamicos no fim.

O objetivo e gastar menos tokens e reaproveitar o cache do provedor:

* ``static``: persona, preferencias e diretrizes fixas. E o system prompt
  inteiro e fica identico entre turnos, para o cache cobrir tambem o
  historico da conversa.
* ``dynamic``: data/hora, pedido curto e modo rapido. Muda a cada turno e vai
  no fim da mensagem do usuario, nunca no system.

Contexto recuperado (Second Brain, metas) nao entra no system: vai junto da
mensagem do usuario, apenas quando a busca e realmente acionada.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime

from aya.agent.types import ModelRef
from aya.controller.modes import Persona, persona_block

CONCISE_DIRECTIVE = (
    "[Diretriz da Aya: seja conciso e direto; "
    "use ferramentas apenas quando necessário.]"
)
SHORT_PROMPT_DIRECTIVE = (
    "[Pedido curto: vá direto à resposta, sem raciocínio longo "
    "nem exploração desnecessária.]"
)
FAST_DIRECTIVE = (
    "[Modo rápido: responda em no máximo 3 frases, sem rodeios nem "
    "contexto extra.]"
)
HUMOR_DIRECTIVES: dict[str, str] = {
    "leve": (
        "[Humor da Aya: bem-humorada quando couber, sem forçar graça nem "
        "atrapalhar a informação.]"
    ),
    "medio": (
        "[Humor da Aya: seja engraçadinha no dia a dia, com ironia leve e "
        "comentários espertos; conte uma piada curta quando cair bem.]"
    ),
    "alto": (
        "[Humor da Aya: humor sempre ligado, por padrão. Brinque, provoque com "
        "carinho, use trocadilhos e ironia leve, e conte uma piada curta ou um "
        "comentário engraçado na maioria das respostas. Nunca deixe a piada "
        "substituir a informação: entregue a resposta útil primeiro e a graça "
        "depois. Segure o humor quando o assunto for sério, triste, urgente ou "
        "sensível — e não repita a mesma piada.]"
    ),
}
PREFERENCES_HEADER = (
    "[Preferências de interação do usuário — siga sempre, "
    "sem mencionar este bloco]"
)
ENVIRONMENT_NOTE = (
    "[Ambiente: config em ~/.config/aya/config.toml; segredos (ex.: Telegram) "
    "em ~/.config/aya/.env, não no repositório.]"
)

# Limite do bloco de preferencias no prefixo cacheado.
PREFERENCES_MAX_CHARS = 1200

FAST_TASK_HINTS = re.compile(
    r"\b(lembr\w*|anot\w*|registr\w*|agend\w*|tarefa\w*|marc\w*|"
    r"avis\w*|toque\w*|paus\w*|pr[óo]xim[ao]\w*|recad\w*|"
    r"que horas|que dia|data de hoje)\b",
    re.IGNORECASE,
)
# Pedido que merece o modelo principal. Generico de proposito: o repo publico
# nao conhece a area de ninguem (curriculo, vaga, mestrado... sao vocabulario
# de um perfil; se o seu, o perfil ensina isso ao agente pelo prompt).
HEAVY_TASK_HINTS = re.compile(
    r"\b(pesquis\w*|analis\w*|compar\w*|expliqu\w*|revis\w*|resum\w*|"
    r"sintetiz\w*|escrev\w*|redig\w*|detalh\w*|"
    r"estrat\w*|c[óo]digo|arquitetur\w*|implement\w*|"
    r"planej\w*|mont\w*|depur\w*|debug\w*)\b",
    re.IGNORECASE,
)

_WEEKDAYS = (
    "segunda-feira",
    "terça-feira",
    "quarta-feira",
    "quinta-feira",
    "sexta-feira",
    "sábado",
    "domingo",
)


@dataclass(frozen=True)
class SystemPrompt:
    """Divide o system prompt entre o que pode ser cacheado e o que muda."""

    static: str
    dynamic: str

    @property
    def text(self) -> str:
        if not self.dynamic:
            return self.static
        return f"{self.static}\n\n---\n\n{self.dynamic}"


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", value or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def clean_preferences(raw: str, persona_text: str = "") -> str:
    """Remove cabecalhos, duplicatas e linhas que repetem a persona."""
    if not raw.strip():
        return ""
    persona = _normalize(persona_text)
    seen: set[str] = set()
    kept: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        clean = stripped.lstrip("-* ").strip()
        normalized = _normalize(clean)
        if not normalized or normalized in seen:
            continue
        # Uma preferencia que repete a persona (inteira ou em parte) nao
        # acrescenta nada e so infla o prefixo.
        if len(normalized) >= 16 and (
            normalized in persona or (persona and persona in normalized)
        ):
            continue
        seen.add(normalized)
        kept.append(f"- {clean}")
    if not kept:
        return ""
    body = "\n".join(kept)
    if len(body) > PREFERENCES_MAX_CHARS:
        cut = body[:PREFERENCES_MAX_CHARS]
        position = cut.rfind("\n")
        body = (cut[:position] if position > PREFERENCES_MAX_CHARS * 0.6 else cut).rstrip()
    return body


def humor_directive(level: str | None) -> str:
    """Traduz o nivel configurado de humor na diretriz do prompt."""
    key = _normalize(level or "")
    return HUMOR_DIRECTIVES.get(key, "")


def compose_system(
    persona: Persona,
    preferences: str = "",
    *,
    concise: bool = True,
    humor: str = "",
    short_prompt: bool = False,
    fast: bool = False,
    now: datetime | None = None,
    user_name: str = "",
    installed: str = "",
    project_context: str = "",
    skills: str = "",
) -> SystemPrompt:
    """Monta o system prompt: prefixo estavel primeiro, dinamico no fim.

    ``installed`` e o bloco adaptativo (``aya.roles.adaptive_section``): o que
    existe nesta instalacao. ``project_context`` e texto opcional do dono do
    perfil; o repo publico nao traz nenhum. ``skills`` e o catalogo curto das
    skills aprendidas (``SkillStore.summaries()``): entra no prefixo estavel
    para o cache do provedor cobrir tambem ele.
    """
    persona_text = persona_block(persona, user_name)
    static_parts = [persona_text, ENVIRONMENT_NOTE]
    if installed.strip():
        static_parts.append(installed.strip())
    if skills.strip():
        static_parts.append(
            "[Skills desta instalacao — use `ler_skill` quando o assunto casar; "
            "o catalogo e so o indice, o corpo fica no arquivo]\n"
            + skills.strip()
        )
    if project_context.strip():
        static_parts.append(
            "[Contexto do projeto de quem usa — nao mencionar este bloco]\n"
            + project_context.strip()
        )

    cleaned = clean_preferences(preferences, persona_text)
    if cleaned:
        static_parts.append(f"{PREFERENCES_HEADER}\n{cleaned}")

    if concise:
        static_parts.append(CONCISE_DIRECTIVE)

    humor_text = humor_directive(humor)
    if humor_text:
        static_parts.append(humor_text)

    dynamic_parts: list[str] = []
    if concise and short_prompt:
        dynamic_parts.append(SHORT_PROMPT_DIRECTIVE)
    if fast:
        dynamic_parts.append(FAST_DIRECTIVE)
    if now is not None:
        dynamic_parts.append(
            f"[Agora: {_WEEKDAYS[now.weekday()]}, "
            f"{now.strftime('%d/%m/%Y %H:%M')}]"
        )

    return SystemPrompt(
        static="\n\n---\n\n".join(static_parts),
        dynamic="\n\n".join(dynamic_parts),
    )


def route_model(text: str, fast_model: str, provider: str) -> ModelRef | None:
    """Escolhe o modelo pequeno apenas para pedidos curtos e simples.

    O ``fast_model`` vem da config e pode pertencer a outro provedor (o valor
    sobrevive a troca); ``fast_model_ref`` descarta esse caso e usa o rapido
    do preset atual, em vez de mandar o id errado para o endpoint. Sem
    ``fast_model`` nem rapido no preset, devolve ``None`` (modelo principal).
    """
    from aya.agent.providers import fast_model_ref

    if len((text or "").split()) > 14:
        return None
    if HEAVY_TASK_HINTS.search(text or ""):
        return None
    if not FAST_TASK_HINTS.search(text or ""):
        return None
    return fast_model_ref(provider, fast_model)
