"""AgentRuntime: the single loop behind chat, tasks, automations and Telegram.

One `AgentLoop` = one LLM conversation with tools. Every iteration:
 1. build request (system + memory + session context)
 2. stream, forwarding text/thinking/tool events to bus + SSE queue
 3. execute tool calls, append results
 4. repeat until no tool calls or the effort step cap is reached

Chat runs persist assistant text to the session; task runs edit a workspace and
record a result. Both publish `run.*` events for the dashboard.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any

from ..config import STEP_HARD_CAP
from ..llm.providers import LLMResult
from ..models import Automation, SessionCreate, Task, TaskRunStatus, now_iso
from . import claude_tools as claude_tools_mod  # noqa: F401  (registers claude tools)
from . import tools as tools_mod
from .prompt import build_live_context, build_system_prompt

log = logging.getLogger("aya.runtime")


@dataclass
class LoopResult:
    text: str
    result: LLMResult | None = None
    steps: int = 0
    stop_reason: str = "end_turn"
    error: str | None = None
    tool_calls: list[str] = field(default_factory=list)
    # Set together with stop_reason == "interrupted":
    # "step_budget" | "cost_budget" | "time_budget" | "loop_detected".
    interrupted_reason: str | None = None


class AgentLoop:
    def __init__(
        self,
        *,
        ctx,
        handle,
        system: str,
        history: list[dict[str, Any]] | None = None,
        mode: str = "chat",
        tool_ctx: tools_mod.ToolContext | None = None,
        max_steps: int | None = None,
        provider_name: str = "anthropic",
        allowed_tools: set[str] | None = None,
    ):
        self.ctx = ctx
        self.handle = handle
        self.system = system
        self.mode = mode
        self.tool_ctx = tool_ctx
        # Effort never caps steps. `max_steps` is an explicit budget (subagents)
        # and otherwise the fixed safety backstop from settings/config.
        if max_steps is not None:
            self.max_steps = max_steps
        else:
            settings = getattr(ctx, "settings", None)
            cap = int((settings.get("agent_step_cap") if settings else 0) or 0)
            self.max_steps = cap or STEP_HARD_CAP
        # Cost/time budgets: 0 disables a brake. Read once per run.
        settings = getattr(ctx, "settings", None)
        self.max_cost_usd = float((settings.get("run_max_cost_usd") if settings else 0) or 0)
        self.max_seconds = float((settings.get("run_max_seconds") if settings else 0) or 0)
        self.history: list[dict[str, Any]] = history or []
        self.steps = 0
        self.tool_calls: list[str] = []
        self.sse_queue: asyncio.Queue[dict[str, Any]] | None = None
        self.provider_name = provider_name
        self.allowed_tools = allowed_tools
        self.usage_totals: dict[str, int] = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_read_tokens": 0,
            "cache_write_tokens": 0,
        }
        self.cost_total = 0.0
        self.last_result: LLMResult | None = None
        self._cancelled = False
        # Repeated-tool guard: last `(tool, input)` signature and how many
        # consecutive iterations asked for it.
        self._repeat_sig: str | None = None
        self._repeat_count = 0
        self.interrupted_reason: str | None = None

    # -------------------------------------------------------------- emit

    def publish(self, event_type: str, payload: dict[str, Any]) -> None:
        payload = {"run_id": self.handle.id, "session_id": self.handle.session_id, **payload}
        self.ctx.bus.publish(event_type, payload)
        if self.sse_queue is not None:
            self.sse_queue.put_nowait({"type": event_type, "payload": payload})

    def _tool_emit(self, event_type: str, payload: dict[str, Any]) -> None:
        self.publish(event_type, payload)

    # -------------------------------------------------------------- loop

    def cancel(self) -> None:
        self._cancelled = True

    async def run(self, user_text: str | None = None) -> LoopResult:
        """Run until the model stops asking for tools.

        Termination is tracked explicitly in `outcome` (not by control flow), so
        new exits (budget, approval pause, handoff) only set a value here and
        never depend on `while/else` subtleties.
        """
        if user_text is not None:
            self.history.append({"role": "user", "content": user_text})
        if not getattr(self, "_live_injected", False):
            self._live_injected = True
            live = await build_live_context(self.ctx)
            if live:
                self.history.append({"role": "user", "content": [{"type": "text", "text": live}]})
        final_text: list[str] = []
        error: str | None = None
        stop_reason = "end_turn"
        outcome: str | None = None  # "done" | "cancelled" | "error" | "refused" | "budget"
        loop_started = time.monotonic()
        while self.steps < self.max_steps and outcome is None:
            if self._cancelled:
                outcome = "cancelled"
                break
            # Time brake: a wall-clock budget, independent of effort.
            if self.max_seconds > 0 and time.monotonic() - loop_started >= self.max_seconds:
                outcome = "budget"
                self.interrupted_reason = "time_budget"
                break
            self.steps += 1
            await self.handle.svc.db.execute(
                "UPDATE runs SET steps=?, updated_at=? WHERE id=?", (self.steps, now_iso(), self.handle.id)
            )
            await self.handle.save_history(self.history)
            messages = self._trim_history(self.history)
            turn_text: list[str] = []
            tool_uses: list[dict[str, Any]] = []
            done_result: LLMResult | None = None
            async for event in self.ctx.router.stream(
                effort=self.handle.effort,
                system=self.system,
                messages=messages,
                tools=await self._tool_defs_async(),
                kind="chat" if self.mode == "chat" else "agent",
                run_id=self.handle.id,
                session_id=self.handle.session_id,
                on_route=self._on_route,
            ):
                etype = event["type"]
                if etype == "text":
                    turn_text.append(event["text"])
                    self.publish(
                        "message.delta",
                        {
                            "run_id": self.handle.id,
                            "session_id": self.handle.session_id,
                            "message_id": self.handle.id,
                            "delta": event["text"],
                            "channel": "text",
                        },
                    )
                elif etype == "thinking":
                    self.publish(
                        "message.delta",
                        {
                            "run_id": self.handle.id,
                            "session_id": self.handle.session_id,
                            "message_id": self.handle.id,
                            "delta": event["text"],
                            "channel": "thinking",
                        },
                    )
                elif etype == "tool_use":
                    tool_uses.append(event)
                elif etype == "done":
                    done_result = event["result"]
                elif etype == "error":
                    error = event["error"]
                if self._cancelled:
                    break
            if turn_text:
                final_text.append("".join(turn_text))
            if self._cancelled:
                outcome = "cancelled"
                stop_reason = "cancelled"
                self.history.append(
                    {"role": "assistant", "content": {"type": "text", "text": "".join(turn_text)[:4000]}}
                )
                break
            if error:
                outcome = "error"
                break
            if done_result is None:
                error = "model returned no result"
                outcome = "error"
                break
            self.last_result = done_result
            stop_reason = done_result.stop_reason
            self._accumulate_usage(done_result)
            assistant_content = [self._jsonable(b) for b in done_result.content]
            if done_result.refused:
                final_text.append("[A resposta foi recusada pelos filtros do provedor.]")
                self.history.append({"role": "assistant", "content": assistant_content or "refused"})
                outcome = "refused"
                break
            if not tool_uses:
                self.history.append({"role": "assistant", "content": assistant_content or done_result.text})
                outcome = "done"
                break
            # Repeated-tool guard: the real loop brake. If the model asks for
            # the exact same (tool, input) three iterations in a row it is
            # spinning; stop cleanly and leave a note for the resumed turn.
            signature = _tool_signature(tool_uses)
            if signature is not None and signature == self._repeat_sig:
                self._repeat_count += 1
            else:
                self._repeat_sig = signature
                self._repeat_count = 1
            if self._repeat_count >= 3:
                self.history.append({"role": "assistant", "content": assistant_content})
                self.history.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": tu["id"],
                                "content": (
                                    f"[interrompido] A mesma chamada ({signature}) se repetiu "
                                    "3 vezes seguidas. Pare de repetir e mude de abordagem."
                                ),
                                "is_error": True,
                            }
                            for tu in tool_uses
                        ],
                    }
                )
                outcome = "budget"
                self.interrupted_reason = "loop_detected"
                break
            # Append the assistant turn (with tool_use blocks) then run tools.
            self.history.append({"role": "assistant", "content": assistant_content})
            results = []
            for tu in tool_uses:
                self.tool_calls.append(tu["name"])
                text, is_error = await tools_mod.execute(tu["name"], tu.get("input") or {}, self.tool_ctx)
                results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": tu["id"],
                        "content": text,
                        **({"is_error": True} if is_error else {}),
                    }
                )
            self.history.append({"role": "user", "content": results})
            self.handle.result_text = "\n\n".join(final_text)[-4000:] or None
            # Cost brake: checked after the step's usage is known.
            if self.max_cost_usd > 0 and self.cost_total >= self.max_cost_usd:
                outcome = "budget"
                self.interrupted_reason = "cost_budget"
                break
        if outcome is None:
            outcome = "budget"
            if not self._cancelled:
                self.interrupted_reason = self.interrupted_reason or "step_budget"
        if outcome == "budget":
            # Anything that stops a run early is an INTERRUPTION, never a
            # success: the runner persists it as `interrupted` (resumable) and
            # the banner below tells the user why.
            stop_reason = "interrupted"
            error = _interrupt_message(
                self.interrupted_reason or "step_budget", self.max_steps, self.cost_total
            )
            final_text.append(error)
        if outcome == "cancelled":
            error = None
            stop_reason = "cancelled"
        if not final_text and self.last_result and self.last_result.text:
            final_text.append(self.last_result.text)
        self.handle.usage = {**self.usage_totals, "cost_usd": round(self.cost_total, 8)}
        self._finished = True
        return LoopResult(
            text="\n\n".join(t for t in final_text if t).strip(),
            result=self.last_result,
            steps=self.steps,
            stop_reason=stop_reason,
            error=error,
            tool_calls=self.tool_calls,
            interrupted_reason=self.interrupted_reason,
        )

    async def _tool_defs_async(self) -> list[dict[str, Any]]:
        defs = await tools_mod.api_defs_async(self.mode, self.tool_ctx)
        if self.allowed_tools is None:
            return defs
        return [d for d in defs if d["name"] in self.allowed_tools]

    def _tool_defs(self) -> list[dict[str, Any]]:
        defs = tools_mod.api_defs(self.mode)
        if self.allowed_tools is None:
            return defs
        return [d for d in defs if d["name"] in self.allowed_tools]

    async def _on_route(self, route) -> None:
        await self.handle.set_model(route.key)
        self.provider_name = route.provider

    def _accumulate_usage(self, result: LLMResult) -> None:
        self.usage_totals["input_tokens"] += result.input_tokens
        self.usage_totals["output_tokens"] += result.output_tokens
        self.usage_totals["cache_read_tokens"] += result.cache_read_tokens
        self.usage_totals["cache_write_tokens"] += result.cache_write_tokens
        self.cost_total += result.cost_usd

    def _trim_history(self, history: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Keep the history under a char budget, preserving tool_use/result pairs."""
        limit_chars = int(self.ctx.settings.get("memory", {}).get("context_chars", 24000)) * 3
        total = 0
        keep: list[dict[str, Any]] = []
        for turn in reversed(history):
            size = len(json.dumps(turn.get("content"), ensure_ascii=False, default=str))
            if keep and total + size > limit_chars:
                break
            keep.append(turn)
            total += size
        keep.reverse()
        # Never start with tool results (requires preceding assistant tool_use).
        while keep and keep[0]["role"] == "user" and isinstance(keep[0]["content"], list):
            keep.pop(0)
        return keep or history[-2:]

    @staticmethod
    def _jsonable(block: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(block, dict):
            return {"type": "text", "text": str(block)}
        if block.get("type") == "tool_use":
            return {"type": "tool_use", "id": block["id"], "name": block["name"], "input": block.get("input", {})}
        if block.get("type") == "thinking":
            return {"type": "thinking", "thinking": block.get("thinking", ""), "signature": block.get("signature", "")}
        return {"type": "text", "text": block.get("text", "")}


class AgentRuntime:
    def __init__(self, ctx):
        self.ctx = ctx
        self._queues: dict[str, asyncio.Queue] = {}

    # -------------------------------------------------------------- chat

    async def prepare_chat(
        self,
        *,
        session_id: str,
        text: str,
        effort: str = "medium",
        project_id: str | None = None,
        history: list[dict[str, Any]] | None = None,
    ):
        ctx = self.ctx
        session = await ctx.sessions.get(session_id)
        if session is None:
            raise ValueError("session not found")
        project_id = project_id or session.project_id
        project = await ctx.projects.get(project_id) if project_id else None
        memory_context = await ctx.memory.context_for(text, project_id=project_id)
        system = await build_system_prompt(
            ctx=ctx,
            session=session,
            project=project,
            memory_context=memory_context,
            effort=effort,
            mode="chat",
        )
        return session, system

    async def start_chat_run(
        self,
        *,
        session_id: str,
        text: str,
        effort: str = "medium",
        project_id: str | None = None,
        resume_run_id: str | None = None,
        mode: str = "chat",
        extra_system: str | None = None,
    ):
        """Create the run + user message, return (run, sse_queue). Streams start
        only once the caller iterates the queue."""
        ctx = self.ctx
        session, system = await self.prepare_chat(
            session_id=session_id, text=text, effort=effort, project_id=project_id
        )
        if extra_system:
            system += "\n\n" + extra_system
        run = await ctx.runs.create(
            kind="chat", ref_id=session_id, session_id=session_id, effort=effort,
            model=ctx.router.model_string(effort),
        )
        queue: asyncio.Queue = asyncio.Queue()
        self._queues[run.id] = queue
        await ctx.sessions.add_message(session_id, "user", text, run_id=run.id)
        # First message titles an untitled session deterministically (no LLM call).
        if session.message_count == 0 and session.title in ("Nova conversa", "New session", ""):
            await ctx.sessions.touch_title(session_id, _title_from(text))
        handle = _ChatHandle(ctx, run)
        loop = AgentLoop(
            ctx=ctx,
            handle=handle,
            system=system,
            mode=mode,
            tool_ctx=tools_mod.ToolContext(
                ctx=ctx,
                session_id=session_id,
                run_id=run.id,
                project_id=project_id or session.project_id,
                effort=effort,
            ),
        )
        loop.tool_ctx.emit = lambda t, p: loop_publish(loop, t, p)
        loop.sse_queue = queue
        ctx.runs.register_loop(run.id, loop)
        history: list[dict[str, Any]] = []
        if resume_run_id:
            history = await ctx.runs.load_history(resume_run_id)
        else:
            prior = await ctx.sessions.context_messages(session_id, limit=40)
            for msg in prior[:-1]:
                if msg.role == "user":
                    history.append({"role": "user", "content": [{"type": "text", "text": msg.content}]})
                elif msg.role == "assistant":
                    history.append({"role": "assistant", "content": [{"type": "text", "text": msg.content}]})
        loop.history = history

        async def runner(_handle):
            # run.started was already published by RunService.create, so every
            # client (web, phone, CLI) follows this run — resumed ones included.
            ctx.bus.publish("run.state", {"run_id": run.id, "state": "executing"})
            result = await loop.run(text)
            if result.text:
                msg = await ctx.sessions.add_message(
                    session_id, "assistant", result.text, run_id=run.id,
                    meta={"model": loop.last_result.model if loop.last_result else None,
                          "tools": result.tool_calls, "steps": result.steps},
                )
                ctx.bus.publish("message.completed", {"run_id": run.id, "message": msg.model_dump()})
            if result.stop_reason == "cancelled":
                await handle.finish("cancelled", result=result.text or None)
            elif result.stop_reason == "interrupted":
                await handle.finish("interrupted", result=result.text or None, error=result.error)
            else:
                status = "failed" if result.error and not result.text else "completed"
                await handle.finish(
                    status, result=result.text or None, error=result.error if status == "failed" else None
                )
            self._queues.pop(run.id, None)
            if queue is not None:
                queue.put_nowait({"type": "done", "payload": {"run_id": run.id, "error": result.error}})
            return result.text

        task = asyncio.create_task(
            ctx.runs._supervise(_handle_adapter(handle), runner), name=f"chat:{run.id}"
        )
        ctx.runs._tasks[run.id] = task
        task.add_done_callback(lambda _t: ctx.runs._tasks.pop(run.id, None))
        return run, queue

    def queue_for(self, run_id: str) -> asyncio.Queue | None:
        return self._queues.get(run_id)

    # -------------------------------------------------------------- tasks

    async def task_thread(self, task: Task, *, create: bool = True) -> str | None:
        """The chat thread that owns this task's execution history.

        One thread per task (`task:<id>`); it doubles as a conversation the user
        can steer by sending messages. Created on demand.
        """
        ctx = self.ctx
        title = f"task:{task.id}"
        sessions = await ctx.sessions.list(include_archived=True)
        existing = next((s for s in sessions if s.title == title), None)
        if existing:
            return existing.id
        if not create:
            return None
        thread = await ctx.sessions.create(
            SessionCreate(title=title, project_id=task.project_id)
        )
        return thread.id

    async def start_task_run(self, task: Task, effort: str, session_id: str | None = None):
        ctx = self.ctx
        project = await ctx.projects.get(task.project_id) if task.project_id else None
        # A task run always writes its history into the task thread.
        thread_id = session_id or await self.task_thread(task)
        run = await ctx.runs.create(
            kind="task", ref_id=task.id, session_id=thread_id, effort=effort,
            model=ctx.router.model_string(effort),
        )
        await ctx.projects.set_task_run(task.id, run_id=run.id, state="executing")
        handle = _TaskHandle(ctx, run)

        brief = _task_brief(task, project)
        system = await build_system_prompt(ctx=ctx, project=project, effort=effort, mode="task")
        system += (
            "\n\n## Task execution protocol\n"
            "You are executing a concrete task in its project workspace. Work in this order:\n"
            "1. Inspect the workspace (list_dir, search_files) and read what matters.\n"
            "2. Call update_plan with the concrete steps.\n"
            "3. Implement with write_file/edit_file (or run_command where appropriate).\n"
            "4. Validate: run the project's tests/build if it has them; otherwise verify by reading/running.\n"
            "5. Finish with a short report: what changed (files), how it was verified, and what is left.\n"
            "Only use tools that exist in this run. Do not claim validation you did not perform."
        )
        if task.project_id == "p_self":
            system += (
                "\n\n## Self-edit protocol (this task edits Aya herself)\n"
                "1. Call self_edit_begin(title, summary) BEFORE any change.\n"
                "2. Read current files with workspace='self'; follow AUTO_EDIT_CONTRACT.md.\n"
                "3. Edit with write_file/edit_file (workspace='self'). UI changes must use theme "
                "tokens and existing primitives; never add dependencies.\n"
                "4. Call self_edit_validate; fix failures and re-validate.\n"
                "5. Only when validation passes, call self_edit_publish, and tell the user that "
                "backend changes apply after a restart and the frontend needs a reload."
            )
        loop = AgentLoop(
            ctx=ctx,
            handle=handle,
            system=system,
            mode="task",
            tool_ctx=tools_mod.ToolContext(
                ctx=ctx,
                session_id=thread_id,
                run_id=run.id,
                project_id=task.project_id,
                effort=effort,
            ),
        )
        loop.tool_ctx.emit = lambda t, p: loop_publish(loop, t, p)
        ctx.runs.register_loop(run.id, loop)

        async def runner(_handle):
            # The brief is the first user turn of the thread (visible + steerable).
            await ctx.sessions.add_message(
                thread_id, "user", brief, run_id=run.id, meta={"kind": "task-brief", "task_id": task.id}
            )
            ctx.bus.publish("run.state", {"run_id": run.id, "state": "planning", "task_id": task.id})
            result = await loop.run(None)
            # Final task lifecycle state (see models.TaskRunStatus). An
            # interruption is not a failure: the task keeps its progress and
            # can be resumed (run_status stays `in_progress`).
            if result.stop_reason in ("cancelled", "interrupted"):
                state: TaskRunStatus = "in_progress"
            elif not result.error:
                state = "done"
            elif result.text:
                state = "in_progress"
            else:
                state = "blocked"
            await ctx.projects.complete_task_run(task.id, state=state, run_id=run.id)
            if result.text:
                await ctx.sessions.add_message(
                    thread_id, "assistant", result.text, run_id=run.id,
                    meta={"task_id": task.id, "tools": result.tool_calls, "steps": result.steps},
                )
            if result.stop_reason in ("cancelled", "interrupted"):
                await ctx.notifications.create(
                    title=f"Tarefa interrompida: {task.title}",
                    body="O progresso foi preservado. Abra a tarefa para retomar ou orientar a Aya.",
                    level="info",
                    source="task",
                    session_id=thread_id,
                )
            else:
                await ctx.notifications.create(
                    title=f"Tarefa concluída: {task.title}" if state == "done" else f"Tarefa com pendências: {task.title}",
                    body=(result.text or result.error or "")[:280],
                    level="success" if state == "done" else "warning",
                    source="task",
                    session_id=thread_id,
                )
            # An interruption is finalised with its own state *before* the
            # supervisor would report `completed`: a stopped run must never
            # look like it finished on its own.
            if result.stop_reason == "cancelled":
                final_state = "cancelled"
            elif result.stop_reason == "interrupted":
                final_state = "interrupted"
            else:
                final_state = "failed" if result.error and not result.text else "completed"
            await handle.finish(final_state, result=result.text or None, error=result.error)
            if final_state in ("cancelled", "interrupted"):
                await ctx.runs.set_state(run.id, final_state)
            return result.text

        task_obj = asyncio.create_task(ctx.runs._supervise(handle, runner), name=f"task:{run.id}")
        ctx.runs._tasks[run.id] = task_obj

        def _cleanup(_t) -> None:
            # Both registries must forget the run, otherwise `live_run_for_task`
            # keeps reporting a finished run and a re-run gets a phantom 409.
            ctx.runs._tasks.pop(run.id, None)
            ctx.runs._loops.pop(run.id, None)

        task_obj.add_done_callback(_cleanup)
        ctx.runs.register_task(run.id, task.id)
        ctx.bus.publish(
            "task.updated",
            {"id": task.id, "run_id": run.id, "run_status": "executing", "thread_session_id": thread_id},
        )
        return run

    async def run_sync_prompt(
        self,
        *,
        prompt: str,
        effort: str = "low",
        mode: str = "automation",
        automation: Automation | None = None,
        telegram_enabled: bool = True,
    ) -> str:
        """Persisted one-shot agent call for automation 'llm' actions.

        Automations do not open chat sessions on their own: the result goes to
        the notification centre (and Telegram) and only becomes a chat when the
        user clicks "Virar chat" on the notification."""
        ctx = self.ctx
        run = await ctx.runs.create(
            kind="automation",
            ref_id=automation.id if automation is not None else None,
            effort=effort,
            model=ctx.router.model_string(effort),
        )
        handle = _TaskHandle(ctx, run)
        system = await build_system_prompt(ctx=ctx, effort=effort, mode=mode)
        loop = AgentLoop(
            ctx=ctx,
            handle=handle,
            system=system,
            mode=mode,
            tool_ctx=tools_mod.ToolContext(
                ctx=ctx,
                run_id=run.id,
                automation_id=automation.id if automation is not None else None,
                telegram_enabled=telegram_enabled,
                effort=effort,
            ),
        )
        try:
            result = await loop.run(prompt)
        except Exception as exc:
            await handle.finish("failed", error=str(exc))
            raise
        failed = bool(result.error) and not result.text
        await handle.finish(
            "failed" if failed else "completed",
            result=result.text or None,
            error=result.error if failed else None,
        )
        return result.text


def loop_publish(loop: AgentLoop, event_type: str, payload: dict[str, Any]) -> None:
    loop.publish(event_type, payload)


def _tool_signature(tool_uses: list[dict[str, Any]]) -> str | None:
    """Stable signature of one iteration's tool calls (name + sorted input).

    Identical calls repeated across iterations mean the model is spinning,
    regardless of whether it asked for one tool or several.
    """
    if not tool_uses:
        return None
    parts = [f"{tu['name']}:{json.dumps(tu.get('input') or {}, sort_keys=True)}" for tu in tool_uses]
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def _interrupt_message(reason: str, max_steps: int, cost: float) -> str:
    """Deterministic banner appended to the run's text. The model never writes
    this: the user must always know a run was paused, and why."""
    if reason == "cost_budget":
        return f"Pausado: orçamento de custo atingido (US$ {cost:.2f}). Posso continuar de onde parei."
    if reason == "time_budget":
        return "Pausado: orçamento de tempo atingido. Posso continuar de onde parei."
    if reason == "loop_detected":
        return "Pausado: a mesma chamada se repetiu 3 vezes seguidas. Posso continuar com outra abordagem."
    return f"Pausado: limite de passos atingido ({max_steps}). Posso continuar de onde parei."


def _title_from(text: str) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    return (clean[:60] + "…") if len(clean) > 60 else (clean or "Nova conversa")


def _task_brief(task: Task, project) -> str:
    parts = [f"# Task: {task.title}", task.description or "(no description)"]
    if task.milestone:
        parts.append(f"Milestone: {task.milestone}")
    if project:
        parts.append(f"Project: {project.name} ({project.category})")
        if project.description:
            parts.append(f"Project context: {project.description}")
        if project.local_path:
            parts.append(f"Workspace: {project.local_path}")
        elif project.repo_url:
            parts.append(f"Repository: {project.repo_url} (not cloned locally; work in the default workspace)")
    parts.append(f"Priority: {task.priority}/4 · effort: {task.effort}")
    return "\n".join(parts)


class _BaseHandle:
    def __init__(self, ctx, run):
        self.ctx = ctx
        self.svc = ctx.runs
        self.run = run
        self.usage: dict[str, Any] = {}
        self.result_text: str | None = None

    @property
    def id(self) -> str:
        return self.run.id

    @property
    def effort(self) -> str:
        return self.run.effort

    @property
    def session_id(self) -> str | None:
        return self.run.session_id

    async def set_model(self, model: str) -> None:
        await self.svc.set_result(self.id, model=model)

    async def save_history(self, history) -> None:
        await self.svc.save_history(self.id, history)

    async def load_history(self):
        return await self.svc.load_history(self.id)


class _ChatHandle(_BaseHandle):
    finished = False

    async def set_state(self, state: str) -> None:
        await self.svc.set_state(self.id, state)

    async def finish(self, state: str, *, result=None, error=None) -> None:
        # The runner finalises an explicit verdict (cancelled, interrupted,
        # failed); `_supervise` afterwards reports a generic "completed" for
        # any runner that returned. That late report must not heal a
        # deliberate verdict back into a success.
        if self.finished and state == "completed":
            return
        self.finished = True
        await self.svc.db.execute(
            "UPDATE runs SET state=?, result=COALESCE(?, result), error=?, usage=?, finished_at=?, updated_at=? WHERE id=?",
            (state, result, error, json.dumps(self.usage, ensure_ascii=False), now_iso(), now_iso(), self.id),
        )
        self.ctx.bus.publish(
            "run.completed",
            {"run_id": self.id, "status": state, "usage": self.usage, "error": error,
             "session_id": self.session_id, "kind": "chat"},
        )


class _TaskHandle(_ChatHandle):
    async def finish(self, state: str, *, result=None, error=None) -> None:
        await super().finish(state, result=result, error=error)


class _handle_adapter:
    """Adapts an internal loop handle to the RunHandle surface `_supervise` uses."""

    def __init__(self, handle):
        self.handle = handle
        self.run = handle.run

    async def set_state(self, state: str) -> None:
        await self.run_svc_set_state(state)

    async def run_svc_set_state(self, state: str) -> None:
        await self.handle.svc.set_state(self.run.id, state)

    async def finish(self, state: str, *, result=None, error=None) -> None:
        pass  # the chat/task runner finishes explicitly
