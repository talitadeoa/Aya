"""Ferramentas de skill: a Aya guarda um procedimento e o reaproveita.

Tres ferramentas, todas de texto (nenhuma executa codigo):

* ``criar_skill``: grava no disco o procedimento que a pessoa pediu para
  guardar. ``requires_approval=True`` porque muda o que a Aya faz sozinha nos
  turnos seguintes (a skill entra no catalogo do prompt). A resposta ja vem
  com a skill renderizada para o modelo apresentar na conversa.
* ``ler_skill``: devolve o procedimento completo de uma skill (o prompt so
  carrega nome + descricao + quando usar).
* ``listar_skills``: catalogo, para quando a pessoa pergunta "o que voce sabe
  fazer?" ou a Aya precisa escolher uma skill.

So existem quando ``[skills] enabled`` (``ToolContext.skills``): sem a secao
ligada, nada aparece no catalogo de ferramentas.
"""

from __future__ import annotations

from typing import Any

from aya.agent.tools.base import (
    Tool,
    ToolContext,
    ToolResult,
    boolean,
    schema,
    string,
)
from aya.skills.store import SkillError, SkillExists, SkillStore, presentation


def _store(ctx: ToolContext) -> SkillStore | None:
    store = getattr(ctx, "skills", None)
    return store if isinstance(store, SkillStore) else None


def _tags(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [part.strip() for part in raw.replace(",", " ").split() if part.strip()]
    if isinstance(raw, (list, tuple)):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


def criar_skill(arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
    """Grava a skill e devolve o texto pronto para apresentar."""
    store = _store(ctx)
    if store is None:
        return ToolResult.failure(
            "skills desligadas ([skills] enabled = false): nao da para guardar"
        )
    name = str(arguments.get("nome") or "").strip()
    body = str(arguments.get("procedimento") or "").strip()
    if not name:
        return ToolResult.failure("nome vazio: diga como a skill deve se chamar")
    if not body:
        return ToolResult.failure(
            "procedimento vazio: descreva o passo a passo, do jeito que deve "
            "ser repetido na proxima vez"
        )
    try:
        skill = store.save(
            name=name,
            body=body,
            description=str(arguments.get("descricao") or ""),
            when=str(arguments.get("quando") or ""),
            tags=_tags(arguments.get("tags")),
            overwrite=bool(arguments.get("overwrite") or False),
        )
    except SkillExists as exc:
        return ToolResult.failure(
            f"{exc}. Leia a skill atual com `ler_skill` e, se a pessoa quiser "
            "substituir, chame de novo com overwrite=true."
        )
    except SkillError as exc:
        return ToolResult.failure(str(exc))
    return ToolResult.success(presentation(skill))


def ler_skill(arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = _store(ctx)
    if store is None:
        return ToolResult.failure("skills desligadas ([skills] enabled = false)")
    name = str(arguments.get("nome") or "").strip()
    if not name:
        return ToolResult.failure("nome vazio: diga qual skill ler")
    try:
        skill = store.get(name)
    except SkillError as exc:
        return ToolResult.failure(str(exc))
    return ToolResult.success(
        f"Skill **{skill.name}** (`{skill.slug}`)\n\n{skill.render()}"
    )


def listar_skills(arguments: dict[str, Any], ctx: ToolContext) -> ToolResult:
    store = _store(ctx)
    if store is None:
        return ToolResult.failure("skills desligadas ([skills] enabled = false)")
    itens = store.summaries(limit=0)
    if not itens:
        return ToolResult.success(
            "nenhuma skill aprendida ainda. Quando alguem pedir para guardar um "
            "procedimento, use `criar_skill`."
        )
    linhas = [item.catalog_line() for item in itens]
    return ToolResult.success(
        f"{len(itens)} skill(s) aprendida(s):\n" + "\n".join(linhas)
    )


SKILL_TOOLS: tuple[dict[str, Any], ...] = (
    dict(
        name="criar_skill",
        description=(
            "Guarda um procedimento como skill reaproveitavel. Use quando a "
            "pessoa pedir 'guarde isso como skill', 'transforma isso em skill', "
            "'aprende esse jeito de fazer' ou depois de resolver junto uma "
            "tarefa repetivel. Escreva o procedimento passo a passo, com nomes "
            "de arquivo, comandos e decisoes que importam (o que evitar "
            "tambem), de forma que outra sessao consiga repetir sem o contexto "
            "desta conversa. Nome curto e descritivo; `descricao` e uma frase "
            "(vira a linha do catalogo); `quando` diz em que pedido a skill se "
            "aplica. Chamar de novo com o mesmo nome nao sobrescreve: use "
            "overwrite=true depois de ler a skill atual."
        ),
        parameters=schema(
            {
                "nome": string("Nome curto da skill (ex.: 'compilar CV em PDF')"),
                "descricao": string(
                    "Uma frase sobre o que a skill resolve (entra no catalogo)"
                ),
                "procedimento": string(
                    "O passo a passo completo em Markdown: contexto, comandos, "
                    "ordem, verificacao e armadilhas"
                ),
                "quando": string(
                    "Em que pedido/situacao usar esta skill (gatilhos concretos)"
                ),
                "tags": string("Tags opcionais separadas por virgula"),
                "overwrite": boolean(
                    "true para substituir uma skill existente com o mesmo nome"
                ),
            },
            ["nome", "procedimento"],
        ),
        handler=criar_skill,
        requires_approval=True,
    ),
    dict(
        name="ler_skill",
        description=(
            "Le o procedimento completo de uma skill aprendida. Antes de repetir "
            "algo que ja foi ensinado (ou quando o catalogo do prompt cita uma "
            "skill que combina com o pedido), leia a skill em vez de improvisar."
        ),
        parameters=schema(
            {"nome": string("Nome ou slug da skill (ver `listar_skills`)")},
            ["nome"],
        ),
        handler=ler_skill,
        requires_approval=False,
    ),
    dict(
        name="listar_skills",
        description=(
            "Lista as skills aprendidas (nome, descricao e quando usar). Use "
            "quando a pessoa perguntar o que a Aya sabe fazer ou quando precisar "
            "escolher uma skill para o pedido atual."
        ),
        parameters=schema({}),
        handler=listar_skills,
        requires_approval=False,
    ),
)


def build_skill_tools() -> tuple[Tool, ...]:
    return tuple(Tool(**spec) for spec in SKILL_TOOLS)


__all__ = [
    "SKILL_TOOLS",
    "build_skill_tools",
    "criar_skill",
    "ler_skill",
    "listar_skills",
]
