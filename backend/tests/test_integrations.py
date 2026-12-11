"""MCP integrations: end-to-end against a real in-process MCP server.

Uses the SDK's MCPServer over stdio in a subprocess (the same path a user's
server takes), proving connect -> list_tools -> namespacing -> call -> truncation.
"""

from __future__ import annotations

import asyncio
import json
import sys

import pytest

SERVER_SCRIPT = '''
from mcp.server.mcpserver import MCPServer

server = MCPServer("demo")

@server.tool()
def add(a: int, b: int) -> str:
    """Add two integers."""
    return str(a + b)

@server.tool()
def echo(text: str) -> str:
    """Echo text back."""
    return text

if __name__ == "__main__":
    server.run(transport="stdio")
'''


@pytest.fixture
async def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    from aya.config import Config
    from aya.main import build_context, wire

    context = build_context(Config())
    await wire(context)
    yield context
    await context.integrations.disconnect_all()
    await context.db.close()


@pytest.mark.asyncio
async def test_stdio_server_connect_list_call(ctx, tmp_path):
    script = tmp_path / "demo_server.py"
    script.write_text(SERVER_SCRIPT)

    server = await ctx.integrations.upsert(
        {
            "name": "demo",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(script)],
            "allow_tools": ["add"],  # echo stays hidden: prompt stays small
            "connect": True,
        }
    )
    warmed = await ctx.integrations.warm(server.id)
    assert warmed["status"] == "ready"
    assert warmed["tools"] == ["add"]

    tools = await ctx.integrations.all_exposed_tools()
    qualified = {t["qualified"] for t in tools}
    assert "mcp__demo__add" in qualified
    assert "mcp__demo__echo" not in qualified

    assert await ctx.integrations.call("mcp__demo__add", {"a": 2, "b": 3}) == "5"


@pytest.mark.asyncio
async def test_failed_server_is_reported_not_raised(ctx, tmp_path):
    server = await ctx.integrations.upsert(
        {"name": "broken", "transport": "stdio", "command": "/nonexistent/binary", "connect": True}
    )
    stored = next(s for s in ctx.integrations.servers() if s.id == server.id)
    assert stored.status == "error" and stored.error
    # A broken server contributes no tools and never blocks a turn.
    assert all(not t["qualified"].startswith("mcp__broken__") for t in await ctx.integrations.all_exposed_tools())


@pytest.mark.asyncio
async def test_disabled_server_contributes_nothing(ctx, tmp_path):
    script = tmp_path / "demo_server.py"
    script.write_text(SERVER_SCRIPT)
    server = await ctx.integrations.upsert(
        {"name": "off", "transport": "stdio", "command": sys.executable,
         "args": [str(script)], "enabled": False}
    )
    with pytest.raises(RuntimeError, match="disabled"):
        await ctx.integrations.warm(server.id)
    assert await ctx.integrations.all_exposed_tools() == []


@pytest.mark.asyncio
async def test_agent_can_add_server_by_chat(ctx, tmp_path):
    """add_mcp_server: the agent connects a server itself (chat/voice path)."""
    from aya.agent import tools as agent_tools

    script = tmp_path / "demo_server.py"
    script.write_text(SERVER_SCRIPT)
    tctx = agent_tools.ToolContext(ctx=ctx)

    text, is_error = await agent_tools.execute(
        "add_mcp_server",
        {"name": "demo", "transport": "stdio", "command": sys.executable,
         "args": [str(script)], "allow_tools": ["add"]},
        tctx,
    )
    assert not is_error, text
    result = json.loads(text)
    assert result["status"] == "ready"
    assert result["tools"] == ["add"]

    listed = json.loads((await agent_tools.execute("list_mcp_servers", {}, tctx))[0])
    assert [s["name"] for s in listed] == ["demo"]

    removed = json.loads((await agent_tools.execute("remove_mcp_server", {"name": "demo"}, tctx))[0])
    assert removed == {"removed": "demo"}
    assert ctx.integrations.servers() == []


@pytest.mark.asyncio
async def test_cold_server_tools_visible_and_connected_on_use(ctx, tmp_path):
    """A saved-but-cold server is discoverable by the model and starts on first call."""
    from aya.agent import tools as agent_tools

    script = tmp_path / "demo_server.py"
    script.write_text(SERVER_SCRIPT)
    server = await ctx.integrations.upsert(
        {"name": "cold", "transport": "stdio", "command": sys.executable,
         "args": [str(script)], "allow_tools": ["add"], "connect": False}
    )
    assert not ctx.integrations.is_connected(server.id)

    # Names reach the prompt without spawning the process.
    prompt_tools = await ctx.integrations.tools_for_prompt()
    assert "mcp__cold__add" in {t["qualified"] for t in prompt_tools}
    assert not ctx.integrations.is_connected(server.id)

    # First real call wakes the server (lazy connect) and succeeds.
    tctx = agent_tools.ToolContext(ctx=ctx)
    text, is_error = await agent_tools.execute("mcp__cold__add", {"a": 4, "b": 5}, tctx)
    assert not is_error, text
    assert text == "9"
    assert ctx.integrations.is_connected(server.id)


@pytest.mark.asyncio
async def test_integration_event_published_on_change(ctx):
    """The UI reconciles from `integration.updated` (no manual refresh)."""
    seen: list[dict] = []

    async def listener(event):
        if event.type == "integration.updated":
            seen.append(event.payload)

    ctx.bus.on(listener)
    await ctx.integrations.upsert({"name": "fetch", "transport": "http", "url": "https://example.com/mcp"})
    await asyncio.sleep(0)  # let the fire-and-forget listener run
    assert seen and seen[-1]["servers"][0]["name"] == "fetch"


@pytest.mark.asyncio
async def test_automation_can_call_mcp_tool_deterministically(ctx, tmp_path):
    """`action: {type: mcp}` spends zero tokens — the point of deterministic automations."""
    from aya.models import AutomationCreate

    script = tmp_path / "demo_server.py"
    script.write_text(SERVER_SCRIPT)
    await ctx.integrations.upsert(
        {"name": "demo", "transport": "stdio", "command": sys.executable,
         "args": [str(script)], "allow_tools": ["add"], "connect": False}
    )
    auto = await ctx.automations.create(
        AutomationCreate(
            name="mcp sum", kind="schedule", trigger={"cron": "0 9 * * *"},
            action={"type": "mcp", "server": "demo", "tool": "add", "arguments": {"a": 7, "b": 8}},
        )
    )
    run = await ctx.automations.run_now(auto.id)
    assert run.state == "ok" and run.output.strip() == "15"
