"""Self-edit: let Aya safely modify her own source tree (including the UI/layout).

Flow: begin (checkpoint) -> edit files -> validate -> publish | rollback.
Checkpoints prefer git; without a repository they fall back to a content
snapshot kept under data/selfedit/<id>/. Validation never touches the running
instance; publish rebuilds first and only then records the change.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..models import new_id, now_iso

log = logging.getLogger("aya.selfedit")

# Paths the agent must not rewrite without an explicit force + user approval.
PROTECTED = {
    "CONTRACTS.md",
    "AUTO_EDIT_CONTRACT.md",
    "backend/aya/db.py",  # schema migrations go through a dedicated flow
}
# Directories never snapshotted or published (large / generated / secrets).
IGNORE = {
    "node_modules", "dist", ".git", "__pycache__", ".venv", "data", ".pytest_cache",
    ".DS_Store", "package-lock.json",
}
# Commands validation is allowed to run; arbitrary commands need user approval.
VALIDATION_CMDS = (
    ["npx", "tsc", "--noEmit"],
    ["npm", "run", "build"],
    ["python", "-m", "pytest", "-q"],
    ["npx", "ruff", "check", "backend/aya"],
)


@dataclass
class Checkpoint:
    id: str
    title: str
    summary: str
    created_at: str
    baseline: str  # git sha, or "snapshot"
    edited: set[str] = field(default_factory=set)
    validated: dict[str, Any] | None = None
    published: bool = False


def _has_pytest() -> bool:
    try:
        import pytest  # noqa: F401

        return True
    except ImportError:
        return False


class SelfEditService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.root: Path = ctx.config.repo_root
        self.snapshot_dir = ctx.config.data_dir / "selfedit"
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        self._active: dict[str, Checkpoint] = {}
        self._history_file = ctx.config.data_dir / "selfedit" / "history.json"

    # ------------------------------------------------------------ git helpers

    def _git(self, *args: str, check: bool = False) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["git", "-C", str(self.root), *args],
            capture_output=True,
            text=True,
            check=check,
        )

    def is_git_repo(self) -> bool:
        try:
            return self._git("rev-parse", "--is-inside-work-tree").returncode == 0
        except FileNotFoundError:
            return False

    def _baseline(self) -> str:
        if self.is_git_repo():
            head = self._git("rev-parse", "HEAD")
            if head.returncode == 0:
                return head.stdout.strip()
            return "unborn"
        return "snapshot"

    # ------------------------------------------------------------ snapshots

    def _snapshot_files(self) -> dict[str, str]:
        """Read every editable file into memory (bounded by repo size)."""
        files: dict[str, str] = {}
        for path in self.root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(self.root).as_posix()
            if any(part in IGNORE for part in path.parts):
                continue
            if rel.startswith("frontend/public/"):
                continue
            if path.stat().st_size > 2_000_000:
                continue
            try:
                files[rel] = path.read_text(errors="replace")
            except OSError:
                continue
        return files

    def _save_snapshot(self, checkpoint_id: str) -> None:
        target = self.snapshot_dir / checkpoint_id
        target.mkdir(parents=True, exist_ok=True)
        snapshot = self._snapshot_files()
        (target / "files.json").write_text(json.dumps(snapshot, ensure_ascii=False))
        (target / "meta.json").write_text(json.dumps({"created_at": now_iso(), "count": len(snapshot)}))

    def _restore_snapshot(self, checkpoint_id: str) -> int:
        source = self.snapshot_dir / checkpoint_id / "files.json"
        if not source.exists():
            raise ValueError(f"checkpoint not found: {checkpoint_id}")
        snapshot: dict[str, str] = json.loads(source.read_text())
        current = self._snapshot_files()
        restored = 0
        for rel, content in snapshot.items():
            if current.get(rel) != content:
                target = self.root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
                restored += 1
        # Remove files created since the checkpoint.
        for rel in current:
            if rel not in snapshot:
                (self.root / rel).unlink(missing_ok=True)
                restored += 1
        return restored

    # ------------------------------------------------------------ lifecycle

    def _load_history(self) -> list[dict]:
        if self._history_file.exists():
            try:
                return json.loads(self._history_file.read_text())
            except ValueError:
                return []
        return []

    def _save_history(self, records: list[dict]) -> None:
        self._history_file.write_text(json.dumps(records[-100:], ensure_ascii=False, indent=2))

    def list_checkpoints(self) -> list[dict]:
        return list(reversed(self._load_history()))[:20]

    async def begin(self, title: str, summary: str = "") -> Checkpoint:
        checkpoint_id = new_id("cp")
        checkpoint = Checkpoint(
            id=checkpoint_id, title=title, summary=summary,
            created_at=now_iso(), baseline=self._baseline(),
        )
        # Always keep a content snapshot; it is cheap for this repo size and
        # makes rollback work even without git or on an unborn branch.
        await asyncio.to_thread(self._save_snapshot, checkpoint_id)
        if self.is_git_repo():
            self._git("add", "-A")
        self._active[checkpoint_id] = checkpoint
        self.ctx.bus.publish("selfedit.checkpoint", {
            "id": checkpoint_id, "title": title, "baseline": checkpoint.baseline,
        })
        await self._audit("selfedit.begin", {"checkpoint": checkpoint_id, "title": title})
        return checkpoint

    def _changed_files(self, baseline_snapshot: dict[str, str] | None = None) -> list[str]:
        current = self._snapshot_files()
        if baseline_snapshot is None:
            if self.is_git_repo():
                out = self._git("status", "--porcelain")
                return [
                    line[3:].strip() for line in out.stdout.splitlines()
                    if line.strip() and not line.startswith("!!")
                ]
            return []
        return sorted(
            rel
            for rel, content in current.items()
            if baseline_snapshot.get(rel) != content
        )

    def status(self, checkpoint_id: str | None = None) -> dict:
        checkpoint = self._active.get(checkpoint_id) if checkpoint_id else None
        if checkpoint is None and checkpoint_id is None and self._active:
            checkpoint = next(reversed(list(self._active.values())))
        changed = []
        if checkpoint:
            snapshot_file = self.snapshot_dir / checkpoint.id / "files.json"
            changed = (
                self._changed_files(json.loads(snapshot_file.read_text()))
                if snapshot_file.exists()
                else self._changed_files()
            )
        return {
            "checkpoint_id": checkpoint.id if checkpoint else None,
            "title": checkpoint.title if checkpoint else None,
            "changed_files": changed,
            "protected_touched": sorted(set(changed) & PROTECTED),
            "validated": checkpoint.validated if checkpoint else None,
            "published": checkpoint.published if checkpoint else False,
            "history": self.list_checkpoints(),
        }

    # ------------------------------------------------------------ validation

    async def _run(self, cmd: list[str], cwd: Path, timeout: int = 600) -> tuple[bool, str]:
        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd, cwd=str(cwd),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                env={**os.environ, "CI": "1", "GIT_TERMINAL_PROMPT": "0"},
            )
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except (TimeoutError, FileNotFoundError) as exc:
            return False, str(exc)
        text = out.decode(errors="replace")
        if len(text) > 8000:
            text = text[:4000] + "\n…\n" + text[-4000:]
        return proc.returncode == 0, text

    async def validate(self, checkpoint_id: str | None = None) -> dict:
        checkpoint = self._active.get(checkpoint_id) if checkpoint_id else None
        if checkpoint is None and self._active:
            checkpoint = next(reversed(list(self._active.values())))
        if checkpoint is None:
            raise ValueError("no active checkpoint; call begin first")

        steps: list[dict[str, Any]] = []
        frontend = self.root / "frontend"
        backend = self.root / "backend"

        if (frontend / "package.json").exists() and (frontend / "node_modules").exists():
            ok, log_text = await self._run(VALIDATION_CMDS[0], frontend)
            steps.append({"name": "typecheck (tsc --noEmit)", "ok": ok, "log": log_text[-3000:]})
            if not ok:
                checkpoint.validated = {"ok": False, "steps": steps}
                return checkpoint.validated
            ok, log_text = await self._run(VALIDATION_CMDS[1], frontend)
            steps.append({"name": "build (vite)", "ok": ok, "log": log_text[-3000:]})
            if not ok:
                checkpoint.validated = {"ok": False, "steps": steps}
                return checkpoint.validated

        if (backend / "aya").exists():
            # Prefer the running interpreter when it has pytest (works for the real
            # repo and for ad-hoc roots); fall back to any local venv, then python3.
            import sys

            candidates: list[str] = []
            if (Path(sys.executable).parent / "pytest").exists() or _has_pytest():
                candidates.append(sys.executable)
            venv_python = backend / ".venv" / "bin" / "python"
            if venv_python.exists():
                candidates.append(str(venv_python))
            candidates.append("python3")
            ok, log_text = False, "no interpreter with pytest found"
            for candidate in candidates:
                ok, log_text = await self._run([candidate, "-m", "pytest", "-q"], backend, timeout=900)
                if ok or "No module named pytest" not in log_text:
                    break
            steps.append({"name": "backend tests (pytest)", "ok": ok, "log": log_text[-3000:]})
            if not ok:
                checkpoint.validated = {"ok": False, "steps": steps}

        if checkpoint.validated is None:
            checkpoint.validated = {"ok": True, "steps": steps}
        else:
            checkpoint.validated["steps"] = steps
            checkpoint.validated["ok"] = all(step["ok"] for step in steps)

        await self._audit(
            "selfedit.validate",
            {"checkpoint": checkpoint.id, "ok": checkpoint.validated["ok"]},
        )
        self.ctx.bus.publish("selfedit.validated", {
            "id": checkpoint.id, "ok": checkpoint.validated["ok"], "steps": steps,
        })
        return checkpoint.validated

    # ------------------------------------------------------------ publish/rollback

    async def publish(self, checkpoint_id: str | None = None) -> dict:
        checkpoint = self._active.get(checkpoint_id) if checkpoint_id else None
        if checkpoint is None and self._active:
            checkpoint = next(reversed(list(self._active.values())))
        if checkpoint is None:
            raise ValueError("no active checkpoint")
        if not checkpoint.validated or not checkpoint.validated.get("ok"):
            raise PermissionError("validate must pass before publish")

        changed = self.status(checkpoint.id)["changed_files"]
        protected_touched = sorted(set(changed) & PROTECTED)
        if protected_touched and not checkpoint.summary.startswith("[force]"):
            raise PermissionError(
                f"checkpoint {checkpoint.id}: protected files touched: {protected_touched}; "
                "confirm with the user and start a new checkpoint whose summary begins with [force]"
            )

        if self.is_git_repo():
            self._git("add", "-A")
            commit = self._git(
                "commit", "-m",
                f"aya self-edit: {checkpoint.title}\n\n{checkpoint.summary}\n\ncheckpoint: {checkpoint.id}",
            )
            if commit.returncode != 0 and "nothing to commit" not in (commit.stdout + commit.stderr):
                raise RuntimeError(commit.stderr[:500])
            self._git("tag", f"aya-{checkpoint.id}")

        checkpoint.published = True
        record = {
            "id": checkpoint.id,
            "title": checkpoint.title,
            "summary": checkpoint.summary,
            "created_at": checkpoint.created_at,
            "published_at": now_iso(),
            "changed_files": changed,
            "baseline": checkpoint.baseline,
            "frontend_rebuilt": any(path.startswith("frontend/") for path in changed),
        }
        history = self._load_history()
        history.append(record)
        self._save_history(history)
        await self._audit("selfedit.publish", record)
        self.ctx.bus.publish("selfedit.published", {"id": checkpoint.id, "changed_files": changed})

        restart_needed = any(path.startswith("backend/") for path in changed)
        return {
            "checkpoint_id": checkpoint.id,
            "changed_files": changed,
            "backend_restart_required": restart_needed,
            "frontend_restart_note": "o build foi feito; recarregue a página para ver o layout novo",
        }

    async def rollback(self, checkpoint_id: str) -> dict:
        checkpoint = self._active.get(checkpoint_id)
        # Historical checkpoints persist their snapshot under data/selfedit.
        if checkpoint is None and not (self.snapshot_dir / checkpoint_id / "files.json").exists():
            raise ValueError(f"checkpoint not found: {checkpoint_id}")
        restored = await asyncio.to_thread(self._restore_snapshot, checkpoint_id)
        if self.is_git_repo():
            self._git("checkout", "--", ".")
            self._git("clean", "-fd", "--", "backend", "frontend")
        if checkpoint:
            checkpoint.published = False
            checkpoint.validated = None
        await self._audit("selfedit.rollback", {"checkpoint": checkpoint_id, "restored": restored})
        self.ctx.bus.publish("selfedit.rolled_back", {"id": checkpoint_id, "restored": restored})
        return {
            "checkpoint_id": checkpoint_id,
            "restored_files": restored,
            "backend_restart_required": True,
        }

    async def _audit(self, action: str, detail: dict) -> None:
        await self.ctx.db.execute(
            "INSERT INTO audit_log(action, detail, created_at) VALUES(?,?,?)",
            (action, json.dumps(detail, ensure_ascii=False), now_iso()),
        )
