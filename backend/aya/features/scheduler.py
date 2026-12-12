"""Single background loop: automations, proactivity, dreaming, checkpoints.

Deterministic work only — the loop itself never calls an LLM. Each subsystem
decides whether a model call is warranted, and services that use it are
rate-limited by design (dreaming once/night, proactivity with quiet hours).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime

log = logging.getLogger("aya.scheduler")


class Scheduler:
    def __init__(self, ctx):
        self.ctx = ctx
        self._task: asyncio.Task | None = None
        self._background: set[asyncio.Task] = set()
        self._last_dream_day: str | None = None
        self._last_checkpoint_hour: str | None = None

    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._task = asyncio.create_task(self._loop(), name="aya:scheduler")
        log.info("scheduler started")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def _loop(self) -> None:
        while True:
            try:
                await self._tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("scheduler tick failed")
            interval = int(self.ctx.settings.get("automations", {}).get("tick_seconds", 30) or 30)
            await asyncio.sleep(max(5, interval))

    async def _tick(self) -> None:
        now = datetime.now()
        await self.ctx.automations.tick()
        if self.ctx.projects:
            await self._reconcile_tasks()
        if self.ctx.proactivity:
            await self.ctx.proactivity.tick()
        if self.ctx.dreaming:
            await self._maybe_dream(now)
        if self.ctx.checkpoints:
            await self._maybe_checkpoint(now)

    async def _reconcile_tasks(self) -> None:
        """A task must never stay stuck in `executing` after its run is gone.

        Covers a process that stopped mid-run (deploy, crash, laptop asleep) and
        any run whose loop ended without finalising the task. Deterministic —
        no model calls."""
        try:
            fixed = await self.ctx.projects.reconcile_stale_runs(
                live_run_ids=self.ctx.runs.live_run_ids() if self.ctx.runs else set()
            )
            if fixed:
                log.info("reconciled %s stale task run(s)", fixed)
        except Exception:
            log.exception("task reconciliation failed")

    async def _maybe_dream(self, now: datetime) -> None:
        cfg = self.ctx.settings.get("dreaming", {})
        if not cfg.get("enabled", True):
            return
        target = str(cfg.get("time") or "02:02")
        hh, _, mm = target.partition(":")
        try:
            due = now.hour == int(hh) and now.minute >= int(mm or 0)
        except ValueError:
            due = False
        day = now.date().isoformat()
        if due and self._last_dream_day != day and not await self.ctx.dreaming.running():
            self._last_dream_day = day
            self._spawn(self.ctx.dreaming.dream())

    async def _maybe_checkpoint(self, now: datetime) -> None:
        cfg = self.ctx.settings.get("checkpoints", {})
        if not cfg.get("enabled", True):
            return
        hour_key = f"{now.date().isoformat()}-{now.hour}"
        if now.minute < 5 or self._last_checkpoint_hour == hour_key:
            return
        self._last_checkpoint_hour = hour_key
        try:
            await self.ctx.proactivity.maybe_checkpoint()
        except Exception:
            log.exception("checkpoint failed")
