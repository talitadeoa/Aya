"""Papeis do agente: o nucleo se adapta pelo que esta configurado.

O repo publico nao sabe quem voce e nem o que voce usa. Em vez de embutir
personas academicas/profissionais (que sao de uma pessoa), o nucleo descreve
no prompt **o que existe nesta instalacao** — derivado de:

* um conjunto pequeno de papeis que o proprio nucleo reconhece
  (``CORE_ROLES``: segundo cerebro, codigo/terminal, voz, Telegram);
* as secoes do perfil (``Config.extras``) declaradas pela pessoa;
* as personas que ela escreveu em ``[interface].personas``.

O agente entao responde como quem tem essas ferramentas, sem que o codigo
carregue a rotina de ninguem. Config vazia => bloco vazio (prompt identico ao
de uma instalacao crua).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

# Registro de papeis do nucleo: secao/path do config -> frase de capacidade.
# O perfil acrescenta os dele por ``Capability.roles`` sem tocar aqui.
CORE_ROLES: dict[str, str] = {
    "agent.tools": "ler, escrever e executar comandos no projeto",
    "secondbrain.path": "memoria em notas Markdown com busca",
    "audio.continuous": "conversa por voz (ouvir e falar)",
    "telegram.enabled": "conversa pelo Telegram",
    "mcp.enabled": "ferramentas de servidores MCP (Agenda, estudos, o que mais estiver ligado)",
}

# Secoes de topo que o perfil declara e que ja indicam uma area de trabalho.
# O texto e gerado a partir do NOME da secao, sem vocabulario embutido.
SECTION_LABEL = "area `{section}` configurada"


def _get(cfg: Any, dotted: str) -> Any:
    """Valor do caminho: campo do modelo ou secao do perfil (``Config.extras``).

    Papeis de dominio (`agenda.enabled`, `career.enabled`) apontam para secoes
    que sairam do nucleo no Passo B: elas chegam do perfil, no dicionario cru.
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


def _verdadeiro(valor: Any) -> bool:
    if isinstance(valor, bool):
        return valor
    if isinstance(valor, str):
        return bool(valor.strip())
    if isinstance(valor, (list, dict, tuple, set)):
        return bool(valor)
    return valor is not None


def roles(cfg: Any) -> dict[str, str]:
    """Papeis ativos: os do nucleo (pelo config) + os declarados pelo perfil."""
    from aya import capabilities

    ativos: dict[str, str] = {}
    for caminho, frase in {**CORE_ROLES, **capabilities.roles(cfg)}.items():
        if _verdadeiro(_get(cfg, caminho)):
            ativos[caminho] = frase
    return ativos


def adaptive_section(cfg: Any) -> str:
    """Bloco curto do prompt descrevendo o que esta instalado (=adapta o tom).

    Vai no prefixo estavel: o conjunto de areas muda raramente, entao o cache
    do provedor continua valendo entre turnos.
    """
    frases = list(roles(cfg).values())
    extras = sorted(getattr(cfg, "extras", {}) or {})
    if extras:
        frases.extend(SECTION_LABEL.format(section=secao) for secao in extras)
    personas = list(getattr(getattr(cfg, "interface", None), "personas", []) or [])
    nomes = [
        str(item.get("name") or item.get("key") or "").strip()
        for item in personas
        if isinstance(item, dict)
    ]
    nomes = [nome for nome in nomes if nome]
    if nomes:
        frases.append("modos disponiveis: " + ", ".join(nomes))
    if not frases:
        return ""
    return "[O que esta instalado nesta Aya]\n" + "\n".join(f"- {frase}" for frase in frases)


def role_keys(cfg: Any) -> Iterable[str]:
    """Somente as chaves ativas (painel/testes)."""
    return roles(cfg).keys()


__all__ = ["CORE_ROLES", "SECTION_LABEL", "adaptive_section", "role_keys", "roles"]
