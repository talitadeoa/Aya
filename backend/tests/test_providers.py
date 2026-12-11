"""Provider curation: only the user's providers are shown, models come live."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from aya.features.providers import model_kind


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    # Anthropic also counts environment credentials; clear them so "empty" is empty.
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "AYA_SECRET_KEY"):
        monkeypatch.delenv(name, raising=False)
    from aya.config import Config
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as test_client:
        yield test_client, app.state.ctx


def test_visible_is_empty_until_a_provider_is_added(client):
    test_client, _ = client
    body = test_client.get("/api/providers").json()
    assert body["providers"] == []
    # The full registry is still announced for the "add provider" menu.
    catalog = test_client.get("/api/settings/catalog").json()
    assert "anthropic" in {entry["key"] for entry in catalog["available"]}
    assert "mock" not in {entry["key"] for entry in catalog["available"]}


def test_adding_a_provider_curates_the_panel(client):
    test_client, _ = client
    result = test_client.post("/api/providers", json={"provider": "deepseek"})
    assert result.status_code == 200, result.text
    assert "deepseek" in result.json()["providers"]
    assert result.json()["status"]["deepseek"]["added"] is True

    # Adding is idempotent and never leaks other providers into the panel.
    again = test_client.post("/api/providers", json={"provider": "deepseek"}).json()
    assert again["providers"] == ["deepseek"]

    # Unknown / test-only providers are rejected.
    assert test_client.post("/api/providers", json={"provider": "nope"}).status_code == 400
    assert test_client.post("/api/providers", json={"provider": "mock"}).status_code == 400


def test_saving_a_key_adds_its_provider(client):
    test_client, _ = client
    test_client.put("/api/settings/secrets/OPENAI_API_KEY", json={"value": "sk-test-1234567890"})
    assert test_client.get("/api/providers").json()["providers"] == ["openai"]


def test_removing_a_provider_moves_slots_off_it(client):
    test_client, _ = client
    test_client.post("/api/providers", json={"provider": "anthropic"})
    # A replacement is only used when it can actually serve traffic.
    test_client.put("/api/settings/secrets/DEEPSEEK_API_KEY", json={"value": "sk-test-1234567890"})
    test_client.patch(
        "/api/settings",
        json={"models": {"main": "deepseek:deepseek-v4-pro", "economical": "anthropic:claude-haiku-5-5"}},
    )

    result = test_client.delete("/api/providers/anthropic").json()
    assert "anthropic" not in result["providers"]
    # The slot that pointed at it moved to a provider still in the panel.
    moved = result["moved_slots"]
    assert moved["economical"].startswith("deepseek:")
    models = test_client.get("/api/settings").json()["settings"]["models"]
    assert models["economical"] == moved["economical"]


def test_provider_models_fall_back_to_the_static_catalog(client):
    test_client, _ = client
    body = test_client.get("/api/providers/deepseek/models").json()
    assert body["provider"] == "deepseek"
    assert body["source"] == "catalog"
    assert [m["id"] for m in body["models"]]
    assert all(set(m) == {"id", "label", "tier", "kind"} for m in body["models"])
    assert test_client.get("/api/providers/nope/models").status_code == 404


def test_live_models_are_used_when_the_provider_answers(client, monkeypatch):
    test_client, ctx = client
    adapter = ctx.router.providers["deepseek"]

    async def fake_list() -> list[str]:
        return ["deepseek-v4-pro", "seedream-5.0", "text-embedding-3"]

    monkeypatch.setattr(type(adapter), "list_models", lambda self: fake_list())
    test_client.put("/api/settings/secrets/DEEPSEEK_API_KEY", json={"value": "sk-test-1234567890"})

    body = test_client.get("/api/providers/deepseek/models?refresh=true").json()
    assert body["source"] == "live"
    kinds = {entry["id"]: entry["kind"] for entry in body["models"]}
    assert kinds["deepseek-v4-pro"] == "chat"
    assert kinds["seedream-5.0"] == "image"
    assert kinds["text-embedding-3"] == "embedding"
    # Chat models sort first: they are the only ones a router slot can use.
    assert body["models"][0]["kind"] == "chat"


def test_model_kind_classification():
    assert model_kind("claude-opus-5-5") == "chat"
    assert model_kind("gpt-image-2.6-flare") == "image"
    assert model_kind("nano-banana-3") == "image"
    assert model_kind("doubao-seedance-2-5-260628") == "video"
    assert model_kind("text-embedding-3-large") == "embedding"
    assert model_kind("whisper-large-v4") == "audio"
