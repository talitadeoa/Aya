"""WebSocket contract tests: hello, error frames, full chat flow."""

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


async def _as_mock(ctx):
    await ctx.settings.patch({"models": {k: "mock:mock-1" for k in
                                         ("economical", "main", "complex", "subagent", "classifier")}})


def test_ws_hello_and_bad_frames(client):
    test_client, _ = client
    with test_client.websocket_connect("/ws") as ws:
        assert ws.receive_json()["type"] == "hello"
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        ws.send_json({"type": "chat.send", "payload": {"session_id": "nope", "text": "x"}})
        error = ws.receive_json()
        assert error["type"] == "error" and "session not found" in error["payload"]["error"]
        # still usable
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"
        ws.send_json({"type": "unknown.kind"})
        assert ws.receive_json()["type"] == "error"


def test_ws_chat_flow(client):
    test_client, ctx = client
    _as_mock_sync(test_client, ctx)

    session = test_client.post("/api/sessions", json={}).json()
    with test_client.websocket_connect("/ws") as ws:
        ws.receive_json()  # hello
        ws.send_json({"type": "chat.send", "payload": {"session_id": session["id"], "text": "crie um projeto", "effort": "low"}})
        types = []
        for _ in range(300):
            frame = ws.receive_json()
            types.append(frame["type"])
            if frame["type"] == "run.completed":
                break
        assert "run.started" in types
        assert "run.tool" in types
        assert "message.delta" in types
        assert "message.completed" in types
        assert "run.completed" in types


def _as_mock_sync(test_client, ctx):
    """Switch model slots to the mock provider from the test thread."""
    test_client.patch("/api/settings", json={"models": {k: "mock:mock-1" for k in
                                                        ("economical", "main", "complex", "subagent", "classifier")}})
