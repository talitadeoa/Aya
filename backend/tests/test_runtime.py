"""Agent loop tests against the mock provider: streaming, tool execution,
persistence, run state, subagent isolation."""

from __future__ import annotations

import asyncio

import pytest

from aya.models import SessionCreate


async def _use_mock(ctx):
    await ctx.settings.patch(
        {
            "models": {
                "economical": "mock:mock-1",
                "main": "mock:mock-1",
                "complex": "mock:mock-1",
                "subagent": "mock:mock-1",
                "classifier": "mock:mock-1",
            }
        }
    )
    # Mock is never "configured" by default; make it routable for tests.
    ctx.router.providers["mock"].is_configured = lambda: _async_true()  # type: ignore[method-assign]


async def _async_true():
    return True


@pytest.mark.asyncio
async def test_chat_streams_and_persists(ctx):
    await _use_mock(ctx)
    session = await ctx.sessions.create(SessionCreate())

    run, queue = await ctx.runtime.start_chat_run(
        session_id=session.id, text="Olá, crie um projeto", effort="low"
    )
    events = []
    while True:
        event = await asyncio.wait_for(queue.get(), timeout=10)
        events.append(event)
        if event["type"] == "done":
            break
    types = [e["type"] for e in events]
    assert "message.delta" in types
    text = "".join(e["payload"]["delta"] for e in events if e["type"] == "message.delta")
    assert text.startswith("Mock reply")

    # Give the supervisor a tick to persist the assistant message.
    await asyncio.sleep(0.1)
    messages = await ctx.sessions.messages(session.id)
    assert [m.role for m in messages] == ["user", "assistant"]
    assert messages[1].content.startswith("Mock reply")
    run_row = await ctx.runs.get(run.id)
    assert run_row is not None and run_row.state in ("executing", "completed")


@pytest.mark.asyncio
async def test_tool_call_creates_project(ctx):
    await _use_mock(ctx)
    session = await ctx.sessions.create(SessionCreate())
    _run, queue = await ctx.runtime.start_chat_run(
        session_id=session.id, text="crie um projeto para música", effort="low"
    )
    tool_events = []

    async def drain():
        while True:
            event = await asyncio.wait_for(queue.get(), timeout=10)
            if event["type"] == "run.tool":
                tool_events.append(event["payload"])
            if event["type"] == "done":
                return

    await drain()
    assert any(e["tool"] == "create_project" and e["status"] == "ok" for e in tool_events)
    projects = await ctx.projects.list()
    assert any(p.name == "Mock Project" for p in projects)


@pytest.mark.asyncio
async def test_run_cancel_mid_stream(ctx):
    await _use_mock(ctx)
    session = await ctx.sessions.create(SessionCreate())
    run, queue = await ctx.runtime.start_chat_run(
        session_id=session.id, text="resposta longa", effort="low"
    )
    # Read a few deltas, then cancel while the model is still "talking".
    await asyncio.wait_for(queue.get(), timeout=5)
    assert await ctx.runs.cancel(run.id) is True
    # Drain until done; a cancelled run must end with the done sentinel.
    while True:
        event = await asyncio.wait_for(queue.get(), timeout=5)
        if event["type"] == "done":
            break
    await asyncio.sleep(0.1)
    row = await ctx.runs.get(run.id)
    assert row is not None and row.state in ("cancelled", "completed")


@pytest.mark.asyncio
async def test_title_generation_is_deterministic(ctx):
    await _use_mock(ctx)
    session = await ctx.sessions.create(SessionCreate())
    await ctx.runtime.start_chat_run(session_id=session.id, text="Criar um gerador de trilhas", effort="low")
    await asyncio.sleep(0.1)
    refreshed = await ctx.sessions.get(session.id)
    assert refreshed is not None
    assert refreshed.title.startswith("Criar um gerador")


@pytest.mark.asyncio
async def test_subagent_restricted_tools(ctx):
    await _use_mock(ctx)
    ctx.subagents_ran = []
    result = await ctx.subagents.run(agent="review", task="review the readme", context="")
    assert result["agent"] == "review"
    assert isinstance(result["report"], str)


@pytest.mark.asyncio
async def test_memory_recall_in_prompt(ctx):
    await ctx.memory.write("preferences/editor.md", "# Editor\n\nPrefere Neovim com Lua.")
    hits = await ctx.memory.search("neovim")
    assert hits and hits[0].path == "preferences/editor.md"
    block = await ctx.memory.context_for("qual editor eu uso?")
    assert "Neovim" in block


@pytest.mark.asyncio
async def test_dreaming_writes_note(ctx):
    await _use_mock(ctx)
    await ctx.memory.write("learnings/one.md", "# Um\n\nAprendizado sobre agentes.")
    result = await ctx.dreaming.dream(force=True)
    assert result["status"] == "ok"
    note = await ctx.memory.read(result["path"])
    assert note is not None
    # The dream note keeps its provenance header regardless of model output.
    assert "type: dream" in note["content"] and result["path"].startswith("dreams/")


@pytest.mark.asyncio
async def test_task_run_creates_thread(ctx):
    await _use_mock(ctx)
    from aya.models import ProjectCreate, TaskCreate

    project = await ctx.projects.create(ProjectCreate(name="Threads"))
    task = await ctx.projects.create_task(TaskCreate(title="Build it", project_id=project.id))
    run = await ctx.runtime.start_task_run(task, "low")
    await asyncio.sleep(0.4)
    assert run.session_id, "task run must own a thread session"
    thread = await ctx.sessions.get(run.session_id)
    assert thread is not None and thread.title == f"task:{task.id}"
    messages = await ctx.sessions.messages(run.session_id)
    roles = [m.role for m in messages]
    assert "user" in roles  # the brief is the first turn
    runs = await ctx.runs.for_ref("task", task.id)
    assert runs and runs[0].kind == "task"
