"""Automation engine.

Design rule: an automation is a deterministic spec first. `schedule` and `watch`
run shell/HTTP/python actions; only `llm` actions (and `prompt` automations)
reach a model, and the router sends them to the economical slot by default.

Actions carry their own parameters; a failing automation records its error and
never crashes the scheduler.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

import httpx
from croniter import croniter

from ..models import (
    Automation,
    AutomationCreate,
    AutomationRun,
    AutomationUpdate,
    dumps,
    map_automation,
    new_id,
    now_iso,
)

log = logging.getLogger("aya.automations")

# Action handlers: name -> async fn(service, action, context) -> str.
# Adding an action kind = register one function (no branching in the engine).
ACTION_HANDLERS: dict[str, ActionHandler] = {}

ActionHandler = "Callable[..., Awaitable[str]]"


def _cron_next(cron: str, base: datetime | None = None) -> str | None:
    try:
        itr = croniter(cron, base or datetime.now(UTC))
        return itr.get_next(datetime).isoformat(timespec="seconds")
    except (ValueError, KeyError) as exc:
        log.warning("bad cron %s: %s", cron, exc)
        return None


def _cron_occurrences(cron: str, start: datetime, end: datetime, limit: int = 500) -> list[str]:
    """Cron firings in [start, end] — the weekly view's source of truth.

    Capped so a `* * * * *` expression over a long window cannot spin; the
    caller is expected to ask for at most a couple of months."""
    try:
        itr = croniter(cron, start)
    except (ValueError, KeyError) as exc:
        log.warning("bad cron %s: %s", cron, exc)
        return []
    out: list[str] = []
    try:
        while len(out) < limit:
            nxt = itr.get_next(datetime)
            if nxt > end:
                break
            out.append(nxt.isoformat(timespec="seconds"))
    except (ValueError, KeyError):
        return out
    return out


class AutomationService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.bus = ctx.bus
        self._running: set[str] = set()
        self._background: set[asyncio.Task] = set()

    # ------------------------------------------------------------ CRUD

    async def list(self) -> list[Automation]:
        rows = await self.db.fetchall("SELECT * FROM automations ORDER BY created_at DESC")
        return [map_automation(r) for r in rows]

    async def get(self, auto_id: str) -> Automation | None:
        row = await self.db.fetchone("SELECT * FROM automations WHERE id=?", (auto_id,))
        return map_automation(row) if row else None

    async def get_by_name(self, name: str) -> Automation | None:
        row = await self.db.fetchone("SELECT * FROM automations WHERE lower(name)=lower(?)", (name,))
        return map_automation(row) if row else None

    async def create(self, data: AutomationCreate) -> Automation:
        aid = new_id("a")
        now = now_iso()
        next_run = _cron_next(data.trigger.get("cron", "")) if data.kind == "schedule" else None
        await self.db.execute(
            "INSERT INTO automations(id,name,description,kind,trigger,action,enabled,next_run_at,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (aid, data.name, data.description, data.kind, dumps(data.trigger), dumps(data.action),
             1 if data.enabled else 0 if data.enabled is not None else 1, next_run, now, now),
        )
        auto = await self.get(aid)
        assert auto
        self.bus.publish("automation.created", auto.model_dump())
        return auto

    async def update(self, auto_id: str, data: AutomationUpdate) -> Automation | None:
        fields = data.model_dump(exclude_none=True)
        if "trigger" in fields:
            fields["trigger"] = dumps(fields["trigger"])
            fields["next_run_at"] = _cron_next(json.loads(fields["trigger"]).get("cron", ""))
        if "action" in fields:
            fields["action"] = dumps(fields["action"])
        if "enabled" in fields:
            fields["enabled"] = 1 if fields["enabled"] else 0
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            await self.db.execute(
                f"UPDATE automations SET {sets}, updated_at=? WHERE id=?",
                (*fields.values(), now_iso(), auto_id),
            )
        auto = await self.get(auto_id)
        if auto:
            self.bus.publish("automation.updated", auto.model_dump())
        return auto

    async def delete(self, auto_id: str) -> None:
        await self.db.execute("DELETE FROM automation_runs WHERE automation_id=?", (auto_id,))
        await self.db.execute("DELETE FROM automations WHERE id=?", (auto_id,))
        self.bus.publish("automation.deleted", {"id": auto_id})

    async def runs(self, auto_id: str, limit: int = 30) -> list[AutomationRun]:
        rows = await self.db.fetchall(
            "SELECT * FROM automation_runs WHERE automation_id=? ORDER BY created_at DESC LIMIT ?",
            (auto_id, limit),
        )
        return [AutomationRun(**{k: r[k] for k in r.keys()}) for r in rows]

    async def occurrences(self, auto_id: str, start: datetime, end: datetime) -> list[str]:
        """Cron firings inside a window (empty for watch automations, which
        react to change rather than to time)."""
        auto = await self.get(auto_id)
        if auto is None:
            raise ValueError("automation not found")
        if auto.kind not in ("schedule", "prompt"):
            return []
        cron = auto.trigger.get("cron")
        if not isinstance(cron, str) or not cron.strip():
            return []
        return _cron_occurrences(cron, start, end)

    # ------------------------------------------------------------ execution

    async def run_now(self, auto_id: str) -> AutomationRun:
        auto = await self.get(auto_id)
        if auto is None:
            raise ValueError("automation not found")
        rid = new_id("ar")
        await self.db.execute(
            "INSERT INTO automation_runs(id,automation_id,state,output,created_at) VALUES(?,?,?,?,?)",
            (rid, auto_id, "running", "", now_iso()),
        )
        run = await self._get_run(rid)
        assert run
        self.bus.publish("automation.run", {"automation_id": auto_id, "run_id": rid, "state": "running"})
        self._running.add(auto_id)
        try:
            output = await self._execute(auto)
            state = "ok"
        except Exception as exc:
            log.exception("automation %s failed", auto.name)
            output = f"error: {exc}"[:2000]
            state = "error"
        finally:
            self._running.discard(auto_id)
        now = now_iso()
        await self.db.execute(
            "UPDATE automation_runs SET state=?, output=?, finished_at=? WHERE id=?",
            (state, output, now, rid),
        )
        next_run = None
        if auto.kind in ("schedule", "prompt"):
            next_run = _cron_next(auto.trigger.get("cron", ""))
        await self.db.execute(
            "UPDATE automations SET last_run_at=?, last_status=?, next_run_at=? WHERE id=?",
            (now, state, next_run, auto_id),
        )
        fresh = await self.get(auto_id)
        if fresh:
            self.bus.publish("automation.updated", fresh.model_dump())
        self.bus.publish(
            "automation.run",
            {"automation_id": auto_id, "run_id": rid, "state": state, "output": output[:400]},
        )
        return await self._get_run(rid)  # type: ignore[return-value]

    async def _get_run(self, rid: str) -> AutomationRun | None:
        row = await self.db.fetchone("SELECT * FROM automation_runs WHERE id=?", (rid,))
        return AutomationRun(**{k: row[k] for k in row.keys()}) if row else None

    async def _execute(self, auto: Automation) -> str:
        action = auto.action or {}
        kind = action.get("type") or ("llm" if auto.kind == "prompt" else "command")

        if auto.kind == "watch":
            changed, summary = await self._check_watch(auto)
            if not changed:
                return f"no change · {summary}"
            return await self._run_action(kind, action, context=summary, auto=auto)

        return await self._run_action(kind, action, context="", auto=auto)

    async def _run_action(
        self, kind: str, action: dict, *, context: str = "", auto: Automation | None = None
    ) -> str:
        handler = ACTION_HANDLERS.get(kind)
        if handler is None:
            raise ValueError(f"unknown action type: {kind}")
        return await handler(self, action, context, auto=auto)

    async def action_command(
        self, action: dict, context: str, *, auto: Automation | None = None
    ) -> str:
        command = action.get("command")
        if not command:
            raise ValueError("automation action needs `command`")
        return await self._shell(command, action.get("cwd"), int(action.get("timeout_s", 120)))

    async def action_script(
        self, action: dict, context: str, *, auto: Automation | None = None
    ) -> str:
        source = action.get("source")
        if not source:
            raise ValueError("script action needs `source`")
        language = action.get("language", "python")
        ext = ".py" if language == "python" else ".sh"
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / f"automation{ext}"
            script.write_text(source)
            cmd = f"python3 {script}" if language == "python" else f"bash {script}"
            return await self._shell(cmd, action.get("cwd"), int(action.get("timeout_s", 300)))

    async def action_http(
        self, action: dict, context: str, *, auto: Automation | None = None
    ) -> str:
        url = action.get("url")
        if not url:
            raise ValueError("http action needs `url`")
        method = (action.get("method") or "GET").upper()
        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.request(
                method, url, headers=action.get("headers"), json=action.get("json"),
                params=action.get("params"),
            )
        return f"{resp.status_code}\n{resp.text[:4000]}"

    async def _push_telegram(self, action: dict, *, title: str, body: str, level: str) -> bool:
        """Mirror an automation notification into Telegram.

        Automations run outside the proactivity gate, so the broadcast happens
        here. Opt out per automation with `"telegram": false`; a Telegram
        failure is logged and never fails the run."""
        if not action.get("telegram", True):
            return False
        telegram = getattr(self.ctx, "telegram", None)
        if telegram is None:
            return False
        try:
            await telegram.broadcast(title=title, body=body, level=level)
            return True
        except Exception:
            log.warning("automation %s: telegram push failed", action.get("type"), exc_info=True)
            return False

    async def action_llm(
        self, action: dict, context: str, *, auto: Automation | None = None
    ) -> str:
        prompt = action.get("prompt") or action.get("task") or "Resume the latest activity."
        if context:
            prompt = f"{prompt}\n\nContext:\n{context}"
        effort = action.get("effort", "low")
        text = await self.ctx.runtime.run_sync_prompt(
            prompt=prompt,
            effort=effort,
            automation=auto,
            telegram_enabled=bool(action.get("telegram", True)),
        )
        if action.get("notify_if_signal", False) and text:
            title = action.get("notify_title") or "Automação com resultado"
            level = action.get("notify_level", "info")
            body = text[:8000]
            await self.ctx.notifications.create(
                title=title, body=body, source="automation", level=level,
            )
            await self._push_telegram(action, title=title, body=body, level=level)
        return text[:8000]

    async def action_notify(
        self, action: dict, context: str, *, auto: Automation | None = None
    ) -> str:
        title = action.get("title") or "Automação"
        raw_body = action.get("body", context)
        body = (raw_body if isinstance(raw_body, str) else str(raw_body or ""))[:8000]
        level = action.get("level", "info")
        note = await self.ctx.notifications.create(
            title=title,
            body=body,
            level=level,
            source="automation",
        )
        pushed = await self._push_telegram(action, title=title, body=body, level=level)
        return f"notified {note.id}" + (" · telegram" if pushed else "")

    async def action_mcp(
        self, action: dict, context: str, *, auto: Automation | None = None
    ) -> str:
        """Call one MCP tool deterministically (no model, no tokens).

        `action = {"type": "mcp", "server": "github", "tool": "search_repositories",
        "arguments": {...}}` — the server is connected on demand.
        """
        server_name = action.get("server")
        tool_name = action.get("tool")
        if not server_name or not tool_name:
            raise ValueError("mcp action needs `server` and `tool`")
        integrations = getattr(self.ctx, "integrations", None)
        if integrations is None:
            raise ValueError("MCP integrations are not available")
        server = next((s for s in integrations.servers() if s.name == server_name), None)
        if server is None:
            raise ValueError(f"unknown MCP server: {server_name}")
        if not await integrations.ensure_connected(server):
            fresh = next((s for s in integrations.servers() if s.id == server.id), server)
            raise RuntimeError(fresh.error or f"MCP server {server_name} could not start")
        arguments = dict(action.get("arguments") or {})
        if context and action.get("context_field"):
            arguments[str(action["context_field"])] = context
        return await integrations.call(f"mcp__{server_name}__{tool_name}", arguments)

    async def _shell(self, command: str, cwd: str | None, timeout: int) -> str:
        root = Path(self.ctx.config.workspaces_dir)
        workdir = Path(cwd) if cwd and Path(cwd).exists() else root
        proc = await asyncio.create_subprocess_shell(
            command,
            cwd=str(workdir),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            raise TimeoutError(f"automation command timed out ({timeout}s)") from None
        text = out.decode(errors="replace")
        return f"exit={proc.returncode}\n{text[:8000]}"

    async def _check_watch(self, auto: Automation) -> tuple[bool, str]:
        trigger = auto.trigger or {}
        urls = trigger.get("urls") or ([trigger["url"]] if trigger.get("url") else [])
        if not urls:
            raise ValueError("watch automation needs trigger.urls")
        changed_any = False
        details = []
        state = trigger.get("_state") or {}
        for url in urls[:10]:
            try:
                async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
                    resp = await client.get(url, headers={"User-Agent": "Aya/0.1 (+personal agent)"})
                body = resp.text
                selector = trigger.get("selector")
                if selector:
                    body = _rough_extract(body, selector)
                digest = hashlib.sha256(body.encode(errors="replace")).hexdigest()
                previous = state.get(url)
                if previous and previous != digest:
                    changed_any = True
                    details.append(f"{url}: changed")
                elif not previous:
                    details.append(f"{url}: baseline stored")
                else:
                    details.append(f"{url}: unchanged")
                state[url] = digest
            except Exception as exc:
                details.append(f"{url}: fetch failed ({exc})")
        trigger["_state"] = state
        await self.db.execute(
            "UPDATE automations SET trigger=?, last_run_at=? WHERE id=?",
            (json.dumps(trigger, ensure_ascii=False), now_iso(), auto.id),
        )
        return changed_any, "; ".join(details)[:1500]

    # ------------------------------------------------------------ scheduler tick

    async def tick(self) -> int:
        """Run every enabled schedule/prompt automation that is due."""
        now = datetime.now(UTC)
        rows = await self.db.fetchall("SELECT * FROM automations WHERE enabled=1")
        executed = 0
        for row in rows:
            auto = map_automation(row)
            if auto.kind not in ("schedule", "prompt"):
                continue
            if auto.id in self._running:
                continue
            cron = auto.trigger.get("cron")
            if not cron:
                continue
            if auto.next_run_at:
                try:
                    due = datetime.fromisoformat(auto.next_run_at)
                except ValueError:
                    due = now
            else:
                due = now
            if due > now:
                continue
            next_run = _cron_next(cron)
            # Stamp first so a slow run is not picked twice.
            await self.db.execute(
                "UPDATE automations SET next_run_at=? WHERE id=?", (next_run, auto.id)
            )
            task = asyncio.create_task(self._safe_run(auto.id))
            self._background.add(task)
            task.add_done_callback(self._background.discard)
            executed += 1
        return executed

    async def _safe_run(self, auto_id: str) -> None:
        try:
            run = await self.run_now(auto_id)
            if run.state == "error":
                auto = await self.get(auto_id)
                await self.ctx.notifications.create(
                    title=f"Automação falhou: {auto.name if auto else auto_id}",
                    body=run.output[:300], level="error", source="automation",
                )
        except Exception:
            log.exception("scheduled automation crashed: %s", auto_id)


def _rough_extract(html: str, selector: str) -> str:
    """Tiny selector support: '.class', '#id', 'tag' via regex (no deps)."""
    import re

    if selector.startswith("."):
        cls = selector[1:]
        pattern = rf'<([a-z0-9]+)[^>]*class="[^"]*\b{re.escape(cls)}\b[^"]*"[^>]*>(.*?)</\1>'
    elif selector.startswith("#"):
        ident = selector[1:]
        pattern = rf'<([a-z0-9]+)[^>]*id="{re.escape(ident)}"[^>]*>(.*?)</\1>'
    else:
        pattern = rf"<{re.escape(selector)}[^>]*>(.*?)</{re.escape(selector)}>"
    matches = re.findall(pattern, html, flags=re.DOTALL | re.IGNORECASE)
    if not matches:
        return html
    flat = []
    for m in matches[:20]:
        part = m[-1] if isinstance(m, tuple) else m
        flat.append(re.sub(r"<[^>]+>", " ", part))
    return "\n".join(flat)


def _register_builtin_actions() -> None:
    ACTION_HANDLERS.update(
        {
            "command": AutomationService.action_command,
            "script": AutomationService.action_script,
            "http": AutomationService.action_http,
            "llm": AutomationService.action_llm,
            "notify": AutomationService.action_notify,
            "mcp": AutomationService.action_mcp,
        }
    )


_register_builtin_actions()
