"""Registry das rotinas continuas: descritor, override e render para o painel."""

from __future__ import annotations

from datetime import datetime

import pytest

from gaia.control import routines as routines_mod
from gaia.memory.store import MemoryStore
from tests.agenda_de_teste import ajustar

NOW = datetime(2026, 11, 24, 10, 0).astimezone()


@pytest.fixture
def cfg(cfg):
    """Config do conftest; aqui os campos do painel sao o que importa."""
    return cfg


@pytest.fixture(autouse=True)
def sem_perfil_rotinas(monkeypatch):
    """Cada teste comeca sem rotina instalada por perfil (fixture explicita)."""
    from gaia import capabilities

    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    routines_mod.clear_extra()
    capabilities.reset_loaded()
    yield
    routines_mod.clear_extra()
    capabilities.clear()
    capabilities.reset_loaded()


@pytest.fixture
def store(tmp_path):
    banco = MemoryStore(tmp_path / "gaia.db")
    yield banco
    banco.close()


def test_registry_do_nucleo(sem_perfil_rotinas):
    """Os ids do nucleo sao contrato: tela, testes e AGENTS.md falam deles."""
    ids = {item.id for item in routines_mod.ROUTINES}
    assert ids == {
        "initiative:greeting",
        "initiative:reminders",
        "initiative:idle",
        "memory:previous_day",
        "memory:dream_catch_up",
        "memory:dream_report",
    }


def test_perfil_acrescenta_rotinas(sem_perfil_rotinas, rotinas_de_perfil):
    ids = {item.id for item in routines_mod.all_routines()}
    assert {
        "initiative:agenda",
        "initiative:estudos",
        "initiative:focus",
        "backlog:notify",
    } <= ids


def test_sem_linha_na_tabela_a_rotina_esta_ligada(cfg, store, rotinas_de_perfil):
    item = routines_mod.render(
        routines_mod.find("initiative:agenda"), cfg, store, NOW
    )
    assert item["enabled"] is True
    assert item["paused"] is False
    assert item["status"] == "active"


def test_pausar_pelo_painel_muda_o_status(cfg, store, rotinas_de_perfil):
    store.set_routine("initiative:agenda", enabled=False)
    item = routines_mod.render(
        routines_mod.find("initiative:agenda"), cfg, store, NOW
    )
    assert item["paused"] is True
    assert item["enabled"] is False
    assert item["status"] == "paused"


def test_gate_do_config_vence_o_checkbox(cfg, store, rotinas_de_perfil):
    """`paused` e a decisao da pessoa; `disabled` e o TOML desligando a skill."""
    cfg.proactive.enabled = False
    item = routines_mod.render(
        routines_mod.find("initiative:agenda"), cfg, store, NOW
    )
    assert item["paused"] is False
    assert item["config_enabled"] is False
    assert item["enabled"] is False
    assert item["status"] == "disabled"
    assert "proactive.enabled" in item["reason"]


def test_gate_numerico_zero_desliga(cfg, store, rotinas_de_perfil):
    """`agenda.tasks_poll_seconds == 0` e o jeito de desligar a pagina de tarefas."""
    ajustar(cfg, "agenda", tasks_poll_seconds=0.0)
    item = routines_mod.render(
        routines_mod.find("initiative:tasks"), cfg, store, NOW
    )
    assert item["status"] == "disabled"

    ajustar(cfg, "agenda", tasks_poll_seconds=60.0)
    item = routines_mod.render(
        routines_mod.find("initiative:tasks"), cfg, store, NOW
    )
    assert item["status"] == "active"


def test_so_as_rotinas_com_handler_rodam_a_mao(sem_perfil_rotinas):
    """`runnable` do nucleo: o que tem handler seguro para "rodar agora"."""
    podem = {item.id for item in routines_mod.ROUTINES if item.runnable}
    assert podem == {
        "initiative:greeting",
        "initiative:reminders",
        "memory:previous_day",
        "memory:dream_catch_up",
        "memory:dream_report",
    }


def test_worker_morto_vira_erro(cfg, store, rotinas_de_perfil):
    """Rotina cujo worker nao esta vivo e falha silenciosa: o painel acusa."""
    item = routines_mod.render(
        routines_mod.find("initiative:agenda"),
        cfg,
        store,
        NOW,
        workers={"iniciativa": False},
    )
    assert item["status"] == "error"
    assert "worker" in item["reason"]


def test_update_valida_e_grava(cfg, store, rotinas_de_perfil):
    resultado = routines_mod.update(
        store, cfg, "initiative:agenda", {"enabled": False}
    )
    assert resultado["paused"] is True
    assert store.routine_enabled("initiative:agenda") is False

    with pytest.raises(KeyError):
        routines_mod.update(store, cfg, "nao:existe", {"enabled": False})
    with pytest.raises(ValueError):
        routines_mod.update(store, cfg, "initiative:agenda", {"enabled": "sim"})
    with pytest.raises(ValueError):
        routines_mod.update(store, cfg, "initiative:agenda", {"at": "09:00"})


def test_describe_routines_segue_a_ordem_do_registry(cfg, store, rotinas_de_perfil):
    """Nucleo + perfil, na ordem do registry (o perfil entra no fim)."""
    lista = routines_mod.describe_routines(cfg, store, NOW)
    assert [item["id"] for item in lista] == [
        item.id for item in routines_mod.all_routines()
    ]
    assert all(item["kind"] == "routine" for item in lista)
    assert all(
        item["trigger"] in {"boot", "loop", "event", "watch"} for item in lista
    )
