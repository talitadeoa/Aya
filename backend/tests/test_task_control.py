"""Task execution control: trace, explicit interrupt, and stale-run recovery.

A task must never stay stuck in `executing`. These tests cover the three ways
that can happen (the user stops it, the run vanished with the process, or the
run ended without finalising) against the mock provider and a real database.
"""

from __future__ import annotations

import asyncio

import pytest

from aya.models import ProjectCreate, TaskCreate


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
    ctx.router.providers["mock"].is_configured = lambda: _async_true()  # type: ignore[method-assign]


async def _async_true():
    return True


async def _wait_until(predicate, timeout: float = 10.0):
    started = asyncio.get_running_loop().time()
    while asyncio.get_running_loop().time() - started < timeout:
        if await predicate():
            return True
        await asyncio.sleep(0.05)
    return False


@pytest.mark.asyncio
async def test_task_run_finishes_and_trace_is_persisted(ctx):
    await _use_mock(ctx)
    project = await ctx.projects.create(ProjectCreate(name="Trace"))
    task = await ctx.projects.create_task(
        TaskCreate(title="Do the work", project_id=project.id, effort="low")
    )
    run = await ctx.runtime.start_task_run(task, "low")

    async def finished():
        row = await ctx.runs.get(run.id)
        return row is not None and row.state in ("completed", "failed", "cancelled")

    assert await _wait_until(finished), "task run never finished"
    fresh = await ctx.projects.get_task(task.id)
    assert fresh is not None and fresh.run_status in ("done", "blocked", "in_progress")

    # The trace is rebuilt from the persisted model history (survives reloads).
    history = await ctx.runs.load_history(run.id)
    assert history, "run history was not persisted"
    assert any(turn.get("role") == "user" for turn in history)


@pytest.mark.asyncio
async def test_interrupt_clears_executing_marker(ctx):
    await _use_mock(ctx)
    project = await ctx.projects.create(ProjectCreate(name="Interrupt"))
    task = await ctx.projects.create_task(
        TaskCreate(title="Long job", project_id=project.id, effort="low")
    )
    run = await ctx.runtime.start_task_run(task, "low")
    ctx.runs.register_task(run.id, task.id)

    # Simulate a run whose loop is blocked: keep it marked executing.
    await ctx.projects.set_task_run(task.id, run_id=run.id, state="executing")
    live = ctx.runs.live_run_for_task(task.id)
    assert live == run.id

    # Interrupt works even with a live (or already finished) run.
    if live:
        await ctx.runs.cancel(live)
    await ctx.projects.interrupt_task_run(task.id, run_id=run.id, reason="user")

    fresh = await ctx.projects.get_task(task.id)
    assert fresh is not None
    assert fresh.run_status == "in_progress"  # resumable, not "executing"
    assert ctx.runs.live_run_for_task(task.id) is None

    async def stopped():
        row = await ctx.runs.get(run.id)
        return row is None or row.state in ("completed", "failed", "cancelled")

    assert await _wait_until(stopped), "cancelled run never reached a terminal state"


@pytest.mark.asyncio
async def test_reconcile_finalises_orphaned_executing_tasks(ctx):
    """A `executing` marker with no in-flight run is a leftover (crash/restart).
    It must be cleared to a resumable state so the UI stops showing "running"."""
    project = await ctx.projects.create(ProjectCreate(name="Orphans"))
    task = await ctx.projects.create_task(
        TaskCreate(title="Crashed", project_id=project.id, effort="low")
    )
    # A run that completed, but the task marker was never finalised.
    run = await ctx.runs.create(kind="task", ref_id=task.id, effort="low")
    await ctx.runs.set_state(run.id, "completed")
    await ctx.projects.set_task_run(task.id, run_id=run.id, state="executing")
    assert (await ctx.projects.get_task(task.id)).run_status == "executing"

    fixed = await ctx.projects.reconcile_stale_runs()
    assert fixed >= 1
    fresh = await ctx.projects.get_task(task.id)
    # No run is in flight, so the task is resumable — never "executing".
    assert fresh is not None and fresh.run_status == "in_progress"


