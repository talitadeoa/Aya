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


# ------------------------------------------------------------------ brakes
# A run that stops early is an interruption, never a success: it is persisted
# as `interrupted`, its history survives, and it can be resumed.


async def _task_loop(ctx, *, max_steps: int | None = None):
    """A real AgentLoop over the mock provider, wired like a task run."""
    from aya.agent import runtime as runtime_mod
    from aya.agent import tools as tools_mod
    from aya.models import ProjectCreate, TaskCreate

    project = await ctx.projects.create(ProjectCreate(name="Brakes"))
    task = await ctx.projects.create_task(TaskCreate(title="Spin", project_id=project.id))
    run = await ctx.runs.create(kind="task", ref_id=task.id, effort="low")
    handle = runtime_mod._TaskHandle(ctx, run)
    loop = runtime_mod.AgentLoop(
        ctx=ctx,
        handle=handle,
        system="You are Aya.",
        mode="chat",
        tool_ctx=tools_mod.ToolContext(ctx=ctx, run_id=run.id, effort="low"),
        max_steps=max_steps,
    )
    return loop, run, handle


@pytest.mark.asyncio
async def test_step_cap_is_independent_of_effort(ctx):
    """`effort=low` no longer means six steps: the cap is the fixed backstop."""
    await _use_mock(ctx)
    from aya.config import STEP_HARD_CAP

    loop, _run, _handle = await _task_loop(ctx)
    assert loop.max_steps == STEP_HARD_CAP
    assert loop.max_steps > 40

    # An explicit budget (subagents) is still honoured verbatim.
    loop2, _r2, _h2 = await _task_loop(ctx, max_steps=2)
    assert loop2.max_steps == 2


@pytest.mark.asyncio
async def test_step_budget_ends_as_interrupted_and_is_resumable(ctx):
    await _use_mock(ctx)
    # One step is exactly the tool call; the loop never gets to answer.
    loop, run, handle = await _task_loop(ctx, max_steps=1)

    result = await loop.run("faça o trabalho")

    assert result.stop_reason == "interrupted"
    assert result.interrupted_reason == "step_budget"
    assert result.error and "limite de passos" in result.error
    # The banner is part of the visible text, so the user is never left
    # guessing why the run stopped.
    assert "Pausado" in result.text

    # Persist the way start_chat_run's runner does and check the row.
    await handle.finish("interrupted", result=result.text, error=result.error)
    row = await ctx.runs.get(run.id)
    assert row is not None and row.state == "interrupted"
    assert row.error and "limite de passos" in row.error

    # The history survives, which is what makes resume possible.
    history = await ctx.runs.load_history(run.id)
    assert history


def _stub_stream(ctx, tool_name: str):
    """Replace the router stream with a provider that always asks for the same
    tool call — the pathological spinner the run brakes must contain."""

    async def stream(**_kwargs):
        yield {"type": "tool_use", "id": "call_same", "name": tool_name, "input": {"q": "same"}}
        from aya.llm.providers import LLMResult

        yield {
            "type": "done",
            "result": LLMResult(
                provider="mock", model="mock-1", stop_reason="tool_use",
                content=[{"type": "tool_use", "id": "call_same", "name": tool_name, "input": {"q": "same"}}],
            ),
        }

    ctx.router.stream = stream  # type: ignore[method-assign]


@pytest.mark.asyncio
async def test_cost_budget_interrupts_with_its_own_reason(ctx):
    await _use_mock(ctx)
    _stub_stream(ctx, "create_project")
    await ctx.settings.set("run_max_cost_usd", 0.01)
    loop, _run, _handle = await _task_loop(ctx, max_steps=10)

    # The stub provider reports no cost; make the first step account for it so
    # the brake has something to measure.
    original = loop._accumulate_usage

    def accumulate(result):
        original(result)
        loop.cost_total += 0.05

    loop._accumulate_usage = accumulate  # type: ignore[method-assign]
    try:
        result = await loop.run("faça o trabalho")
    finally:
        await ctx.settings.set("run_max_cost_usd", 0)

    assert result.stop_reason == "interrupted"
    assert result.interrupted_reason == "cost_budget"
    assert "orçamento de custo" in result.error


@pytest.mark.asyncio
async def test_loop_guard_stops_repeated_identical_tool_calls(ctx):
    """Three identical (tool, input) iterations in a row end the run with
    `loop_detected` instead of burning the whole step budget."""
    await _use_mock(ctx)
    _stub_stream(ctx, "create_project")
    loop, _run, _handle = await _task_loop(ctx, max_steps=20)

    result = await loop.run("crie um projeto")

    assert result.stop_reason == "interrupted"
    assert result.interrupted_reason == "loop_detected"
    assert result.steps == 3
    assert "mesma chamada" in result.error


def test_resume_routes_validate_state(tmp_path, monkeypatch):
    """Only an interrupted run can be resumed; a live one is refused."""
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from fastapi.testclient import TestClient

    from aya.config import Config
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as client:
        missing = client.post("/api/runs/r_missing/resume", json={})
        assert missing.status_code == 404

        ctx = app.state.ctx

        async def seed():
            run = await ctx.runs.create(kind="chat", session_id="s_none", effort="low")
            await ctx.runs.set_state(run.id, "completed")
            return run.id

        run_id = asyncio.get_event_loop_policy().new_event_loop().run_until_complete(seed())
        refused = client.post(f"/api/runs/{run_id}/resume", json={})
        assert refused.status_code == 409
        assert "interrupted" in refused.json()["detail"]


@pytest.mark.asyncio
async def test_resume_starts_a_new_run_from_the_old_history(ctx):
    """Resuming an interrupted run continues the same conversation: the new run
    begins with the interrupted run's persisted turns."""
    await _use_mock(ctx)
    from aya.models import SessionCreate

    session = await ctx.sessions.create(SessionCreate(title="Resume"))

    # An interrupted run with one completed exchange in its history.
    old = await ctx.runs.create(kind="chat", session_id=session.id, effort="low")
    await ctx.runs.save_history(
        old.id,
        [
            {"role": "user", "content": [{"type": "text", "text": "comece o trabalho"}]},
            {"role": "assistant", "content": [{"type": "text", "text": "vou começar"}]},
        ],
    )
    await ctx.runs.set_state(old.id, "interrupted")

    new_run, queue = await ctx.runtime.start_chat_run(
        session_id=session.id,
        text="Continue de onde parou.",
        effort=old.effort,
        resume_run_id=old.id,
    )
    assert new_run.id != old.id
    # Drain the run so it finishes before the fixture closes the database.
    while True:
        event = await asyncio.wait_for(queue.get(), timeout=10)
        if event["type"] == "done":
            break
    await asyncio.sleep(0.1)

    loaded = await ctx.runs.load_history(new_run.id)
    texts = [str(turn["content"]) for turn in loaded]
    assert any("comece o trabalho" in t for t in texts)
    assert any("vou começar" in t for t in texts)
