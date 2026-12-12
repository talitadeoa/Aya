"""Claude Code hosts: run Claude Code headlessly on machines the user controls.

Aya is the operator; Claude Code is the engine. Each execution is an ordinary
Run (kind="claude"), so it shows up in the dashboard, streams events over the
WebSocket, can be cancelled from the phone and lands in the notification list
when it finishes.

Transport is decided per host:
  - "local": `claude` runs on this machine.
  - "ssh":   `claude` runs on a remote machine reachable by an SSH alias.

Capabilities (verified against Claude Code CLI 2.1.341, 2026-12-11):
  - `claude -p PROMPT --output-format stream-json --verbose` emits one JSON
    object per line: `system` (init: session_id), `assistant` (tool calls and
    text), `result` (final text, cost, usage). Conversations resume with
    `--resume <session_id>`.
  - `--bg` cannot be combined with `-p`; background control lives in
    `claude agents --json` / `claude logs` / `claude stop`, which this service
    does not drive.
  - Remote auth needs a long-lived token on the remote host
    (`claude setup-token` -> CLAUDE_CODE_OAUTH_TOKEN) or an API key; SSH logins
    are non-interactive and the macOS Keychain is unavailable there.

Hosts are installation state, never repo defaults: they live in the
`claude_hosts` settings key (like MCP integrations), and only the local
machine ships as the built-in first entry.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import shlex
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..models import new_id, now_iso
from ..security import audit

log = logging.getLogger("aya.claude_hosts")

PERMISSION_MODES = (
    "plan", "default", "acceptEdits", "auto", "dontAsk", "manual", "bypassPermissions",
)
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

# How much of a command's output we keep for the run trace. The model only
# sees the tail: Claude Code logs grow fast and the trace is for the user.
OUTPUT_LIMIT = 60_000
RESULT_LIMIT = 20_000
DEFAULT_TIMEOUT = 1800


@dataclass
class ClaudeHost:
    id: str
    name: str
    transport: str = "local"  # "local" | "ssh"
    ssh_alias: str = ""
    cwd: str = ""
    claude_bin: str = "claude"
    permission_mode: str = "plan"
    allowed_tools: list[str] = field(default_factory=list)
    model: str = ""
    effort: str = ""
    max_budget_usd: float = 0.0
    timeout_s: int = DEFAULT_TIMEOUT
    enabled: bool = True

    @property
    def is_local(self) -> bool:
        return self.transport != "ssh"

    @property
    def target(self) -> str:
        if self.is_local:
            return "this machine"
        return f"{self.ssh_alias} ({self.cwd or '~'})"

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id, "name": self.name, "transport": self.transport,
            "ssh_alias": self.ssh_alias, "cwd": self.cwd, "claude_bin": self.claude_bin,
            "permission_mode": self.permission_mode, "allowed_tools": self.allowed_tools,
            "model": self.model, "effort": self.effort,
            "max_budget_usd": self.max_budget_usd, "timeout_s": self.timeout_s,
            "enabled": self.enabled, "local": self.is_local,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ClaudeHost:
        known = {k: raw[k] for k in cls.__dataclass_fields__ if k in raw}
        host = cls(**known)
        if host.permission_mode not in PERMISSION_MODES:
            host.permission_mode = "plan"
        if host.effort and host.effort not in EFFORT_LEVELS:
            host.effort = ""
        host.allowed_tools = [str(t) for t in host.allowed_tools if str(t).strip()]
        return host


def default_host() -> ClaudeHost:
    return ClaudeHost(id="local", name="Este Mac", transport="local", cwd=str(Path.home()))


def claude_available() -> bool:
    return shutil.which("claude") is not None


class ClaudeHostService:
    def __init__(self, ctx):
        self.ctx = ctx
        self._procs: dict[str, asyncio.subprocess.Process] = {}
        self._timers: dict[str, asyncio.Task] = {}

    # ---------------------------------------------------------------- hosts

    def hosts(self) -> list[ClaudeHost]:
        raw = self.ctx.settings.get("claude_hosts", {}) or {}
        entries = raw.get("hosts") if isinstance(raw, dict) else None
        if not entries:
            return [default_host()]
        out = [ClaudeHost.from_dict(e) for e in entries if isinstance(e, dict)]
        return out or [default_host()]

    def host(self, host_id: str | None) -> ClaudeHost | None:
        if not host_id:
            out = self.hosts()
            return out[0] if out else None
        return next((h for h in self.hosts() if h.id == host_id), None)

    def local_available(self) -> bool:
        return claude_available()

    async def upsert(self, payload: dict[str, Any]) -> ClaudeHost:
        host_id = str(payload.get("id") or "").strip()
        hosts = self.hosts()
        existing = next((h for h in hosts if h.id == host_id), None) if host_id else None
        base = existing.__dict__ if existing else ClaudeHost(id=new_id("h"), name="Host").__dict__
        merged = {**base, **{k: v for k, v in payload.items() if v is not None}}
        host = ClaudeHost.from_dict(merged)
        if not host.name.strip():
            host.name = host.ssh_alias or "Host"
        if not host.ssh_alias and host.transport == "ssh":
            raise ValueError("host remoto precisa de um alias SSH (`ssh_alias`)")
        updated = [h for h in hosts if h.id != host.id] + [host]
        await self._save(updated)
        return host

    async def remove(self, host_id: str) -> None:
        if host_id == "local":
            raise ValueError("o host local não pode ser removido")
        if self._procs.get(host_id) is not None:
            raise ValueError("pare as execuções deste host antes de removê-lo")
        await self._save([h for h in self.hosts() if h.id != host_id])

    async def _save(self, hosts: list[ClaudeHost]) -> None:
        await self.ctx.settings.set(
            "claude_hosts", {"hosts": [h.__dict__ for h in hosts]}, publish=False
        )
        self.ctx.bus.publish("claude_hosts.updated", {"hosts": [h.public() for h in hosts], "ts": now_iso()})

    async def check(self, host: ClaudeHost) -> dict[str, Any]:
        """Probe the host: is the CLI there, which version, is auth ready?"""
        if host.is_local and not claude_available():
            return {"ok": False, "error": "`claude` não está no PATH desta máquina"}
        try:
            proc = await asyncio.create_subprocess_exec(
                *self._wrap(host, [host.claude_bin, "--version"]),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=60)
        except (TimeoutError, FileNotFoundError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        text = out.decode(errors="replace").strip()
        if proc.returncode != 0:
            return {"ok": False, "error": text[:500] or f"exit {proc.returncode}"}
        return {"ok": True, "version": text[:200]}

    # ------------------------------------------------------------ execution

    async def run(
        self,
        *,
        host: ClaudeHost,
        prompt: str,
        cwd: str | None = None,
        resume_session: str | None = None,
        permission_mode: str | None = None,
        allowed_tools: list[str] | None = None,
        model: str | None = None,
        effort: str | None = None,
        max_budget_usd: float | None = None,
        timeout_s: int | None = None,
        handle=None,
    ) -> dict[str, Any]:
        """Run one headless prompt. Returns {text, session_id, cost_usd, usage, exit_code}.

        `handle` is the RunHandle: text deltas stream as `message.delta`
        events (the same channel chat uses) and tool calls as `run.tool`, so
        an open client renders the execution live.
        """
        if not host.is_local and not host.ssh_alias:
            raise ValueError("host remoto sem alias SSH")
        argv = self._build_argv(
            host,
            prompt=prompt,
            cwd=cwd,
            resume_session=resume_session,
            permission_mode=permission_mode,
            allowed_tools=allowed_tools,
            model=model,
            effort=effort,
            max_budget_usd=max_budget_usd,
        )
        timeout = int(timeout_s or host.timeout_s or DEFAULT_TIMEOUT)
        log.info("claude run on %s: %s", host.name, " ".join(argv[:6]))
        await audit(self.ctx.db, "claude.run", {
            "host": host.id, "transport": host.transport,
            "permission_mode": permission_mode or host.permission_mode,
            "resume": bool(resume_session), "prompt_chars": len(prompt),
        })

        proc = await asyncio.create_subprocess_exec(
            *self._wrap(host, argv),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            cwd=self._local_cwd(host, cwd) or None,
        )
        self._procs[host.id] = proc
        timer = asyncio.create_task(self._kill_after(proc, timeout))
        self._timers[host.id] = timer

        parsed = _StreamParser()
        output: list[str] = []
        try:
            # Claude Code emits JSON lines on stdout. stderr is folded into the
            # same pipe, so unknown lines surface as raw output instead of being
            # dropped.
            assert proc.stdout is not None
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                line = raw.decode(errors="replace").rstrip("\n")
                if not line:
                    continue
                output.append(line)
                if len(output) > 4000:
                    output = output[-2000:]
                for event in parsed.feed(line):
                    if handle is None:
                        continue
                    if event["kind"] == "text" and event.get("text"):
                        handle.publish("message.delta", {"channel": "text", "delta": event["text"]})
                    elif event["kind"] == "tool":
                        handle.publish("run.tool", {
                            "tool": event.get("tool"), "status": event.get("status", "running"),
                            "input": event.get("input"),
                        })
            await proc.wait()
            if parsed.cost_usd:
                self._spend(parsed.cost_usd, parsed.usage, host=host, handle=handle)
        except asyncio.CancelledError:
            await self._kill(proc)
            raise
        finally:
            timer.cancel()
            self._timers.pop(host.id, None)
            self._procs.pop(host.id, None)

        text = parsed.final_text or _fallback_text(output)
        if handle is not None and parsed.session_id:
            handle.session_id_hint = parsed.session_id  # type: ignore[attr-defined]
        return {
            "text": text[-RESULT_LIMIT:] if text else "",
            "session_id": parsed.session_id,
            "cost_usd": parsed.cost_usd,
            "usage": _usage_ints(parsed.usage),
            "exit_code": proc.returncode,
            "raw": "\n".join(output)[-OUTPUT_LIMIT:],
        }

    def _spend(self, cost: float, usage: dict[str, Any], *, host: ClaudeHost, handle=None) -> None:
        """Record the cost the Claude Code CLI reports in the dashboard's usage."""
        from ..models import now_iso as _now

        async def _insert() -> None:
            await self.ctx.db.execute(
                "INSERT INTO usage_events(run_id,session_id,provider,model,input_tokens,output_tokens,"
                "cache_read_tokens,cache_write_tokens,cost_usd,latency_ms,kind,created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    getattr(handle, "id", None),
                    getattr(handle, "session_id", None),
                    "claude-code",
                    (getattr(getattr(handle, "run", None), "model", None) or host.model or "claude"),
                    int(usage.get("input_tokens") or 0),
                    int(usage.get("output_tokens") or 0),
                    int(usage.get("cache_read_input_tokens") or 0),
                    int(usage.get("cache_creation_input_tokens") or 0),
                    float(cost), 0, "claude", _now(),
                ),
            )

        task = asyncio.create_task(_insert())
        task.add_done_callback(lambda t: t.exception() if not t.cancelled() else None)

    async def cancel(self, host_id: str) -> bool:
        proc = self._procs.get(host_id)
        if proc is None:
            return False
        await self._kill(proc)
        return True

    def busy_hosts(self) -> list[str]:
        return list(self._procs)

    async def _kill_after(self, proc: asyncio.subprocess.Process, timeout: int) -> None:
        try:
            await asyncio.wait_for(proc.wait(), timeout=timeout)
        except TimeoutError:
            await self._kill(proc)

    async def _kill(self, proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), timeout=10)
        except (TimeoutError, ProcessLookupError):
            with contextlib.suppress(ProcessLookupError):
                proc.kill()

    # -------------------------------------------------------------- argv/exec

    def _build_argv(
        self,
        host: ClaudeHost,
        *,
        prompt: str,
        cwd: str | None,
        resume_session: str | None,
        permission_mode: str | None,
        allowed_tools: list[str] | None,
        model: str | None,
        effort: str | None,
        max_budget_usd: float | None,
    ) -> list[str]:
        argv = [
            host.claude_bin, "-p", prompt,
            "--output-format", "stream-json",
            "--verbose",
            "--permission-mode", permission_mode or host.permission_mode,
        ]
        tools = allowed_tools if allowed_tools is not None else host.allowed_tools
        if tools:
            argv += ["--allowedTools", *tools]
        chosen_model = model or host.model
        if chosen_model:
            argv += ["--model", chosen_model]
        chosen_effort = effort or host.effort
        if chosen_effort:
            argv += ["--effort", chosen_effort]
        budget = max_budget_usd if max_budget_usd is not None else host.max_budget_usd
        if budget and budget > 0:
            argv += ["--max-budget-usd", f"{budget:.2f}"]
        workdir = cwd or host.cwd
        if workdir and host.is_local:
            argv = [*argv, "--add-dir", workdir]
        if resume_session:
            argv += ["--resume", resume_session]
        return argv

    def _wrap(self, host: ClaudeHost, argv: list[str]) -> list[str]:
        """Prefix with ssh for remote hosts; quote for the remote shell once."""
        if host.is_local:
            return argv
        remote = " ".join(shlex.quote(a) for a in argv)
        ssh = ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=12", host.ssh_alias]
        workdir = host.cwd.strip()
        if workdir:
            ssh += [f"cd {shlex.quote(workdir)} && {remote}"]
        else:
            ssh += [remote]
        return ssh

    def _local_cwd(self, host: ClaudeHost, cwd: str | None) -> str | None:
        if not host.is_local:
            return None
        target = Path(cwd or host.cwd or "~").expanduser()
        if not target.is_dir():
            raise ValueError(f"diretório inexistente: {target}")
        return str(target)


