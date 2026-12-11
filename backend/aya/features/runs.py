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

TERMINAL = {"completed", "failed", "cancelled"}


class RunService:
    def __init__(self, db, bus: EventBus):
        self.db = db
        self.bus = bus
        self._tasks: dict[str, asyncio.Task] = {}
        self._loops: dict[str, Any] = {}

    async def get(self, run_id: str) -> Run | None:
        row = await self.db.fetchone("SELECT * FROM runs WHERE id=?", (run_id,))
        return map_run(row) if row else None

    async def list(self, *, active_only: bool = False, limit: int = 50) -> list[Run]:
        sql = "SELECT * FROM runs"
        if active_only:
            sql += " WHERE state NOT IN ('completed','failed','cancelled')"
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
        task.add_done_callback(lambda _t: (self._tasks.pop(run.id, None), self._loops.pop(run.id, None)))
        return run

    async def _supervise(self, handle: RunHandle, runner) -> None:
        try:
            await handle.set_state("executing")
            result = await runner(handle)
            await handle.finish("completed", result=result)
        except asyncio.CancelledError:
            await handle.finish("cancelled")
        except Exception as exc:
            log.exception("run %s failed", handle.run.id)
            await handle.finish("failed", error=str(exc))

    def register_loop(self, run_id: str, loop) -> None:
        self._loops[run_id] = loop

    async def cancel(self, run_id: str) -> bool:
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

    async def set_state(self, run_id: str, state: str, *, error: str | None = None) -> None:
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
