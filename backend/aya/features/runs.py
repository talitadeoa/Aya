"""Run registry: every long job (chat, task, automation, dream) is a run.

Runs execute as asyncio tasks, persist their state, mirror their model history
into `run_messages` (so an interrupted run can be resumed), publish state
transitions, and can be cancelled by id.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from ..events import EventBus
from ..models import Run, dumps, loads, map_run, new_id, now_iso

log = logging.getLogger("aya.runs")

TERMINAL = frozenset({"completed", "failed", "cancelled", "interrupted"})
TERMINAL_EFFORTS = {"low", "medium", "high", "xhigh"}

# SQL fragment built from the single source above, so no module re-lists the
# terminal states by hand.
TERMINAL_SQL = "(" + ", ".join(f"'{state}'" for state in sorted(TERMINAL)) + ")"


class RunService:
    def __init__(self, db, bus: EventBus):
        self.db = db
        self.bus = bus
        self._tasks: dict[str, asyncio.Task] = {}
        self._loops: dict[str, Any] = {}
        self._task_ids: dict[str, str] = {}
        # Run ids the user (or the watchdog) asked to stop. A cancel is sticky
        # so a runner that swallows the interruption cannot report "completed".
        self._cancelled: set[str] = set()

    async def get(self, run_id: str) -> Run | None:
        row = await self.db.fetchone("SELECT * FROM runs WHERE id=?", (run_id,))
        return map_run(row) if row else None

    async def list(self, *, active_only: bool = False, limit: int = 50) -> list[Run]:
        sql = "SELECT * FROM runs"
        if active_only:
            sql += f" WHERE state NOT IN {TERMINAL_SQL}"
        sql += " ORDER BY created_at DESC LIMIT ?"
        return [map_run(r) for r in await self.db.fetchall(sql, (limit,))]

    async def for_ref(self, kind: str, ref_id: str, limit: int = 20) -> list[Run]:
        rows = await self.db.fetchall(
            "SELECT * FROM runs WHERE kind=? AND ref_id=? ORDER BY created_at DESC LIMIT ?",
            (kind, ref_id, limit),
        )
        return [map_run(r) for r in rows]

    async def create(
        self,
        *,
        kind: str,
        ref_id: str | None = None,
        session_id: str | None = None,
        effort: str = "medium",
        model: str | None = None,
    ) -> Run:
        run_id = new_id("r")
        now = now_iso()
        await self.db.execute(
            "INSERT INTO runs(id,kind,ref_id,session_id,state,effort,model,steps,usage,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,0,'{}',?,?)",
            (run_id, kind, ref_id, session_id, "queued", effort, model, now, now),
        )
        run = await self.get(run_id)
        assert run is not None
        self.bus.publish(
            "run.started",
            {"run_id": run_id, "kind": kind, "ref_id": ref_id, "session_id": session_id,
             "effort": effort, "model": model},
        )
        return run

    async def start(
        self,
        *,
        kind: str,
        runner: Callable[[RunHandle], Awaitable[Any]],
        ref_id: str | None = None,
        session_id: str | None = None,
        effort: str = "medium",
        model: str | None = None,
    ) -> Run:
        run = await self.create(
            kind=kind, ref_id=ref_id, session_id=session_id, effort=effort, model=model
        )
        handle = RunHandle(self, run)
        task = asyncio.create_task(self._supervise(handle, runner), name=f"run:{run.id}")
        self._tasks[run.id] = task
        task.add_done_callback(
            lambda _t: (
                self._tasks.pop(run.id, None),
                self._loops.pop(run.id, None),
                self._cancelled.discard(run.id),
            )
        )
        return run

    async def _supervise(self, handle: RunHandle, runner) -> None:
        try:
            await handle.set_state("executing")
            result = await runner(handle)
            # The runner may have swallowed a stop (e.g. a provider that ends
            # its stream instead of raising). Honour the sticky cancel.
            await handle.finish(
                "cancelled" if self.was_cancelled(handle.run.id) else "completed",
                result=result,
            )
        except asyncio.CancelledError:
            await handle.finish("cancelled")
        except Exception as exc:
            log.exception("run %s failed", handle.run.id)
            await handle.finish("failed", error=str(exc))

    def register_loop(self, run_id: str, loop) -> None:
        self._loops[run_id] = loop

    async def set_effort(self, run_id: str, effort: str) -> bool:
        """Change the effort of a live run; applied on the next model call.

        Effort only governs how deeply the model reasons — it never changes the
        step budget or any other brake, so this cannot shrink (or extend) the
        work a run is allowed to do.
        """
        if effort not in TERMINAL_EFFORTS:
            raise ValueError("invalid effort")
        await self.db.execute(
            "UPDATE runs SET effort=?, updated_at=? WHERE id=?", (effort, now_iso(), run_id)
        )
        row = await self.db.fetchone("SELECT ref_id, kind FROM runs WHERE id=?", (run_id,))
        loop = self._loops.get(run_id)
        if loop is not None:
            # Keep the in-memory handle (which the loop reads) in sync too.
            try:
                loop.handle.run.effort = effort
            except AttributeError:
                pass
        self.bus.publish(
            "run.effort",
            {"run_id": run_id, "effort": effort,
             "task_id": row["ref_id"] if row and row["kind"] == "task" else None},
        )
        return loop is not None

    def register_task(self, run_id: str, task_id: str) -> None:
        """Remember which task a run belongs to, for the interrupt endpoint."""
        self._task_ids[run_id] = task_id

    def task_for(self, run_id: str) -> str | None:
        return self._task_ids.get(run_id)

    def live_run_ids(self) -> set[str]:
        """Run ids actually executing in this process (in-memory asyncio task)."""
        live: set[str] = set()
        for run_id, task in self._tasks.items():
            if task.done() or task.cancelled() or task.cancelling():
                continue
            live.add(run_id)
        return live

    def live_run_for_task(self, task_id: str) -> str | None:
        for run_id, ref in self._task_ids.items():
            if ref != task_id:
                continue
            loop = self._loops.get(run_id)
            if loop is not None and getattr(loop, "_cancelled", False):
                continue  # cancelled: the supervisor is finalising it
            task = self._tasks.get(run_id)
            if task is not None:
                # `cancelling()` covers the window between cancel() and the
                # task actually stopping — it is no longer a live executor.
                if task.done() or task.cancelled() or task.cancelling():
                    continue
                return run_id
            if loop is not None and not getattr(loop, "_finished", False):
                return run_id
        return None

    async def cancel(self, run_id: str) -> bool:
        run = await self.get(run_id)
        if run is not None and run.state in TERMINAL:
            return False
        self._cancelled.add(run_id)
        loop = self._loops.get(run_id)
        if loop is not None:
            loop.cancel()
            return True
        task = self._tasks.get(run_id)
        if task and not task.done():
            task.cancel()
            return True
        run = await self.get(run_id)
        if run and run.state not in TERMINAL:
            await self.set_state(run_id, "cancelled")
            return True
        return False

    def was_cancelled(self, run_id: str) -> bool:
        return run_id in self._cancelled

    async def set_state(self, run_id: str, state: str, *, error: str | None = None) -> None:
        if state in TERMINAL and self.was_cancelled(run_id):
            # A cancelled run stays cancelled, whoever reports last.
            state = "cancelled"
        await self.db.execute(
            "UPDATE runs SET state=?, error=COALESCE(?, error), updated_at=? WHERE id=?",
            (state, error, now_iso(), run_id),
        )
        self.bus.publish("run.state", {"run_id": run_id, "state": state, "error": error})

    async def set_result(self, run_id: str, *, result: str | None = None, usage: dict | None = None,
                         steps: int | None = None, model: str | None = None) -> None:
        fields: dict[str, Any] = {"updated_at": now_iso()}
        if result is not None:
            fields["result"] = result
        if usage is not None:
            fields["usage"] = dumps(usage)
        if steps is not None:
            fields["steps"] = steps
        if model is not None:
            fields["model"] = model
        sets = ", ".join(f"{k}=?" for k in fields)
        await self.db.execute(f"UPDATE runs SET {sets} WHERE id=?", (*fields.values(), run_id))

    # ------------------------------------------------------------ history mirror

    async def save_history(self, run_id: str, history: list[dict[str, Any]]) -> None:
        await self.db.execute("DELETE FROM run_messages WHERE run_id=?", (run_id,))
        await self.db.executemany(
            "INSERT INTO run_messages(run_id, seq, role, content) VALUES(?,?,?,?)",
            [(run_id, i, h["role"], dumps(h["content"])) for i, h in enumerate(history)],
        )

    async def load_history(self, run_id: str) -> list[dict[str, Any]]:
        rows = await self.db.fetchall(
            "SELECT role, content FROM run_messages WHERE run_id=? ORDER BY seq", (run_id,)
        )
        return [{"role": r["role"], "content": loads(r["content"], r["content"])} for r in rows]


class RunHandle:
    """Passed to runners. Owns state transitions and live streaming."""

    def __init__(self, svc: RunService, run: Run):
        self.svc = svc
        self.run = run
        self.bus = svc.bus
        self.cancelled = False
        self.usage: dict[str, Any] = {}
        self.result_text: str | None = None
        self.finished = False

    @property
    def id(self) -> str:
        return self.run.id

    @property
    def kind(self) -> str:
        return self.run.kind

    @property
    def effort(self) -> str:
        return self.run.effort

    @property
    def ref_id(self) -> str | None:
        return self.run.ref_id

    @property
    def session_id(self) -> str | None:
        return self.run.session_id

    async def set_state(self, state: str) -> None:
        await self.svc.set_state(self.id, state)

    def publish(self, type: str, payload: dict[str, Any]) -> None:
        self.bus.publish(type, {"run_id": self.id, **payload})

    async def set_model(self, model: str) -> None:
        await self.svc.set_result(self.id, model=model)

    async def save_history(self, history: list[dict[str, Any]]) -> None:
        await self.svc.save_history(self.id, history)

    async def load_history(self) -> list[dict[str, Any]]:
        return await self.svc.load_history(self.id)

    async def finish(self, state: str, *, result: str | None = None, error: str | None = None) -> None:
        # A sticky cancel wins over any later terminal report: a stopped run
        # must never be persisted (or announced) as "completed".
        if state != "cancelled" and self.svc.was_cancelled(self.id):
            state = "cancelled"
        # The runner finalises an explicit verdict (cancelled, interrupted, or
        # failed with no output); `_supervise` then reports a generic
        # "completed" for every runner that returned. That late report must not
        # heal a deliberate verdict back into a success.
        if self.finished and state == "completed":
            return
        self.finished = True
        now = now_iso()
        await self.svc.db.execute(
            "UPDATE runs SET state=?, result=COALESCE(?, result), error=COALESCE(?, error),"
            " usage=?, finished_at=?, updated_at=? WHERE id=?",
            (state, result if result is not None else self.result_text, error,
             dumps(self.usage), now, now, self.id),
        )
        self.bus.publish(
            "run.completed",
            {"run_id": self.id, "status": state, "usage": self.usage, "error": error,
             "session_id": self.session_id, "ref_id": self.ref_id, "kind": self.kind},
        )