class _StreamParser:
    """Parse Claude Code `stream-json` lines into text/tool events."""

    def __init__(self) -> None:
        self.session_id: str | None = None
        self.final_text: str = ""
        self.cost_usd: float | None = None
        self.usage: dict[str, Any] = {}

    def feed(self, line: str) -> list[dict[str, Any]]:
        try:
            data = json.loads(line)
        except ValueError:
            return []
        if not isinstance(data, dict):
            return []
        kind = data.get("type") or ""
        if kind == "system":
            sid = data.get("session_id") or (data.get("data") or {}).get("session_id")
            if sid:
                self.session_id = sid
            return []
        if kind == "result":
            self.final_text = str(data.get("result") or data.get("text") or "")
            if data.get("session_id"):
                self.session_id = str(data["session_id"])
            cost = data.get("total_cost_usd")
            if isinstance(cost, (int, float)):
                self.cost_usd = float(cost)
            usage = data.get("usage")
            if isinstance(usage, dict):
                self.usage = usage
            return []
        if kind in ("assistant", "user"):
            message = data.get("message") or {}
            content = message.get("content") if isinstance(message, dict) else None
            if not isinstance(content, list):
                return []
            events: list[dict[str, Any]] = []
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get("type") == "text" and kind == "assistant":
                    events.append({"kind": "text", "text": str(block.get("text") or "")})
                if block.get("type") == "tool_use":
                    events.append({
                        "kind": "tool",
                        "tool": str(block.get("name") or ""),
                        "input": block.get("input"),
                        "status": "running",
                    })
            return events
        return []


def _usage_ints(usage: dict[str, Any]) -> dict[str, int]:
    """Keep only the integer counters; the CLI also reports nested maps."""
    keep = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return {k: int(usage[k]) for k in keep if isinstance(usage.get(k), (int, float))}


def _fallback_text(output: list[str]) -> str:
    """When no `result` line arrived (crash or timeout), keep what is usable."""
    if not output:
        return ""
    return "\n".join(output)[-RESULT_LIMIT:]


async def env_for_remote() -> dict[str, str]:
    """Env hints surfaced in the UI for remote hosts (never secrets)."""
    return {
        "CLAUDE_CODE_OAUTH_TOKEN": os.environ.get("CLAUDE_CODE_OAUTH_TOKEN", "") and "set",
        "ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY", "") and "set",
    }
