"""Catalogo de skills: descritores estaticos + status derivado da config.

Nao existe "objeto skill executavel" aqui de proposito. A skill real e o codigo
que ja existe no nucleo (``controller/memory.py``, ``initiative.py``,
``agent/tools/``) ou no perfil, que instala os descritores dele por
``Capability.skills`` (``register``). Este modulo apenas os descreve no painel.

``enabled`` NAO e campo do descritor: e calculado em ``describe_skills`` a
partir do ``Config`` e das credenciais. Duas fontes de verdade para "esta
ativa?" foi exatamente o problema do incidente de 22/11.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from gaia.config import Config
from gaia.memory.store import MemoryStore


@dataclass(frozen=True)
class Skill:
    """Descritor de uma capacidade do agente."""

    id: str
    name: str
    description: str
    kind: str  # routine | tool_group
    # Caminhos de config que precisam ser verdadeiros: "career.enabled".
    requires: tuple[str, ...] = ()
    # Nomes de variavel de ambiente exigidos (segredo nunca e lido aqui).
    needs_env: tuple[str, ...] = ()
    # Ferramentas expostas ao modelo (kind=tool_group).
    provides: tuple[str, ...] = ()
    # Quando roda, em linguagem para a tela.
    schedule_hint: str = ""
    # Area do repo onde vive a implementacao (rastreabilidade).
    module: str = ""
    tags: tuple[str, ...] = field(default_factory=tuple)


SKILLS: tuple[Skill, ...] = (
    Skill(
        id="memory",
        name="Memoria consolidada",
        description=(
            "Consolida os turnos do dia numa nota do Second Brain, com resumo "
            "local ou pelo modelo."
        ),
        kind="routine",
        requires=("memory.enabled",),
        schedule_hint="diaria, no horario configurado",
        module="gaia/controller/memory.py, gaia/memory/consolidation.py",
        tags=("memoria",),
    ),
    Skill(
        id="dream",
        name="Sonho noturno",
        description=(
            "Cruza a memoria do dia com notas antigas e escreve uma nota de sonho "
            "na madrugada; avisa no dia seguinte."
        ),
        kind="routine",
        requires=("memory.enabled", "memory.dream_enabled"),
        schedule_hint="janela da madrugada (horario configuravel)",
        module="gaia/memory/dream.py",
        tags=("memoria",),
    ),
    Skill(
        id="initiative",
        name="Iniciativa proativa",
        description=(
            "Saudacao, lembretes, check-in de ociosidade e foco: o agente fala "
            "sem ser chamado, respeitando quiet hours e limites diarios."
        ),
        kind="routine",
        requires=("proactive.enabled",),
        schedule_hint="ciclo continuo (intervalo configurado)",
        module="gaia/controller/initiative.py",
        tags=("proatividade",),
    ),
    Skill(
        id="audiobook",
        name="Audiobook",
        description=(
            "Converte PDF/texto da pasta inbox em MP3 com capitulos, retomando "
            "trechos ja narrados apos uma queda."
        ),
        kind="tool_group",
        requires=("audiobook.enabled",),
        provides=("audiobook",),
        module="gaia/audiobook/",
        tags=("audio", "ferramentas"),
    ),
    Skill(
        id="automations",
        name="Automacoes criadas pelo chat",
        description=(
            "Cria automacao recorrente (lembrete, resumo da agenda, resumo de "
            "estudos) a partir de uma frase, com confianca medida por regras. "
            "O agendador executa pelo id `user:*` da tabela `automations`."
        ),
        kind="tool_group",
        # Sem estes gates a automacao nasce mas nunca executa: o handler checa
        # os mesmos caminhos em `_user_automation_*`.
        requires=("agent.tools",),
        provides=("criar_automacao",),
        module="gaia/controller/automation_builder.py, gaia/agent/tools/automations.py",
        tags=("automacao", "ferramentas"),
    ),
    Skill(
        id="planilhas",
        name="Planilhas",
        description="Le e escreve planilhas dentro do Second Brain.",
        kind="tool_group",
        requires=(),
        provides=("planilha_*",),
        module="gaia/agent/tools/planilhas.py",
        tags=("ferramentas",),
    ),
    Skill(
        id="tools",
        name="Ferramentas do sistema",
        description=(
            "Leitura, escrita, edicao, busca e shell. write/edit/bash exigem "
            "aprovacao, salvo auto_approve explicito."
        ),
        kind="tool_group",
        requires=("agent.tools",),
        provides=("read", "write", "edit", "list", "glob", "grep", "bash"),
        module="gaia/agent/tools/",
        tags=("sistema", "ferramentas"),
    ),
)


# Skills instaladas pelo perfil (``Capability.skills``). Fora da tupla acima:
# o painel lista as do nucleo e as do perfil, sem o repo publico conhecer
# Agenda, estudos, carteira ou vagas.
_EXTRA: list[Skill] = []


def register(*skills: Skill) -> None:
    """Instala skills do perfil (substitui pelo id)."""
    instaladas = {skill.id for skill in _EXTRA}
    for skill in skills:
        if skill.id in instaladas:
            _EXTRA[:] = [atual for atual in _EXTRA if atual.id != skill.id]
        _EXTRA.append(skill)


def clear_extra() -> None:
    _EXTRA.clear()


def all_skills() -> tuple[Skill, ...]:
    """Skills do nucleo + as do perfil (o painel mostra esta lista)."""
    return SKILLS + tuple(_EXTRA)


def find_skill(skill_id: str) -> Skill | None:
    for skill in all_skills():
        if skill.id == skill_id:
            return skill
    return None


def _get(cfg: Config, dotted: str) -> Any:
    """Valor de um caminho de config, modelo do nucleo ou secao do perfil.

    `career.enabled` procura primeiro no atributo do modelo e depois em
    ``Config.extras['career']['enabled']`` -- as secoes de dominio sairam do
    nucleo (Passo B), mas o painel continua declarando o caminho, nao o tipo.
    """
    partes = dotted.split(".")
    atual: Any = cfg
    for parte in partes:
        atual = getattr(atual, parte, None)
        if atual is None:
            break
    else:
        return atual
    extra: Any = getattr(cfg, "extras", {}) or {}
    for parte in partes:
        if not isinstance(extra, dict):
            return None
        extra = extra.get(parte)
        if extra is None:
            return None
    return extra


def _env_present(names: tuple[str, ...]) -> bool:
    import os

    return any(os.environ.get(name, "").strip() for name in names)


def skill_status(cfg: Config, skill: Skill) -> tuple[str, str]:
    """Devolve ``(status, motivo)``: active | disabled | error."""
    for caminho in skill.requires:
        valor = _get(cfg, caminho)
        if valor is False:
            return "disabled", f"{caminho} = false"
    if skill.needs_env and not _env_present(skill.needs_env):
        return "error", f"credencial ausente: {', '.join(skill.needs_env)}"
    # Rotinas que entregam no Telegram sem bot configurado nao funcionam, mas
    # estao ligadas: e erro de configuracao, nao desligamento.
    if skill.kind == "routine" and "notificacao" in skill.tags:
        if not cfg.telegram.enabled or not cfg.telegram.bot_token.strip():
            return "error", "telegram desligado ou sem bot_token"
    return "active", ""


def describe_skills(
    cfg: Config, store: MemoryStore | None = None
) -> list[dict[str, Any]]:
    """Catalogo pronto para o painel, com status e ultima execucao."""
    itens: list[dict[str, Any]] = []
    for skill in all_skills():
        status, motivo = skill_status(cfg, skill)
        ultima = None
        if store is not None and skill.kind == "routine":
            linha = store.last_run(skill.id)
            if linha is not None:
                ultima = {
                    "id": int(linha.get("id") or 0),
                    "status": str(linha.get("status") or ""),
                    "started_at": str(linha.get("started_at") or ""),
                    "duration_ms": int(linha.get("duration_ms") or 0),
                    "detail": str(linha.get("detail") or ""),
                    "error": str(linha.get("error") or ""),
                    "error_kind": str(linha.get("error_kind") or ""),
                }
        itens.append(
            {
                "id": skill.id,
                "name": skill.name,
                "description": skill.description,
                "kind": skill.kind,
                "status": status,
                "reason": motivo,
                "requires": list(skill.requires),
                "needs_env": list(skill.needs_env),
                "provides": list(skill.provides),
                "schedule_hint": skill.schedule_hint,
                "module": skill.module,
                "tags": list(skill.tags),
                "last_run": ultima,
            }
        )
    return itens
