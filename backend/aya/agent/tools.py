"""Tool registry and built-in tools.

Tool = {name, description, input_schema, handler, ctx: ToolContext, flags}.
`ctx.dangerous` marks side-effectful filesystem/bash tools (the runtime records
them in the audit log; they stay within configured workspaces).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..models import TaskCreate, TaskUpdate
from ..security import confine_path

log = logging.getLogger("aya.tools")

MISSING = object()


@dataclass
class ToolContext:
    ctx: Any
    session_id: str | None = None
    run_id: str | None = None
    project_id: str | None = None
    automation_id: str | None = None
    effort: str = "medium"
    agent_name: str = "aya"
    # Automation specs can opt out with `"telegram": false`; mirrors the action
    # paths (`notify`, `llm` with notify_if_signal) for tool-issued notices.
    telegram_enabled: bool = True
    emit: Callable[[str, dict], Any] | None = None

    def workspace(self, project_id: str | None = None) -> Path:
        pid = project_id or self.project_id
        if pid == "__self__":
            return self.ctx.config.repo_root
        if pid:
            project = self.ctx.projects.get_cached(pid)
            if project and project.local_path:
                return Path(project.local_path).expanduser()
        root = self.ctx.settings.get("workspaces", {}).get("default_dir")
        if root:
            return Path(root).expanduser()
        return self.ctx.config.workspaces_dir


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[[dict[str, Any], ToolContext], Awaitable[Any]]
    dangerous: bool = False
    contexts: tuple[str, ...] = ("chat", "task", "automation", "subagent")
    permission: str | None = None
    category: str = "core"


TOOLS: dict[str, Tool] = {}


def tool(
    name: str,
    description: str,
    schema: dict[str, Any],
    *,
    dangerous: bool = False,
    contexts: tuple[str, ...] = ("chat", "task", "automation", "subagent"),
    permission: str | None = None,
    category: str = "core",
):
    def decorator(fn):
        TOOLS[name] = Tool(
            name=name,
            description=description.strip(),
            input_schema=schema,
            handler=fn,
            dangerous=dangerous,
            contexts=contexts,
            permission=permission,
            category=category,
        )
        return fn

    return decorator


def schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def defs_for_context(mode: str) -> list[dict[str, Any]]:
    out = []
    for t in TOOLS.values():
        if mode in t.contexts:
            out.append(
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.input_schema,
                    "category": t.category,  # stripped before the API call
                }
            )
    return out


def api_defs(mode: str) -> list[dict[str, Any]]:
    return [{k: v for k, v in d.items() if k != "category"} for d in defs_for_context(mode)]


async def api_defs_async(mode: str, tctx: ToolContext | None = None) -> list[dict[str, Any]]:
    """Built-in tools plus tools from MCP servers the user has asked for.

    MCP tools are namespaced (`mcp__server__tool`). Every ENABLED server
    contributes its allow-listed tool names even when cold: the names + short
    descriptions are what let the model know the capability exists, and the
    client connects on demand when one of those tools is actually called
    (`execute` -> `ensure_connected`). The prompt stays bounded by the server's
    allow list (max 25 per server), so an idle server costs a few lines.
    """
    defs = api_defs(mode)
    if tctx is None or mode not in ("chat", "task", "subagent", "automation"):
        return defs
    integrations = getattr(tctx.ctx, "integrations", None)
    if integrations is None:
        return defs
    # Two saved servers may share a name (the same agenda added twice, say), and
    # they then publish identical `mcp__<server>__<tool>` names. Providers reject
    # a tool list with repeated function names (opendesign answers 400
    # upstream_error), which used to break every chat turn. First definition wins.
    seen = {d["name"] for d in defs}
    try:
        for tool_info in await integrations.tools_for_prompt():
            name = tool_info["qualified"]
            if name in seen:
                continue
            seen.add(name)
            schema = tool_info["input_schema"]
            if not isinstance(schema, dict) or schema.get("type") != "object":
                schema = {"type": "object", "properties": {}}
            defs.append(
                {
                    "name": name,
                    "description": tool_info["description"],
                    "input_schema": schema,
                }
            )
    except Exception:
        pass
    return defs


async def execute(name: str, args: dict[str, Any], tctx: ToolContext) -> tuple[str, bool]:
    """Run a tool; returns (text result for the model, is_error)."""
    if name.startswith("mcp__"):
        if tctx.emit:
            tctx.emit("run.tool", {"tool": name, "status": "running", "input": _trim(args)})
        try:
            text = await _call_mcp(name, args or {}, tctx)
        except Exception as exc:
            if tctx.emit:
                tctx.emit("run.tool", {"tool": name, "status": "error", "output": str(exc)[:300]})
            return f"Error: {exc}", True
        if tctx.emit:
            tctx.emit("run.tool", {"tool": name, "status": "ok", "output": text[:300]})
        return text, False
    t = TOOLS.get(name)
    if t is None:
        return f"Unknown tool: {name}", True
    if tctx.emit:
        tctx.emit("run.tool", {"tool": name, "status": "running", "input": _trim(args)})
    try:
        result = await t.handler(args, tctx)
        text = json.dumps(result, ensure_ascii=False) if isinstance(result, (dict, list)) else str(result)
    except Exception as exc:
        log.warning("tool %s failed: %s", name, exc)
        if tctx.emit:
            tctx.emit("run.tool", {"tool": name, "status": "error", "input": _trim(args), "output": str(exc)[:400]})
        return f"Error: {exc}", True
    if tctx.emit:
        tctx.emit("run.tool", {"tool": name, "status": "ok", "input": _trim(args), "output": text[:400]})
    return text, False


def _trim(value: Any, limit: int = 600) -> Any:
    if isinstance(value, dict):
        return {k: _trim(v, limit) for k, v in list(value.items())[:20]}
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + "…"
    return value


async def _call_mcp(name: str, args: dict[str, Any], tctx: ToolContext) -> str:
    """Call one MCP tool, connecting its server on demand if the client is cold."""
    integrations = tctx.ctx.integrations
    server = integrations.server_for_tool(name)
    if server is not None and not integrations.is_connected(server.id):
        if not await integrations.ensure_connected(server):
            fresh = integrations.server_for_tool(name) or server
            raise RuntimeError(fresh.error or f"MCP server '{server.name}' could not start")
    return await integrations.call(name, args)


# ------------------------------------------------------------------ projects

@tool(
    "create_project",
    "Create a project on the dashboard. Use for any initiative the user wants to track: "
    "repos, music/video generators, research, studies, automations, personal projects. "
    "Call this when the user asks to start or set up a new project.",
    schema(
        {
            "name": {"type": "string", "description": "Short project name"},
            "description": {"type": "string"},
            "category": {
                "type": "string",
                "enum": ["software", "music", "video", "research", "study", "automation", "personal", "general"],
            },
            "goals": {"type": "array", "items": {"type": "string"}},
            "repo_url": {"type": "string", "description": "GitHub URL, if any"},
            "local_path": {"type": "string", "description": "Absolute path to a local folder, if any"},
            "project_id": {"type": "string", "description": "Ignored; for compatibility"},
        },
        ["name"],
    ),
    category="projects",
)
async def create_project(args: dict, tctx: ToolContext):
    from ..models import ProjectCreate

    data = ProjectCreate(
        name=args["name"],
        description=args.get("description", ""),
        category=args.get("category", "general"),
        goals=args.get("goals", []),
        repo_url=args.get("repo_url"),
        local_path=args.get("local_path"),
    )
    return (await tctx.ctx.projects.create(data)).model_dump()


@tool(
    "update_project",
    "Change a project's fields (status, description, goals, repo, path). Call when the "
    "user says a project is paused/done, renames it, or wants details changed.",
    schema(
        {
            "project_id": {"type": "string"},
            "name": {"type": "string"},
            "description": {"type": "string"},
            "status": {"type": "string", "enum": ["active", "paused", "done", "archived"]},
            "category": {"type": "string"},
            "goals": {"type": "array", "items": {"type": "string"}},
            "repo_url": {"type": "string"},
            "local_path": {"type": "string"},
        },
        ["project_id"],
    ),
    category="projects",
)
async def update_project(args: dict, tctx: ToolContext):
    from ..models import ProjectUpdate

    pid = args.pop("project_id")
    update = ProjectUpdate(**{k: v for k, v in args.items() if v is not None})
    result = await tctx.ctx.projects.update(pid, update)
    if result is None:
        raise ValueError(f"project not found: {pid}")
    return result.model_dump()


@tool(
    "list_projects",
    "List projects with open-task counts. Call before answering questions about the "
    "user's work, and before creating a project that may already exist.",
    schema({"status": {"type": "string"}, "limit": {"type": "integer"}}),
    category="projects",
)
async def list_projects(args: dict, tctx: ToolContext):
    projects = await tctx.ctx.projects.list(status=args.get("status"))
    out = []
    for p in projects[: int(args.get("limit", 20))]:
        tasks = await tctx.ctx.projects.tasks(p.id)
        out.append(
            {
                "id": p.id,
                "name": p.name,
                "status": p.status,
                "category": p.category,
                "open_tasks": sum(1 for t in tasks if t.status in ("todo", "in_progress", "blocked")),
                "tasks_done": sum(1 for t in tasks if t.status == "done"),
            }
        )
    return out


# ------------------------------------------------------------------ tasks

@tool(
    "create_task",
    "Add a task (or subtask) to a project. Tasks are runnable from the dashboard with "
    "an effort selector. Call for any 'add a task to...' request. Include concrete, "
    "actionable descriptions; the task runner will implement them later.",
    schema(
        {
            "title": {"type": "string"},
            "description": {"type": "string", "description": "What must be done, acceptance criteria"},
            "project_id": {"type": "string", "description": "Omit to use the active project"},
            "parent_id": {"type": "string", "description": "Set to create a subtask"},
            "priority": {"type": "integer", "enum": [1, 2, 3, 4], "description": "1 low .. 4 urgent"},
            "effort": {"type": "string", "enum": ["low", "medium", "high", "xhigh"]},
            "depends_on": {"type": "array", "items": {"type": "string"}},
            "milestone": {"type": "string"},
            "due_at": {"type": "string", "description": "ISO date/time the task is due (optional)"},
        },
        ["title"],
    ),
    category="tasks",
)
async def create_task(args: dict, tctx: ToolContext):
    data = TaskCreate(
        title=args["title"],
        description=args.get("description", ""),
        project_id=args.get("project_id") or tctx.project_id,
        parent_id=args.get("parent_id"),
        priority=int(args.get("priority", 2)),
        effort=args.get("effort", "medium"),
        depends_on=args.get("depends_on", []),
        milestone=args.get("milestone"),
        due_at=args.get("due_at"),
    )
    return await tctx.ctx.projects.create_task(data).model_dump()


@tool(
    "update_task",
    "Change a task's status, priority, effort, description or milestone. Use "
    "status='done' when the user reports completion, or to convert work into a milestone "
    "set milestone=<name>.",
    schema(
        {
            "task_id": {"type": "string"},
            "title": {"type": "string"},
            "description": {"type": "string"},
            "status": {"type": "string", "enum": ["todo", "in_progress", "done", "blocked", "cancelled"]},
            "priority": {"type": "integer"},
            "effort": {"type": "string", "enum": ["low", "medium", "high", "xhigh"]},
            "milestone": {"type": "string"},
            "depends_on": {"type": "array", "items": {"type": "string"}},
            "due_at": {"type": "string", "description": "ISO date/time the task is due ('' clears it)"},
        },
        ["task_id"],
    ),
    category="tasks",
)
async def update_task(args: dict, tctx: ToolContext):
    tid = args.pop("task_id")
    update = TaskUpdate(**{k: v for k, v in args.items() if v is not None})
    result = await tctx.ctx.projects.update_task(tid, update)
    if result is None:
        raise ValueError(f"task not found: {tid}")
    return result.model_dump()


@tool(
    "list_tasks",
    "List tasks, optionally filtered by project or status. Call before answering "
    "'what is next' questions.",
    schema(
        {
            "project_id": {"type": "string"},
            "status": {"type": "string", "enum": ["todo", "in_progress", "done", "blocked", "cancelled"]},
            "limit": {"type": "integer"},
        }
    ),
    category="tasks",
)
async def list_tasks(args: dict, tctx: ToolContext):
    tasks = await tctx.ctx.projects.tasks(
        args.get("project_id") or tctx.project_id, status=args.get("status")
    )
    return [
        {"id": t.id, "title": t.title, "status": t.status, "priority": t.priority,
         "effort": t.effort, "milestone": t.milestone, "project_id": t.project_id,
         "due_at": t.due_at}
        for t in tasks[: int(args.get("limit", 50))]
    ]


@tool(
    "run_task",
    "Start executing a task now in the background with a chosen effort level. The task "
    "runner plans, edits the workspace and validates. Call when the user says 'execute' "
    "or 'implement' a task.",
    schema(
        {
            "task_id": {"type": "string"},
            "effort": {"type": "string", "enum": ["low", "medium", "high", "xhigh"]},
        },
        ["task_id"],
    ),
    category="tasks",
)
async def run_task(args: dict, tctx: ToolContext):
    task = await tctx.ctx.projects.get_task(args["task_id"])
    if task is None:
        raise ValueError("task not found")
    run = await tctx.ctx.runtime.start_task_run(
        task, args.get("effort") or task.effort, session_id=tctx.session_id
    )
    return {"run_id": run.id, "state": run.state, "task_id": task.id}


# ------------------------------------------------------------------ automations

@tool(
    "create_automation",
    "Create a recurring automation. Prefer deterministic kinds: 'schedule' with a cron "
    "trigger, or 'watch' that checks URLs/files and only calls the LLM when something "
    "changed. Use kind='prompt' only when interpretation is unavoidable. Always write "
    "automations as small, inspectable specs.",
    schema(
        {
            "name": {"type": "string"},
            "description": {"type": "string"},
            "kind": {"type": "string", "enum": ["schedule", "watch", "prompt"]},
            "trigger": {
                "type": "object",
                "description": "schedule: {cron:'0 9 * * 1', tz?}. watch: {urls:[...], selector?, every_min?}. prompt: {cron}.",
            },
            "action": {
                "type": "object",
                "description": "schedule/watch: {type:'command'|'http'|'script'|'llm'|'mcp'|'notify', ...}. "
                "command: {command}. script: {language:'python', source}. http: {url,method?}. "
                "llm: {prompt, effort?}. mcp: {server, tool, arguments?, context_field?} to call an "
                "MCP tool deterministically. notify: {title, body}.",
            },
            "enabled": {"type": "boolean"},
        },
        ["name", "kind", "trigger", "action"],
    ),
    category="automations",
)
async def create_automation(args: dict, tctx: ToolContext):
    from ..models import AutomationCreate

    data = AutomationCreate(
        name=args["name"],
        description=args.get("description", ""),
        kind=args["kind"],
        trigger=args["trigger"],
        action=args["action"],
        enabled=1 if args.get("enabled", True) else 0,
    )
    return (await tctx.ctx.automations.create(data)).model_dump()


@tool(
    "set_automation_enabled",
    "Turn an automation on or off by name or id.",
    schema(
        {
            "automation_id": {"type": "string"},
            "enabled": {"type": "boolean"},
        },
        ["enabled"],
    ),
    category="automations",
)
async def set_automation_enabled(args: dict, tctx: ToolContext):
    from ..models import AutomationUpdate

    auto_id = args.get("automation_id")
    if not auto_id:
        wanted = str(args.get("name", "")).strip().lower()
        match = [a for a in await tctx.ctx.automations.list() if a.name.lower() == wanted]
        if not match:
            raise ValueError("automation not found; pass automation_id")
        auto_id = match[0].id
    result = await tctx.ctx.automations.update(auto_id, AutomationUpdate(enabled=1 if args["enabled"] else 0))
    if result is None:
        raise ValueError("automation not found")
    return result.model_dump()


@tool(
    "list_automations",
    "List automations with status and schedules.",
    schema({}),
    category="automations",
)
async def list_automations(args: dict, tctx: ToolContext):
    return [
        {"id": a.id, "name": a.name, "kind": a.kind, "enabled": bool(a.enabled),
         "trigger": a.trigger, "last_run_at": a.last_run_at, "last_status": a.last_status}
        for a in await tctx.ctx.automations.list()
    ]


@tool(
    "run_automation",
    "Trigger an automation immediately.",
    schema({"automation_id": {"type": "string"}}, ["automation_id"]),
    category="automations",
)
async def run_automation(args: dict, tctx: ToolContext):
    run = await tctx.ctx.automations.run_now(args["automation_id"])
    return {"automation_run_id": run.id, "state": run.state}


@tool(
    "update_automation",
    "Change an existing automation by name or id: rename, change the cron/watch "
    "trigger, replace the action, or edit the description. Pass only what changes.",
    schema(
        {
            "automation_id": {"type": "string"},
            "name": {"type": "string", "description": "Current name if the id is unknown"},
            "new_name": {"type": "string"},
            "description": {"type": "string"},
            "trigger": {"type": "object"},
            "action": {"type": "object"},
            "enabled": {"type": "boolean"},
        },
        [],
    ),
    category="automations",
)
async def update_automation(args: dict, tctx: ToolContext):
    from ..models import AutomationUpdate

    auto_id = args.get("automation_id")
    if not auto_id:
        wanted = str(args.get("name", "")).strip().lower()
        match = [a for a in await tctx.ctx.automations.list() if a.name.lower() == wanted]
        if not match:
            raise ValueError("automation not found; pass automation_id")
        auto_id = match[0].id
    fields: dict[str, Any] = {}
    if args.get("new_name"):
        fields["name"] = args["new_name"]
    for key in ("description", "trigger", "action"):
        if args.get(key) is not None:
            fields[key] = args[key]
    if args.get("enabled") is not None:
        fields["enabled"] = 1 if args["enabled"] else 0
    if not fields:
        raise ValueError("nothing to update")
    result = await tctx.ctx.automations.update(auto_id, AutomationUpdate(**fields))
    if result is None:
        raise ValueError("automation not found")
    return result.model_dump()


@tool(
    "delete_automation",
    "Delete an automation by name or id.",
    schema({"automation_id": {"type": "string"}, "name": {"type": "string"}}, []),
    category="automations",
)
async def delete_automation(args: dict, tctx: ToolContext):
    auto_id = args.get("automation_id")
    if not auto_id:
        wanted = str(args.get("name", "")).strip().lower()
        match = [a for a in await tctx.ctx.automations.list() if a.name.lower() == wanted]
        if not match:
            raise ValueError("automation not found; pass automation_id")
        auto_id = match[0].id
    auto = await tctx.ctx.automations.get(auto_id)
    if auto is None:
        raise ValueError("automation not found")
    await tctx.ctx.automations.delete(auto_id)
    return {"deleted": auto.name}


@tool(
    "bulk_update_automations",
    "Rename and/or change MANY automations in one call (a rename of 50 items is "
    "one tool call, not 50). Select with `ids` or a `filter`, then describe the "
    "change in `set`. Always run once with dry_run=true (the default) to review "
    "the exact before→after names, then call again with dry_run=false. Name "
    "transformations: name_template with {0}..{n} reusing regex captures from "
    "`match`+`replace` applied to the current name, or simple name_prefix/suffix. "
    "Set `trigger`, `action` or `enabled` to apply the same value to every match.",
    schema(
        {
            "ids": {"type": "array", "items": {"type": "string"}},
            "filter": {
                "type": "object",
                "description": "name_contains?: str, enabled?: bool, kind?: str",
            },
            "set": {
                "type": "object",
                "description": "Rename and/or update. Provide at least one field.",
                "properties": {
                    "match": {"type": "string", "description": "Regex applied to the current name"},
                    "replace": {"type": "string", "description": "Replacement (supports \\1 groups)"},
                    "name_prefix": {"type": "string"},
                    "name_suffix": {"type": "string"},
                    "trigger": {"type": "object"},
                    "action": {"type": "object"},
                    "enabled": {"type": "boolean"},
                },
            },
            "dry_run": {"type": "boolean", "description": "Default true: nothing is written"},
        },
        ["set"],
    ),
    category="automations",
)
async def bulk_update_automations(args: dict, tctx: ToolContext):
    import re as _re

    from ..models import AutomationUpdate

    change = args.get("set") or {}
    if not any(
        key in change
        for key in ("match", "replace", "name_prefix", "name_suffix", "trigger", "action", "enabled")
    ):
        raise ValueError("set must contain at least one change")
    dry_run = bool(args.get("dry_run", True))
    automations = await tctx.ctx.automations.list()

    ids = set(args.get("ids") or [])
    flt = args.get("filter") or {}
    needle = str(flt.get("name_contains") or "").lower()
    enabled_filter = flt.get("enabled")
    kind_filter = flt.get("kind")

    def selected(a) -> bool:
        if ids and a.id not in ids:
            return False
        if needle and needle not in a.name.lower():
            return False
        if enabled_filter is not None and bool(a.enabled) != bool(enabled_filter):
            return False
        if kind_filter and a.kind != kind_filter:
            return False
        return True

    pattern = _re.compile(change["match"]) if change.get("match") is not None else None
    replacement = change.get("replace") or ""
    prefix = change.get("name_prefix") or ""
    suffix = change.get("name_suffix") or ""

    planned: list[dict[str, str]] = []
    for auto in automations:
        if not selected(auto):
            continue
        new_name = auto.name
        if pattern is not None:
            new_name = pattern.sub(replacement, new_name)
        if prefix:
            new_name = prefix + new_name
        if suffix:
            new_name = new_name + suffix
        planned.append({"id": auto.id, "from": auto.name, "to": new_name})

    if dry_run:
        return {"dry_run": True, "would_update": len(planned), "changes": planned}

    updated: list[dict[str, str]] = []
    failed: list[dict[str, str]] = []
    for item in planned:
        auto = next((a for a in automations if a.id == item["id"]), None)
        if auto is None:
            continue
        fields = {
            key: change[key]
            for key in ("trigger", "action", "enabled")
            if change.get(key) is not None
        }
        if item["to"] != item["from"]:
            fields["name"] = item["to"]
        try:
            result = await tctx.ctx.automations.update(item["id"], AutomationUpdate(**fields))
        except Exception as exc:  # one bad item must not abort the batch
            failed.append({"id": item["id"], "error": str(exc)[:200]})
            continue
        if result is None:
            failed.append({"id": item["id"], "error": "not found"})
            continue
        updated.append({"id": item["id"], "from": item["from"], "to": result.name})
    return {"dry_run": False, "updated": len(updated), "failed": failed, "changes": updated}


# ------------------------------------------------------------------ MCP integrations
# The agent can add/connect an MCP server itself (chat, voice, Telegram), and the
# page reconciles from the `integration.updated` event — no manual refresh.


def _match_server(integrations, name: str):
    wanted = name.strip().lower()
    for server in integrations.servers():
        if server.name.lower() == wanted or server.id == name:
            return server
    return None


@tool(
    "add_mcp_server",
    "Connect an MCP server (external tool server) by chat/voice. Pass either a preset "
    "name ('filesystem', 'github', 'fetch') or explicit `transport` + `command`/`url`. "
    "Secrets go through `env`, never into the chat. The server connects immediately "
    "(lazy: tools only enter context once needed) and the Integrations page updates live.",
    schema(
        {
            "name": {"type": "string", "description": "Short name, e.g. 'notion', 'github'."},
            "preset": {"type": "string", "description": "filesystem | github | fetch"},
            "transport": {"type": "string", "enum": ["stdio", "http"]},
            "command": {"type": "string", "description": "stdio: executable, e.g. npx"},
            "args": {"type": "array", "items": {"type": "string"}},
            "url": {"type": "string", "description": "http: streamable HTTP endpoint"},
            "allow_tools": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Only these tools enter the prompt (recommended, keeps cost low)",
            },
            "env": {
                "type": "object",
                "description": "Environment variables / headers. Stored in the vault, never echoed back.",
            },
            "autoload": {"type": "boolean", "description": "Connect at boot instead of on first use"},
        },
        ["name"],
    ),
    category="integrations",
)
async def add_mcp_server(args: dict, tctx: ToolContext):
    from ..features.integrations import preset_by_name

    payload: dict[str, Any] = {"name": args["name"].strip(), "connect": True}
    preset = preset_by_name(args.get("preset") or args["name"])
    if preset and not args.get("command") and not args.get("url"):
        payload.update(
            transport=preset["transport"],
            command=preset.get("command", ""),
            args=preset.get("args", []),
            allow_tools=preset.get("allow_tools", []),
        )
    else:
        payload.update(
            transport=args.get("transport", "stdio"),
            command=args.get("command", ""),
            args=list(args.get("args") or []),
            url=args.get("url", ""),
            allow_tools=list(args.get("allow_tools") or []),
        )
    if args.get("env"):
        payload["env"] = {str(k): str(v) for k, v in args["env"].items()}
    if args.get("autoload") is not None:
        payload["autoload"] = bool(args["autoload"])

    server = await tctx.ctx.integrations.upsert(payload)
    view = server.public()
    if server.status == "error":
        view["error"] = server.error or "connection failed"
    else:
        try:
            view["tools"] = await tctx.ctx.integrations.discover(server)
        except Exception as exc:
            view["error"] = str(exc)[:300]
    # A preset that needs a secret is saved but not usable until one is given.
    if preset and preset.get("env_hint") and not args.get("env"):
        view["needs_env"] = preset["env_hint"]
    return view


@tool(
    "list_mcp_servers",
    "List connected MCP servers with status, transport and exposed tools.",
    schema({}),
    category="integrations",
)
async def list_mcp_servers(args: dict, tctx: ToolContext):
    integrations = tctx.ctx.integrations
    out = []
    for server in integrations.servers():
        tools = []
        if integrations.is_connected(server.id):
            with contextlib.suppress(Exception):
                tools = [t["name"] for t in await integrations.list_tools(server)]
        out.append({**server.public(), "tools": tools})
    return out


@tool(
    "connect_mcp_server",
    "Connect (or reconnect) an MCP server by name or id and report the tools it exposes.",
    schema({"name": {"type": "string"}}, ["name"]),
    category="integrations",
)
async def connect_mcp_server(args: dict, tctx: ToolContext):
    server = _match_server(tctx.ctx.integrations, args["name"])
    if server is None:
        raise ValueError(f"MCP server not found: {args['name']}")
    if not server.enabled:
        await tctx.ctx.integrations.toggle(server.id, True)
        server = _match_server(tctx.ctx.integrations, server.id) or server
    await tctx.ctx.integrations.disconnect(server.id)
    connected = await tctx.ctx.integrations.ensure_connected(server)
    fresh = _match_server(tctx.ctx.integrations, server.id) or server
    if not connected:
        raise RuntimeError(fresh.error or "connection failed")
    return {"id": fresh.id, "name": fresh.name, "status": fresh.status,
            "tools": await tctx.ctx.integrations.discover(fresh)}


@tool(
    "remove_mcp_server",
    "Disconnect and delete an MCP server by name or id.",
    schema({"name": {"type": "string"}}, ["name"]),
    category="integrations",
)
async def remove_mcp_server(args: dict, tctx: ToolContext):
    server = _match_server(tctx.ctx.integrations, args["name"])
    if server is None:
        raise ValueError(f"MCP server not found: {args['name']}")
    await tctx.ctx.integrations.remove(server.id)
    return {"removed": server.name}


# ------------------------------------------------------------------ memory

@tool(
    "remember",
    "Write or update a Markdown note in the Second Brain. Call whenever the user "
    "states a durable preference, decision, fact about a project, goal or learning. "
    "Categories: profile, preferences, projects, decisions, knowledge, goals, "
    "automations, learnings, activity. Keep notes atomic and short; merge into an "
    "existing note instead of duplicating.",
    schema(
        {
            "path": {
                "type": "string",
                "description": "Relative path like profile/work-style.md or projects/music-generator.md",
            },
            "content": {"type": "string", "description": "Full Markdown content (for updates, rewrite the file)"},
            "append": {"type": "boolean", "description": "Append instead of overwrite"},
            "title": {"type": "string"},
        },
        ["path", "content"],
    ),
    category="memory",
)
async def remember(args: dict, tctx: ToolContext):
    return await tctx.ctx.memory.write(
        args["path"], args["content"], append=bool(args.get("append")), title=args.get("title")
    )


@tool(
    "recall",
    "Search the Second Brain (full-text + title/category) and return the best notes. "
    "Call before answering anything about past decisions, preferences or history.",
    schema(
        {
            "query": {"type": "string"},
            "limit": {"type": "integer"},
            "category": {"type": "string", "description": "Optional folder filter, e.g. 'projects'"},
        },
        ["query"],
    ),
    category="memory",
)
async def recall(args: dict, tctx: ToolContext):
    results = await tctx.ctx.memory.search(
        args["query"], limit=int(args.get("limit", 5)), category=args.get("category")
    )
    return [r.model_dump() for r in results]


@tool(
    "read_memory_note",
    "Read one note in full by its path.",
    schema({"path": {"type": "string"}}, ["path"]),
    category="memory",
)
async def read_memory_note(args: dict, tctx: ToolContext):
    note = await tctx.ctx.memory.read(args["path"])
    if note is None:
        raise ValueError("note not found")
    return note


# ------------------------------------------------------------------ notifications

@tool(
    "notify",
    "Send the user a notification card (and Telegram when configured). Use for "
    "completed background work, important findings, or anything they should see "
    "without opening the app.",
    schema(
        {
            "title": {"type": "string"},
            "body": {"type": "string"},
            "level": {"type": "string", "enum": ["info", "success", "warning", "error"]},
        },
        ["title"],
    ),
    category="notifications",
)
async def notify(args: dict, tctx: ToolContext):
    note = await tctx.ctx.notifications.create(
        title=args["title"],
        body=args.get("body", ""),
        level=args.get("level", "info"),
        source="automation" if tctx.automation_id else "aya",
        session_id=tctx.session_id,
    )
    if tctx.telegram_enabled:
        telegram = getattr(tctx.ctx, "telegram", None)
        if telegram is not None:
            try:
                await telegram.broadcast(title=note.title, body=note.body, level=note.level)
            except Exception:
                # The in-app notification already exists; a Telegram outage
                # must never fail the tool call or the automation run.
                log.warning("notify: telegram push failed", exc_info=True)
    return {"notification_id": note.id}


# ------------------------------------------------------------------ skills

@tool(
    "create_skill",
    "Create a reusable skill (SKILL.md + metadata) after solving a recurring task. "
    "Skills are listed in Settings and their instructions can be loaded later.",
    schema(
        {
            "name": {"type": "string", "description": "kebab-case"},
            "description": {"type": "string", "description": "When to use this skill"},
            "instructions": {"type": "string", "description": "Full SKILL.md body in Markdown"},
            "tools": {"type": "array", "items": {"type": "string"}},
            "permissions": {"type": "array", "items": {"type": "string"}},
        },
        ["name", "description", "instructions"],
    ),
    category="skills",
)
async def create_skill(args: dict, tctx: ToolContext):
    skill = await tctx.ctx.skills.create_from_text(
        name=args["name"],
        description=args["description"],
        instructions=args["instructions"],
        tools=args.get("tools", []),
        permissions=args.get("permissions", []),
    )
    return skill.model_dump()


@tool(
    "read_skill",
    "Load a skill's full instructions before doing work it covers.",
    schema({"name": {"type": "string"}}, ["name"]),
    category="skills",
)
async def read_skill(args: dict, tctx: ToolContext):
    text = await tctx.ctx.skills.read_instructions(args["name"])
    if text is None:
        raise ValueError("skill not found or disabled")
    return text


# ------------------------------------------------------------------ planning / delegation

@tool(
    "update_plan",
    "Publish the working plan for this run so the user sees progress on the dashboard "
    "and in chat. Call once at the start of a multi-step job and again when steps change.",
    schema(
        {
            "steps": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "status": {"type": "string", "enum": ["pending", "running", "done", "failed"]},
                    },
                    "required": ["title", "status"],
                },
            },
            "summary": {"type": "string"},
        },
        ["steps"],
    ),
    category="planning",
)
async def update_plan(args: dict, tctx: ToolContext):
    if tctx.emit:
        tctx.emit("run.plan", {"steps": args["steps"], "summary": args.get("summary", "")})
    return {"ok": True, "steps": len(args["steps"])}


@tool(
    "delegate",
    "Send an independent sub-job to a specialised subagent (research, coding, review, "
    "docs, data, automation). Use only for substantial independent work; give a compact "
    "brief and the files/context it needs. Results are consolidated by you.",
    schema(
        {
            "agent": {
                "type": "string",
                "enum": ["research", "coding", "review", "docs", "data", "automation"],
            },
            "task": {"type": "string", "description": "Self-contained brief"},
            "context": {"type": "string", "description": "Only the facts the subagent needs"},
            "project_id": {"type": "string"},
        },
        ["agent", "task"],
    ),
    category="planning",
)
async def delegate(args: dict, tctx: ToolContext):
    return await tctx.ctx.subagents.run(
        agent=args["agent"],
        task=args["task"],
        context=args.get("context", ""),
        project_id=args.get("project_id") or tctx.project_id,
        parent_ctx=tctx,
    )


# ------------------------------------------------------------------ filesystem
# Deterministic, workspace-rooted tools. Prefer these over bash for file edits.

def _fmt_numbered(text: str, start: int = 1) -> str:
    lines = text.splitlines()
    return "\n".join(f"{i + start:>6}\t{line}" for i, line in enumerate(lines))


def _sync_read(path: Path, offset: int, limit: int) -> str:
    text = path.read_text(errors="replace")
    lines = text.splitlines()
    chunk = lines[offset: offset + limit]
    return _fmt_numbered("\n".join(chunk), start=offset + 1)


@tool(
    "read_file",
    "Read a text file with line numbers. Paths are relative to the active project "
    "workspace (or the default workspace). Use offset/limit for large files.",
    schema(
        {
            "path": {"type": "string"},
            "offset": {"type": "integer", "description": "0-based first line"},
            "limit": {"type": "integer", "description": "Max lines (default 400)"},
            "workspace": {"type": "string", "enum": ["project", "self"],
                          "description": "'self' reads Aya's own source tree"},
        },
        ["path"],
    ),
    dangerous=True,
    category="files",
)
async def read_file(args: dict, tctx: ToolContext):
    root = tctx.workspace("__self__" if args.get("workspace") == "self" else None)
    target = confine_path(root, args["path"])
    if not target.exists():
        raise FileNotFoundError(f"No such file: {args['path']}")
    if target.is_dir():
        return await list_dir(args, tctx)
    if target.stat().st_size > 2_000_000:
        raise ValueError("file too large to read")
    return await asyncio.to_thread(_sync_read, target, int(args.get("offset", 0)), int(args.get("limit", 400)))


@tool(
    "write_file",
    "Create or overwrite a text file with the given contents. Parent directories are "
    "created. Use `edit_file` for small changes to existing files.",
    schema(
        {
            "path": {"type": "string"},
            "contents": {"type": "string"},
            "workspace": {"type": "string", "enum": ["project", "self"]},
        },
        ["path", "contents"],
    ),
    dangerous=True,
    category="files",
)
async def write_file(args: dict, tctx: ToolContext):
    root = tctx.workspace("__self__" if args.get("workspace") == "self" else None)
    target = confine_path(root, args["path"])
    target.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(target.write_text, args["contents"])
    return f"Wrote {len(args['contents'])} chars to {args['path']}"


@tool(
    "edit_file",
    "Replace one exact occurrence of old_str with new_str in a file. Fails if old_str "
    "is absent or appears more than once; include surrounding lines to disambiguate.",
    schema(
        {
            "path": {"type": "string"},
            "old_str": {"type": "string"},
            "new_str": {"type": "string"},
            "workspace": {"type": "string", "enum": ["project", "self"]},
        },
        ["path", "old_str", "new_str"],
    ),
    dangerous=True,
    category="files",
)
async def edit_file(args: dict, tctx: ToolContext):
    root = tctx.workspace("__self__" if args.get("workspace") == "self" else None)
    target = confine_path(root, args["path"])
    text = await asyncio.to_thread(target.read_text)
    count = text.count(args["old_str"])
    if count == 0:
        raise ValueError("old_str not found")
    if count > 1:
        raise ValueError(f"old_str appears {count} times; include more context")
    await asyncio.to_thread(target.write_text, text.replace(args["old_str"], args["new_str"], 1))
    return f"Edited {args['path']}"


@tool(
    "list_dir",
    "List a directory in the workspace (name, type, size).",
    schema({"path": {"type": "string", "description": "Default '.'"},
            "workspace": {"type": "string", "enum": ["project", "self"]}}),
    dangerous=True,
    category="files",
)
async def list_dir(args: dict, tctx: ToolContext):
    root = tctx.workspace("__self__" if args.get("workspace") == "self" else None)
    target = confine_path(root, args.get("path") or ".")
    entries = []
    for child in sorted(target.iterdir()):
        if child.name in {".git", "node_modules", "__pycache__", ".venv"}:
            continue
        entries.append(
            {
                "name": child.name + ("/" if child.is_dir() else ""),
                "size": 0 if child.is_dir() else child.stat().st_size,
            }
        )
    return entries[:500]


@tool(
    "search_files",
    "Search text or file names under the workspace. mode='content' greps file contents; "
    "mode='name' matches paths. Returns file:line hits.",
    schema(
        {
            "query": {"type": "string"},
            "mode": {"type": "string", "enum": ["content", "name"]},
            "glob": {"type": "string", "description": "Optional glob such as '*.py'"},
            "max_results": {"type": "integer"},
            "workspace": {"type": "string", "enum": ["project", "self"]},
        },
        ["query"],
    ),
    dangerous=True,
    category="files",
)
async def search_files(args: dict, tctx: ToolContext):
    root = tctx.workspace("__self__" if args.get("workspace") == "self" else None)
    query = args["query"]
    pattern = args.get("glob") or "*"
    max_results = int(args.get("max_results", 50))
    if args.get("mode", "content") == "name":
        return [
            p.relative_to(root).as_posix() for p in root.rglob(pattern) if query.lower() in p.name.lower()
        ][:max_results]

    hits: list[str] = []
    for path in root.rglob(pattern):
        if not path.is_file() or any(part in {".git", "node_modules", ".venv", "__pycache__"} for part in path.parts):
            continue
        if path.stat().st_size > 500_000:
            continue
        try:
            for n, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
                if query in line:
                    hits.append(f"{path.relative_to(root).as_posix()}:{n}: {line.strip()[:160]}")
                    if len(hits) >= max_results:
                        return hits
        except (OSError, UnicodeError):
            continue
    return hits


@tool(
    "run_command",
    "Run a shell command in a workspace with a timeout. Use for builds, tests, "
    "formatters and git within the workspace. Keep commands non-interactive. "
    "`workspace='self'` runs in Aya's own source repo (from the repo root); the "
    "default runs in the active project's workspace, NOT in the Aya repo.",
    schema(
        {
            "command": {"type": "string"},
            "cwd": {"type": "string", "description": "Optional subdirectory of the workspace"},
            "timeout_s": {"type": "integer", "description": "Default 120"},
            "workspace": {"type": "string", "enum": ["project", "self"]},
        },
        ["command"],
    ),
    dangerous=True,
    category="files",
)
async def run_command(args: dict, tctx: ToolContext):
    root = tctx.workspace("__self__" if args.get("workspace") == "self" else None)
    cwd = confine_path(root, args["cwd"]) if args.get("cwd") else root
    timeout = min(int(args.get("timeout_s", 120)), 600)
    proc = await asyncio.create_subprocess_shell(
        args["command"],
        cwd=str(cwd),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise TimeoutError(f"command timed out after {timeout}s") from None
    text = out.decode(errors="replace")
    if len(text) > 20_000:
        text = text[:10_000] + "\n…[truncated]…\n" + text[-10_000:]
    return f"exit={proc.returncode}\n{text}"


# ------------------------------------------------------------------ info

@tool(
    "get_usage",
    "Return token/cost usage so far (today, this week) to answer 'how much have I spent'.",
    schema({}),
    category="info",
)
async def get_usage(args: dict, tctx: ToolContext):
    return await tctx.ctx.usage_summary()


# ------------------------------------------------------------------ self-edit
# These let Aya modify her own source tree (UI, layout, components) safely:
# checkpoint -> edit with workspace="self" -> validate -> publish | rollback.

@tool(
    "self_edit_begin",
    "Start editing Aya's own source code (including UI/layout). Creates a checkpoint "
    "that can be rolled back. ALWAYS call this before touching self files. Then use "
    "read_file/write_file/edit_file with workspace='self'.",
    schema(
        {
            "title": {"type": "string", "description": "Short name of the change"},
            "summary": {"type": "string", "description": "What will change and why"},
        },
        ["title"],
    ),
    category="selfedit",
)
async def self_edit_begin(args: dict, tctx: ToolContext):
    checkpoint = await tctx.ctx.selfedit.begin(args["title"], args.get("summary", ""))
    return {
        "checkpoint_id": checkpoint.id,
        "baseline": checkpoint.baseline,
        "instructions": (
            "Edit files with workspace='self'. Paths are repo-relative, e.g. "
            "frontend/src/components/... or frontend/src/styles/theme.css. "
            "Use only theme tokens and existing primitives. Then call self_edit_validate."
        ),
    }


@tool(
    "self_edit_status",
    "Show the active self-edit checkpoint: changed files, validation state, history.",
    schema({"checkpoint_id": {"type": "string"}}),
    category="selfedit",
)
async def self_edit_status(args: dict, tctx: ToolContext):
    return tctx.ctx.selfedit.status(args.get("checkpoint_id"))


@tool(
    "self_edit_validate",
    "Run typecheck, build and tests against the edited source tree WITHOUT deploying. "
    "Call after edits and before publish. Returns per-step ok/log.",
    schema({"checkpoint_id": {"type": "string"}}),
    category="selfedit",
)
async def self_edit_validate(args: dict, tctx: ToolContext):
    return await tctx.ctx.selfedit.validate(args.get("checkpoint_id"))


@tool(
    "self_edit_publish",
    "Publish validated self-edits: rebuild the frontend and commit the checkpoint. "
    "Refuses if validation failed. Backend changes apply after a restart; tell the user.",
    schema({"checkpoint_id": {"type": "string"}}),
    category="selfedit",
)
async def self_edit_publish(args: dict, tctx: ToolContext):
    return await tctx.ctx.selfedit.publish(args.get("checkpoint_id"))


@tool(
    "self_edit_rollback",
    "Restore the source tree to a checkpoint, undoing self-edits.",
    schema({"checkpoint_id": {"type": "string"}}, ["checkpoint_id"]),
    category="selfedit",
)
async def self_edit_rollback(args: dict, tctx: ToolContext):
    return await tctx.ctx.selfedit.rollback(args["checkpoint_id"])


# ------------------------------------------------------------------ self-design
# Cheap, deterministic design tools. The point: changing Aya's look costs a few
# hundred tokens, not a full file read. The agent reads a compact map plus the
# token list, then writes tokens or one small component — never whole bundles.

THEME_FILE = "frontend/src/styles/theme.css"
BASE_FILE = "frontend/src/styles/base.css"


def _repo(ctx):
    return ctx.config.repo_root


@tool(
    "design_map",
    "Compact map of Aya's own UI: files, line counts and the headline comment of each. "
    "Call FIRST for any visual/layout change — it is far cheaper than reading files. "
    "Then read only the one file you will touch.",
    schema({"area": {"type": "string", "enum": ["all", "styles", "components", "dashboard", "chat"]}}),
    category="selfedit",
)
async def design_map(args: dict, tctx: ToolContext):
    root = _repo(tctx.ctx) / "frontend" / "src"
    area = args.get("area", "all")
    folders = {
        "styles": ["styles"],
        "chat": ["components/chat"],
        "dashboard": ["components/dashboard"],
        "components": ["components"],
        "all": ["styles", "components", "i18n"],
    }[area]
    out = []
    for folder in folders:
        base = root / folder
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix not in (".css", ".tsx", ".ts"):
                continue
            try:
                text = path.read_text(errors="replace")
            except OSError:
                continue
            lines = text.count("\n") + 1
            headline = ""
            for line in text.splitlines()[:6]:
                stripped = line.strip(" /*")
                if stripped and not stripped.startswith(("import", "export", "*", "//", "{")):
                    headline = stripped[:95]
                    break
            out.append({
                "path": path.relative_to(root.parent.parent).as_posix(),
                "lines": lines,
                "headline": headline,
            })
    return out


@tool(
    "read_theme_tokens",
    "List every CSS design token (name + current value) for one theme, without sending "
    "the stylesheet. Use before set_theme_tokens.",
    schema({"theme": {"type": "string", "enum": ["aya", "dawn", "noir", "aurora"]}}),
    category="selfedit",
)
async def read_theme_tokens(args: dict, tctx: ToolContext):
    return _theme_tokens(tctx, args.get("theme", "aya"))


def _theme_tokens(tctx, theme: str) -> dict:
    import re

    path = _repo(tctx.ctx) / THEME_FILE
    text = path.read_text()
    tokens: dict[str, str] = {}
    # Each theme block starts with a selector header and ends at the closing brace.
    blocks = re.findall(r"(?::root(?:\[data-theme='[\w-]+'\])?[^{]*)\{([^}]*)\}", text)
    selectors = re.findall(r"((?::root)(?:\[data-theme='[\w-]+'\])?(?:\s*,\s*:root\[data-theme='[\w-]+'\])?)[^{]*\{", text)
    for selector, body in zip(selectors, blocks, strict=False):
        names = re.findall(r"data-theme='([\w-]+)'", selector)
        if names:
            if theme not in names:
                continue
        elif theme != "aya":
            continue
        for name, value in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", body):
            tokens.setdefault(name, value.strip())
    return tokens


@tool(
    "set_theme_tokens",
    "Change design tokens for one theme, deterministically and cheaply. Pass only the "
    "variables you want to change, e.g. {\"--accent-1\": \"#ff7a59\", \"--radius-md\": \"12px\"}. "
    "Call self_edit_begin first (checkpoint), then set_theme_tokens, self_edit_validate, "
    "self_edit_publish. Do NOT read theme.css first — read_theme_tokens is enough.",
    schema(
        {
            "theme": {"type": "string", "enum": ["aya", "dawn", "noir", "aurora"]},
            "tokens": {"type": "object", "description": "CSS custom properties to set"},
        },
        ["theme", "tokens"],
    ),
    category="selfedit",
)
async def set_theme_tokens(args: dict, tctx: ToolContext):
    import re

    theme = args.get("theme", "aya")
    updates: dict[str, str] = {
        str(k): str(v) for k, v in (args.get("tokens") or {}).items() if str(k).startswith("--")
    }
    if not updates:
        raise ValueError("tokens must contain at least one --css-variable")
    path = _repo(tctx.ctx) / THEME_FILE
    text = path.read_text()
    start = _theme_block_start(text, theme)
    if start is None:
        raise ValueError(f"theme block not found: {theme}")
    header_end = text.index("{", start)
    body_end = _block_end(text, header_end)
    body = text[header_end + 1: body_end]
    applied, missing = [], []
    for name, value in updates.items():
        pattern = re.compile(rf"(\s*{re.escape(name)}\s*:\s*)([^;]+)(;)")
        replacement = value
        if pattern.search(body):
            body = pattern.sub(
                lambda m, _v=replacement: m.group(1) + _v + m.group(3), body, count=1
            )
            applied.append(name)
        else:
            missing.append(name)
    # Unknown tokens are meaningful new variables: append them to the block.
    extra = "".join(f"\n  {name}: {value};" for name in missing if name not in body)
    if extra:
        body = body.rstrip() + extra + "\n"
        applied.extend(missing)
    path.write_text(text[: header_end + 1] + body + text[body_end:])
    missing = [name for name in missing if name not in applied]
    return {"theme": theme, "file": THEME_FILE, "applied": applied, "added": missing}


def _theme_block_start(text: str, theme: str) -> int | None:
    import re

    # A theme block is a selector list (possibly multi-line) that ends with `{`.
    # `aya` is the default block: its selector list contains a bare `:root`
    # (or an explicit `:root[data-theme='aya']`). Other themes must include
    # their exact `data-theme='<theme>'` marker; a bare `:root` is NOT enough
    # because `:root, :root[data-theme='aya']` also lists `:root`.
    pattern = re.compile(r":root[^{}]*\{")
    fallback_aya: int | None = None
    for match in pattern.finditer(text):
        selector = match.group(0)[: -1]  # drop the trailing `{`
        if "/*" in selector:
            continue
        names = set(re.findall(r"data-theme='([\w-]+)'", selector))
        header_end = match.end() - 1
        block_end = _block_end(text, header_end)
        # Theme blocks always define `--bg`; the base `:root` block does not.
        if "--bg:" not in text[header_end:block_end]:
            continue
        if theme == "aya":
            if "aya" in names:
                return match.start()
            if ":root" in selector and not names:
                fallback_aya = match.start()
                continue
        elif theme in names:
            return match.start()
    if theme == "aya":
        return fallback_aya
    return None


def _block_end(text: str, open_index: int) -> int:
    depth = 0
    for index in range(open_index, len(text)):
        char = text[index]
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return len(text)
