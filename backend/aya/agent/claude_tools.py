"""Claude Code tools: Aya sends prompts to Claude Code running on a host the
user controls and hands back the result.

The run itself is a normal Run (kind="claude"), so every execution shows up in
the dashboard, streams `run.token` / `run.tool` events to any open client and
notifies the user when it ends. See features/claude_hosts.py.

The chat tool blocks its model turn until the Claude run ends; the REST
endpoint starts the same run and returns immediately. Both go through
`start_run`.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from .tools import ToolContext, schema, tool
from ..features.runs import TERMINAL

log = logging.getLogger("aya.tools.claude")

# Completion announcers, kept alive until they finish (a bare create_task
# reference can be garbage-collected mid-flight).
_announcers: dict[str, asyncio.Task] = {}


def service(tctx_or_ctx):
    """Resolve the host service from a ToolContext or an AppContext."""
    ctx = getattr(tctx_or_ctx, "ctx", tctx_or_ctx)
    svc = getattr(ctx, "claude_hosts", None)
    if svc is None:
        raise RuntimeError("Claude Code hosts não estão configurados")
    return svc


def host_or_raise(svc, host: str | None):
    """`host` accepts an id or a name; empty falls back to the first host."""
    if host:
        wanted = host.strip().lower()
        match = next(
            (h for h in svc.hosts() if h.id == host or h.name.strip().lower() == wanted), None
        )
        if match is None:
            names = ", ".join(f"{h.name} ({h.id})" for h in svc.hosts()) or "nenhum"
            raise ValueError(f"host desconhecido: {host}. Disponíveis: {names}")
        return match
    first = svc.host(None)
    if first is None:
        raise ValueError("nenhum host Claude configurado")
    return first


async def start_run(ctx, *, prompt: str, session_id: str, **options) -> Any:
    """Start a Claude run in the background and return its Run row."""
    svc = service(ctx)
    host = host_or_raise(svc, options.get("host"))
    if host.is_local and not svc.local_available():
        raise RuntimeError("`claude` não está no PATH desta máquina")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("prompt vazio")

    async def runner(handle):
        result = await svc.run(
            host=host,
            prompt=prompt,
            cwd=options.get("cwd"),
            resume_session=options.get("claude_session_id"),
            permission_mode=options.get("permission_mode"),
            allowed_tools=options.get("allowed_tools"),
            model=options.get("model"),
            effort=options.get("effort"),
            max_budget_usd=options.get("max_budget_usd"),
            timeout_s=options.get("timeout_s"),
            handle=handle,
        )
        cost = result.get("cost_usd")
        if cost:
            handle.usage = {**handle.usage, "cost_usd": cost, **(result.get("usage") or {})}
        if result["exit_code"] not in (0, None) and not result["text"]:
            raise RuntimeError(
                f"claude saiu com {result['exit_code']}: {(result.get('raw') or '')[-800:]}"
            )
        text = result.get("text") or ""
        claude_session = result.get("session_id") or options.get("claude_session_id")
        # A hidden system message carries the Claude Code session id forward so
        # a later follow-up resumes the same conversation.
        if claude_session:
            await ctx.sessions.add_message(
                session_id,
                "system",
                text[:4000],
                run_id=handle.id,
                meta={
                    "kind": "claude", "host": host.id,
                    "claude_session_id": claude_session,
                    "prompt": prompt[:2000],
                },
            )
        return text

    run = await ctx.runs.start(
        kind="claude",
        session_id=session_id,
        ref_id=host.id,
        effort=options.get("effort") or ctx.settings.get("default_effort", "medium"),
        model=options.get("model") or host.model or None,
        runner=runner,
    )

    async def _announce(task_id: str, run_id: str) -> None:
        # Wait for the supervisor task to settle, then tell the user.
        task = ctx.runs._tasks.get(run_id)
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        finished = await ctx.runs.get(run_id)
        if finished is None:
            return
        title = prompt.strip().splitlines()[0][:70]
        if finished.state == "completed":
            note = (finished.result or "")[:280]
            level = "success"
            headline = f"Claude Code concluiu: {title}"
        elif finished.state == "cancelled":
            note = "A execução foi interrompida."
            level = "info"
            headline = f"Claude Code interrompido: {title}"
        else:
            note = (finished.error or "")[:280]
            level = "warning"
            headline = f"Claude Code falhou: {title}"
        try:
            await ctx.notifications.create(
                title=headline, body=note, level=level, source="claude", session_id=session_id
            )
        except Exception:
            log.exception("claude completion notification failed")

    # Keep a handle so the task isn't collected; errors are logged inside.
    _announcers[run.id] = asyncio.create_task(_announce(run.id, run.id))
    _announcers[run.id].add_done_callback(lambda _t: _announcers.pop(run.id, None))
    return run


async def latest_claude_session(ctx, session_id: str) -> str | None:
    """The Claude Code session id of the most recent Claude run in a chat."""
    rows = await ctx.db.fetchall(
        "SELECT meta FROM messages WHERE session_id=? AND role='system'"
        " ORDER BY created_at DESC LIMIT 20",
        (session_id,),
    )
    for row in rows:
        try:
            meta = json.loads(row["meta"] or "{}")
        except ValueError:
            continue
        if meta.get("claude_session_id"):
            return str(meta["claude_session_id"])
    return None


@tool(
    "claude_list_hosts",
    "List the Claude Code hosts Aya can drive (machines where `claude` runs headlessly) "
    "with their transport, default permission mode, allowed tools and workspace. Call "
    "before claude_run when the user names a machine or when you are unsure where "
    "Claude Code is installed.",
    schema({}),
    category="claude",
)
async def claude_list_hosts(args: dict, tctx: ToolContext):
    svc = service(tctx)
    out = []
    for host in svc.hosts():
        entry = host.public()
        if host.is_local:
            entry["available"] = svc.local_available()
        out.append(entry)
    return {"hosts": out, "busy": svc.busy_hosts()}


@tool(
    "claude_run",
    "Send a prompt to Claude Code on one of the user's machines and return the result. "
    "Claude Code works in its own directory with its own tools, under the host's "
    "permission mode. Use for real coding/build/inspection work on that machine "
    "('ask Claude on gaia to ...', 'run Claude Code here and fix the build'). The run "
    "is tracked on the dashboard and the user is notified when it finishes. Omit "
    "`session_id` to continue the conversation this chat already has with that host.",
    schema(
        {
            "prompt": {"type": "string", "description": "What Claude Code should do, as a task."},
            "host": {"type": "string", "description": "Host id or name. Default: the first host."},
            "cwd": {"type": "string", "description": "Directory Claude Code works in (host path)."},
            "session_id": {"type": "string", "description": "Resume this Claude Code session."},
            "continue_chat": {
                "type": "boolean",
                "description": "Resume the last Claude session in this chat (default true when session_id is omitted).",
            },
            "permission_mode": {
                "type": "string",
                "enum": ["plan", "default", "acceptEdits", "auto", "dontAsk", "manual", "bypassPermissions"],
                "description": "Override the host's permission mode for this run.",
            },
            "allowed_tools": {
                "type": "array", "items": {"type": "string"},
                "description": "Override the allow-list, e.g. ['Read','Bash(git *)'].",
            },
            "model": {"type": "string", "description": "Override the host's model (e.g. 'sonnet')."},
            "effort": {"type": "string", "enum": ["low", "medium", "high", "xhigh", "max"]},
            "max_budget_usd": {"type": "number", "description": "Hard dollar cap for this run."},
            "timeout_s": {"type": "integer", "description": "Kill after N seconds (default 1800)."},
        },
        ["prompt"],
    ),
    dangerous=True,
    category="claude",
)
async def claude_run(args: dict, tctx: ToolContext):
    if tctx.session_id is None:
        raise ValueError("claude_run precisa de uma conversa (session) ativa")
    claude_session = args.get("session_id")
    if not claude_session and args.get("continue_chat", True):
        claude_session = await latest_claude_session(tctx.ctx, tctx.session_id)
    run = await start_run(
        tctx.ctx,
        prompt=str(args.get("prompt") or ""),
        session_id=tctx.session_id,
        host=args.get("host"),
        cwd=args.get("cwd"),
        claude_session_id=claude_session,
        permission_mode=args.get("permission_mode"),
        allowed_tools=args.get("allowed_tools"),
        model=args.get("model"),
        effort=args.get("effort"),
        max_budget_usd=args.get("max_budget_usd"),
        timeout_s=args.get("timeout_s"),
    )
    # Block the model turn until Claude finishes; cancellation propagates.
    while True:
        current = await tctx.ctx.runs.get(run.id)
        if current is None:
            raise RuntimeError("run desapareceu")
        if current.state in TERMINAL:
            text = current.result or ""
            if current.state == "cancelled":
                raise asyncio.CancelledError()
            if current.state == "interrupted":
                raise RuntimeError(current.error or "claude run was interrupted")
            if current.state == "failed":
                raise RuntimeError(current.error or "claude run failed")
            if len(text) > 12000:
                text = text[:8000] + "\n…[truncado]…\n" + text[-4000:]
            return text
        await asyncio.sleep(0.5)


@tool(
    "claude_status",
    "Show recent Claude Code runs Aya started (state, host, model, cost) or one run by id. "
    "Use to check background work or to find the Claude session id for a follow-up.",
    schema({"run_id": {"type": "string"}, "limit": {"type": "integer"}}),
    category="claude",
)
async def claude_status(args: dict, tctx: ToolContext):
    svc = service(tctx)
    run_id = args.get("run_id")
    if run_id:
        run = await tctx.ctx.runs.get(str(run_id))
        if run is None or run.kind != "claude":
            raise ValueError(f"run não encontrado: {run_id}")
        history = await tctx.ctx.runs.load_history(run.id)
        claude_session = next(
            (h.get("meta", {}).get("claude_session_id") for h in reversed(history)
             if isinstance(h.get("meta"), dict) and h["meta"].get("claude_session_id")),
            None,
        )
        return {**run.model_dump(), "claude_session_id": claude_session}
    limit = min(int(args.get("limit") or 10), 50)
    rows = await tctx.ctx.db.fetchall(
        "SELECT * FROM runs WHERE kind='claude' ORDER BY created_at DESC LIMIT ?", (limit,)
    )
    runs = []
    for row in rows:
        try:
            usage = json.loads(row["usage"] or "{}")
        except ValueError:
            usage = {}
        runs.append({
            "id": row["id"], "host": row["ref_id"], "state": row["state"],
            "model": row["model"], "created_at": row["created_at"],
            "finished_at": row["finished_at"], "cost_usd": usage.get("cost_usd"),
        })
    return {"hosts_busy": svc.busy_hosts(), "runs": runs}


@tool(
    "claude_cancel",
    "Stop the Claude Code run currently executing on a host.",
    schema({"host": {"type": "string"}, "run_id": {"type": "string"}}),
    dangerous=True,
    category="claude",
)
async def claude_cancel(args: dict, tctx: ToolContext):
    svc = service(tctx)
    if args.get("run_id"):
        cancelled = await tctx.ctx.runs.cancel(str(args["run_id"]))
        return {"cancelled": cancelled, "run_id": args["run_id"]}
    host = host_or_raise(svc, args.get("host"))
    stopped = await svc.cancel(host.id)
    return {"cancelled": stopped, "host": host.id}
