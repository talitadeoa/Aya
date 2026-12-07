"""Ferramentas padrao do agente."""

from __future__ import annotations

from pathlib import Path

from aya import capabilities
from aya.agent.tools.audiobook import build_audiobook_tools
from aya.agent.tools.automations import build_automation_tools
from aya.agent.tools.base import Tool, ToolContext, ToolResult, ToolSet
from aya.agent.tools.filesystem import (
    EDIT_TOOL,
    GLOB_TOOL,
    GREP_TOOL,
    LIST_TOOL,
    READ_TOOL,
    WRITE_TOOL,
)
from aya.agent.tools.pendencias import build_pending_tools
from aya.agent.tools.pi import build_pi_tools
from aya.agent.tools.planilhas import build_planilha_tools
from aya.agent.tools.reacoes import build_reaction_tools
from aya.agent.tools.shell import BASH_TOOL
from aya.agent.tools.skills import build_skill_tools
from aya.mcp.tools import build_mcp_tools


def build_tools(ctx: ToolContext) -> ToolSet:
    tools = ToolSet()
    tools.add(
        Tool(**READ_TOOL),
        Tool(**WRITE_TOOL),
        Tool(**EDIT_TOOL),
        Tool(**LIST_TOOL),
        Tool(**GLOB_TOOL),
        Tool(**GREP_TOOL),
        Tool(**BASH_TOOL),
    )
    # Planilhas: so quando existe um SecondBrain (a ferramenta le de la).
    if str(ctx.secondbrain or "").strip() and Path(ctx.secondbrain).expanduser().is_dir():
        tools.add(*build_planilha_tools())
    # Audiobook: so com a secao configurada e ligada.
    if ctx.audiobook is not None and getattr(ctx.audiobook, "enabled", False):
        tools.add(*build_audiobook_tools())
    # Pi: harness de codigo externo, so quando ligado no config.
    if ctx.pi is not None and getattr(ctx.pi, "enabled", False):
        tools.add(*build_pi_tools())
    # Automacoes: so com config E banco, porque a ferramenta grava na tabela
    # `automations` (sem store ela nao teria onde criar nada).
    if ctx.cfg is not None and ctx.store is not None:
        tools.add(*build_automation_tools())
    # Pendencias/projetos: o nucleo so' tem o mecanismo. Sem perfil nao ha
    # colecao (`capabilities.pending_label()` vazio) e a ferramenta nao existe.
    label = capabilities.pending_label()
    if label:
        tools.add(*build_pending_tools(label))
    # Reacoes: so quando o canal sabe reagir (Telegram, com a mensagem em maos).
    if ctx.reaction_watch is not None:
        tools.add(*build_reaction_tools())
    # Skills aprendidas na conversa: so com o store da secao `[skills]` ligada.
    if ctx.skills is not None:
        tools.add(*build_skill_tools())
    # Servidores MCP do `[mcp]`: a sessao ja esta aberta pelo dono do contexto
    # (AgentClient); aqui so viram ferramentas. Sem servidor, nada aparece.
    if ctx.mcp is not None:
        tools.add(*build_mcp_tools(ctx))
    # Capacidades do perfil (repo privado): Agenda, estudos, X, e o que mais
    # ele declarar. Quem decide se a ferramenta aparece (credencial, secao
    # ligada) e o proprio perfil — o nucleo so agrega a lista. Sem perfil ela
    # e vazia e o nucleo continua generico.
    extras = capabilities.tools_for(ctx)
    if extras:
        tools.add(*extras)
    return tools


__all__ = ["Tool", "ToolContext", "ToolResult", "ToolSet", "build_tools"]
