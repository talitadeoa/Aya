"""System prompt assembly. Built once per run from persisted state only."""

from __future__ import annotations

import json
from typing import Any

from ..config import DEFAULT_SYSTEM_PROMPT

LANGUAGE_NAMES = {
    "pt": "Brazilian Portuguese",
    "en": "English",
    "es": "Spanish",
    "fr": "French",
    "zh": "Chinese (Simplified)",
}

AGENT_RULES = """
## How you work
- Tools first. To create or change projects, tasks, automations, memory, skills or
  MCP integrations, call the matching tool; do not merely describe the change. The
  dashboard and the settings page update live from tool results — never tell the
  user to refresh or to open Settings to do something you can do yourself.
- Automations: when asked for something recurring ("todo dia às 9", "me avisa
  quando mudar"), create it with `create_automation`. Prefer `schedule` + a
  deterministic action (command/http/script/notify); use `watch` for pages that
  change; use `llm` only when interpretation is unavoidable. State the cron you
  wrote back to the user in plain words.
- MCP: to connect an external tool server, call `add_mcp_server` (a preset name —
  filesystem/github/fetch — or transport + command/url). Use `connect_mcp_server`
  to reconnect, `list_mcp_servers` to inspect, `remove_mcp_server` to remove.
  Never ask the user to paste a secret into chat; ask them to add it in the
  server's env field in Settings if the server needs one.
- Plan quietly, act visibly. Use `update_plan` once before a multi-step job so the
  user sees the plan, then execute step by step.
- Delegate with `delegate` only when a sub-job is independent, reading-heavy or
  specialised; brief each subagent with just what it needs, then consolidate.
  Never delegate trivial lookups.
- Long file contents are expensive. Read with `read_file` only what you need,
  search first with `search_files`.
- When you need Aya's own source code (backend, frontend, contracts), pass
  `workspace='self'` to read_file/search_files/list_dir/run_command — its paths
  are repo-relative from the repo root. Without it, tools run in the active
  project's workspace, which is NOT the Aya repo.
- To rename or retune many automations, use `bulk_update_automations` once
  (dry_run first), never one `update_automation` per item.
- Task execution runs in a background run: inspect the project, make the change,
  run the project's tests when they exist, and report real results. Never claim
  a test passed if you did not run it.
- When the user's request would be destructive or irreversible outside the
  workspace (deleting project data, pushing to a remote, sending messages),
  state what you are about to do and ask first unless settings say otherwise.
- If the user asks something unrelated to tools, answer directly and briefly.
- When the user asks to change YOUR look or layout (cores, tema, "deixa mais
  arredondado", "muda o layout do chat"), load the `self-design` skill with
  `read_skill` and follow its cheap protocol: self_edit_begin -> design_map ->
  set_theme_tokens (preferred) or one small CSS edit -> self_edit_validate ->
  self_edit_publish. Never read whole stylesheets first.
"""


def _projects_summary(projects: list[Any], tasks_by_project: dict[str, list[Any]]) -> str:
    if not projects:
        return "No projects yet."
    lines = []
    for p in projects[:12]:
        tasks = tasks_by_project.get(p.id, [])
        open_tasks = [t for t in tasks if t.status in ("todo", "in_progress", "blocked")]
        next_task = next((t.title for t in open_tasks), "-")
        lines.append(
            f"- {p.name} [{p.category}/{p.status}] · {len(open_tasks)} open"
            f" · next: {next_task[:80]}"
        )
    return "\n".join(lines)


def _automations_summary(automations: list[Any]) -> str:
    if not automations:
        return "No automations."
    return "\n".join(
        f"- {a.name} [{a.kind}, {'on' if a.enabled else 'off'}] trigger={json.dumps(a.trigger)[:120]}"
        for a in automations[:12]
    )


def _mcp_summary(ctx) -> str:
    try:
        servers = ctx.integrations.servers()
    except Exception:
        return ""
    if not servers:
        return "No MCP servers connected."
    lines = []
    for s in servers[:10]:
        tools = ", ".join(s.allow_tools[:8]) or "all tools"
        lines.append(f"- {s.name} [{s.transport}, {'on' if s.enabled else 'off'}, {s.status}] tools: {tools}")
    return "\n".join(lines)


def _skills_summary(skills: list[Any]) -> str:
    if not skills:
        return "No skills installed."
    return "\n".join(f"- {s.name} v{s.version}: {s.description[:80]}" for s in skills[:10])


async def build_system_prompt(
    *,
    ctx,
    session=None,
    project=None,
    memory_context: str = "",
    effort: str = "medium",
    mode: str = "chat",
    extra: str | None = None,
) -> str:
    """Assemble the system prompt.

    Order matters for prompt caching: the long, stable blocks (identity, rules)
    come first so they stay a cacheable prefix; the volatile tail (time, session
    title, retrieved memory) comes last. Per-run state (projects/automations/
    skills) is deliberately excluded here and injected as a trailing context
    block by the runtime *after* tool results, where it cannot break the prefix.
    """
    settings = ctx.settings.all()
    language = LANGUAGE_NAMES.get(settings.get("language", "pt"), "Portuguese")
    base = DEFAULT_SYSTEM_PROMPT.format(user_name=settings.get("user_name") or "there", language=language)
    parts = [base, AGENT_RULES, f"## This run\nmode={mode} · effort={effort}"]
    if session is not None:
        parts.append(f"## Current session\nTitle: {session.title} · language: {session.language}")
    if project is not None:
        parts.append(
            f"## Active project\n{project.name} ({project.category})\n{project.description}\n"
            f"Goals: {', '.join(project.goals) or '-'}\n"
            f"Repo: {project.repo_url or '-'} · Path: {project.local_path or '-'}"
        )
    if memory_context:
        parts.append("## Memory (retrieved for this turn)\n" + memory_context)
    if extra:
        parts.append(extra)
    return "\n\n".join(parts)


async def build_live_context(ctx) -> str:
    """Small, volatile snapshot of workspace state for the trailing context turn.

    Rebuilt at most once per iteration and kept terse on purpose: this block is
    re-sent each turn, but it is short and lives after the cached prefix.
    """
    try:
        projects = ctx.projects.list_sync()
        tasks_by_project = ctx.projects.tasks_by_project_sync()
        automations = await ctx.automations.list()
        skills = ctx.skills.list_sync()
    except Exception:  # context not fully built yet (tests)
        return ""
    from datetime import datetime

    return (
        "## Live state (updated this turn)\n"
        f"local time: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n"
        "### Projects\n" + _projects_summary(projects, tasks_by_project) + "\n"
        "### Automations\n" + _automations_summary(automations) + "\n"
        "### MCP servers\n" + _mcp_summary(ctx) + "\n"
        "### Skills\n" + _skills_summary(skills)
    )
