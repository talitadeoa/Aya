"""Dreaming: nightly association pass over recent activity.

Not a summary of the conversation — it looks for connections, patterns and
hypotheses across projects, decisions and learnings, writes one dated note in
`dreams/`, and may leave follow-up suggestions as notifications.

Economical by construction: inputs are a bounded digest (last N messages of
recent sessions, open tasks, activity log) and the call runs on the `economical`
slot with effort=low. Each night is distinct; the digest is incremental.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from ..models import now_iso

log = logging.getLogger("aya.dreaming")

DREAM_SYSTEM = """You are Aya's dreaming layer. You are not summarising: you are associating.
Given a digest of recent work, produce a dream note in Markdown with exactly these sections:
## Seed (what fed this dream — one or two lines, factual)
## Patterns (recurring themes, tensions, or forces you notice across projects/decisions)
## Connections (non-obvious links between notes, projects, learnings)
## Hypotheses (testable guesses, clearly marked as hypotheses)
## Questions for {user} (at most three, concrete)
## Suggested next steps (at most three, each actionable and cheap)
Be concise. Distinguish facts from interpretation from hypothesis. Never invent events that
are not in the digest. Write in {language}.
"""


class DreamingService:
    def __init__(self, ctx):
        self.ctx = ctx
        self._running = asyncio.Lock()

    async def running(self) -> bool:
        return self._running.locked()

    async def dream(self, *, force: bool = False) -> dict:
        if self._running.locked():
            return {"status": "already-running"}
        async with self._running:
            return await self._dream()

    async def _dream(self) -> dict:
        ctx = self.ctx
        cfg = ctx.settings.get("dreaming", {})
        budget = int(cfg.get("max_input_chars", 60000))
        digest = await self._digest(budget)
        if not digest.strip():
            return {"status": "skipped", "reason": "nothing to dream about"}
        language = {"pt": "Brazilian Portuguese", "en": "English", "es": "Spanish",
                    "fr": "French", "zh": "Chinese"}.get(ctx.settings.get("language", "pt"), "Portuguese")
        prompt = DREAM_SYSTEM.format(user=ctx.settings.get("user_name") or "the user", language=language)
        text = await ctx.router.complete_text(
            prompt="Digest of recent work:\n\n" + digest + "\n\nWrite tonight's dream note.",
            system=prompt,
            effort="low",
            kind="classify",  # economical slot; this is associative light work
            max_tokens=1600,
        )
        if not text:
            return {"status": "skipped", "reason": "model returned nothing"}
        day = now_iso()[:10]
        stamp = datetime.now(UTC).strftime("%Y-%m-%d-%H%M")
        path = f"dreams/{stamp}.md"
        frontmatter = (
            f"---\ntitle: Sonho {day}\ndate: {day}\ntype: dream\n"
            f"generated_at: {now_iso()}\n---\n\n"
            f"> Camada de associação. Fatos vêm do digest; o resto é interpretação ou hipótese.\n\n"
        )
        note = await ctx.memory.write(path, frontmatter + text)
        # Observations that deserve the user's attention become a quiet notification.
        if "## Questions" in text or "## Suggested" in text:
            lines = [
                line.strip("- ").strip()
                for line in text.splitlines()
                if line.startswith("- ") and len(line) > 8
            ][:3]
            if lines:
                await ctx.notifications.create(
                    title="Sonho da noite: conexões novas",
                    body=" · ".join(lines)[:400],
                    level="info",
                    source="dream",
                )
        ctx.bus.publish("memory.updated", {"path": note["path"], "kind": "dream"})
        await ctx.memory.log_activity(f"dream → {path}")
        return {"status": "ok", "path": note["path"], "chars": len(text)}

    async def _digest(self, budget: int) -> str:
        """Compact, incremental digest assembled with SQL and the filesystem."""
        ctx = self.ctx
        parts: list[str] = []
        used = 0

        def add(block: str) -> bool:
            nonlocal used
            if used + len(block) > budget:
                return False
            parts.append(block)
            used += len(block)
            return True

        # 1. Recent sessions' user messages (last 3 days, capped).
        rows = await ctx.db.fetchall(
            "SELECT s.title, m.content, m.created_at FROM messages m JOIN sessions s ON s.id=m.session_id"
            " WHERE m.role='user' AND m.created_at >= date('now','-3 day')"
            " ORDER BY m.created_at DESC LIMIT 40"
        )
        if rows:
            block = "## Recent requests\n" + "\n".join(
                f"- [{r['created_at'][:16]}] ({r['title'][:30]}) {r['content'][:240]}" for r in rows
            ) + "\n"
            add(block)

        # 2. Open tasks and milestones.
        tasks = await ctx.projects.tasks(status="todo") + await ctx.projects.tasks(status="in_progress")
        if tasks:
            block = "## Open tasks\n" + "\n".join(
                f"- {t.title[:100]} [{t.status}/{t.effort}] project={t.project_id}" for t in tasks[:30]
            ) + "\n"
            add(block)

        # 3. Completed tasks in the window.
        done = [t for t in await ctx.projects.tasks(status="done") if (t.last_run_at or t.updated_at) >= _days_ago(3)]
        if done:
            add("## Recently completed\n" + "\n".join(f"- {t.title[:100]}" for t in done[:20]) + "\n")

        # 4. Activity log for the window.
        from datetime import timedelta

        for day_offset in range(3):
            day = (datetime.now(UTC).date() - timedelta(days=day_offset)).isoformat()
            note = await ctx.memory.read(f"activity/{day}.md")
            if note:
                add(f"## Activity {day}\n{note['content'][:2000]}\n")

        # 5. Automation outcomes.
        runs = await ctx.db.fetchall(
            "SELECT a.name, ar.state, ar.output, ar.created_at FROM automation_runs ar"
            " JOIN automations a ON a.id=ar.automation_id"
            " WHERE ar.created_at >= date('now','-3 day') ORDER BY ar.created_at DESC LIMIT 15"
        )
        if runs:
            add("## Automation results\n" + "\n".join(
                f"- {r['name']}: {r['state']} — {(r['output'] or '')[:120]}" for r in runs
            ) + "\n")

        # 6. Recent decisions/learnings notes (titles + first lines).
        tree = await ctx.memory.tree()
        for category in ("decisions", "learnings", "goals", "preferences"):
            cat = next((c for c in tree if c["category"] == category), None)
            if not cat:
                continue
            lines = []
            for n in cat["notes"][:8]:
                note = await ctx.memory.read(n["path"])
                if note:
                    first = " ".join(note["content"].split())[:160]
                    lines.append(f"- {note['title']}: {first}")
            if lines:
                add(f"## {category.title()}\n" + "\n".join(lines) + "\n")
        return "\n".join(parts)


def _days_ago(n: int) -> str:
    from datetime import timedelta

    return (datetime.now(UTC) - timedelta(days=n)).isoformat(timespec="seconds")
