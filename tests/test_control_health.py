"""Testes do System Health."""

from __future__ import annotations

import pytest

from aya.control.health import (
    database_health,
    engine_health,
    overall_status,
    providers_health,
    system_health,
    telegram_health,
)


@pytest.fixture
def cfg(cfg, tmp_path):
    raiz = tmp_path / "brain"
    (raiz / "Inbox").mkdir(parents=True)
    cfg.secondbrain.path = str(raiz)
    return cfg


def _por_id(itens):
    return {item["id"]: item for item in itens}


def test_system_health_tem_os_componentes(cfg, store):
    itens = _por_id(system_health(cfg, store))
    assert {
        "engine",
        "database",
        "second_brain",
        "providers",
        "telegram",
        "scheduler",
        "config",
    } <= set(itens)
    for item in itens.values():
        assert item["status"] in {"ok", "warn", "error", "off"}
        assert item["detail"].strip()
        assert item["checked_at"]


def test_engine_com_motor(cfg):
    class FakeOrch:
        _busy = False
        channel = "serve"
        cfg = None

    fake = FakeOrch()
    fake.cfg = cfg
    item = engine_health(fake)
    assert item["status"] == "ok"
    assert "serve" in item["detail"]
    assert item["busy"] is False


def test_database_ok(cfg, store):
    item = database_health(cfg, store)
    assert item["status"] == "ok"
    assert item["schema_version"] >= 6
    assert "WAL" in item["detail"] or "wal" in item["detail"].lower()


def test_providers_com_chave(monkeypatch, cfg):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-teste-1234")
    item = providers_health(cfg, [{"name": "openai", "has_key": True}])
    assert item["status"] in {"ok", "error"}
    assert "sk-teste" not in item["detail"]


def test_telegram_ok_com_ultimo_erro(cfg):
    cfg.telegram.enabled = True
    cfg.telegram.bot_token = "1:abc"
    cfg.telegram.allowed_chat_id = "42"
    assert telegram_health(cfg)["status"] == "ok"
    assert telegram_health(cfg, "409 conflict")["status"] == "warn"


def _segunda(hora=12, minuto=0):
    from datetime import datetime

    return datetime(2026, 11, 23, hora, minuto).astimezone()


def test_overall_status_pega_o_pior():
    itens = [
        {"status": "ok"},
        {"status": "off"},
        {"status": "warn"},
        {"status": "error"},
    ]
    assert overall_status(itens) == "error"
    assert overall_status([{"status": "ok"}, {"status": "off"}]) == "ok"
    assert overall_status([]) == "ok"
