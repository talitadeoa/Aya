"""Proactivity: Aya decides when to speak first.

Deterministic checks produce *signals* (overdue tasks, stalled projects,
failed automations, finished runs). A signal is promoted to a notification
only if it clears the policy: proactivity enabled, inside allowed hours,
under the daily cap, and past the minimum interval. A cheap LLM call is used
only to phrase/prioritise a batch of signals, not to find them.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

log = logging.getLogger("aya.proactivity")

WEEKDAYS = {i: w for i, w in enumerate(["mon", "tue", "wed", "thu", "fri", "sat", "sun"])}


class ProactivityService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.bus = ctx.bus
        self._last_at: datetime | None = None
        self._today_count_hash: dict[str, int] = {}
        self._last_checkpoint: datetime | None = None

    # ------------------------------------------------------------ policy

    def _cfg(self) -> dict:
        return self.ctx.settings.get("proactivity", {})

    def _in_quiet_hours(self, now: datetime) -> bool:
        cfg = self._cfg()
        start, end = cfg.get("quiet_start", "23:00"), cfg.get("quiet_end", "07:30")
        try:
            sh, sm = map(int, start.split(":"))
            eh, em = map(int, end.split(":"))
        except ValueError:
            return False
        start_m, end_m = sh * 60 + sm, eh * 60 + em
        now_m = now.hour * 60 + now.minute
        if start_m <= end_m:
            return start_m <= now_m < end_m
        return now_m >= start_m or now_m < end_m  # crosses midnight

    async def _daily_count(self) -> int:
        row = await self.db.fetchone(
            "SELECT COUNT(*) AS c FROM notifications WHERE source='proactive' AND created_at >= date('now')"
        )
        return int(row["c"]) if row else 0

    async def allowed(self, now: datetime | None = None) -> bool:
        now = now or datetime.now()
        cfg = self._cfg()
        if not cfg.get("enabled", True):
            return False
        if self._in_quiet_hours(now):
            return False
        if await self._daily_count() >= int(cfg.get("max_per_day", 4)):
            return False
        min_interval = int(cfg.get("min_interval_min", 120))
        return not (self._last_at and now - self._last_at < timedelta(minutes=min_interval))

    async def emit(self, *, title: str, body: str, level: str = "info") -> bool:
        if not await self.allowed():
            return False
        await self.ctx.notifications.create(title=title, body=body, level=level, source="proactive")
        self._last_at = datetime.now()
        await self.ctx.telegram.broadcast(title=title, body=body, level=level)
        return True

    # ------------------------------------------------------------ signals

    async def signals(self) -> list[dict]:
        """Deterministic scan. No LLM, cheap SQL comparisons."""
        ctx = self.ctx
        out: list[dict] = []
        now = datetime.now(UTC)
        stall_days = 7
        tasks = await ctx.projects.tasks()
        active_projects = {p.id: p for p in await ctx.projects.list() if p.status == "active"}
        # 1. Overdue / stale in-progress tasks.
        for t in tasks:
            if t.status == "in_progress" and t.updated_at < (now - timedelta(days=2)).isoformat():
                out.append({"key": f"stale-task:{t.id}", "level": "info",
                            "title": f"Tarefa parada: {t.title}",
                            "body": "Está em andamento há mais de 2 dias sem atualização."})
        # 2. Projects with no done task in a week and open work.
        for pid, p in active_projects.items():
            project_tasks = [t for t in tasks if t.project_id == pid]
            if not project_tasks:
                continue
            recent_done = [
                t for t in project_tasks
                if t.status == "done" and (t.updated_at or "") >= (now - timedelta(days=stall_days)).isoformat()
            ]
            open_count = sum(1 for t in project_tasks if t.status in ("todo", "in_progress"))
            if not recent_done and open_count >= 3:
                out.append({"key": f"stalled:{pid}", "level": "info",
                            "title": f"Projeto sem progresso: {p.name}",
                            "body": f"{open_count} tarefas abertas, nenhuma concluída em {stall_days} dias."})
        # 3. Automations failing.
        rows = await self.db.fetchall(
            "SELECT id, name, last_status FROM automations WHERE enabled=1 AND last_status='error'"
        )
        for r in rows:
            out.append({"key": f"automation-failing:{r['id']}", "level": "warning",
                        "title": f"Automação falhando: {r['name']}",
                        "body": "A última execução terminou com erro. Veja o histórico no card de automações."})
        # 4. Finished task runs not yet seen (completed in last day, no notification of type task).
        recent = await self.db.fetchall(
            "SELECT r.id, t.title, r.state FROM runs r JOIN tasks t ON t.id=r.ref_id"
            " WHERE r.kind='task' AND r.finished_at >= datetime('now','-1 day') AND r.state='completed'"
        )
        for r in recent[:3]:
            seen = await self.db.fetchone(
                "SELECT 1 FROM notifications WHERE source='proactive' AND body LIKE ?", (f"%{r['title'][:40]}%",)
            )
            if not seen:
                out.append({"key": f"run-done:{r['id']}", "level": "success",
                            "title": f"Execução concluída: {r['title']}",
                            "body": "Uma execução em background terminou. Revise o resultado no dashboard."})
        return out

    async def tick(self) -> None:
        """Called by the scheduler every few minutes; emits at most one batch."""
        cfg = self._cfg()
        if not cfg.get("enabled", True):
            return
        if not await self.allowed():
            return
        try:
            sigs = await self.signals()
        except Exception:
            log.exception("signal scan failed")
            return
        # Suppress signals already notified (by title prefix) in the last 3 days.
        fresh = []
        for s in sigs:
            seen = await self.db.fetchone(
                "SELECT 1 FROM notifications WHERE title=? AND created_at >= datetime('now','-3 day')",
                (s["title"],),
            )
            if not seen:
                fresh.append(s)
        if not fresh:
            return
        top = fresh[0]
        extra = f" (+{len(fresh) - 1} outros sinais)" if len(fresh) > 1 else ""
        await self.emit(title=top["title"] + extra, body=top["body"], level=top["level"])

    # ------------------------------------------------------------ checkpoints

    async def maybe_checkpoint(self) -> None:
        """Hourly glance at goals; one economical LLM call at most every 4h."""
        cfg = self._cfg()
        if not cfg.get("enabled", True):
            return
        now = datetime.now()
        if self._last_checkpoint and now - self._last_checkpoint < timedelta(hours=4):
            return
        self._last_checkpoint = now
        goals = await self.ctx.memory.tree()
        goal_cat = next((c for c in goals if c["category"] == "goals"), None)
        if not goal_cat or not goal_cat["notes"]:
            return
        if not await self.allowed(now):
            return
        notes = "\n\n".join(
            (await self.ctx.memory.read(n["path"]) or {}).get("content", "")[:600] for n in goal_cat["notes"][:4]
        )
        tasks = [t.title for t in await self.ctx.projects.tasks(status="todo")][:20]
        prompt = (
            "Goals:\n" + notes + "\n\nOpen tasks:\n- " + "\n- ".join(tasks) +
            "\n\nIf any open task directly advances a goal and looks timely, respond in ONE short "
            "Portuguese sentence naming the task and why now. If nothing is clearly actionable, "
            "respond exactly: NOTHING."
        )
        try:
            text = await self.ctx.router.complete_text(
                prompt=prompt,
                system="You are Aya's quiet goal-tracking layer. Be precise and conservative.",
                effort="low", kind="classify", max_tokens=120,
            )
        except Exception:
            log.exception("checkpoint model call failed")
            return
        text = text.strip()
        if not text or "NOTHING" in text or len(text) < 12:
            return
        await self.emit(title="Um próximo passo que vale a pena", body=text, level="info")
