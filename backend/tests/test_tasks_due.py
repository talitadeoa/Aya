"""Task due dates travel through the same CRUD every screen reads."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from aya.config import Config
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as test_client:
        yield test_client


def test_task_due_at_roundtrip(client):
    project = client.post("/api/projects", json={"name": "Deadlines"}).json()
    task = client.post(
        f"/api/projects/{project['id']}/tasks",
        json={"title": "Ship board", "due_at": "2026-12-20T12:00:00"},
    ).json()
    assert task["due_at"] == "2026-12-20T12:00:00"

    updated = client.patch(f"/api/tasks/{task['id']}", json={"due_at": "2026-12-24"}).json()
    assert updated["due_at"] == "2026-12-24"

    # Every view reads the same row: the list keeps the new deadline.
    listed = client.get("/api/tasks").json()
    assert listed[0]["due_at"] == "2026-12-24"

    # Status and due date update independently (kanban move + editor save).
    moved = client.patch(f"/api/tasks/{task['id']}", json={"status": "in_progress"}).json()
    assert moved["status"] == "in_progress" and moved["due_at"] == "2026-12-24"


def test_task_due_at_defaults_to_null(client):
    task = client.post("/api/tasks", json={"title": "No deadline"}).json()
    assert task["due_at"] is None


def test_task_due_at_can_be_cleared(client):
    task = client.post("/api/tasks", json={"title": "Limpar", "due_at": "2026-12-24"}).json()
    cleared = client.patch(f"/api/tasks/{task['id']}", json={"due_at": ""}).json()
    assert cleared["due_at"] is None


def test_task_can_be_detached_from_its_project(client):
    project = client.post("/api/projects", json={"name": "Mover"}).json()
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "Sair"}).json()
    detached = client.patch(f"/api/tasks/{task['id']}", json={"project_id": ""}).json()
    assert detached["project_id"] is None
