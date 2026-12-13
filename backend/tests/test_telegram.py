"""Telegram pairing: the panel learns who writes to the bot, and an unknown
sender gets their own id back so access can be granted from either side."""

from __future__ import annotations


def _message(user_id: int, username: str = "tali", chat_type: str = "private") -> dict:
    return {
        "update_id": 1,
        "message": {
            "message_id": 10,
            "date": 0,
            "from": {"id": user_id, "first_name": "Talita", "username": username},
            "chat": {"id": user_id, "type": chat_type},
            "text": "oi",
        },
    }


async def test_status_lists_senders_and_flags_authorization(ctx, monkeypatch):
    await ctx.vault.set("TELEGRAM_BOT_TOKEN", "123:test")

    async def fake_api(self, client, token, method, params=None):
        if method == "getMe":
            return {"ok": True, "result": {"username": "aya_bot"}}
        raise AssertionError(f"unexpected call {method}")

    monkeypatch.setattr(type(ctx.telegram), "_api", fake_api)
    ctx.telegram._record(_message(42)["message"])

    status = await ctx.telegram.status()
    assert status["configured"] is True and status["bot"] == "aya_bot"
    assert [entry["user_id"] for entry in status["seen"]] == ["42"]
    assert status["seen"][0]["authorized"] is False
    # Internal bookkeeping (the monotonic clock) never leaves the process.
    assert all("_ts" not in entry for entry in status["seen"])

    await ctx.settings.patch({"telegram": {"allowed_user_ids": [42]}})
    assert (await ctx.telegram.status())["seen"][0]["authorized"] is True


async def test_detect_waits_for_a_new_message_and_advances_the_offset(ctx, monkeypatch):
    await ctx.vault.set("TELEGRAM_BOT_TOKEN", "123:test")
    old = {**_message(7, "antiga"), "update_id": 5}
    new = {**_message(99, "nova"), "update_id": 6}
    calls = {"n": 0}

    async def fake_api(self, client, token, method, params=None):
        if method == "getMe":
            return {"ok": True, "result": {"username": "aya_bot"}}
        if method != "getUpdates":
            raise AssertionError(f"unexpected call {method}")
        if params.get("offset") == -1:  # drain: the backlog exists
            return {"ok": True, "result": [old]}
        if params.get("offset") == 0:  # drain: acknowledge it
            return {"ok": True, "result": []}
        calls["n"] += 1
        return {"ok": True, "result": [new] if calls["n"] >= 1 else []}

    monkeypatch.setattr(type(ctx.telegram), "_api", fake_api)
    status = await ctx.telegram.detect(timeout_s=5)

    # Only the message sent after detection started counts — the backlog is
    # acknowledged, never replayed as "who am I".
    assert [entry["user_id"] for entry in status["seen"]] == ["99"]
    assert ctx.telegram._offset == 7


async def test_unknown_sender_is_told_their_id_once(ctx, monkeypatch):
    await ctx.vault.set("TELEGRAM_BOT_TOKEN", "123:test")
    sent: list[tuple[str, str]] = []

    async def fake_send(self, chat_id, text):
        sent.append((str(chat_id), text))

    monkeypatch.setattr(type(ctx.telegram), "send", fake_send)
    await ctx.telegram._handle("123:test", _message(555)["message"])
    await ctx.telegram._handle("123:test", _message(555)["message"])

    assert len(sent) == 1
    chat_id, text = sent[0]
    assert chat_id == "555" and "555" in text and "não autorizado" in text
    assert (await ctx.telegram.status())["seen"][0]["user_id"] == "555"


async def test_detect_rejects_a_bad_token(ctx, monkeypatch):
    await ctx.vault.set("TELEGRAM_BOT_TOKEN", "bad:token")

    async def fake_api(self, client, token, method, params=None):
        raise ValueError("Telegram rejected the bot token. Check it with @BotFather and paste it again.")

    monkeypatch.setattr(type(ctx.telegram), "_api", fake_api)
    try:
        await ctx.telegram.detect(timeout_s=1)
    except ValueError as exc:
        assert "rejected the bot token" in str(exc)
    else:  # pragma: no cover - the assertion above is the contract
        raise AssertionError("detect should surface a rejected token")


def test_detect_route_returns_status(app_client_ctx, monkeypatch):
    test_client, ctx = app_client_ctx
    test_client.put("/api/settings/secrets/TELEGRAM_BOT_TOKEN", json={"value": "123:test"})

    async def fake_api(self, client, token, method, params=None):
        return {"ok": True, "result": []}

    monkeypatch.setattr(type(ctx.telegram), "_api", fake_api)
    body = test_client.post("/api/telegram/detect", json={"timeout_s": 0}).json()
    assert body["configured"] is True and body["seen"] == []


def test_detect_route_without_token_is_400(app_client_ctx):
    test_client, _ = app_client_ctx
    resp = test_client.post("/api/telegram/detect", json={"timeout_s": 0})
    assert resp.status_code == 400
    assert "TELEGRAM_BOT_TOKEN" in resp.json()["detail"]