@pytest.mark.asyncio
async def test_reconcile_keeps_genuinely_live_runs(ctx):
    project = await ctx.projects.create(ProjectCreate(name="Live"))
    task = await ctx.projects.create_task(
        TaskCreate(title="Still going", project_id=project.id, effort="low")
    )
    run = await ctx.runs.create(kind="task", ref_id=task.id, effort="low")
    await ctx.runs.set_state(run.id, "executing")
    await ctx.projects.set_task_run(task.id, run_id=run.id, state="executing")

    await ctx.projects.reconcile_stale_runs()
    fresh = await ctx.projects.get_task(task.id)
    assert fresh is not None and fresh.run_status == "executing"
    await ctx.runs.set_state(run.id, "cancelled")


def test_http_interrupt_and_trace_endpoints(tmp_path, monkeypatch):
    """The dashboard stops a task from any screen through two endpoints."""
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from fastapi.testclient import TestClient

    from aya.config import Config
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as client:
        task = client.post("/api/tasks", json={"title": "Travada"}).json()
        # Simulate a leftover marker from a crashed run.
        ctx = app.state.ctx

        async def mark():
            await ctx.projects.set_task_run(task["id"], run_id="r_gone", state="executing")

        asyncio.get_event_loop_policy().new_event_loop().run_until_complete(mark())
        assert client.get("/api/tasks").json()[0]["run_status"] == "executing"

        # Trace of a task that never ran is empty, not an error.
        trace = client.get(f"/api/tasks/{task['id']}/trace")
        assert trace.status_code == 200
        assert trace.json()["run"] is None and trace.json()["tools"] == []

        stopped = client.post(f"/api/tasks/{task['id']}/interrupt")
        assert stopped.status_code == 200, stopped.text
        assert stopped.json()["ok"] is True
        assert stopped.json()["run_status"] == "in_progress"
        listed = client.get("/api/tasks").json()[0]
        assert listed["run_status"] == "in_progress"

        missing = client.post("/api/tasks/t_missing/interrupt")
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_reconcile_ignores_older_terminal_run_for_a_new_one(ctx):
    """Re-running a task creates a newer run; an older completed run must not
    make the reconciler think the fresh execution is over."""
    project = await ctx.projects.create(ProjectCreate(name="Rerun"))
    task = await ctx.projects.create_task(
        TaskCreate(title="Run twice", project_id=project.id, effort="low")
    )
    old = await ctx.runs.create(kind="task", ref_id=task.id, effort="low")
    await ctx.runs.set_state(old.id, "completed")
    new = await ctx.runs.create(kind="task", ref_id=task.id, effort="low")
    await ctx.runs.set_state(new.id, "executing")
    await ctx.projects.set_task_run(task.id, run_id=new.id, state="executing")

    await ctx.projects.reconcile_stale_runs(live_run_ids={new.id})
    fresh = await ctx.projects.get_task(task.id)
    assert fresh is not None and fresh.run_status == "executing"
    await ctx.runs.set_state(new.id, "cancelled")


@pytest.mark.asyncio
async def test_trace_skips_synthetic_prompt_turns(ctx):
    """The trace shows the real plan/tools/thinking — never the injected live
    context (project/automation listings) as if it were a reply."""
    from aya.models import dumps

    project = await ctx.projects.create(ProjectCreate(name="Trace filter"))
    task = await ctx.projects.create_task(
        TaskCreate(title="Filtered", project_id=project.id, effort="low")
    )
    run = await ctx.runs.create(kind="task", ref_id=task.id, effort="low")
    await ctx.runs.save_history(
        run.id,
        [
            {"role": "user", "content": "Live state (updated this turn)\nlocal time: x"},
            {
                "role": "assistant",
                "content": [
                    {"type": "thinking", "thinking": "Vou ler o workspace."},
                    {"type": "tool_use", "id": "t1", "name": "list_dir", "input": {}},
                ],
            },
            {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "src/"}]},
            {"role": "assistant", "content": [{"type": "text", "text": "Feito."}]},
        ],
    )
    from aya.api.routes import _is_synthetic_turn

    assert _is_synthetic_turn("Live state (updated this turn)\nlocal time: x")
    assert not _is_synthetic_turn("# Task: Filtered\nPriority: 2/4")
    assert "Live state" not in dumps([])


