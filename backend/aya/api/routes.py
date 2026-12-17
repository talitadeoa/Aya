"""REST + SSE endpoints. Thin: validate, delegate to services, return models."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse

from ..features.claude_hosts import PERMISSION_MODES
from ..features.integrations import PRESETS
from ..features.runs import TERMINAL
from ..models import (
    AutomationCreate,
    AutomationUpdate,
    ChatRequest,
    ChatStop,
    ProjectCreate,
    ProjectUpdate,
    SessionCreate,
    SessionUpdate,
    SkillCreate,
    TaskCreate,
    TaskUpdate,
)

log = logging.getLogger("aya.api")


def router(ctx) -> APIRouter:
    r = APIRouter(prefix="/api")

    # ------------------------------------------------------------ health

    @r.get("/health")
    async def health():
        return {"ok": True, "version": "0.1.0", "time": __import__("aya.models", fromlist=["now_iso"]).now_iso()}

    # ------------------------------------------------------------ onboarding

    @r.get("/onboarding")
    async def onboarding_status():
        return await ctx.onboarding.status()

    @r.post("/onboarding/verify")
    async def onboarding_verify(payload: dict = Body(...)):
        provider = str(payload.get("provider", "anthropic"))
        model = str(payload.get("model", ""))
        api_key = str(payload.get("api_key", ""))
        if not model:
            raise HTTPException(400, "model required")
        return await ctx.onboarding.verify(provider=provider, api_key=api_key, model=model)

    @r.post("/onboarding/complete")
    async def onboarding_complete(payload: dict = Body(...)):
        result = await ctx.onboarding.complete(
            user_name=str(payload.get("user_name", "")),
            provider=str(payload.get("provider", "anthropic")),
            model=str(payload.get("model", "")),
            api_key=payload.get("api_key"),
            language=str(payload.get("language", "pt")),
            theme=str(payload.get("theme", "aya")),
            effort=str(payload.get("effort", "medium")),
            skip_verification=bool(payload.get("skip_verification", False)),
        )
        if not result.get("ok"):
            raise HTTPException(400, result.get("error", "onboarding failed"))
        return result

    # ------------------------------------------------------------ sessions

    @r.get("/sessions")
    async def list_sessions(include_archived: bool = False):
        return [s.model_dump() for s in await ctx.sessions.list(include_archived)]

    @r.post("/sessions/search")
    async def search_sessions(payload: dict = Body(...)):
        """Full-text search over session titles and message bodies."""
        query = str(payload.get("query", "")).strip()
        if not query:
            return []
        try:
            limit = max(1, min(int(payload.get("limit") or 12), 50))
        except (TypeError, ValueError):
            raise HTTPException(422, "limit must be a number") from None
        return [hit.model_dump() for hit in await ctx.sessions.search(query, limit=limit)]

    @r.post("/sessions")
    async def create_session(data: SessionCreate):
        return (await ctx.sessions.create(data)).model_dump()

    @r.get("/sessions/{session_id}")
    async def get_session(session_id: str):
        s = await ctx.sessions.get(session_id)
        if s is None:
            raise HTTPException(404, "session not found")
        return s.model_dump()

    @r.patch("/sessions/{session_id}")
    async def update_session(session_id: str, data: SessionUpdate):
        s = await ctx.sessions.update(session_id, data)
        if s is None:
            raise HTTPException(404, "session not found")
        return s.model_dump()

    @r.delete("/sessions/{session_id}")
    async def delete_session(session_id: str):
        await ctx.sessions.delete(session_id)
        return {"ok": True}

    @r.get("/sessions/{session_id}/messages")
    async def get_messages(session_id: str, limit: int | None = Query(None, ge=1, le=500)):
        return [m.model_dump() for m in await ctx.sessions.messages(session_id, limit=limit)]

    @r.post("/sessions/{session_id}/messages")
    async def post_message(session_id: str, payload: dict = Body(...)):
        text = str(payload.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "text required")
        m = await ctx.sessions.add_message(session_id, "user", text)
        return m.model_dump()

    # ------------------------------------------------------------ chat (SSE)

    async def _resume_run(run_id: str, text: str | None):
        """Start a new run from an interrupted run's persisted history."""
        old = await ctx.runs.get(run_id)
        if old is None:
            raise HTTPException(404, "run not found")
        if old.state != "interrupted":
            raise HTTPException(409, "only an interrupted run can be resumed")
        if not old.session_id:
            raise HTTPException(409, "run has no session to resume into")
        session = await ctx.sessions.get(old.session_id)
        if session is None:
            raise HTTPException(404, "session not found")
        run, _queue = await ctx.runtime.start_chat_run(
            session_id=old.session_id,
            text=text or "Continue de onde parou.",
            effort=old.effort,
            project_id=session.project_id,
            resume_run_id=run_id,
        )
        return run

    @r.post("/chat")
    async def chat(req: ChatRequest, request: Request):
        session = await ctx.sessions.get(req.session_id)
        if session is None:
            raise HTTPException(404, "session not found")
        run, queue = await ctx.runtime.start_chat_run(
            session_id=req.session_id,
            text=req.text,
            effort=req.effort,
            project_id=req.project_id,
        )

        async def event_stream():
            yield _sse({"type": "run.started", "payload": {"run_id": run.id}})
            while True:
                if await request.is_disconnected():
                    await ctx.runs.cancel(run.id)
                    break
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=600)
                except TimeoutError:
                    break
                yield _sse(event)
                if event["type"] == "done":
                    break

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Run-Id": run.id, "X-Accel-Buffering": "no"},
        )

    @r.post("/chat/stop")
    async def stop_chat(data: ChatStop):
        ok = await ctx.runs.cancel(data.run_id)
        return {"cancelled": ok}

    # ------------------------------------------------------------ projects

    @r.get("/projects")
    async def list_projects(status: str | None = None):
        projects = await ctx.projects.list(status)
        out = []
        for p in projects:
            progress = ctx.projects.progress(p.id)
            out.append({**p.model_dump(), "progress": progress})
        return out

    @r.post("/projects")
    async def create_project(data: ProjectCreate):
        return (await ctx.projects.create(data)).model_dump()

    @r.get("/projects/{project_id}")
    async def get_project(project_id: str):
        p = await ctx.projects.get(project_id)
        if p is None:
            raise HTTPException(404, "project not found")
        return {**p.model_dump(), "progress": ctx.projects.progress(project_id)}

    @r.patch("/projects/{project_id}")
    async def update_project(project_id: str, data: ProjectUpdate):
        p = await ctx.projects.update(project_id, data)
        if p is None:
            raise HTTPException(404, "project not found")
        return p.model_dump()

    @r.delete("/projects/{project_id}")
    async def delete_project(project_id: str):
        await ctx.projects.delete(project_id)
        return {"ok": True}

    @r.get("/projects/{project_id}/tasks")
    async def project_tasks(project_id: str):
        return [t.model_dump() for t in await ctx.projects.tasks(project_id)]

    @r.post("/projects/{project_id}/tasks")
    async def create_task(project_id: str, data: TaskCreate):
        data.project_id = project_id
        return (await ctx.projects.create_task(data)).model_dump()

    @r.get("/tasks")
    async def all_tasks(project_id: str | None = None, status: str | None = None):
        return [t.model_dump() for t in await ctx.projects.tasks(project_id, status=status)]

    @r.post("/tasks")
    async def create_standalone_task(data: TaskCreate):
        """Tasks that belong to no project (the kanban's own "+ nova tarefa")."""
        return (await ctx.projects.create_task(data)).model_dump()

    @r.patch("/tasks/{task_id}")
    async def update_task(task_id: str, data: TaskUpdate):
        t = await ctx.projects.update_task(task_id, data)
        if t is None:
            raise HTTPException(404, "task not found")
        return t.model_dump()

    @r.delete("/tasks/{task_id}")
    async def delete_task(task_id: str):
        await ctx.projects.delete_task(task_id)
        return {"ok": True}

    @r.post("/tasks/{task_id}/run")
    async def run_task(task_id: str, payload: dict = Body(default={})):
        task = await ctx.projects.get_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        live = ctx.runs.live_run_for_task(task_id)
        if live is not None:
            # One executor per task; the UI shows the live run and can stop it.
            raise HTTPException(409, {"error": "task is already running", "run_id": live})
        effort = payload.get("effort") or task.effort
        if effort not in ("low", "medium", "high", "xhigh"):
            raise HTTPException(400, "invalid effort")
        run = await ctx.runtime.start_task_run(task, effort)
        return {"run_id": run.id, "state": run.state, "thread_session_id": run.session_id}

    @r.post("/tasks/{task_id}/interrupt")
    async def interrupt_task(task_id: str):
        """Stop a live task run and clear its `executing` marker.

        Works even when the run loop is blocked inside a provider call: the run
        is cancelled by id, the task is finalised as `in_progress` (resumable),
        and the change is published so every screen stops showing "running".
        """
        task = await ctx.projects.get_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        run_id = ctx.runs.live_run_for_task(task_id)
        cancelled = False
        if run_id:
            cancelled = await ctx.runs.cancel(run_id)
        # Always clear the marker: a stale `executing` from a crashed process
        # must not survive an explicit user interrupt.
        await ctx.projects.interrupt_task_run(task_id, run_id=run_id, reason="user")
        fresh = await ctx.projects.get_task(task_id)
        return {
            "ok": True,
            "cancelled": cancelled,
            "run_id": run_id,
            "run_status": fresh.run_status if fresh else None,
        }

    @r.post("/tasks/{task_id}/effort")
    async def change_task_effort(task_id: str, payload: dict = Body(...)):
        """Change the effort of a task, on the fly when it is executing.

        The agent loop reads the effort per step, so a live run switches on its
        next model call. The task row and the run row are updated together, so
        a later manual run starts with the same effort.
        """
        task = await ctx.projects.get_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        effort = str(payload.get("effort") or "").strip()
        if effort not in ("low", "medium", "high", "xhigh"):
            raise HTTPException(400, "invalid effort")
        live = ctx.runs.live_run_for_task(task_id)
        # Persist on the task itself (the run uses it if started later).
        await ctx.projects.update_task(task_id, TaskUpdate(effort=effort))
        applied = False
        if live:
            applied = await ctx.runs.set_effort(live, effort)
        fresh = await ctx.projects.get_task(task_id)
        return {
            "ok": True,
            "effort": effort,
            "run_id": live,
            "applied": applied,
            "run_status": fresh.run_status if fresh else None,
        }

    @r.get("/tasks/{task_id}/trace")
    async def task_trace(task_id: str, limit: int = 400):
        """The live run trace for a task: plan, tool calls and reasoning.

        Built from `run_messages` (the persisted model history) so it survives
        reloads, plus the run row; empty when the task never ran.
        """
        task = await ctx.projects.get_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        runs = await ctx.runs.for_ref("task", task_id, limit=1)
        run = runs[0] if runs else None
        if run is None:
            return {"task_id": task_id, "run": None, "steps": [], "tools": [], "thinking": "", "text": ""}
        history = await ctx.runs.load_history(run.id)
        steps: list[dict] = []
        tools: list[dict] = []
        thinking: list[str] = []
        text: list[str] = []
        for turn in history:
            content = turn.get("content")
            # Synthetic turns (live context, tool results, the steering system
            # note) are not the immutable reply of a run; never surface them.
            if isinstance(content, str) and _is_synthetic_turn(content):
                continue
            if isinstance(content, str):
                if turn.get("role") == "assistant":
                    text.append(content)
                elif turn.get("role") == "user":
                    steps.append({"role": "user", "text": content[:2000]})
                continue
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "thinking" and block.get("thinking"):
                    thinking.append(block["thinking"])
                elif btype == "tool_use":
                    tools.append({"name": block.get("name"), "input": block.get("input", {})})
                elif btype == "tool_result":
                    if tools:
                        tools[-1]["result"] = str(block.get("content"))[:1200]
                        tools[-1]["error"] = bool(block.get("is_error"))
                elif btype == "text" and block.get("text"):
                    text.append(block["text"])
        return {
            "task_id": task_id,
            "run": run.model_dump(),
            "steps": steps,
            "tools": tools[-limit:],
            "thinking": "\n\n".join(thinking)[-8000:],
            "text": "\n\n".join(text)[-8000:],
        }

    @r.get("/tasks/{task_id}/thread")
    async def task_thread(task_id: str):
        """The conversation thread for a task: messages + run history.

        This is what the dashboard/mobile opens to follow or steer a task.
        """
        task = await ctx.projects.get_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        session_id = await ctx.runtime.task_thread(task, create=False)
        runs = await ctx.runs.for_ref("task", task_id, limit=5)
        active = next((r for r in runs if r.state not in TERMINAL), None)
        messages = (
            [m.model_dump() for m in await ctx.sessions.messages(session_id)] if session_id else []
        )
        return {
            "task_id": task_id,
            "session_id": session_id,
            "messages": messages,
            "runs": [r.model_dump() for r in runs],
            "active_run": active.model_dump() if active else None,
            "run_status": task.run_status,
            "status": task.status,
        }

    @r.post("/tasks/{task_id}/message")
    async def task_message(task_id: str, payload: dict = Body(...)):
        """Send a steering message into a task's thread (same agent, same tools)."""
        text = str(payload.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "text required")
        task = await ctx.projects.get_task(task_id)
        if task is None:
            raise HTTPException(404, "task not found")
        session_id = await ctx.runtime.task_thread(task)
        run, _queue = await ctx.runtime.start_chat_run(
            session_id=session_id, text=text, effort=payload.get("effort", "medium"),
            project_id=task.project_id, mode="task",
            extra_system=(
                "You are steering task execution in this thread. The user may redirect the work, "
                "ask for status, or request changes. Keep the task's status coherent and report "
                "concretely what you did."
            ),
        )
        return {"run_id": run.id, "session_id": session_id}

    # ------------------------------------------------------------ runs

    @r.get("/runs")
    async def list_runs(active: bool = False, limit: int = 50):
        return [x.model_dump() for x in await ctx.runs.list(active_only=active, limit=limit)]

    @r.get("/runs/{run_id}")
    async def get_run(run_id: str):
        run = await ctx.runs.get(run_id)
        if run is None:
            raise HTTPException(404, "run not found")
        return run.model_dump()

    @r.get("/runs/{run_id}/messages")
    async def run_messages(run_id: str):
        state = ctx.runtime.queue_for(run_id)
        if state is not None:
            raise HTTPException(409, "run is live; subscribe to /ws")
        return []

    @r.post("/runs/{run_id}/cancel")
    async def cancel_run(run_id: str):
        return {"cancelled": await ctx.runs.cancel(run_id)}

    @r.post("/runs/{run_id}/resume")
    async def resume_run(run_id: str, payload: dict = Body(default={})):
        """Continue an interrupted run from where it stopped.

        The interrupted run stays in the history; the response carries the NEW
        run id, which the client follows over the websocket like any run.
        """
        run = await _resume_run(run_id, payload.get("text"))
        return {"run_id": run.id, "session_id": run.session_id, "resumed_from": run_id}

    @r.post("/sessions/{session_id}/resume")
    async def resume_session_run(session_id: str, payload: dict = Body(default={})):
        run_id = payload.get("run_id")
        if not run_id:
            raise HTTPException(400, "run_id required")
        session = await ctx.sessions.get(session_id)
        if session is None:
            raise HTTPException(404, "session not found")
        old = await ctx.runs.get(run_id)
        if old is None or old.session_id != session_id:
            raise HTTPException(404, "run not found in this session")
        run = await _resume_run(run_id, payload.get("text"))
        return {"run_id": run.id, "session_id": session_id, "resumed_from": run_id}

    # ------------------------------------------------------------ automations

    @r.get("/automations")
    async def list_automations():
        return [a.model_dump() for a in await ctx.automations.list()]

    @r.post("/automations")
    async def create_automation(data: AutomationCreate):
        return (await ctx.automations.create(data)).model_dump()

    @r.patch("/automations/{auto_id}")
    async def update_automation(auto_id: str, data: AutomationUpdate):
        a = await ctx.automations.update(auto_id, data)
        if a is None:
            raise HTTPException(404, "automation not found")
        return a.model_dump()

    @r.delete("/automations/{auto_id}")
    async def delete_automation(auto_id: str):
        await ctx.automations.delete(auto_id)
        return {"ok": True}

    @r.post("/automations/{auto_id}/run")
    async def run_automation(auto_id: str):
        run = await ctx.automations.run_now(auto_id)
        return run.model_dump()

    @r.get("/automations/{auto_id}/runs")
    async def automation_runs(auto_id: str):
        return [x.model_dump() for x in await ctx.automations.runs(auto_id)]

    @r.get("/automations/{auto_id}/occurrences")
    async def automation_occurrences(auto_id: str, start: str, end: str):
        """Cron firings inside [start, end] — ISO timestamps, used by the week view."""
        from datetime import datetime

        try:
            start_dt = datetime.fromisoformat(start)
            end_dt = datetime.fromisoformat(end)
        except ValueError as exc:
            raise HTTPException(400, f"invalid window: {exc}") from exc
        if end_dt <= start_dt:
            raise HTTPException(400, "end must be after start")
        try:
            return await ctx.automations.occurrences(auto_id, start_dt, end_dt)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ------------------------------------------------------------ memory

    @r.get("/memory/tree")
    async def memory_tree():
        return await ctx.memory.tree()

    @r.get("/memory/file")
    async def memory_file(path: str):
        note = await ctx.memory.read(path)
        if note is None:
            raise HTTPException(404, "note not found")
        return note

    @r.put("/memory/file")
    async def memory_write(payload: dict = Body(...)):
        path = str(payload.get("path", "")).strip()
        if not path:
            raise HTTPException(400, "path required")
        return await ctx.memory.write(path, str(payload.get("content", "")), title=payload.get("title"))

    @r.delete("/memory/file")
    async def memory_delete(path: str):
        if not await ctx.memory.delete(path):
            raise HTTPException(404, "note not found")
        return {"ok": True}

    @r.post("/memory/search")
    async def memory_search(payload: dict = Body(...)):
        query = str(payload.get("query", "")).strip()
        if not query:
            return []
        return [h.model_dump() for h in await ctx.memory.search(
            query, limit=int(payload.get("limit", 20)), category=payload.get("category")
        )]

    @r.get("/memory/dreams")
    async def memory_dreams():
        return await ctx.memory.dreams()

    @r.post("/memory/dream")
    async def memory_dream():
        return await ctx.dreaming.dream(force=True)

    # ------------------------------------------------------------ skills

    @r.get("/skills")
    async def list_skills():
        return [s.model_dump() for s in await ctx.skills.list()]

    @r.post("/skills")
    async def create_skill(data: SkillCreate):
        return (await ctx.skills.create(data)).model_dump()

    @r.patch("/skills/{skill_id}")
    async def update_skill(skill_id: str, payload: dict = Body(...)):
        if "enabled" not in payload:
            raise HTTPException(400, "only `enabled` can be patched")
        skill = await ctx.skills.set_enabled(skill_id, bool(payload["enabled"]))
        if skill is None:
            raise HTTPException(404, "skill not found")
        return skill.model_dump()

    @r.get("/skills/{name}/docs")
    async def skill_docs(name: str):
        docs = await ctx.skills.read_docs(name)
        if docs is None:
            raise HTTPException(404, "skill not found")
        return {"name": name, "content": docs}

    # ------------------------------------------------------------ settings

    @r.get("/settings")
    async def get_settings():
        return {
            "settings": ctx.settings.all(),
            "secrets": await ctx.vault.presence(),
            "providers": await ctx.provider_status_fn(),
        }

    @r.patch("/settings")
    async def patch_settings(payload: dict = Body(...)):
        updated = await ctx.settings.patch(payload)
        return {"settings": updated}

    # ------------------------------------------------------------ providers

    @r.get("/providers")
    async def list_providers():
        """The providers this user uses (explicitly added or serving a slot)."""
        return {
            "providers": ctx.providers.visible(),
            "status": await ctx.providers.status(),
        }

    @r.post("/providers")
    async def add_provider(payload: dict = Body(...)):
        name = str(payload.get("provider", "")).strip().lower()
        result = await ctx.providers.add(name)
        if not result.get("ok"):
            raise HTTPException(400, result.get("error", "could not add provider"))
        return result

    @r.delete("/providers/{name}")
    async def remove_provider(name: str):
        result = await ctx.providers.remove(name)
        if not result.get("ok"):
            raise HTTPException(400, result.get("error", "could not remove provider"))
        return result

    @r.get("/providers/{name}/models")
    async def provider_models(name: str, refresh: bool = False):
        result = await ctx.providers.models(name, refresh=refresh)
        if result.get("error") == "unknown provider":
            raise HTTPException(404, "unknown provider")
        return result

    @r.put("/settings/secrets/{name}")
    async def set_secret(name: str, payload: dict = Body(...)):
        value = str(payload.get("value", "")).strip()
        if not value:
            raise HTTPException(400, "value required")
        await ctx.vault.set(name, value)
        # A key makes its provider usable: keep it in the curated provider set.
        from .. import llm
        from ..llm.providers import PROVIDER_SPECS

        for provider_name, spec in PROVIDER_SPECS.items():
            if name in spec.secret_names:
                await ctx.providers.add(provider_name)
                llm.catalog.invalidate(provider_name)
                break
        await ctx.security_audit("secret.set", {"name": name})
        return {"ok": True, "secrets": await ctx.vault.presence()}

    @r.delete("/settings/secrets/{name}")
    async def delete_secret(name: str):
        await ctx.vault.delete(name)
        from .. import llm
        from ..llm.providers import PROVIDER_SPECS

        for provider_name, spec in PROVIDER_SPECS.items():
            if name in spec.secret_names:
                llm.catalog.invalidate(provider_name)
                break
        await ctx.security_audit("secret.delete", {"name": name})
        return {"ok": True, "secrets": await ctx.vault.presence()}

    # ------------------------------------------------------------ backup

    @r.post("/backup/export")
    async def backup_export(payload: dict = Body(default={})):
        include_secrets = bool(payload.get("include_secrets", False))
        destination = str(payload.get("destination") or "")
        try:
            return await ctx.backup.export(
                include_secrets=include_secrets, destination=destination
            )
        except OSError as exc:
            raise HTTPException(400, f"não consegui escrever: {exc}") from exc

    @r.post("/backup/upload")
    async def backup_upload(file: UploadFile = File(...)):
        """Stage a chosen archive in the data dir so it can be opened by path.

        Browsers hand over bytes, not paths; the rest of the backup API works
        on paths (the same ones `aya backup` uses in the terminal).
        """
        from ..features.backup import BackupError

        name = Path(file.filename or "backup.tar.gz").name
        if not re.search(r"\.(tar\.gz|tgz|zip)$", name, re.IGNORECASE):
            raise HTTPException(400, "use um arquivo .tar.gz, .tgz ou .zip")
        dest_dir = ctx.config.data_dir / "backups"
        dest_dir.mkdir(parents=True, exist_ok=True)
        target = dest_dir / name
        tmp = target.with_suffix(target.suffix + ".part")
        try:
            with tmp.open("wb") as out:
                while chunk := await file.read(1024 * 1024):
                    out.write(chunk)
            tmp.replace(target)
            return await ctx.backup.inspect(str(target))
        except BackupError as exc:
            tmp.unlink(missing_ok=True)
            target.unlink(missing_ok=True)
            raise HTTPException(400, str(exc)) from exc

    @r.post("/backup/inspect")
    async def backup_inspect(payload: dict = Body(...)):
        from ..features.backup import BackupError

        try:
            return await ctx.backup.inspect(str(payload.get("path") or ""))
        except BackupError as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.post("/backup/restore")
    async def backup_restore(payload: dict = Body(...)):
        from ..features.backup import BackupError

        try:
            return await ctx.backup.import_archive(str(payload.get("path") or ""))
        except BackupError as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.get("/settings/catalog")
    async def settings_catalog():
        return {
            "providers": ctx.provider_catalog(),
            "available": [
                {"key": key, "label": value["label"], "docs": value["docs"], "local": value.get("local", False)}
                for key, value in ctx.provider_catalog().items()
            ],
            "efforts": ["low", "medium", "high", "xhigh"],
            "languages": ["pt", "en", "es", "fr", "zh"],
            "themes": ["aya", "dawn", "noir", "aurora"],
            "agent_kinds": ["schedule", "watch", "prompt"],
        }

    # ------------------------------------------------------------ usage

    @r.get("/usage/summary")
    async def usage_summary(days: int = 30):
        return await ctx.usage_summary(days)

    @r.get("/usage/events")
    async def usage_events(limit: int = 100):
        rows = await ctx.db.fetchall(
            "SELECT * FROM usage_events ORDER BY id DESC LIMIT ?", (limit,)
        )
        return [dict(r) for r in rows]

    # ------------------------------------------------------------ notifications

    @r.get("/notifications")
    async def list_notifications(unread: bool = False, limit: int = 50):
        return [n.model_dump() for n in await ctx.notifications.list(unread_only=unread, limit=limit)]

    @r.post("/notifications/{notification_id}/read")
    async def read_notification(notification_id: str):
        await ctx.notifications.mark_read(notification_id)
        return {"ok": True}

    @r.post("/notifications/read-all")
    async def read_all_notifications():
        await ctx.notifications.mark_all_read()
        return {"ok": True}

    @r.post("/notifications/{notification_id}/chat")
    async def notification_to_chat(notification_id: str):
        """Open the session behind a notification, or turn the notice into one.

        Notifications without a backing chat (deterministic `notify` actions,
        proactive cards, old records) become a new session whose first Aya
        message is the notification body, linked back to the card."""
        note = await ctx.notifications.get(notification_id)
        if note is None:
            raise HTTPException(404, "notification not found")
        session = await ctx.sessions.get(note.session_id) if note.session_id else None
        if session is None:
            title = (note.title or "Notificação").strip()[:200] or "Notificação"
            session = await ctx.sessions.create(SessionCreate(title=title))
            await ctx.sessions.add_message(
                session.id,
                "assistant",
                note.body or note.title,
                meta={"kind": "notification", "notification_id": note.id, "source": note.source},
            )
            await ctx.notifications.link_session(note.id, session.id)
        if not note.read:
            await ctx.notifications.mark_read(note.id)
        fresh = await ctx.sessions.get(session.id)
        return {"session_id": session.id, "session": (fresh or session).model_dump()}

    # ------------------------------------------------------------ voice

    @r.get("/voice/config")
    async def voice_config():
        return await ctx.voice.config()

    @r.post("/voice/stt")
    async def voice_stt(request: Request):
        form = await request.form()
        upload = form.get("file")
        if upload is None:
            raise HTTPException(400, "file required")
        data = await upload.read()
        if not data:
            raise HTTPException(400, "empty audio")
        try:
            return await ctx.voice.stt(data, getattr(upload, "filename", "audio.webm") or "audio.webm")
        except Exception as exc:
            raise HTTPException(503, str(exc)) from exc

    @r.post("/voice/tts")
    async def voice_tts(payload: dict = Body(...)):
        text = str(payload.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "text required")
        try:
            audio, media_type = await ctx.voice.tts(text, voice=payload.get("voice"))
        except Exception as exc:
            raise HTTPException(503, str(exc)) from exc
        return Response(audio, media_type=media_type)

    # ------------------------------------------------------------ telegram

    @r.get("/telegram/status")
    async def telegram_status():
        return await ctx.telegram.status()

    @r.post("/telegram/start")
    async def telegram_start():
        try:
            return await ctx.telegram.start()
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.post("/telegram/stop")
    async def telegram_stop():
        await ctx.telegram.stop()
        return await ctx.telegram.status()

    @r.post("/telegram/detect")
    async def telegram_detect(payload: dict = Body(default={})):
        """Wait for the next message to the bot, so the panel can learn who is
        talking to it without the user having to find a numeric id by hand."""
        try:
            return await ctx.telegram.detect(timeout_s=float(payload.get("timeout_s") or 25))
        except (TypeError, ValueError) as exc:
            raise HTTPException(400, str(exc)) from exc

    # ------------------------------------------------------------ translate

    @r.post("/translate")
    async def translate(payload: dict = Body(...)):
        text = str(payload.get("text", "")).strip()
        target = str(payload.get("target", "en"))
        if not text:
            raise HTTPException(400, "text required")
        from ..agent.prompt import LANGUAGE_NAMES

        language = LANGUAGE_NAMES.get(target, target)
        translated = await ctx.router.complete_text(
            prompt=f"Translate the following message to {language}. Return only the translation.\n\n{text}",
            system="You are a precise translator. Keep formatting and technical terms.",
            effort="low",
            kind="classify",
            max_tokens=min(4000, max(256, len(text))),
        )
        return {"translation": translated, "target": target}

    # ------------------------------------------------------------ github sync

    @r.get("/github/status")
    async def github_status(project_id: str):
        try:
            return await ctx.github.status(project_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.post("/github/push")
    async def github_push(payload: dict = Body(...)):
        try:
            return await ctx.github.push(str(payload["project_id"]))
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.post("/github/pull")
    async def github_pull(payload: dict = Body(...)):
        try:
            return await ctx.github.pull(str(payload["project_id"]))
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    # ------------------------------------------------------------ integrations (MCP)

    @r.get("/integrations")
    async def list_integrations():
        servers = ctx.integrations.servers()
        return [s.public() for s in servers]

    @r.get("/integrations/presets")
    async def integration_presets():
        """One-click MCP servers for the empty state (all official/well-known)."""
        return PRESETS

    @r.post("/integrations")
    async def upsert_integration(payload: dict = Body(...)):
        server = await ctx.integrations.upsert(payload)
        return server.public()

    @r.delete("/integrations/{server_id}")
    async def delete_integration(server_id: str):
        await ctx.integrations.remove(server_id)
        return {"ok": True}

    @r.post("/integrations/{server_id}/toggle")
    async def toggle_integration(server_id: str, payload: dict = Body(...)):
        await ctx.integrations.toggle(server_id, bool(payload.get("enabled", True)))
        return {"ok": True}

    @r.post("/integrations/{server_id}/test")
    async def test_integration(server_id: str):
        try:
            return await ctx.integrations.warm(server_id)
        except Exception as exc:
            raise HTTPException(400, str(exc)) from exc

    @r.post("/integrations/{server_id}/disconnect")
    async def disconnect_integration(server_id: str):
        await ctx.integrations.disconnect(server_id)
        await ctx.integrations._mark(server_id, status="unknown")
        return {"ok": True}

    # ------------------------------------------------------------ self-edit

    @r.get("/selfedit/status")
    async def selfedit_status(checkpoint_id: str | None = None):
        return ctx.selfedit.status(checkpoint_id)

    @r.post("/selfedit/begin")
    async def selfedit_begin(payload: dict = Body(default={})):
        checkpoint = await ctx.selfedit.begin(
            str(payload.get("title", "self edit")), str(payload.get("summary", ""))
        )
        return {"checkpoint_id": checkpoint.id, "baseline": checkpoint.baseline}

    @r.post("/selfedit/validate")
    async def selfedit_validate(payload: dict = Body(default={})):
        return await ctx.selfedit.validate(payload.get("checkpoint_id"))

    @r.post("/selfedit/publish")
    async def selfedit_publish(payload: dict = Body(default={})):
        try:
            return await ctx.selfedit.publish(payload.get("checkpoint_id"))
        except PermissionError as exc:
            raise HTTPException(403, str(exc)) from exc

    @r.post("/selfedit/rollback")
    async def selfedit_rollback(payload: dict = Body(...)):
        try:
            return await ctx.selfedit.rollback(str(payload["checkpoint_id"]))
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc

    # ------------------------------------------------------------ agent metadata

    @r.get("/agent/subagents")
    async def list_subagents():
        return ctx.subagents.list()

    # ------------------------------------------------------------ Claude Code hosts

    @r.get("/claude/hosts")
    async def claude_hosts():
        svc = ctx.claude_hosts
        return {
            "hosts": [{**h.public(), "available": svc.local_available()} if h.is_local else h.public()
                      for h in svc.hosts()],
            "busy": svc.busy_hosts(),
            "cli_available": svc.local_available(),
            "modes": list(PERMISSION_MODES),
        }

    @r.post("/claude/hosts")
    async def upsert_claude_host(payload: dict = Body(...)):
        try:
            host = await ctx.claude_hosts.upsert(payload)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return host.public()

    @r.delete("/claude/hosts/{host_id}")
    async def delete_claude_host(host_id: str):
        try:
            await ctx.claude_hosts.remove(host_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"ok": True}

    @r.post("/claude/hosts/{host_id}/check")
    async def check_claude_host(host_id: str):
        host = ctx.claude_hosts.host(host_id)
        if host is None:
            raise HTTPException(404, "host not found")
        return {"host_id": host.id, **await ctx.claude_hosts.check(host)}

    @r.post("/claude/run")
    async def claude_run(payload: dict = Body(...)):
        from ..agent.claude_tools import latest_claude_session, start_run

        session_id = str(payload.get("session_id") or "").strip()
        if not session_id:
            raise HTTPException(400, "session_id required")
        claude_session = payload.get("claude_session_id")
        if not claude_session and payload.get("continue_chat", True):
            claude_session = await latest_claude_session(ctx, session_id)
        try:
            run = await start_run(
                ctx,
                prompt=str(payload.get("prompt") or ""),
                session_id=session_id,
                host=payload.get("host"),
                cwd=payload.get("cwd"),
                claude_session_id=claude_session,
                permission_mode=payload.get("permission_mode"),
                allowed_tools=payload.get("allowed_tools"),
                model=payload.get("model"),
                effort=payload.get("effort"),
                max_budget_usd=payload.get("max_budget_usd"),
                timeout_s=payload.get("timeout_s"),
            )
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(503, str(exc)) from exc
        return {"run_id": run.id, "host": run.ref_id, "state": run.state}

    @r.get("/claude/runs")
    async def claude_runs(limit: int = 20):
        rows = await ctx.db.fetchall(
            "SELECT * FROM runs WHERE kind='claude' ORDER BY created_at DESC LIMIT ?",
            (min(max(limit, 1), 100),),
        )
        from ..models import map_run

        return [map_run(r).model_dump() for r in rows]

    @r.post("/claude/runs/{run_id}/cancel")
    async def claude_cancel_run(run_id: str):
        return {"cancelled": await ctx.runs.cancel(run_id), "run_id": run_id}

    return r


def _is_synthetic_turn(content: str) -> bool:
    """Prompt scaffolding injected as a user turn: not part of the reply."""
    head = content.lstrip()[:80].lower()
    return head.startswith(
        (
            "live state (",
            "you are steering task execution",
            "you are executing a concrete task",
            "## task execution protocol",
        )
    )


def _sse(event: dict[str, Any]) -> str:
    return f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
