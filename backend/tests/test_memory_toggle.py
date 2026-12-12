"""Memory master switch: off means no injection, no writes, no indexing."""

from __future__ import annotations

import pytest

from aya.features.memory import MemoryDisabled


@pytest.mark.asyncio
async def test_memory_defaults_to_enabled(ctx):
    settings = ctx.settings.all()
    assert settings["memory"]["enabled"] is True
    assert ctx.memory.enabled is True


@pytest.mark.asyncio
async def test_disabled_memory_injects_nothing_and_writes_nothing(ctx):
    await ctx.memory.write("preferences/cafe.md", "# Café\n\nespresso sem açúcar")
    assert "espresso" in await ctx.memory.context_for("espresso")

    await ctx.settings.patch({"memory": {"enabled": False}})
    assert ctx.memory.enabled is False
    assert await ctx.memory.context_for("espresso") == ""

    with pytest.raises(MemoryDisabled):
        await ctx.memory.write("preferences/outra.md", "# Outra\n\nnada")

    # The activity log stays silent too (dreams/onboarding use it).
    await ctx.memory.log_activity("tentativa")
    note = await ctx.memory.read("activity/" + __import__("aya.models", fromlist=["now_iso"]).now_iso()[:10])
    assert note is None

    await ctx.settings.patch({"memory": {"enabled": True}})
    assert "espresso" in await ctx.memory.context_for("espresso")


@pytest.mark.asyncio
async def test_memory_toggle_via_settings_api(ctx):
    await ctx.settings.patch({"memory": {"enabled": False, "recall_limit": 3}})
    merged = ctx.settings.get("memory")
    # A partial patch merges: the other keys survive.
    assert merged == {"enabled": False, "recall_limit": 3, "context_chars": 24000}
