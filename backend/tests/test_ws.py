"""WebSocket contract tests: hello, error frames, full chat flow."""

from __future__ import annotations

from conftest import MOCK_MODELS


def test_ws_hello_and_bad_frames(app_client_ctx):
    test_client, _ = app_client_ctx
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


def test_ws_chat_flow(app_client_ctx):
    test_client, _ctx = app_client_ctx
    test_client.patch("/api/settings", json={"models": MOCK_MODELS})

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
