"""Pydantic models shared by API and services, plus row mappers."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field

Effort = Literal["low", "medium", "high", "xhigh"]
TaskStatus = Literal["todo", "in_progress", "done", "blocked", "cancelled"]
ProjectStatus = Literal["active", "paused", "done", "archived"]
RunState = Literal[
    "queued", "planning", "executing", "validating",
    "completed", "failed", "cancelled", "interrupted",
]
# NOTE: `interrupted` is terminal (the run is no longer executing) but unlike
# the others it is RESUMABLE: its model history is intact and
# `/api/runs/{id}/resume` starts a new run from it. See features/runs.py.
# Lifecycle marker written to `tasks.run_status` (distinct from RunState above,
# which describes a run). Set to "executing" when a task run starts, then
# finalised to "done" | "blocked" (or "in_progress" when the run ended with
# partial output). The dashboard maps these through `dash:runs.state.<value>`;
# keep both sides in sync when adding a value.
TaskRunStatus = Literal["executing", "done", "blocked", "in_progress"]


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def new_id(prefix: str) -> str:
    import uuid

    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def loads(value: Any, default: Any = None) -> Any:
    if value is None or value == "":
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


# ---------------------------------------------------------------- sessions

class Session(BaseModel):
    id: str
    title: str
    project_id: str | None = None
    language: str = "pt"
    archived: int = 0
    created_at: str
    updated_at: str
    last_message_at: str | None = None
    message_count: int = 0


class SessionCreate(BaseModel):
    title: str | None = None
    project_id: str | None = None
    language: str | None = None


class SessionUpdate(BaseModel):
    title: str | None = None
    project_id: str | None = None
    language: str | None = None
    archived: int | None = None


class Message(BaseModel):
    id: str
    session_id: str
    role: Literal["user", "assistant", "system", "tool"]
    content: str
    translated: str | None = None
    lang: str | None = None
    run_id: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)
    created_at: str


class ChatRequest(BaseModel):
    session_id: str
    text: str
    effort: Effort = "medium"
    project_id: str | None = None
    translate: bool = False


class ChatStop(BaseModel):
    run_id: str


# ---------------------------------------------------------------- projects

class Project(BaseModel):
    id: str
    name: str
    description: str = ""
    category: str = "general"
    status: ProjectStatus = "active"
    goals: list[str] = Field(default_factory=list)
    repo_url: str | None = None
    local_path: str | None = None
    github_sync: int = 0
    color: str | None = None
    created_at: str
    updated_at: str


class ProjectCreate(BaseModel):
    name: str
    description: str = ""
    category: str = "general"
    status: ProjectStatus = "active"
    goals: list[str] = Field(default_factory=list)
    repo_url: str | None = None
    local_path: str | None = None
    github_sync: int = 0
    color: str | None = None


class ProjectUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    category: str | None = None
    status: ProjectStatus | None = None
    goals: list[str] | None = None
    repo_url: str | None = None
    local_path: str | None = None
    github_sync: int | None = None
    color: str | None = None


class Task(BaseModel):
    id: str
    project_id: str | None = None
    parent_id: str | None = None
    title: str
    description: str = ""
    status: TaskStatus = "todo"
    priority: int = 2  # 1 low, 2 normal, 3 high, 4 urgent
    effort: Effort = "medium"
    depends_on: list[str] = Field(default_factory=list)
    milestone: str | None = None
    position: int = 0
    due_at: str | None = None
    run_status: TaskRunStatus | None = None
    last_run_at: str | None = None
    created_at: str
    updated_at: str


class TaskCreate(BaseModel):
    title: str
    description: str = ""
    project_id: str | None = None
    parent_id: str | None = None
    status: TaskStatus = "todo"
    priority: int = 2
    effort: Effort = "medium"
    depends_on: list[str] = Field(default_factory=list)
    milestone: str | None = None
    due_at: str | None = None


class TaskUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    project_id: str | None = None
    status: TaskStatus | None = None
    priority: int | None = None
    effort: Effort | None = None
    depends_on: list[str] | None = None
    milestone: str | None = None
    position: int | None = None
    due_at: str | None = None


# ---------------------------------------------------------------- runs

class Run(BaseModel):
    id: str
    kind: Literal["chat", "task", "automation", "dream", "claude"]
    ref_id: str | None = None
    session_id: str | None = None
    state: RunState = "queued"
    effort: Effort = "medium"
    model: str | None = None
    steps: int = 0
    error: str | None = None
    usage: dict[str, Any] = Field(default_factory=dict)
    result: str | None = None
    created_at: str
    updated_at: str
    finished_at: str | None = None


# ---------------------------------------------------------------- automations

class Automation(BaseModel):
    id: str
    name: str
    description: str = ""
    kind: Literal["schedule", "watch", "prompt"] = "schedule"
    trigger: dict[str, Any] = Field(default_factory=dict)
    action: dict[str, Any] = Field(default_factory=dict)
    enabled: int = 1
    last_run_at: str | None = None
    next_run_at: str | None = None
    last_status: str | None = None
    created_at: str
    updated_at: str


class AutomationCreate(BaseModel):
    name: str
    description: str = ""
    kind: Literal["schedule", "watch", "prompt"] = "schedule"
    trigger: dict[str, Any] = Field(default_factory=dict)
    action: dict[str, Any] = Field(default_factory=dict)
    enabled: int = 1


class AutomationUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    kind: Literal["schedule", "watch", "prompt"] | None = None
    trigger: dict[str, Any] | None = None
    action: dict[str, Any] | None = None
    enabled: int | None = None


class AutomationRun(BaseModel):
    id: str
    automation_id: str
    state: str
    output: str = ""
    run_id: str | None = None
    created_at: str
    finished_at: str | None = None


# ---------------------------------------------------------------- skills

class Skill(BaseModel):
    id: str
    name: str
    description: str = ""
    version: str = "0.1.0"
    enabled: int = 1
    path: str = ""
    tools: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)
    created_at: str
    updated_at: str


class SkillCreate(BaseModel):
    name: str
    description: str = ""
    instructions: str = ""
    tools: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------- usage

class UsageEvent(BaseModel):
    id: int | None = None
    run_id: str | None = None
    session_id: str | None = None
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    kind: str = "chat"
    created_at: str


# ---------------------------------------------------------------- notifications

class Notification(BaseModel):
    id: str
    title: str
    body: str = ""
    level: Literal["info", "success", "warning", "error"] = "info"
    source: str = "aya"
    read: int = 0
    session_id: str | None = None
    created_at: str


# ---------------------------------------------------------------- mappers

T = TypeVar("T", bound=BaseModel)


def row_to(cls: type[T], row: Any, *, json_fields: tuple[str, ...] = ()) -> T:
    d = {k: row[k] for k in row.keys()}
    for f in json_fields:
        if f in d:
            d[f] = loads(d[f], [] if f in ("goals", "depends_on", "tools", "permissions") else {})
    return cls(**d)


def map_session(row) -> Session:
    return row_to(Session, row)


def map_message(row) -> Message:
    return row_to(Message, row, json_fields=("meta",))


def map_project(row) -> Project:
    return row_to(Project, row, json_fields=("goals",))


def map_task(row) -> Task:
    return row_to(Task, row, json_fields=("depends_on",))


def map_run(row) -> Run:
    return row_to(Run, row, json_fields=("usage",))


def map_automation(row) -> Automation:
    return row_to(Automation, row, json_fields=("trigger", "action"))


def map_skill(row) -> Skill:
    return row_to(Skill, row, json_fields=("tools", "permissions"))


def map_notification(row) -> Notification:
    return row_to(Notification, row)
