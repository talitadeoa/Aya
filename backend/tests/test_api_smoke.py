"""HTTP-level smoke tests via TestClient (uses the mock provider)."""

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
        ctx = app.state.ctx
        yield test_client, ctx


def test_health_and_settings(client):
    test_client, _ = client
    assert test_client.get("/api/health").json()["ok"] is True
    payload = test_client.get("/api/settings").json()
    assert payload["settings"]["theme"] == "aya"
    assert "providers" in payload


def test_onboarding_flow_without_network(client, monkeypatch):
    test_client, ctx = client

    status = test_client.get("/api/onboarding").json()
    assert status["complete"] is False

    # Force verification to "pass" without network by stubbing the provider check.
    async def ok_verify(self):
        return True, "ok"

    monkeypatch.setattr(type(ctx.router.providers["anthropic"]), "verify_key", ok_verify)
    monkeypatch.setattr(type(ctx.router.providers["anthropic"]), "is_configured", lambda self: _true())

    result = test_client.post(
        "/api/onboarding/complete",
        json={
            "user_name": "Ana",
            "provider": "anthropic",
            "model": "claude-opus-5-5",
            "api_key": "sk-ant-test-1234567890",
            "language": "en",
            "theme": "dawn",
            "effort": "high",
            "skip_verification": False,
        },
    )
    assert result.status_code == 200, result.text
    body = result.json()
    assert body["ok"] is True and body["session_id"]
    settings = test_client.get("/api/settings").json()
    assert settings["settings"]["user_name"] == "Ana"
    assert settings["settings"]["language"] == "en"
    assert settings["settings"]["models"]["main"] == "anthropic:claude-opus-5-5"
    assert settings["secrets"]["ANTHROPIC_API_KEY"]["set"] is True
    # Second status check reflects completion.
    assert test_client.get("/api/onboarding").json()["complete"] is True


async def _true():
    return True


def test_project_task_crud(client):
    test_client, _ = client
    project = test_client.post("/api/projects", json={"name": "Music", "category": "music"}).json()
    assert project["id"].startswith("p_")
    task = test_client.post(
        f"/api/projects/{project['id']}/tasks",
        json={"title": "Procedural melody", "priority": 3},
    ).json()
    updated = test_client.patch(f"/api/tasks/{task['id']}", json={"status": "done"}).json()
    assert updated["status"] == "done"
    listed = test_client.get("/api/tasks").json()
    assert any(t["id"] == task["id"] for t in listed)
    assert test_client.delete(f"/api/projects/{project['id']}").json()["ok"] is True
    assert test_client.get("/api/tasks").json() == []


def test_memory_write_search(client):
    test_client, _ = client
    written = test_client.put(
        "/api/memory/file",
        json={"path": "preferences/coffee.md", "content": "# Café\n\nPrefere espresso sem açúcar."},
    )
    assert written.status_code == 200
    hits = test_client.post("/api/memory/search", json={"query": "espresso"}).json()
    assert hits and hits[0]["path"] == "preferences/coffee.md"
    note = test_client.get("/api/memory/file?path=preferences/coffee.md").json()
    assert "espresso" in note["content"]


def test_automation_command_runs(client):
    test_client, _ = client
    auto = test_client.post(
        "/api/automations",
        json={
            "name": "echo test",
            "kind": "schedule",
            "trigger": {"cron": "0 9 * * *"},
            "action": {"type": "command", "command": "echo aya-ok"},
        },
    ).json()
    run = test_client.post(f"/api/automations/{auto['id']}/run").json()
    assert run["state"] == "ok"
    assert "aya-ok" in run["output"]


