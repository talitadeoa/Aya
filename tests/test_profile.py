"""Perfil portatil: `gaia profile show|export|import|dir`.

O perfil e o que faz a Gaia deixar de ser generica sem virar um fork: secoes de
config que o nucleo nao conhece, personas em texto e o contexto de projeto.
Pode viver num repo privado e ser importado em qualquer maquina.
"""

from __future__ import annotations

import tomllib

import pytest

from gaia import capabilities
from gaia import profile as profile_mod
from gaia.config import Config
from gaia.controller import modes


@pytest.fixture(autouse=True)
def sem_perfil(monkeypatch):
    """O perfil portatil (`profile.toml`) e testado sem o pacote do perfil.

    Com `gaia_personal` instalado, as personas dele entram por
    `Capability.personas` e a conta do arquivo viraria outra.
    """
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv(profile_mod.ENV_DIR, str(tmp_path / "profile"))
    monkeypatch.setenv(profile_mod.ENV_PACKAGE, "")
    return tmp_path


def _cfg(tmp_path) -> Config:
    return Config.load(config_path=tmp_path / "config.toml", env={"GAIA_DATA_DIR": str(tmp_path)})


def test_sem_perfil_o_dir_e_o_padrao_e_nada_e_declarado(tmp_path, monkeypatch):
    monkeypatch.delenv(profile_mod.ENV_DIR, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    cfg = _cfg(tmp_path)
    assert profile_mod.resolve_dir(cfg) == tmp_path / ".config" / "gaia" / "profile"
    assert profile_mod.load(cfg) == {}


def test_profile_toml_chega_em_extras_sem_secao_no_modelo(tmp_path, ambiente):
    (ambiente / "profile").mkdir(parents=True, exist_ok=True)
    (ambiente / "profile" / "profile.toml").write_text(
        '[meu_app]\nenv_file = "~/proj/.env"\n\n[meu_app.banco]\ntabela = "notas"\n',
        encoding="utf-8",
    )
    cfg = _cfg(tmp_path)
    assert cfg.extras["meu_app"] == {
        "env_file": "~/proj/.env",
        "banco": {"tabela": "notas"},
    }
    assert not hasattr(cfg, "meu_app")


def test_config_local_ganha_do_perfil_secao_por_secao(tmp_path, ambiente):
    (ambiente / "profile").mkdir(parents=True, exist_ok=True)
    (ambiente / "profile" / "profile.toml").write_text(
        '[meu_app]\nenv_file = "~/do-perfil/.env"\npoll_minutes = 10\n', encoding="utf-8"
    )
    (tmp_path / "config.toml").write_text(
        '[meu_app]\npoll_minutes = 90\n', encoding="utf-8"
    )
    cfg = _cfg(tmp_path)
    # O que so o perfil tinha continua; o que a maquina ajustou vence.
    assert cfg.extras["meu_app"]["env_file"] == "~/do-perfil/.env"
    assert cfg.extras["meu_app"]["poll_minutes"] == 90


def test_perfil_quebrado_nao_impede_o_app_de_abrir(tmp_path, ambiente):
    (ambiente / "profile").mkdir(parents=True, exist_ok=True)
    (ambiente / "profile" / "profile.toml").write_text("[agenda\nisto = quebrado", encoding="utf-8")
    cfg = _cfg(tmp_path)
    assert cfg.extras == {}


def test_export_e_import_ida_e_volta(tmp_path, ambiente, monkeypatch):
    cfg = _cfg(tmp_path)
    cfg.extras = {"meu_app": {"enabled": True, "tabela": "notas", "tags": ["a", "b"]}}
    cfg.interface.user_name = "Ana"
    cfg.interface.personas = [{"key": "pesquisadora", "name": "Pesquisadora", "directive": "X"}]

    destino = profile_mod.exportar(cfg, tmp_path / "perfil.toml")
    dados = tomllib.loads(destino.read_text(encoding="utf-8"))
    assert dados["meu_app"]["tabela"] == "notas"
    assert dados["interface"]["user_name"] == "Ana"
    assert dados["interface"]["personas"][0]["key"] == "pesquisadora"

    # Importar em outra pasta: o conteudo volta igual e legivel.
    outra = tmp_path / "outra"
    monkeypatch.setenv(profile_mod.ENV_DIR, str(outra))
    alvo = profile_mod.importar(destino, None)
    assert alvo == outra / "profile.toml"
    reimportado = tomllib.loads(alvo.read_text(encoding="utf-8"))
    assert reimportado["meu_app"]["tags"] == ["a", "b"]


def test_importar_faz_backup_do_anterior(tmp_path, ambiente):
    pasta = ambiente / "profile"
    pasta.mkdir(parents=True, exist_ok=True)
    (pasta / "profile.toml").write_text("[antigo]\nx = 1\n", encoding="utf-8")
    novo = tmp_path / "novo.toml"
    novo.write_text("[novo]\ny = 2\n", encoding="utf-8")
    profile_mod.importar(novo, None)
    assert (pasta / "profile.toml.bak").is_file()
    assert "antigo" in (pasta / "profile.toml.bak").read_text(encoding="utf-8")


def test_personas_do_perfil_entram_no_app(tmp_path, ambiente):
    (ambiente / "profile").mkdir(parents=True, exist_ok=True)
    (ambiente / "profile" / "profile.toml").write_text(
        """
[interface]
personas = [
  { key = "pesquisadora", name = "Pesquisadora", summary = "pesquisa", directive = "Ajude." },
]
persona_aliases = [{ alias = "academica", key = "pesquisadora" }]
""",
        encoding="utf-8",
    )
    cfg = _cfg(tmp_path)
    assert set(modes.all_personas(cfg)) == {"assistente", "pesquisadora"}
    assert modes.resolve_mode("academica", cfg).key == "pesquisadora"
    assert modes.resolve_mode("qualquer", cfg).key == "assistente"


def test_resumo_do_perfil_para_o_painel(tmp_path, ambiente):
    (ambiente / "profile").mkdir(parents=True, exist_ok=True)
    (ambiente / "profile" / "profile.toml").write_text(
        "[meu_app]\nenabled = true\n", encoding="utf-8"
    )
    cfg = _cfg(tmp_path)
    resumo = profile_mod.resumo(cfg)
    assert resumo["dir"].endswith("profile")
    assert resumo["sections"] == ["meu_app"]
    assert resumo["exists"] is True
    assert resumo["package"] == ""
    assert resumo["enabled"] is True


def test_cli_profile_dir_e_export(tmp_path, ambiente):
    from gaia import cli_commands
    from gaia.interface.terminal import TerminalUI

    cfg = _cfg(tmp_path)
    cfg.extras = {"meu_app": {"enabled": True}}
    ui = TerminalUI(quiet=True)

    cli_commands._profile_command(cfg, ui, "dir", "", "", False)
    assert (ambiente / "profile").is_dir()

    cli_commands._profile_command(cfg, ui, "export", "", "", False)
    cfg_carregada = _cfg(tmp_path)
    assert cfg_carregada.extras["meu_app"]["enabled"] is True

    # As acoes nao levantam com o perfil ausente/presente.
    cli_commands._profile_command(cfg, ui, "show", "", "", False)
    cli_commands._profile_command(cfg, ui, "acao_estranha", "", "", False)


def test_parser_aceita_os_subcomandos():
    from gaia.cli_parser import build_parser

    parser = build_parser()
    for argv in (["profile"], ["profile", "show"], ["profile", "dir"], ["profile", "export"]):
        args = parser.parse_args(argv)
        assert args.command == "profile"
    args = parser.parse_args(["profile", "import", "arquivo.toml"])
    assert args.profile_action == "import" and args.origin == "arquivo.toml"
