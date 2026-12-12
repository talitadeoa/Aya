"""Terminal chat: talks to the same runtime and session store as web/Telegram.

Rendering is line-oriented; tool activity prints compactly. Ctrl+C stops the
streaming reply; /quit exits.
"""

from __future__ import annotations

import asyncio
import sys

from .models import SessionCreate

BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[36m"
MAGENTA = "\033[35m"
RESET = "\033[0m"


async def terminal_chat(ctx, *, session_ref: str | None, effort: str, project_id: str | None) -> None:
    session_id = None
    if session_ref:
        sessions = await ctx.sessions.list(include_archived=True)
        match = next((s for s in sessions if s.id == session_ref), None) or next(
            (s for s in sessions if s.title == session_ref), None
        )
        if match:
            session_id = match.id
            print(f"{DIM}resuming session: {match.title}{RESET}")
        else:
            print(f"{DIM}no session '{session_ref}'; creating one{RESET}")
    if session_id is None:
        session = await ctx.sessions.create(SessionCreate(title=session_ref))
        session_id = session.id

    print(f"{BOLD}Aya{RESET} {DIM}· effort={effort} · /quit to exit · Ctrl+C stops a reply{RESET}")
    history = await ctx.sessions.messages(session_id, limit=8)
    for message in history:
        prefix = "you" if message.role == "user" else "aya"
        print(f"{CYAN if message.role == 'user' else MAGENTA}{prefix}:{RESET} {message.content[:400]}")

    last_run_id: str | None = None
    while True:
        try:
            text = await asyncio.to_thread(input, f"{CYAN}you ▸ {RESET}")
        except (EOFError, KeyboardInterrupt):
            print()
            return
        text = text.strip()
        if not text:
            continue
        if text in ("/quit", "/exit", ":q"):
            return
        if text == "/resume":
            # Continue the last interrupted run, if there is one.
            if not last_run_id:
                print(f"{DIM}nada para retomar{RESET}")
                continue
            run = await ctx.runs.get(last_run_id)
            if run is None or run.state != "interrupted":
                print(f"{DIM}o último run não está interrompido ({run.state if run else 'sumiu'}){RESET}")
                continue
            run, queue = await ctx.runtime.start_chat_run(
                session_id=session_id, text="Continue de onde parou.",
                effort=effort, project_id=project_id, resume_run_id=last_run_id,
            )
        else:
            run, queue = await ctx.runtime.start_chat_run(
                session_id=session_id, text=text, effort=effort, project_id=project_id
            )
        last_run_id = run.id
        print(f"{MAGENTA}aya ▸ {RESET}", end="", flush=True)
        print(f"{DIM}[{run.id}]{RESET}")
        try:
            await _render(queue)
        except KeyboardInterrupt:
            await ctx.runs.cancel(run.id)
            print("\n" + DIM + "cancelled" + RESET)


async def _render(queue: asyncio.Queue) -> None:
    line_open = False
    while True:
        event = await asyncio.wait_for(queue.get(), timeout=600)
        kind = event["type"]
        payload = event["payload"]
        if kind == "message.delta":
            if payload.get("channel") == "text":
                sys.stdout.write(payload.get("delta", ""))
                sys.stdout.flush()
                line_open = True
        elif kind == "run.tool":
            if line_open:
                sys.stdout.write("\n")
                line_open = False
            status = payload.get("status")
            color = {"running": DIM, "ok": CYAN, "error": "\033[31m"}.get(status, DIM)
            print(f"{color}  ⚙ {payload.get('tool')} {status}{RESET}")
        elif kind == "run.plan":
            print(f"{DIM}  plan: {payload.get('summary') or len(payload.get('steps', []))} steps{RESET}")
        elif kind == "done":
            if line_open:
                print()
            if payload.get("error"):
                print(f"\033[31merror: {payload['error']}\033[0m")
            return
