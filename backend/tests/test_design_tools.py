"""Self-design tools: token read/write must hit exactly one theme block."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
async def repo_copy(tmp_path, monkeypatch):
    work = tmp_path / "repo"
    shutil.copytree(REPO / "frontend" / "src", work / "frontend" / "src")
    monkeypatch.setenv("AYA_REPO_ROOT", str(work))
    from aya.config import Config
    from aya.main import build_context, wire

    ctx = build_context(Config())
    await wire(ctx)
    yield ctx, work
    await ctx.db.close()


@pytest.mark.asyncio
async def test_set_theme_tokens_only_touches_requested_theme(repo_copy):
    from aya.agent import tools

    ctx, work = repo_copy
    tctx = tools.ToolContext(ctx=ctx)
    await ctx.selfedit.begin("warm accent", "test")

    tokens = await tools.TOOLS["read_theme_tokens"].handler({"theme": "aya"}, tctx)
    assert tokens["--accent-1"] and tokens["--bg"]

    result = await tools.TOOLS["set_theme_tokens"].handler(
        {"theme": "aya", "tokens": {"--accent-1": "#ff7a59", "--accent-2": "#ffb347"}}, tctx
    )
    assert set(result["applied"]) == {"--accent-1", "--accent-2"}

    text = (work / "frontend" / "src" / "styles" / "theme.css").read_text()
    assert text.count("#ff7a59") == 1
    dawn = text.index("[data-theme='dawn']")
    assert "#ff7a59" not in text[dawn : dawn + 5000]


@pytest.mark.asyncio
async def test_set_theme_tokens_rejects_unknown_theme(repo_copy):
    from aya.agent import tools

    ctx, _ = repo_copy
    tctx = tools.ToolContext(ctx=ctx)
    await ctx.selfedit.begin("t", "t")
    # Unknown theme names must fail loudly (the tool schema only allows the
    # four real themes; direct handler calls must still be safe).
    with pytest.raises(ValueError):
        await tools.TOOLS["set_theme_tokens"].handler(
            {"theme": "not-a-theme", "tokens": {"--bg": "#000"}}, tctx
        )
