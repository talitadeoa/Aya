"""Claude Code hosts: the stream-json parser, then one end-to-end run.

The end-to-end test drives the real path — tool -> dashboard Run -> service ->
subprocess — using a fake `claude` executable that emits the same `stream-json`
lines as the real CLI, so nothing is spent. One run covers: text reaching the
caller, the Run row, the recorded Claude session id (resume), and cost/usage.
"""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aya.agent import claude_tools
from aya.agent.tools import ToolContext
from aya.features.claude_hosts import _StreamParser


def test_stream_parser():
    parser = _StreamParser()
    lines = [
        json.dumps({"type": "system", "subtype": "init", "session_id": "s-123"}),
        json.dumps({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "Vou olhar o erro."},
            {"type": "tool_use", "name": "Read", "input": {"path": "a.py"}},
        ]}}),
        json.dumps({"type": "result", "result": "Corrigido.", "total_cost_usd": 0.12,
                    "usage": {"input_tokens": 10, "output_tokens": 5}}),
    ]
    events = [parser.feed(line) for line in lines]
    assert parser.session_id == "s-123"
    assert events[1][0] == {"kind": "text", "text": "Vou olhar o erro."}
    assert events[1][1] == {"kind": "tool", "tool": "Read", "input": {"path": "a.py"}, "status": "running"}
    assert parser.final_text == "Corrigido."
    assert parser.cost_usd == 0.12
    assert parser.usage["output_tokens"] == 5

    # Malformed / unknown lines are skipped, not raised.
    assert parser.feed("not json") == []
    assert parser.feed('{"type":"unexpected"}') == []


async def test_hosts_default_and_upsert(ctx):
    hosts = ctx.claude_hosts.hosts()
    assert [h.id for h in hosts] == ["local"]

    remote = await ctx.claude_hosts.upsert(
        {"name": "gaia", "transport": "ssh", "ssh_alias": "gaia", "cwd": "~/repo",
         "permission_mode": "acceptEdits", "allowed_tools": ["Read", "Bash(git *)"]}
    )
    assert remote.transport == "ssh"
    ids = [h.id for h in ctx.claude_hosts.hosts()]
    assert "local" in ids and remote.id in ids

    with pytest.raises(ValueError):
        await ctx.claude_hosts.upsert({"name": "sem alias", "transport": "ssh"})
    with pytest.raises(ValueError):
        await ctx.claude_hosts.remove("local")


async def test_run_end_to_end(ctx, tmp_path):
    """Tool -> Run -> service -> fake CLI, then resume + cost bookkeeping."""
    fake = tmp_path / "claude"
    fake.write_text(
        "#!/bin/sh\n"
        'echo \'{"type":"system","subtype":"init","session_id":"s-xyz"}\'\n'
        'echo \'{"type":"assistant","message":{"content":[{"type":"text","text":"ok"}]}}\'\n'
        'echo \'{"type":"result","result":"tudo certo","total_cost_usd":0.01,'
        '"usage":{"input_tokens":10,"output_tokens":2}}\'\n'
    )
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    host = await ctx.claude_hosts.upsert(
        {"id": "fake", "name": "Fake", "transport": "local", "claude_bin": str(fake),
         "cwd": str(tmp_path)}
    )
    session = await ctx.sessions.create(__import__("aya.models", fromlist=["SessionCreate"]).SessionCreate())
    tctx = ToolContext(ctx=ctx, session_id=session.id, effort="medium")

    text = await claude_tools.claude_run(
        {"prompt": "faça algo", "host": host.id, "continue_chat": False}, tctx
    )
    assert text == "tudo certo"

    runs = await ctx.runs.for_ref("claude", host.id)
    assert runs and runs[0].kind == "claude" and runs[0].state == "completed"
    assert runs[0].usage["cost_usd"] == 0.01

    # The next run in this chat resumes the same Claude session.
    assert await claude_tools.latest_claude_session(ctx, session.id) == "s-xyz"
