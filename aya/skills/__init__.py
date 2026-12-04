"""Skills aprendidas na conversa: playbooks em Markdown que entram no prompt.

Uma skill aqui e *conteudo*, nao codigo: a pessoa pede "guarde isso como skill"
e a Aya salva o procedimento num `.md` (``store.SkillStore``). No turno
seguinte o catalogo curto (nome + descricao + quando usar) ja esta no system
prompt, e o procedimento completo sai de ``ler_skill`` quando o pedido combina.

Isto nao se confunde com ``aya/control/skills.py``: la sao descritores do que
o codigo ja faz (para o painel); aqui e o que a pessoa ensinou. A distincao esta
no nome do modulo e no caminho (``<AYA_DATA_DIR>/skills``).
"""

from aya.skills.store import (
    CATALOG_MAX,
    Skill,
    SkillError,
    SkillExists,
    SkillNotFound,
    SkillStore,
    SkillSummary,
    presentation,
    slugify,
)

__all__ = [
    "CATALOG_MAX",
    "Skill",
    "SkillError",
    "SkillExists",
    "SkillNotFound",
    "SkillStore",
    "SkillSummary",
    "presentation",
    "slugify",
]
