"""Test fixtures: an isolated app wired against a temp data dir and the mock provider."""

from __future__ import annotations

import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aya.config import Config
from aya.main import build_context, wire


@pytest.fixture(autouse=True)
def _isolated_data(tmp_path, monkeypatch):
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    # Never download a speech model during a test run.
    monkeypatch.setenv("AYA_SKIP_VOICE_WARMUP", "1")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("AYA_SECRET_KEY", raising=False)
    yield


@asynccontextmanager
async def wired_ctx():
    """A context wired against the current env (AYA_DATA_DIR/AYA_REPO_ROOT).

    Teardown is the same for every caller: close MCP clients, then the DB.
    """
    context = build_context(Config())
    await wire(context)
    try:
        yield context
    finally:
        await context.integrations.disconnect_all()
        await context.db.close()


@pytest.fixture
async def ctx():
    async with wired_ctx() as context:
        yield context


# --- HTTP / WS clients -------------------------------------------------------
# `_isolated_data` above already points AYA_DATA_DIR at a per-test temp dir, so a
# client fixture only has to build the app and open its lifespan.


@pytest.fixture
def no_anthropic_env(monkeypatch):
    """Anthropic also counts `ANTHROPIC_AUTH_TOKEN` as a credential."""
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)


@pytest.fixture
def app_client():
    """The TestClient alone (the common case)."""
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def app_client_ctx():
    """The TestClient plus the wired AppContext, for tests that stub services."""
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as test_client:
        yield test_client, app.state.ctx


MOCK_SLOTS = ("economical", "main", "complex", "subagent", "classifier")
MOCK_MODELS = {slot: "mock:mock-1" for slot in MOCK_SLOTS}


async def use_mock(ctx):
    """Route every model slot at the in-process mock provider."""
    await ctx.settings.patch({"models": dict(MOCK_MODELS)})

    # Mock is never "configured" by default; make it routable for tests.
    async def _true():
        return True

    ctx.router.providers["mock"].is_configured = lambda: _true()  # type: ignore[method-assign]
