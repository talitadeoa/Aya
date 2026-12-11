"""Specialised subagents. Each runs a bounded AgentLoop with a narrow tool set
and its own system prompt, on the `subagent` model slot, then returns a report.

Subagents never talk to the user directly; the parent consolidates. They share
the parent's workspace/project scope and cannot run tasks or delegate further.
"""

from __future__ import annotations

import logging

from . import tools as tools_mod
from .prompt import build_system_prompt

log = logging.getLogger("aya.subagents")

AGENTS: dict[str, dict] = {
    "research": {
        "title": "Research Agent",
        "system": (
            "You are the research subagent. Investigate the brief using memory (recall), "
            "the workspace (search_files/read_file) and web tools when configured. "
            "Return a compact report: findings, evidence, uncertainties, next actions. "
            "Do not change files or project state."
        ),
        "tools": ("recall", "read_memory_note", "read_file", "search_files", "list_dir", "web_search", "fetch_url"),
        "steps": 8,
    },
    "coding": {
        "title": "Coding Agent",
        "system": (
            "You are the coding subagent. Implement the brief precisely in the workspace. "
            "Read before editing, keep diffs minimal, follow existing conventions, and "
            "report files changed and how to verify."
        ),
        "tools": ("read_file", "write_file", "edit_file", "list_dir", "search_files", "run_command"),
        "steps": 16,
    },
    "review": {
        "title": "Review Agent",
        "system": (
            "You are the review subagent. Inspect the described changes/files for bugs, "
            "regressions, security issues and missing tests. Report only concrete findings "
            "with file:line, severity and a suggested fix. Read-only."
        ),
        "tools": ("read_file", "search_files", "list_dir", "run_command"),
        "steps": 8,
    },
    "docs": {
        "title": "Documentation Agent",
        "system": (
            "You are the documentation subagent. Write or update documentation in the "
            "workspace (README, guides, docstrings) based on the brief and the code. "
            "Be accurate; never document behaviour you did not verify."
        ),
        "tools": ("read_file", "write_file", "edit_file", "list_dir", "search_files"),
        "steps": 10,
    },
    "data": {
        "title": "Data Analysis Agent",
        "system": (
            "You are the data subagent. Analyse files/data in the workspace with small "
            "scripts (python). Report results, assumptions and limits compactly."
        ),
        "tools": ("read_file", "write_file", "list_dir", "search_files", "run_command"),
        "steps": 12,
    },
    "automation": {
        "title": "Automation Agent",
        "system": (
            "You are the automation subagent. Turn the brief into a deterministic, "
            "reusable automation: prefer shell/python/http over LLM calls. Return the "
            "automation spec as JSON {name, kind, trigger, action, description} and any "
            "script source, plus how to test it."
        ),
        "tools": ("read_file", "write_file", "list_dir", "search_files", "run_command"),
        "steps": 10,
    },
}

# Only these tools are exposed to subagents at all.
SUBAGENT_TOOLS = {
    "read_file", "write_file", "edit_file", "list_dir", "search_files", "run_command",
    "remember", "recall", "read_memory_note", "notify", "read_skill", "get_usage",
    "web_search", "fetch_url",
}


class SubagentService:
    def __init__(self, ctx):
        self.ctx = ctx

    async def run(self, *, agent: str, task: str, context: str = "", project_id: str | None = None,
                  parent_ctx: tools_mod.ToolContext | None = None) -> dict:
        spec = AGENTS.get(agent)
        if spec is None:
            raise ValueError(f"unknown subagent: {agent}")
        ctx = self.ctx
        effort = "medium"
        run = await ctx.runs.create(kind="task", ref_id=parent_ctx.run_id if parent_ctx else None,
                                    session_id=parent_ctx.session_id if parent_ctx else None,
                                    effort=effort, model=ctx.router.model_string(effort))
        project = await ctx.projects.get(project_id) if project_id else None
        memory = await ctx.memory.context_for(task, project_id=project_id)
        system = await build_system_prompt(
            ctx=ctx, project=project, memory_context=memory, effort=effort, mode=f"subagent:{agent}"
        )
        system += (
            f"\n\n## Role\n{spec['system']}\n"
            f"## Brief\n{task}\n"
            + (f"## Provided context\n{context}\n" if context else "")
            + "\nFinish with a final report. You cannot delegate further or run tasks."
        )
        allowed = set(spec["tools"]) & SUBAGENT_TOOLS & set(tools_mod.TOOLS)
        if not await ctx.providers_ready():
            allowed.discard("web_search")
            allowed.discard("fetch_url")
        parent_id = parent_ctx.run_id if parent_ctx else None
        ctx.bus.publish("subagent.started", {
            "run_id": run.id, "parent_run_id": parent_id,
            "agent": agent, "title": spec["title"], "task": task[:200],
        })
        handle = _SubHandle(ctx, run)
        loop = _SubLoop(
            ctx=ctx,
            handle=handle,
            system=system,
            allowed=allowed,
            max_steps=int(spec["steps"]),
        )
        try:
            result = await loop.run(task)
        finally:
            ctx.bus.publish("subagent.completed", {
                "run_id": run.id, "parent_run_id": parent_id, "agent": agent,
                "title": spec["title"], "ok": run.state != "failed",
            })
        await ctx.runs.set_result(run.id, result=result.text, usage={
            **loop.usage_totals, "cost_usd": round(loop.cost_total, 8)})
        await ctx.runs.set_state(run.id, "completed" if not result.error else "failed")
        return {
            "agent": agent,
            "ok": not result.error,
            "report": result.text,
            "tools_used": result.tool_calls,
            "error": result.error,
        }

    def list(self) -> list[dict]:
        return [{"key": k, **{kk: vv for kk, vv in v.items() if kk != "system"}} for k, v in AGENTS.items()]


class _SubHandle:
    def __init__(self, ctx, run):
        self.svc = ctx.runs
        self.run = run
        self.usage: dict = {}
        self.result_text = None

    @property
    def id(self) -> str:
        return self.run.id

    @property
    def effort(self) -> str:
        return self.run.effort

    @property
    def session_id(self):
        return self.run.session_id

    async def set_model(self, model: str) -> None:
        await self.svc.set_result(self.id, model=model)

    async def save_history(self, history) -> None:
        await self.svc.save_history(self.id, history)


class _SubLoop:
    """Thin wrapper that runs a normal AgentLoop with a restricted tool set."""

    def __init__(self, *, ctx, handle, system, allowed: set[str], max_steps: int):
        from .runtime import AgentLoop

        self._loop = AgentLoop(
            ctx=ctx,
            handle=handle,
            system=system,
            mode="subagent",
            tool_ctx=tools_mod.ToolContext(
                ctx=ctx, run_id=handle.id, session_id=handle.session_id, effort=handle.effort
            ),
            max_steps=max_steps,
            allowed_tools=allowed,
        )

    async def run(self, task: str):
        return await self._loop.run(task)

    @property
    def usage_totals(self):
        return self._loop.usage_totals

    @property
    def cost_total(self):
        return self._loop.cost_total
