"""Test fixtures: an isolated app wired against a temp data dir and the mock provider."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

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


@pytest.fixture
async def ctx():
    context = build_context(Config())
    await wire(context)
    yield context
    await context.db.close()
