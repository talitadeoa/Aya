"""MCP integrations: connect external tool servers to Aya.

Token-economy rules baked in here:
  - Connections are LAZY: nothing starts until the agent needs a server's tools.
  - Tool descriptions are truncated; only ALLOW-LISTED tools are exposed, so the
    model prompt carries a handful of tools instead of hundreds.
  - Results are truncated before entering the model context.
  - A server that fails to start is disabled and reported once (not retried on
    every turn).
  - Tools are namespaced `mcp__<server>__<tool>` so no collisions with built-ins.

Transports: stdio (command) and streamable HTTP (url). Config lives in the
`integrations` settings key; secrets (env/headers) go to the vault.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any

from ..models import new_id

log = logging.getLogger("aya.integrations")

RESULT_LIMIT = 6000
DESCRIPTION_LIMIT = 300

# One-click servers. Single source of truth for the Settings presets and for
# `add_mcp_server` (so Aya can connect any of them by name from chat/voice).
PRESETS: list[dict[str, Any]] = [
    {
        "name": "filesystem",
        "label": "Filesystem",
        "description": "Ler e editar arquivos de uma pasta escolhida",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "~"],
        "allow_tools": ["read_file", "write_file", "list_directory", "search_files"],
    },
    {
        "name": "github",
        "label": "GitHub",
        "description": "Issues, PRs e código dos seus repositórios",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-github"],
        "env_hint": '{"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_..."}',
        "allow_tools": ["search_repositories", "get_file_contents", "create_issue", "list_issues"],
    },
    {
        "name": "fetch",
        "label": "Fetch",
        "description": "Buscar e extrair conteúdo de páginas web",
        "transport": "stdio",
        "command": "npx",
        "args": ["-y", "mcp-server-fetch"],
        "allow_tools": ["fetch"],
    },
]


def preset_by_name(name: str) -> dict[str, Any] | None:
    wanted = (name or "").strip().lower()
    return next((p for p in PRESETS if p["name"] == wanted), None)


@dataclass
class MCPServer:
    id: str
    name: str
    transport: str  # "stdio" | "http"
    command: str = ""
    args: list[str] = field(default_factory=list)
    url: str = ""
    env_secret: str = ""  # vault name holding a JSON object of env vars/headers
    enabled: bool = True
    autoload: bool = False  # start at boot instead of on first use
    allow_tools: list[str] = field(default_factory=list)  # empty = all (capped)
    disabled_tools: list[str] = field(default_factory=list)
    status: str = "unknown"  # unknown | connecting | ready | error | disabled
    error: str | None = None

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "transport": self.transport,
            "command": self.command, "args": self.args, "url": self.url,
            "enabled": self.enabled, "autoload": self.autoload,
            "allow_tools": self.allow_tools, "disabled_tools": self.disabled_tools,
            "status": self.status, "error": self.error, "has_env": bool(self.env_secret),
        }


class IntegrationService:
    def __init__(self, ctx):
        self.ctx = ctx
        self._clients: dict[str, Any] = {}
        self._clients_cm: dict[str, Any] = {}
        self._tool_cache: dict[str, list[dict[str, Any]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}

    # ------------------------------------------------------------ config

    def servers(self) -> list[MCPServer]:
        raw = self.ctx.settings.get("integrations", {}) or {}
        out = []
        for entry in raw.get("mcp", []):
            out.append(MCPServer(**entry))
        return out

    async def save_servers(self, servers: list[MCPServer], *, publish: bool = True) -> None:
        await self.ctx.settings.set(
            "integrations", {"mcp": [s.__dict__ for s in servers]}, publish=publish
        )
        if publish:
            # Dedicated event so the Integrations page can reconcile without a
            # full settings reload (settings.updated is generic and noisy).
            self.ctx.bus.publish("integration.updated", {"servers": [s.public() for s in servers]})

    async def upsert(self, payload: dict[str, Any]) -> MCPServer:
        servers = self.servers()
        existing = next((s for s in servers if s.id == payload.get("id")), None)
        env_secret = existing.env_secret if existing else ""
        secret_input = payload.get("env")
        if secret_input:
            env_secret = f"mcp_env_{payload.get('id') or new_id('m')}"
            await self.ctx.vault.set(env_secret, json.dumps(secret_input))
        server = MCPServer(
            id=existing.id if existing else new_id("mcp"),
            name=payload.get("name", "server"),
            transport=payload.get("transport", "stdio"),
            command=payload.get("command", ""),
            args=list(payload.get("args") or []),
            url=payload.get("url", ""),
            env_secret=env_secret,
            enabled=bool(payload.get("enabled", True)),
            autoload=bool(payload.get("autoload", False)),
            allow_tools=list(payload.get("allow_tools") or []),
            disabled_tools=list(payload.get("disabled_tools") or []),
            status="unknown",
        )
        if existing:
            await self.disconnect(server.id)
            servers = [server if s.id == server.id else s for s in servers]
        else:
            servers.append(server)
        await self.save_servers(servers)
        # Optional eager connect (the Settings "Test/Connect" action). Failure is
        # recorded on the server, never raised to the caller.
        if payload.get("connect") and server.enabled:
            with contextlib.suppress(Exception):  # status carries the error
                await self.warm(server.id)
        return next((s for s in self.servers() if s.id == server.id), server)

    async def remove(self, server_id: str) -> None:
        await self.disconnect(server_id)
        servers = [s for s in self.servers() if s.id != server_id]
        await self.save_servers(servers)

    async def toggle(self, server_id: str, enabled: bool) -> None:
        servers = self.servers()
        for server in servers:
            if server.id == server_id:
                server.enabled = enabled
                if not enabled:
                    await self.disconnect(server_id)
        await self.save_servers(servers)

    # ------------------------------------------------------------ connect

    def _lock(self, server_id: str) -> asyncio.Lock:
        if server_id not in self._locks:
            self._locks[server_id] = asyncio.Lock()
        return self._locks[server_id]

    async def _env_for(self, server: MCPServer) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("AYA_", "ANTHROPIC_"))}
        if server.env_secret:
            raw = await self.ctx.vault.get(server.env_secret)
            if raw:
                try:
                    env.update({str(k): str(v) for k, v in json.loads(raw).items()})
                except ValueError:
                    log.warning("bad env payload for %s", server.name)
        return env

    async def connect(self, server: MCPServer) -> Any:
        """Open (and keep) one MCP client per server. mcp 2.x `Client` accepts a
        transport or StdioServerParameters directly and owns the whole lifecycle."""
        if server.id in self._clients:
            return self._clients[server.id]
        if not server.enabled:
            raise RuntimeError("server disabled")
        async with self._lock(server.id):
            if server.id in self._clients:
                return self._clients[server.id]
            try:
                from mcp import Client, StdioServerParameters

                if server.transport == "http":
                    from mcp.client.streamable_http import streamable_http_client

                    client_cm = Client(streamable_http_client(server.url))
                else:
                    params = StdioServerParameters(
                        command=server.command,
                        args=server.args,
                        env=await self._env_for(server),
                    )
                    client_cm = Client(params)
                client = await client_cm.__aenter__()
                self._clients_cm[server.id] = client_cm
                self._clients[server.id] = client
                await self._mark(server.id, status="ready", error=None)
                log.info("mcp connected: %s", server.name)
                return client
            except Exception as exc:
                self._clients.pop(server.id, None)
                await self._mark(server.id, status="error", error=str(exc)[:300])
                log.warning("mcp connect failed (%s): %s", server.name, exc)
                raise

    async def disconnect(self, server_id: str) -> None:
        cm = self._clients_cm.pop(server_id, None)
        self._clients.pop(server_id, None)
        self._tool_cache.pop(server_id, None)
        if cm is not None:
            try:
                await cm.__aexit__(None, None, None)
            except Exception:
                log.debug("mcp disconnect error (ignored)")

    async def disconnect_all(self) -> None:
        for server_id in list(self._clients_cm):
            await self.disconnect(server_id)

    async def _mark(self, server_id: str, **changes: Any) -> None:
        servers = self.servers()
        for server in servers:
            if server.id == server_id:
                for key, value in changes.items():
                    setattr(server, key, value)
        await self.save_servers(servers)

    # ------------------------------------------------------------ tools

    async def list_tools(self, server: MCPServer) -> list[dict[str, Any]]:
        """Exposed tools for one server, filtered by allow/deny lists."""
        if server.id in self._tool_cache:
            return self._tool_cache[server.id]
        client = await self.connect(server)
        result = await client.list_tools()
        tools = []
        for tool in result.tools:
            name = tool.name
            if server.disabled_tools and name in server.disabled_tools:
                continue
            if server.allow_tools and name not in server.allow_tools:
                continue
            description = (tool.description or "")[:DESCRIPTION_LIMIT]
            tools.append(
                {
                    "server_id": server.id,
                    "server_name": server.name,
                    "name": name,
                    "qualified": f"mcp__{server.name}__{name}",
                    "description": description,
                    "input_schema": getattr(tool, "inputSchema", None) or {"type": "object", "properties": {}},
                }
            )
            if len(tools) >= 25:
                break
        self._tool_cache[server.id] = tools
        return tools

    async def all_exposed_tools(self) -> list[dict[str, Any]]:
        tools: list[dict[str, Any]] = []
        for server in self.servers():
            if not server.enabled:
                continue
            try:
                # Only servers already connected contribute tools; connecting is
                # lazy so a cold server never delays a chat turn.
                if server.id not in self._clients:
                    continue
                tools.extend(await self.list_tools(server))
            except Exception:
                continue
        return tools

    # ------------------------------------------------------------ prompt view

    def is_connected(self, server_id: str) -> bool:
        return server_id in self._clients

    def server_for_tool(self, qualified: str) -> MCPServer | None:
        """Resolve `mcp__<server>__<tool>` to its configured server."""
        _, _, rest = qualified.partition("__")
        server_name, _, _tool = rest.partition("__")
        return next((s for s in self.servers() if s.name == server_name), None)

    async def tools_for_prompt(self) -> list[dict[str, Any]]:
        """Enabled servers' allow-listed tools, without connecting cold servers.

        A connected server contributes its real tool list (with schemas). A cold
        server contributes its allow list by name — enough for the model to know
        the capability exists and to call it; the client starts on first use.
        Servers with no allow list stay invisible until connected, because we
        cannot know their tool names without spawning them.
        """
        tools: list[dict[str, Any]] = []
        for server in self.servers():
            if not server.enabled:
                continue
            if server.id in self._clients:
                try:
                    tools.extend(await self.list_tools(server))
                    continue
                except Exception:
                    continue
            if not server.allow_tools:
                continue
            for tool_name in server.allow_tools[:25]:
                if server.disabled_tools and tool_name in server.disabled_tools:
                    continue
                tools.append(
                    {
                        "server_id": server.id,
                        "server_name": server.name,
                        "name": tool_name,
                        "qualified": f"mcp__{server.name}__{tool_name}",
                        "description": (
                            f"[{server.name}] {tool_name} — servidor desconectado. "
                            f"Chame connect_mcp_server(name='{server.name}') primeiro para "
                            "ver o schema, depois chame esta ferramenta."
                        ),
                        "input_schema": {"type": "object", "properties": {}, "additionalProperties": True},
                    }
                )
        return tools

    async def ensure_connected(self, server: MCPServer) -> bool:
        """Wake one server for THIS iteration only.

        The agent loop calls this when the model wants a tool from a server it
        knows about but whose client is cold (lazy connect). Returns True when a
        client is live, False when the server cannot start — never raises, so a
        broken server costs one turn, not the chat.
        """
        if not server.enabled:
            return False
        if server.id in self._clients:
            return True
        try:
            await self.connect(server)
            return True
        except Exception:
            return False

    async def discover(self, server: MCPServer) -> list[str]:
        """Connect lazily and return the allow-listed tool names (for `test`)."""
        await self.ensure_connected(server)
        return [t["name"] for t in await self.list_tools(server)]

    async def call(self, qualified: str, arguments: dict[str, Any]) -> str:
        _, _, rest = qualified.partition("__")
        server_name, _, tool_name = rest.partition("__")
        server = next((s for s in self.servers() if s.name == server_name), None)
        if server is None:
            raise ValueError(f"unknown MCP server in tool name: {qualified}")
        client = await self.connect(server)
        result = await client.call_tool(tool_name, arguments or {})
        parts: list[str] = []
        for block in getattr(result, "content", []) or []:
            text = getattr(block, "text", None)
            if text:
                parts.append(text)
            else:
                parts.append(json.dumps(getattr(block, "model_dump", lambda: {})() or {}, ensure_ascii=False))
        output = "\n".join(parts)
        if getattr(result, "is_error", False):
            raise RuntimeError(output[:RESULT_LIMIT] or "tool returned an error")
        return output[:RESULT_LIMIT]

    async def warm(self, server_id: str) -> dict[str, Any]:
        """Connect on demand and fetch tools (used by Settings 'Test')."""
        server = next((s for s in self.servers() if s.id == server_id), None)
        if server is None:
            raise ValueError("server not found")
        await self.connect(server)
        tools = await self.list_tools(server)
        return {"status": "ready", "tools": [t["name"] for t in tools]}

    async def autoload(self) -> None:
        for server in self.servers():
            if server.enabled and server.autoload:
                try:
                    await self.connect(server)
                except Exception:
                    continue



def describe(server: MCPServer) -> str:
    return f"{server.name} [{server.transport}] {'on' if server.enabled else 'off'} · {server.status}"
