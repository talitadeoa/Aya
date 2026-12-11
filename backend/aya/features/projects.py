"""Projects + tasks: the dashboard's work tracking core."""

from __future__ import annotations

import logging

from ..events import EventBus
from ..models import (
    Project,
    ProjectCreate,
    ProjectUpdate,
    Task,
    TaskCreate,
    TaskRunStatus,
    TaskUpdate,
    dumps,
    map_project,
    map_task,
    new_id,
    now_iso,
)

log = logging.getLogger("aya.projects")


class ProjectService:
    def __init__(self, db, bus: EventBus):
        self.db = db
        self.bus = bus
        self._projects: dict[str, Project] = {}
        self._tasks: dict[str, Task] = {}

    # ------------------------------------------------------------ sync helpers
    # The agent prompt is built often; these read from a write-through cache so
    # prompt assembly costs no queries.

    def list_sync(self, status: str | None = None) -> list[Project]:
        items = sorted(self._projects.values(), key=lambda p: p.updated_at, reverse=True)
        return [p for p in items if status is None or p.status == status]

    def tasks_by_project_sync(self) -> dict[str, list[Task]]:
        out: dict[str, list[Task]] = {}
        for t in self._tasks.values():
            if t.project_id:
                out.setdefault(t.project_id, []).append(t)
        for ts in out.values():
            ts.sort(key=lambda t: (t.position, t.created_at))
        return out

    def get_cached(self, project_id: str) -> Project | None:
        return self._projects.get(project_id)

    def get_task_cached(self, task_id: str) -> Task | None:
        return self._tasks.get(task_id)

    async def load_cache(self) -> None:
        for row in await self.db.fetchall("SELECT * FROM projects"):
            p = map_project(row)
            self._projects[p.id] = p
            self.bus.publish("project.created", {"id": p.id}) if False else None
        for row in await self.db.fetchall("SELECT * FROM tasks"):
            t = map_task(row)
            self._tasks[t.id] = t

    # ------------------------------------------------------------ projects

    async def list(self, status: str | None = None) -> list[Project]:
        if not self._projects:
            await self.load_cache()
        return self.list_sync(status)

    async def get(self, project_id: str | None) -> Project | None:
        if not project_id:
            return None
        if project_id not in self._projects:
            row = await self.db.fetchone("SELECT * FROM projects WHERE id=?", (project_id,))
            if row:
                self._projects[project_id] = map_project(row)
        return self._projects.get(project_id)

    async def create(self, data: ProjectCreate) -> Project:
        pid = new_id("p")
        now = now_iso()
        await self.db.execute(
            "INSERT INTO projects(id,name,description,category,status,goals,repo_url,local_path,"
            "github_sync,color,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                pid, data.name, data.description, data.category, data.status, dumps(data.goals),
                data.repo_url, data.local_path, data.github_sync, data.color, now, now,
            ),
        )
        project = await self.get(pid)
        assert project
        self.bus.publish("project.created", project.model_dump())
        return project

    async def update(self, project_id: str, data: ProjectUpdate) -> Project | None:
        fields = data.model_dump(exclude_none=True)
        if fields:
            if "goals" in fields:
                fields["goals"] = dumps(fields["goals"])
            sets = ", ".join(f"{k}=?" for k in fields)
            await self.db.execute(
                f"UPDATE projects SET {sets}, updated_at=? WHERE id=?",
                (*fields.values(), now_iso(), project_id),
            )
        self._projects.pop(project_id, None)
        project = await self.get(project_id)
        if project:
            self.bus.publish("project.updated", project.model_dump())
        return project

    async def delete(self, project_id: str) -> None:
        task_ids = [t.id for t in self._tasks.values() if t.project_id == project_id]
        await self.db.execute("DELETE FROM tasks WHERE project_id=?", (project_id,))
        await self.db.execute("DELETE FROM projects WHERE id=?", (project_id,))
        for tid in task_ids:
            self._tasks.pop(tid, None)
        self._projects.pop(project_id, None)
        self.bus.publish("project.deleted", {"id": project_id})

    def progress(self, project_id: str) -> dict[str, int]:
        tasks = [t for t in self._tasks.values() if t.project_id == project_id]
        done = sum(1 for t in tasks if t.status == "done")
        return {"total": len(tasks), "done": done}

    # ------------------------------------------------------------ tasks

    async def tasks(self, project_id: str | None = None, *, status: str | None = None) -> list[Task]:
        if not self._tasks:
            await self.load_cache()
        items = [
            t for t in self._tasks.values()
            if (project_id is None or t.project_id == project_id) and (status is None or t.status == status)
        ]
        items.sort(key=lambda t: (t.project_id or "", t.position, t.created_at))
        return items

    async def get_task(self, task_id: str) -> Task | None:
        if task_id not in self._tasks:
            row = await self.db.fetchone("SELECT * FROM tasks WHERE id=?", (task_id,))
            if row:
                self._tasks[task_id] = map_task(row)
        return self._tasks.get(task_id)

    async def create_task(self, data: TaskCreate) -> Task:
        if not self._tasks:
            await self.load_cache()
        position = max(
            [t.position for t in self._tasks.values() if t.project_id == data.project_id] + [-1]
        ) + 1
        tid = new_id("t")
        now = now_iso()
        await self.db.execute(
            "INSERT INTO tasks(id,project_id,parent_id,title,description,status,priority,effort,"
            "depends_on,milestone,position,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                tid, data.project_id, data.parent_id, data.title, data.description, data.status,
                data.priority, data.effort, dumps(data.depends_on), data.milestone, position, now, now,
            ),
        )
        task = await self.get_task(tid)
        assert task
        self.bus.publish("task.created", task.model_dump())
        return task

    async def update_task(self, task_id: str, data: TaskUpdate) -> Task | None:
        fields = data.model_dump(exclude_none=True)
        if "depends_on" in fields:
            fields["depends_on"] = dumps(fields["depends_on"])
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            await self.db.execute(
                f"UPDATE tasks SET {sets}, updated_at=? WHERE id=?",
                (*fields.values(), now_iso(), task_id),
            )
        self._tasks.pop(task_id, None)
        task = await self.get_task(task_id)
        if task:
            self.bus.publish("task.updated", task.model_dump())
        return task

    async def delete_task(self, task_id: str) -> None:
        await self.db.execute("DELETE FROM tasks WHERE id=? OR parent_id=?", (task_id, task_id))
        for tid in [k for k, v in self._tasks.items() if k == task_id or v.parent_id == task_id]:
            self._tasks.pop(tid, None)
        self.bus.publish("task.deleted", {"id": task_id})

    async def set_task_run(self, task_id: str, *, run_id: str, state: TaskRunStatus) -> None:
        await self.db.execute(
            "UPDATE tasks SET run_status=?, last_run_at=?, updated_at=? WHERE id=?",
            (state, now_iso(), now_iso(), task_id),
        )
        task = await self.get_task(task_id)
        if task and task.status == "todo":
            await self.update_task(task_id, TaskUpdate(status="in_progress"))
            task = await self.get_task(task_id)
        if task:
            self.bus.publish("task.updated", {**task.model_dump(), "run_id": run_id})

    async def complete_task_run(self, task_id: str, *, state: TaskRunStatus, run_id: str) -> None:
        await self.db.execute(
            "UPDATE tasks SET run_status=?, updated_at=? WHERE id=?",
            (state, now_iso(), task_id),
        )
        task = await self.get_task(task_id)
        if task is None:
            return
        if state == "done":
            await self.update_task(task_id, TaskUpdate(status="done"))
        self.bus.publish("task.updated", {**task.model_dump(), "run_id": run_id, "run_status": state})
