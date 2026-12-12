"""The weekly view's data source: cron firings inside a requested window."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    from aya.config import Config
    from aya.main import build_app

    app = build_app(Config())
    with TestClient(app) as test_client:
        yield test_client


def _create(client: TestClient, **overrides) -> dict:
    body = {
        "name": "daily digest",
        "kind": "schedule",
        "trigger": {"cron": "0 9 * * *"},
        "action": {"type": "command", "command": "true"},
    }
    body.update(overrides)
    response = client.post("/api/automations", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def _week_window() -> tuple[str, str]:
    start = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)  # a Monday
    end = start + timedelta(days=7)
    return start.isoformat(), end.isoformat()


def test_occurrences_return_cron_firings_in_window(client):
    auto = _create(client)
    start, end = _week_window()
    response = client.get(
        f"/api/automations/{auto['id']}/occurrences",
        params={"start": start, "end": end},
    )
    assert response.status_code == 200, response.text
    stamps = response.json()
    assert len(stamps) == 7
    start_dt, end_dt = datetime.fromisoformat(start), datetime.fromisoformat(end)
    parsed = [datetime.fromisoformat(stamp) for stamp in stamps]
    assert all(start_dt <= moment <= end_dt for moment in parsed)
    assert all(moment.hour == 9 and moment.minute == 0 for moment in parsed)
    assert parsed == sorted(parsed)


def test_occurrences_are_empty_for_watch_automations(client):
    auto = _create(
        client,
        name="watch page",
        kind="watch",
        trigger={"urls": ["https://example.com"]},
    )
    start, end = _week_window()
    response = client.get(
        f"/api/automations/{auto['id']}/occurrences",
        params={"start": start, "end": end},
    )
    assert response.status_code == 200, response.text
    assert response.json() == []


def test_occurrences_reject_bad_windows_and_unknown_ids(client):
    auto = _create(client)
    start, end = _week_window()

    bad_window = client.get(
        f"/api/automations/{auto['id']}/occurrences",
        params={"start": end, "end": start},
    )
    assert bad_window.status_code == 400

    malformed = client.get(
        f"/api/automations/{auto['id']}/occurrences",
        params={"start": "not-a-date", "end": end},
    )
    assert malformed.status_code == 400

    missing = client.get(
        "/api/automations/a_missing/occurrences",
        params={"start": start, "end": end},
    )
    assert missing.status_code == 404
