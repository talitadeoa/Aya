"""Cliente MCP (Model Context Protocol) do nucleo: stdio, sem dependencia.

A Aya fala com servidores MCP locais por stdio e transforma as tools que eles
anunciam em ferramentas do agente. Qualquer servidor serve: o nucleo nao
conhece dominio nenhum, so o protocolo.

Por que um cliente proprio em vez do SDK: o nucleo evita dependencia nova, e o
transporte que serve (JSON-RPC 2.0 sobre stdio, com linha por mensagem) cabe em
~300 linhas legiveis. O processo filho e do dono do servidor (node, uvx, npx),
nunca um shell: `command`, `args` e `env` sao executados direto.

Layout:

* ``config.py``  — `McpServerConfig` e `McpConfig` (secao `[mcp]` do TOML)
* ``client.py``  — `McpClient`: handshake, `tools/list`, `tools/call`
* ``session.py`` — `McpSession`: servidores vivos do processo, aberto/fechado
  pelo dono do `ToolContext`
* ``tools.py``   — ponte `Tool` do agente -> `tools/call` do servidor

Atencao ao import: este `__init__` NAO reexporta `session`/`tools`. `config`
importa daqui (`Config` precisa de `McpConfig`), e `tools.py` importa
`aya.agent`, que importa `aya.config` — reexportar fecharia o ciclo.
"""

from aya.mcp.config import McpConfig, McpServerConfig

__all__ = ["McpConfig", "McpServerConfig"]