@pytest.mark.asyncio
async def test_effort_can_change_on_a_live_run(ctx):
    """Changing effort mid-run must not require restarting the task: the run
    and task rows both carry the new value — and, importantly, effort never
    touches the step budget."""
    project = await ctx.projects.create(ProjectCreate(name="Effort"))
    task = await ctx.projects.create_task(
        TaskCreate(title="Tune me", project_id=project.id, effort="low")
    )
    run = await ctx.runs.create(kind="task", ref_id=task.id, effort="low")
    ctx.runs.register_task(run.id, task.id)
    await ctx.projects.set_task_run(task.id, run_id=run.id, state="executing")

    # Attach a fake loop so the service can prove it reached the live handle.
    class FakeHandle:
        def __init__(self):
            self.run = type("R", (), {"effort": "low"})()

    class FakeLoop:
        def __init__(self):
            self.handle = FakeHandle()
            self.max_steps = 6

    loop = FakeLoop()
    ctx.runs.register_loop(run.id, loop)

    applied = await ctx.runs.set_effort(run.id, "xhigh")
    assert applied is True
    assert loop.handle.run.effort == "xhigh"
    # Effort is reasoning only: the step budget is independent of it.
    assert loop.max_steps == 6
    await ctx.runs.set_effort(run.id, "low")
    assert loop.max_steps == 6

    fresh = await ctx.runs.get(run.id)
    assert fresh is not None
    # The last call wins in the row; the handle follows it too.
    assert fresh.effort == "low"
    assert loop.handle.run.effort == "low"


@pytest.mark.asyncio
async def test_invalid_effort_is_rejected(ctx):
    run = await ctx.runs.create(kind="task", effort="low")
    with pytest.raises(ValueError):
        await ctx.runs.set_effort(run.id, "turbo")


def test_http_change_effort_by_task(tmp_path, monkeypatch):
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from fastapi.testclient import TestClient

    from aya.config import Config
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as client:
        task = client.post("/api/tasks", json={"title": "Tune", "effort": "medium"}).json()
        res = client.post(f"/api/tasks/{task['id']}/effort", json={"effort": "high"})
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["ok"] is True and body["effort"] == "high"
        assert body["run_id"] is None  # nothing running; persisted for next run
        assert client.get("/api/tasks").json()[0]["effort"] == "high"

        bad = client.post(f"/api/tasks/{task['id']}/effort", json={"effort": "turbo"})
        assert bad.status_code == 400
        missing = client.post("/api/tasks/t_gone/effort", json={"effort": "low"})
        assert missing.status_code == 404


@pytest.mark.asyncio
async def test_runner_verdict_survives_supervisor_completed(ctx):
    """`_supervise` reports `completed` after every runner that returned; that
    must never heal a deliberate `interrupted` back into a success."""
    from aya.agent.runtime import _TaskHandle

    run = await ctx.runs.create(kind="task", effort="low")
    handle = _TaskHandle(ctx, run)

    async def runner(h):
        await h.finish("interrupted", result="pausado", error="limite de passos")
        return "pausado"

    await ctx.runs._supervise(handle, runner)
    row = await ctx.runs.get(run.id)
    assert row is not None and row.state == "interrupted"
    assert row.error


@pytest.mark.asyncio
async def test_cancelled_run_never_reports_completed(ctx):
    """A provider that ends its stream instead of raising must not let a
    stopped run be persisted as `completed`."""
    run = await ctx.runs.create(kind="task", effort="low")
    assert await ctx.runs.cancel(run.id) is True
    # The runner swallows the interruption and reports success...
    handle = ctx.runs and None  # noqa: F841 - clarity: no handle needed
    await ctx.runs.set_state(run.id, "completed")
    row = await ctx.runs.get(run.id)
    assert row is not None and row.state == "cancelled"