def test_integrations_crud_and_presets(client):
    test_client, _ = client
    presets = test_client.get("/api/integrations/presets").json()
    assert {p["name"] for p in presets} >= {"filesystem", "github", "fetch"}

    # Save without connecting: the UI/agent can configure now, connect later.
    saved = test_client.post(
        "/api/integrations",
        json={"name": "notion", "transport": "http", "url": "https://example.com/mcp",
              "allow_tools": ["search"], "connect": False},
    ).json()
    assert saved["status"] == "unknown" and saved["enabled"] is True
    assert saved["has_env"] is False

    listed = test_client.get("/api/integrations").json()
    assert [s["name"] for s in listed] == ["notion"]

    test_client.post(f"/api/integrations/{saved['id']}/toggle", json={"enabled": False})
    assert test_client.get("/api/integrations").json()[0]["enabled"] is False

    assert test_client.delete(f"/api/integrations/{saved['id']}").json() == {"ok": True}
    assert test_client.get("/api/integrations").json() == []


def test_session_search_titles_bodies_and_scoping(client):
    test_client, _ = client
    talk = test_client.post("/api/sessions", json={"title": "Nova conversa"}).json()
    test_client.post(f"/api/sessions/{talk['id']}/messages", json={"text": "barra de pesquisa nas sessões"})
    task_thread = test_client.post("/api/sessions", json={"title": "task:t_123"}).json()
    test_client.post(f"/api/sessions/{task_thread['id']}/messages", json={"text": "pesquisa de mercado interna"})
    archived = test_client.post("/api/sessions", json={"title": "Pesquisa arquivada"}).json()
    test_client.patch(f"/api/sessions/{archived['id']}", json={"archived": 1})

    hits = test_client.post("/api/sessions/search", json={"query": "pesquisa"}).json()
    assert [hit["session_id"] for hit in hits] == [talk["id"]]
    assert hits[0]["message_id"] and hits[0]["role"] == "user"
    assert "pesquisa" in hits[0]["excerpt"]

    # Diacritics are ignored (unicode61 remove_diacritics): "sessoes" finds "sessões".
    assert test_client.post("/api/sessions/search", json={"query": "sessoes"}).json()

    # A renamed title is re-indexed and still points the reader at the session.
    test_client.patch(f"/api/sessions/{talk['id']}", json={"title": "Redesign do painel"})
    titled = test_client.post("/api/sessions/search", json={"query": "redesign"}).json()
    assert titled and titled[0]["session_id"] == talk["id"]
    assert titled[0]["message_id"] == ""
    # ...and renaming did not detach the title row from the message rows.
    again = test_client.post("/api/sessions/search", json={"query": "pesquisa"}).json()
    assert [hit["session_id"] for hit in again] == [talk["id"]]
    assert again[0]["message_id"]

    # Stopwords alone match nothing instead of erroring.
    assert test_client.post("/api/sessions/search", json={"query": "a"}).json() == []


def test_agent_tools_manage_automations_by_name(client):
    """Chat/voice can create -> update -> delete an automation; the panel reconciles
    from the automation.* WS events the service publishes."""
    import asyncio

    _, ctx = client
    from aya.agent import tools as agent_tools

    async def run():
        tctx = agent_tools.ToolContext(ctx=ctx)
        created, err = await agent_tools.execute(
            "create_automation",
            {"name": "resumo diário", "kind": "schedule", "trigger": {"cron": "0 9 * * *"},
             "action": {"type": "notify", "title": "bom dia", "body": "resumo"}},
            tctx,
        )
        assert not err, created
        changed, err = await agent_tools.execute(
            "update_automation",
            {"name": "resumo diário", "new_name": "resumo da manhã",
             "trigger": {"cron": "30 8 * * *"}},
            tctx,
        )
        assert not err, changed
        listed = await ctx.automations.list()
        assert listed[0].name == "resumo da manhã"
        assert listed[0].trigger["cron"] == "30 8 * * *"

        removed, err = await agent_tools.execute("delete_automation", {"name": "resumo da manhã"}, tctx)
        assert not err, removed
        assert await ctx.automations.list() == []

    asyncio.run(run())
