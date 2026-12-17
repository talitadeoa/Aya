"""Automation results reach Telegram, not only the in-app notification centre.

`notify` and `llm` (with notify_if_signal) create a notification row; these tests
pin the second half of the contract — the mirror into Telegram, its opt-out and
the rule that a Telegram outage never fails the automation run.
"""

from __future__ import annotations

from aya.models import AutomationCreate


async def _automation(ctx, action: dict):
    return await ctx.automations.create(
        AutomationCreate(
            name="aviso de teste",
            kind="schedule",
            trigger={"cron": "0 9 1 1 *"},
            action=action,
        )
    )


async def test_notify_action_pushes_to_telegram(ctx, monkeypatch):
    sent: list[tuple[str, str, str]] = []

    async def fake_broadcast(self, *, title, body, level="info"):
        sent.append((title, body, level))

    monkeypatch.setattr(type(ctx.telegram), "broadcast", fake_broadcast)
    auto = await _automation(
        ctx, {"type": "notify", "title": "Digest", "body": "3 vagas", "level": "success"}
    )

    run = await ctx.automations.run_now(auto.id)

    assert run.state == "ok"
    assert sent == [("Digest", "3 vagas", "success")]
    assert "telegram" in run.output
    # The in-app notification still happens: Telegram is a mirror, not a swap.
    assert [n.title for n in await ctx.notifications.list()] == ["Digest"]


async def test_telegram_false_opts_out_per_automation(ctx, monkeypatch):
    sent: list[str] = []

    async def fake_broadcast(self, *, title, body, level="info"):
        sent.append(title)

    monkeypatch.setattr(type(ctx.telegram), "broadcast", fake_broadcast)
    auto = await _automation(
        ctx, {"type": "notify", "title": "Só no app", "body": "x", "telegram": False}
    )

    run = await ctx.automations.run_now(auto.id)

    assert run.state == "ok"
    assert sent == []
    assert "telegram" not in run.output
    assert [n.title for n in await ctx.notifications.list()] == ["Só no app"]


async def test_telegram_failure_never_fails_the_run(ctx, monkeypatch):
    async def boom(self, *, title, body, level="info"):
        raise RuntimeError("telegram down")

    monkeypatch.setattr(type(ctx.telegram), "broadcast", boom)
    auto = await _automation(ctx, {"type": "notify", "title": "x", "body": "y"})

    run = await ctx.automations.run_now(auto.id)

    assert run.state == "ok"
    assert [n.title for n in await ctx.notifications.list()] == ["x"]


async def test_notify_tool_also_mirrors_into_telegram(ctx, monkeypatch):
    from aya.agent import tools as tools_mod
    from aya.agent.tools import ToolContext

    sent: list[tuple[str, str, str]] = []

    async def fake_broadcast(self, *, title, body, level="info"):
        sent.append((title, body, level))

    monkeypatch.setattr(type(ctx.telegram), "broadcast", fake_broadcast)

    result = await tools_mod.execute(
        "notify",
        {"title": "Vagas júnior", "body": "3 vagas novas", "level": "info"},
        ToolContext(ctx=ctx, automation_id="a_test"),
    )

    assert result[1] is False
    assert sent == [("Vagas júnior", "3 vagas novas", "info")]
    notes = await ctx.notifications.list()
    assert [n.source for n in notes] == ["automation"]


async def test_notify_tool_respects_automation_telegram_opt_out(ctx, monkeypatch):
    from aya.agent import tools as tools_mod
    from aya.agent.tools import ToolContext

    sent: list[str] = []

    async def fake_broadcast(self, *, title, body, level="info"):
        sent.append(title)

    monkeypatch.setattr(type(ctx.telegram), "broadcast", fake_broadcast)

    await tools_mod.execute(
        "notify",
        {"title": "Só no app", "body": "x"},
        ToolContext(ctx=ctx, automation_id="a_test", telegram_enabled=False),
    )

    assert sent == []
    assert [n.title for n in await ctx.notifications.list()] == ["Só no app"]


async def test_notify_tool_telegram_failure_never_fails_the_tool(ctx, monkeypatch):
    from aya.agent import tools as tools_mod
    from aya.agent.tools import ToolContext

    async def boom(self, *, title, body, level="info"):
        raise RuntimeError("telegram down")

    monkeypatch.setattr(type(ctx.telegram), "broadcast", boom)

    ok, error = await tools_mod.execute(
        "notify",
        {"title": "x", "body": "y"},
        ToolContext(ctx=ctx),
    )

    assert error is False
    assert [n.title for n in await ctx.notifications.list()] == ["x"]


async def test_llm_signal_also_mirrors_into_telegram(ctx, monkeypatch):
    from conftest import use_mock

    await use_mock(ctx)
    sent: list[str] = []

    async def fake_broadcast(self, *, title, body, level="info"):
        sent.append(title)

    monkeypatch.setattr(type(ctx.telegram), "broadcast", fake_broadcast)
    auto = await _automation(
        ctx,
        {
            "type": "llm",
            "prompt": "Diga apenas: ok",
            "notify_if_signal": True,
            "notify_title": "Sinal",
        },
    )

    run = await ctx.automations.run_now(auto.id)

    assert run.state == "ok"
    assert sent == ["Sinal"]
