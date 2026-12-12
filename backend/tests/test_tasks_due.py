"""Task due dates travel through the same CRUD every screen reads."""

from __future__ import annotations


def test_task_due_at_roundtrip(app_client):
    client = app_client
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

    # An empty string is how the editor clears a deadline (SQL NULL).
    cleared = client.patch(f"/api/tasks/{task['id']}", json={"due_at": ""}).json()
    assert cleared["due_at"] is None


def test_task_due_at_defaults_to_null(app_client):
    task = app_client.post("/api/tasks", json={"title": "No deadline"}).json()
    assert task["due_at"] is None


def test_task_can_be_detached_from_its_project(app_client):
    client = app_client
    project = client.post("/api/projects", json={"name": "Mover"}).json()
    task = client.post(f"/api/projects/{project['id']}/tasks", json={"title": "Sair"}).json()
    detached = client.patch(f"/api/tasks/{task['id']}", json={"project_id": ""}).json()
    assert detached["project_id"] is None
