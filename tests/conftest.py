from __future__ import annotations

from pathlib import Path

import pytest

from aya import capabilities
from aya.config import Config, SecondBrainConfig
from aya.memory.store import MemoryStore
from aya.secondbrain.index import SecondBrainIndex
from aya.secondbrain.notes import SecondBrain


@pytest.fixture(autouse=True)
def sem_perfil_instalado(monkeypatch):
    """O repo publico nao tem o pacote do perfil: nada de capacidade extra.

    Sem isto o boot carregaria um `aya_personal` que estivesse instalado no
    venv do desenvolvedor, e a suite deixaria de provar o nucleo generico.
    """
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()


@pytest.fixture
def isolated_env(tmp_path, monkeypatch):
    """Isola config/dados do ambiente real do usuario.

    ``AYA_CONFIG`` importa: sem ele, qualquer teste que chame
    ``save_agent_model`` sem caminho explicito escreveria no config real.
    """
    monkeypatch.setenv("AYA_DOTENV", str(tmp_path / "nao-existe.env"))
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("AYA_CONFIG", str(tmp_path / "config.toml"))
    # Pasta do perfil pessoal: sem isto o `Config.load()` mescla o
    # `profile.toml` que a pessoa realmente tem em `~/.config/aya/profile/` e a
    # suite passa a medir a maquina de quem roda, nao o codigo (secoes de
    # dominio apareceriam em `extras` do nada). Pasta inexistente = perfil
    # vazio; quem testa o perfil aponta `AYA_PROFILE_DIR` para a propria
    # `tmp_path`. Mesmo isolamento que o conftest do repo do perfil ja faz.
    monkeypatch.setenv("AYA_PROFILE_DIR", str(tmp_path / "perfil"))
    return tmp_path


@pytest.fixture
def agenda_de_perfil(monkeypatch, cfg):
    """Instala a agenda de automacoes de um perfil (briefing, carteira, vagas).

    O nucleo agenda so a memoria; quem exercita o agendador com briefing/vagas
    usa esta fixture (`tests/agenda_de_teste.py`). A `cfg` recebe os defaults
    das secoes do perfil, como o boot real faz.
    """
    from tests.agenda_de_teste import instalar

    instalar(monkeypatch, capabilities, cfg)
    yield
    capabilities.clear()
    capabilities.reset_loaded()


@pytest.fixture
def config_models_de_perfil(cfg):
    """Declara no registro os schemas das secoes do perfil (painel).

    O painel (`aya/control/settings.py`) so mostra uma secao de dominio quando
    `capabilities.config_models()` a declara. Este fixture registra modelos de
    mentira (briefing/career/estudos, em `tests/agenda_de_teste.py`) e publica
    os defaults em `Config.extras`, como o `boot(cfg)` do perfil faz. Separado
    de `agenda_de_perfil` de proposito: so quem testa o painel paga o efeito.
    """
    from aya.capabilities import Capability
    from tests.agenda_de_teste import MODELOS, config_extras

    config_extras(cfg)
    capabilities.register(
        Capability(id="config_models_de_teste", config_models=dict(MODELOS))
    )
    yield
    capabilities.clear()
    capabilities.reset_loaded()


@pytest.fixture
def handlers_de_automacao():
    """Instala os handlers das automacoes de dominio no agendador.

    O nucleo agenda so a memoria: `career:weekly`, `market:watchlist` e
    `briefing:*` sao do perfil, que os instala por
    `scheduler.register_automation_methods` no boot.
    """
    from aya.controller import scheduler as scheduler_mod
    from tests.agenda_de_teste import automation_targets

    # Skills do chat (`user:agenda_summary`/`user:estudos_summary`): a lista
    # fechada do construtor e o despacho do agendador, os dois lados juntos.
    automation_targets.register()
    scheduler_mod.register_automation_methods(
        {
            "career:weekly": "_automation_career",
            "market:watchlist": "_automation_market",
            "briefing:morning": "_automation_briefing",
            "briefing:noon": "_automation_briefing",
            "briefing:evening": "_automation_evening",
        },
        {
            "career:weekly": ("_career_last_attempt",),
            "market:watchlist": ("_market_last_attempt",),
            "briefing:morning": ("_briefing_last_attempt",),
            "briefing:noon": ("_briefing_last_attempt",),
            "briefing:evening": ("_briefing_last_attempt",),
        },
    )
    yield
    scheduler_mod.clear_extra()
    automation_targets.clear()


@pytest.fixture
def rotinas_de_perfil(cfg):
    """Instala as rotinas de um perfil (Agenda, estudos, foco, backlog).

    Tambem publica os defaults das secoes do perfil em ``Config.extras``,
    como o perfil de verdade faz no boot: sem isso `agenda.enabled` nao
    existiria e o gate da rotina acharia que esta desligada.
    """
    from aya.control import routines as routines_mod
    from aya.controller import routines as handlers_mod
    from tests.agenda_de_teste import config_extras
    from tests.rotinas_de_teste import instalar

    config_extras(cfg)
    capabilities.clear()
    routines_mod.clear_extra()
    handlers_mod.clear_extra()
    instalar(capabilities)
    yield
    handlers_mod.clear_extra()
    routines_mod.clear_extra()
    capabilities.clear()
    capabilities.reset_loaded()


@pytest.fixture
def cfg(isolated_env):
    """Config isolada; o caminho vem do ``AYA_CONFIG`` do ``isolated_env``.

    Nao recarregue a config a mao com outro ``config_path``: quem escreve no
    TOML (painel, ``save_agent_model``) tem de cair em ``tmp_path``, nunca no
    config real do usuario. Precisa de ajuste? Sobrescreva o fixture pedindo
    ``cfg`` (``def cfg(cfg): ...``), como nos testes do Control Center.
    """
    return Config.load(
        config_path=isolated_env / "config.toml",
        env={"AYA_DATA_DIR": str(isolated_env / "data")},
    )


@pytest.fixture
def store(tmp_path):
    instance = MemoryStore(tmp_path / "aya.db")
    yield instance
    instance.close()


@pytest.fixture
def brain(tmp_path):
    root = tmp_path / "brain"
    (root / "Inbox").mkdir(parents=True)
    cfg = SecondBrainConfig(path=str(root), default_folder="Inbox")
    index = SecondBrainIndex(cfg, tmp_path / "sb.db")
    instance = SecondBrain(cfg, index)
    yield instance
    index.close()


def write_note(root: Path, rel: str, text: str) -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
