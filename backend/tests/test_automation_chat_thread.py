"""Notifications stay notifications; a chat session is born only on click.

LLM automations do not open sessions in the background. The result lives in
the notification card (full body, expandable) and Telegram; the notification
endpoint either opens the linked session or turns the notice into a new chat.
"""

from __future__ import annotations

from conftest import use_mock

from aya.agent import tools as tools_mod
from aya.agent.tools import ToolContext
from aya.models import AutomationCreate, SessionCreate


async def _automation(ctx, action: dict, *, name: str = "Vagas júnior"):
    return await ctx.automations.create(
        AutomationCreate(
            name=name,
            kind="schedule",
            trigger={"cron": "0 7 * * 1"},
            action=action,
        )
    )


async def test_llm_automation_does_not_create_chat_session(ctx):
    await use_mock(ctx)
    auto = await _automation(
        ctx,
        {"type": "llm", "prompt": "Diga apenas: ok", "effort": "low",
         "notify_if_signal": True, "notify_title": "Resultado"},
    )

    run = await ctx.automations.run_now(auto.id)

    assert run.state == "ok"
    assert await ctx.sessions.list() == []
    notes = await ctx.notifications.list()
    assert len(notes) == 1
    assert notes[0].session_id is None
    assert notes[0].body == run.output
    runs = await ctx.runs.for_ref("automation", auto.id)
    assert runs and runs[0].session_id is None
    assert runs[0].state == "completed"


async def test_notify_action_does_not_truncate_long_body(ctx):
    long_body = "vaga relevante · " * 80
    auto = await _automation(ctx, {"type": "notify", "title": "Digest", "body": long_body})

    run = await ctx.automations.run_now(auto.id)

    assert run.state == "ok"
    notes = await ctx.notifications.list()
    assert notes[0].body == long_body[:8000]
    assert len(notes[0].body) > 400


async def test_notify_tool_links_notification_to_its_chat_session(ctx, monkeypatch):
    async def fake_broadcast(self, *, title, body, level="info"):
        return None

    monkeypatch.setattr(type(ctx.telegram), "broadcast", fake_broadcast)
    session = await ctx.sessions.create(SessionCreate(title="Vagas"))

    await tools_mod.execute(
        "notify",
        {"title": "Vagas júnior", "body": "digest"},
        ToolContext(ctx=ctx, session_id=session.id, automation_id="a_test"),
    )

    notes = await ctx.notifications.list()
    assert notes[0].session_id == session.id


def test_notification_endpoint_turns_notice_into_chat(app_client_ctx):
    client, _ctx = app_client_ctx
    auto = client.post(
        "/api/automations",
        json={
            "name": "Aviso de vagas",
            "kind": "schedule",
            "trigger": {"cron": "0 7 * * 1"},
            "action": {
                "type": "notify",
                "title": "Vagas júnior — hoje",
                "body": "1. Dev Júnior · Acme · remoto",
                "telegram": False,
            },
        },
    ).json()
    assert client.post(f"/api/automations/{auto['id']}/run").json()["state"] == "ok"
    note = client.get("/api/notifications").json()[0]
    assert note["session_id"] is None

    first = client.post(f"/api/notifications/{note['id']}/chat")
    assert first.status_code == 200
    payload = first.json()
    session_id = payload["session_id"]
    assert payload["session"]["title"] == "Vagas júnior — hoje"
    messages = client.get(f"/api/sessions/{session_id}/messages").json()
    assert [m["role"] for m in messages] == ["assistant"]
    assert messages[0]["content"] == "1. Dev Júnior · Acme · remoto"

    # The same button now opens the linked session instead of duplicating it.
    second = client.post(f"/api/notifications/{note['id']}/chat")
    assert second.json()["session_id"] == session_id
    fresh = client.get("/api/notifications").json()[0]
    assert fresh["read"] == 1
    assert fresh["session_id"] == session_id


async def test_llm_signal_notification_keeps_full_result(ctx, monkeypatch):
    long_text = "**Digest de vagas**\n" + ("linha da vaga\n" * 80)

    async def fake_run_sync_prompt(**_kwargs):
        return long_text

    monkeypatch.setattr(ctx.runtime, "run_sync_prompt", fake_run_sync_prompt)
    auto = await _automation(
        ctx,
        {
            "type": "llm",
            "prompt": "buscar vagas",
            "notify_if_signal": True,
            "notify_title": "Vagas",
        },
    )

    run = await ctx.automations.run_now(auto.id)

    assert run.state == "ok"
    notes = await ctx.notifications.list()
    assert notes[0].body == long_text[:8000]
    assert len(notes[0].body) > 400
    assert notes[0].session_id is None
    assert await ctx.sessions.list() == []
