"""Paths, environment and constants. No imports from the rest of aya."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _env(name: str) -> str | None:
    v = os.environ.get(name)
    return v if v and v.strip() else None


@dataclass
class Config:
    data_dir: Path = field(default_factory=lambda: Path(_env("AYA_DATA_DIR") or REPO_ROOT / "data"))
    host: str = field(default_factory=lambda: _env("AYA_HOST") or "127.0.0.1")
    port: int = field(default_factory=lambda: int(_env("AYA_PORT") or "8888"))
    frontend_dir: Path = field(default_factory=lambda: REPO_ROOT / "frontend" / "dist")

    @property
    def repo_root(self) -> Path:
        """Root of Aya's own source tree (target of self-edits)."""
        return Path(_env("AYA_REPO_ROOT") or REPO_ROOT)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "aya.db"

    @property
    def brain_dir(self) -> Path:
        return self.data_dir / "brain"

    @property
    def workspaces_dir(self) -> Path:
        return self.data_dir / "workspaces"

    @property
    def skills_dir(self) -> Path:
        return self.data_dir / "skills"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def key_path(self) -> Path:
        return self.data_dir / "key"

    @property
    def pid_path(self) -> Path:
        return self.data_dir / "aya.pid"

    def ensure(self) -> None:
        for p in (
            self.data_dir,
            self.brain_dir,
            self.workspaces_dir,
            self.skills_dir,
            self.logs_dir,
        ):
            p.mkdir(parents=True, exist_ok=True)


EFFORT_LEVELS = ("low", "medium", "high", "xhigh")

# Effort controls how deeply the model reasons, never how much work a run may
# do. Termination is governed by three independent brakes in the loop:
#   1. this fixed hard cap (a backstop against a runaway loop),
#   2. an optional cost budget (`run_max_cost_usd` in settings),
#   3. an optional wall-clock budget (`run_max_seconds` in settings),
# plus repeated-tool detection. When any brake fires the run ends as
# `interrupted` — visible, resumable, never reported as a success.
STEP_HARD_CAP = 120

DEFAULT_SYSTEM_PROMPT = """You are Aya, {user_name}'s personal agent. You are not a chatbot: you are an
operating layer over their projects, memory and automations. You act, persist and
report. Reply in {language}. Be concise and concrete; prefer doing over explaining.
When a request changes projects, tasks, automations or memory, use the tools instead
of describing the change. Never invent results: if a tool fails, say so plainly.
When you finish a multi-step job, close with a short summary of what changed."""

DEFAULT_EFFORT_FOR_CHAT = "medium"
