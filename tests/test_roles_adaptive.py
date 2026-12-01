"""Nucleo adaptativo: o prompt descreve o que esta instalado, sem perfil fixo.

O repo publico nao carrega a rotina de ninguem. Em vez de dizer ao modelo
"voce e a Pesquisadora e usa a Agenda", o nucleo monta o bloco a partir do que
esta configurado (`gaia/roles.py`) e do texto que a pessoa escreveu no config.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from gaia import capabilities
from gaia.config import Config
from gaia.config.models import InterfaceConfig, ProfileConfig
from gaia.controller.modes import Persona, all_personas, resolve_mode
from gaia.controller.prompt import compose_system
from gaia.roles import adaptive_section


@pytest.fixture(autouse=True)
def sem_perfil(monkeypatch):
    """Este arquivo prova o nucleo puro: o perfil instalado nao participa.

    O `gaia_personal` publica personas e papeis (`agenda.enabled` -> "agenda do
    dia"); aqui o que vale e o que o repo publico entrega sozinho.
    """
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()


def _cfg(tmp_path, **interface) -> Config:
    cfg = Config.load(config_path=tmp_path / "config.toml", env={"GAIA_DATA_DIR": str(tmp_path)})
    for chave, valor in interface.items():
        setattr(cfg.interface, chave, valor)
    return cfg


def test_sem_nada_configurado_o_bloco_adaptativo_e_vazio(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.agent.tools = False
    cfg.audio.continuous = False
    cfg.telegram.enabled = False
    cfg.secondbrain.path = ""
    assert adaptive_section(cfg) == ""


def test_bloco_adaptativo_lista_so_o_que_esta_ligado(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.agent.tools = True
    cfg.audio.continuous = False
    cfg.telegram.enabled = True
    bloco = adaptive_section(cfg)
    assert "comandos no projeto" in bloco
    assert "Telegram" in bloco
    assert "voz" not in bloco


def test_secoes_do_perfil_aparecem_sem_vocabulario_embutido(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.extras = {"agenda": {"enabled": True}, "estudos": {"enabled": True}}
    bloco = adaptive_section(cfg)
    assert "`agenda`" in bloco
    assert "`estudos`" in bloco


def test_personas_do_config_aparecem_no_bloco(tmp_path):
    cfg = _cfg(
        tmp_path,
        personas=[{"key": "pesquisadora", "name": "Pesquisadora", "directive": "..."}],
    )
    assert "Pesquisadora" in adaptive_section(cfg)


def test_persona_escrita_no_config_vira_modo(tmp_path):
    cfg = _cfg(
        tmp_path,
        personas=[
            {
                "key": "pesquisadora",
                "name": "Pesquisadora",
                "summary": "pesquisa",
                "directive": "Ajude com pesquisa academica.",
            }
        ],
        persona_aliases=[{"alias": "academica", "key": "pesquisadora"}],
    )
    assert set(all_personas(cfg)) == {"assistente", "pesquisadora"}
    assert resolve_mode("academica", cfg).key == "pesquisadora"


def test_contexto_do_projeto_vai_para_o_prefixo_estavel(tmp_path):
    persona = Persona(key="assistente", name="Assistente", summary="", directive="Seja util.")
    sem = compose_system(persona, now=datetime(2026, 11, 24, 9, 0))
    com = compose_system(
        persona,
        now=datetime(2026, 11, 24, 9, 0),
        project_context="Estou escrevendo uma tese sobre X.",
        installed="[O que esta instalado nesta Gaia]\n- codigo",
    )
    assert "tese sobre X" not in sem.static
    assert "tese sobre X" in com.static
    assert com.dynamic == sem.dynamic  # continua cacheavel entre turnos


def test_config_aceita_secao_de_perfil_sem_conhecer_o_schema(tmp_path):
    """O nucleo guarda secao que nao conhece em `extras` e nao chuta default."""
    caminho = tmp_path / "config.toml"
    caminho.write_text(
        "[agent]\nmodel = \"x/y\"\n\n[meu_projeto]\nenv_file = \"~/proj/.env\"\n"
        "\n[meu_projeto.banco]\ntabela = \"notas\"\n",
        encoding="utf-8",
    )
    cfg = Config.load(config_path=caminho, env={"GAIA_DATA_DIR": str(tmp_path)})
    assert cfg.extras["meu_projeto"]["env_file"] == "~/proj/.env"
    assert cfg.extras["meu_projeto"]["banco"]["tabela"] == "notas"
    # O nucleo nao inventa default para secao que nao e dele.
    assert not hasattr(cfg, "meu_projeto")


def test_profile_config_isolado(tmp_path):
    cfg = _cfg(tmp_path)
    assert isinstance(cfg.profile, ProfileConfig)
    assert cfg.profile.enabled is True
    assert cfg.profile.dir == ""
    assert isinstance(cfg.interface, InterfaceConfig)
