"""Ponte entre as tools de um servidor MCP e as ferramentas do agente.

Cada tool anunciada por `tools/list` vira uma `Tool` da Aya com nome prefixado
pelo servidor (`exemplo_listar`, `notas_resumo`). Prefixo existe por motivo
pratico: dois servidores podem anunciar uma tool com o mesmo nome e o ToolSet e
um dicionario por nome — colisao silenciosa perderia uma delas.

Permissao: `readOnlyHint = true` no schema (a convencao MCP) dispensa
aprovacao; todo o resto exige, porque a chamada tem efeito fora da conversa.
Sem hint, exige — o padrao seguro.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from aya.agent.tools.base import Tool, ToolContext, ToolResult
from aya.mcp.client import McpError
from aya.mcp.config import McpServerConfig
from aya.mcp.session import McpSession

# Teto do texto devolvido ao modelo por chamada. Servidores costumam responder
# JSON indentado (uma lista de 200 registros passa de 40 KB): sem corte o
# historico do turno vira lixo. O corte e anunciado, nunca silencioso.
MAX_CHARS = 12000


def _descricao(servidor: str, bruto: dict[str, Any]) -> str:
    texto = str(bruto.get("description") or "").strip()
    if not texto:
        titulo = str(bruto.get("title") or bruto.get("name") or "").strip()
        texto = titulo or "ferramenta do servidor MCP"
    return f"[mcp {servidor}] {texto}"


def _schema(bruto: dict[str, Any]) -> dict[str, Any]:
    """`inputSchema` da tool, com o formato que o provedor espera."""
    schema = bruto.get("inputSchema") or bruto.get("input_schema")
    if not isinstance(schema, dict) or not schema:
        return {"type": "object", "properties": {}}
    dados = dict(schema)
    dados.setdefault("type", "object")
    dados.setdefault("properties", {})
    return dados


def _somente_leitura(bruto: dict[str, Any], servidor: McpServerConfig) -> bool:
    """Dispensa aprovacao: `readOnlyHint` da tool ou `read_only` do servidor."""
    if servidor.read_only:
        return True
    anotacoes = bruto.get("annotations")
    return isinstance(anotacoes, dict) and anotacoes.get("readOnlyHint") is True


def _cortar(texto: str) -> str:
    if len(texto) <= MAX_CHARS:
        return texto
    return f"{texto[:MAX_CHARS]}\n\n[truncado em {MAX_CHARS} caracteres]"


def _handler(sessao: McpSession, servidor: str, ferramenta: str) -> Callable:
    def executar(argumentos: dict[str, Any], ctx: ToolContext) -> ToolResult:
        # O servidor pode ter morrido depois do ToolSet montado: falha aqui e
        # erro de ferramenta (o modelo ve e contorna), nao excecao do turno.
        try:
            texto, erro = sessao.call(servidor, ferramenta, dict(argumentos or {}))
        except McpError as exc:
            return ToolResult.failure(str(exc))
        corpo = _cortar(texto)
        if erro:
            return ToolResult.failure(corpo)
        return ToolResult.success(corpo)

    return executar


def build_mcp_tools(ctx: ToolContext) -> tuple[Tool, ...]:
    """Ferramentas de todos os servidores MCP ativos.

    Recebe o `ToolContext` ja com `ctx.mcp` (um `McpSession` aberto) — quem
    abre e fecha e o dono do contexto, nao este modulo.
    """
    sessao = getattr(ctx, "mcp", None)
    if not isinstance(sessao, McpSession):
        return ()
    construidas: list[Tool] = []
    for servidor in sessao.servidores():
        prefixo = _prefixo(servidor)
        for bruto in sessao.tools_of(servidor.name):
            nome_mcp = str(bruto.get("name") or "").strip()
            if not nome_mcp:
                continue
            construidas.append(
                Tool(
                    name=f"{prefixo}{_slug(nome_mcp)}",
                    description=_descricao(servidor.name, bruto),
                    parameters=_schema(bruto),
                    handler=_handler(sessao, servidor.name, nome_mcp),
                    requires_approval=not _somente_leitura(bruto, servidor),
                )
            )
    return tuple(construidas)


def _prefixo(servidor: McpServerConfig) -> str:
    """Prefixo do nome, sem ponto nem hifen (nome de ferramenta e `[A-Za-z0-9_]`)."""
    return _slug(servidor.tool_prefix()) + "_"


def _slug(valor: str) -> str:
    """Troca o que nao e letra/digito/`_` por `_` (regra dos provedores)."""
    texto = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in str(valor))
    return texto.strip("_")


__all__ = ["MAX_CHARS", "build_mcp_tools"]
