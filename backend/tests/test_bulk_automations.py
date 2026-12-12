"""Bulk automation edits: one call renames many, dry_run never writes."""

from __future__ import annotations

import pytest

from aya.agent import tools as tools_mod
from aya.models import AutomationCreate


async def _seed(ctx, names: list[str]):
    for name in names:
        await ctx.automations.create(
            AutomationCreate(
                name=name,
                kind="schedule",
                trigger={"cron": "0 9 1 1 *"},
                action={"type": "command", "command": "true"},
            )
        )


async def _run_bulk(ctx, args):
    tctx = tools_mod.ToolContext(ctx=ctx)
    return await tools_mod.TOOLS["bulk_update_automations"].handler(args, tctx)


@pytest.mark.asyncio
async def test_dry_run_plans_without_writing(ctx):
    await _seed(ctx, ["Lua 2027 · D-2 · Cheia em Áries 13/10"])
    result = await _run_bulk(
        ctx,
        {
            "filter": {"name_contains": "lua 2027"},
            "set": {"match": r"^Lua 2027 · D-2 · ", "replace": ""},
        },
    )
    assert result["dry_run"] is True
    assert result["would_update"] == 1
    assert result["changes"][0]["to"] == "Cheia em Áries 13/10"
    # Nothing written.
    assert [a.name for a in await ctx.automations.list()] == [
        "Lua 2027 · D-2 · Cheia em Áries 13/10"
    ]


@pytest.mark.asyncio
async def test_apply_renames_every_match_in_one_call(ctx):
    await _seed(ctx, ["Lua 2027 · D-2 · Cheia em Áries 13/10", "Lua 2027 · D-2 · Nova em Touro 12/11"])
    result = await _run_bulk(
        ctx,
        {
            "filter": {"name_contains": "lua 2027"},
            "set": {"match": r"^Lua 2027 · D-2 · ", "replace": ""},
            "dry_run": False,
        },
    )
    assert result["updated"] == 2 and result["failed"] == []
    names = sorted(a.name for a in await ctx.automations.list())
    assert names == ["Cheia em Áries 13/10", "Nova em Touro 12/11"]


@pytest.mark.asyncio
async def test_prefix_and_suffix_apply(ctx):
    await _seed(ctx, ["Fase Cheia em Leão"])
    result = await _run_bulk(
        ctx,
        {"filter": {"name_contains": "leão"}, "set": {"name_prefix": "2027 · "}, "dry_run": False},
    )
    assert result["updated"] == 1
    assert (await ctx.automations.list())[0].name == "2027 · Fase Cheia em Leão"
