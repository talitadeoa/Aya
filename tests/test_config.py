from __future__ import annotations

import os
import tomllib

import pytest

from aya.config import (
    Config,
    ServeConfig,
    model_env_override,
    save_agent_model,
    write_default_config,
)


@pytest.fixture
def sem_perfil(monkeypatch):
    """Roda estes casos como o **repo publico**: sem o pacote do perfil.

    Com `aya_personal` instalado, `Config.load` publica os defaults das secoes
    de dominio em `extras` (o nucleo nao carrega schema nenhum, entao sem eles
    a rotina pareceria desligada). O nucleo generico e provado com a variavel
    vazia: `extras` fica vazio e o app nao inventa secao de ninguem.
    """
    from aya import capabilities

    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()


def test_defaults(isolated_env):
    cfg = Config.load(
        config_path=isolated_env / "missing.toml", env={"AYA_DATA_DIR": str(isolated_env / "data")}
    )
    assert cfg.agent.provider == "commandcode"
    assert cfg.agent.model == "deepseek/deepseek-v4.1-flash"
    assert cfg.agent.model_slug() == "commandcode/deepseek/deepseek-v4.1-flash"
    assert cfg.stt.language == "pt"
    assert cfg.stt.confirm_transcript is False
    assert cfg.audio.continuous is True
    assert cfg.audio.silence_ms == 5000
    assert cfg.audio.max_seconds == 0.0
    assert cfg.stt.partial_transcription is True
    assert cfg.tts.provider == "edge"
    assert cfg.secondbrain.confirm_create is False
    assert cfg.secondbrain.require_confirmation is True
    assert cfg.interface.concise is True
    assert cfg.interface.echo_language == "zh"
    assert cfg.proactive.enabled is True
    assert cfg.proactive.quiet_hours == "23:00-08:00"
    assert cfg.secondbrain.path.endswith("SecondBrain")
    assert cfg.preferences_path().name == "preferences.md"
    assert cfg.preferences_path().parent == cfg.second_brain_path()
    assert cfg.resolved_data_dir() == (isolated_env / "data").resolve()


def test_idioma_do_eco_vem_do_ambiente_e_do_toml(isolated_env):
    """`echo_language` aceita zh/en/fr; qualquer outra coisa e erro de config."""
    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={"AYA_ECHO_LANGUAGE": "EN", "AYA_DATA_DIR": str(isolated_env / "data")},
    )
    assert cfg.interface.echo_language == "en"

    config_path = isolated_env / "config.toml"
    config_path.write_text('[interface]\necho_language = "fr"\n', encoding="utf-8")
    cfg = Config.load(
        config_path=config_path, env={"AYA_DATA_DIR": str(isolated_env / "data")}
    )
    assert cfg.interface.echo_language == "fr"

    with pytest.raises(ValueError):
        Config.load(
            config_path=isolated_env / "missing.toml",
            env={"AYA_ECHO_LANGUAGE": "de", "AYA_DATA_DIR": str(isolated_env / "data")},
        )


def test_toml_and_env_precedence(isolated_env):
    config_path = isolated_env / "config.toml"
    config_path.write_text(
        """
[agent]
provider = "openai"
model = "gpt-x"
api_key = "segredo"

[tts]
provider = "say"
""",
        encoding="utf-8",
    )
    env = {
        "AYA_AGENT_MODEL": "gpt-y",
        "AYA_TTS_PROVIDER": "edge",
        "AYA_SECOND_BRAIN_PATH": str(isolated_env / "sb"),
        "AYA_SB_AUTO_CONTEXT": "false",
        "AYA_DATA_DIR": str(isolated_env / "data2"),
    }
    cfg = Config.load(config_path=config_path, env=env)
    assert cfg.agent.provider == "openai"
    assert cfg.agent.model == "gpt-y"
    assert cfg.tts.provider == "edge"
    assert cfg.secondbrain.path == str(isolated_env / "sb")
    assert cfg.secondbrain.auto_context is False
    assert cfg.public_dict()["agent"]["api_key"] == "***"


def test_config_antiga_migra_para_agent(isolated_env):
    config_path = isolated_env / "legacy.toml"
    config_path.write_text(
        """
[opencode]
model = "deepseek/deepseek-flash"
auto_approve = true
directory = "/tmp/proj"
""",
        encoding="utf-8",
    )
    cfg = Config.load(config_path=config_path, env={"AYA_DATA_DIR": str(isolated_env / "data")})
    assert cfg.agent.provider == "commandcode"
    assert cfg.agent.model == "deepseek/deepseek-v4.1-flash"
    assert cfg.agent.auto_approve is True
    assert cfg.agent.directory == "/tmp/proj"


def test_chave_do_ambiente_chega_ao_agente(isolated_env):
    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={
            "AYA_DATA_DIR": str(isolated_env / "data"),
            "AYA_AGENT_PROVIDER": "deepseek",
            "DEEPSEEK_API_KEY": "sk-teste",
        },
    )
    assert cfg.agent.api_key == "sk-teste"
    assert cfg.public_dict()["agent"]["api_key"] == "***"


def test_env_types_are_inferred_from_model(isolated_env):
    env = {
        "AYA_UI": "terminal",  # string, antes era tratado como bool
        "AYA_UI_DASHBOARD_COLLAPSED": "false",
        "AYA_TELEGRAM_AUTO_APPROVE": "true",
        "AYA_AUDIO_SILENCE_MS": "1500",
        "AYA_AUDIO_VAD_THRESHOLD": "0.7",
        "AYA_SB_AUTO_CONTEXT": "yes",
        "AYA_FAST": "off",
        "AYA_UI_MARKDOWN": "false",
        "AYA_DATA_DIR": str(isolated_env / "data"),
    }
    cfg = Config.load(config_path=isolated_env / "missing.toml", env=env)
    assert cfg.interface.ui == "terminal"
    assert cfg.interface.dashboard_collapsed is False
    assert cfg.telegram.auto_approve is True
    assert cfg.audio.silence_ms == 1500
    assert cfg.audio.vad_threshold == 0.7
    assert cfg.secondbrain.auto_context is True
    assert cfg.interface.fast is False
    assert cfg.interface.markdown_render is False


def test_dotenv_fica_visivel_para_subprocessos(tmp_path, monkeypatch):
    dotenv = tmp_path / ".env"
    dotenv.write_text(
        "AYA_TELEGRAM_BOT_TOKEN=abc123\nAYA_TELEGRAM_ENABLED=true\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("AYA_DOTENV", str(dotenv))
    monkeypatch.setenv("AYA_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("AYA_TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("AYA_TELEGRAM_ENABLED", raising=False)
    try:
        cfg = Config.load(config_path=tmp_path / "missing.toml")
        assert cfg.telegram.bot_token == "abc123"
        assert os.environ["AYA_TELEGRAM_BOT_TOKEN"] == "abc123"
        assert os.environ["AYA_TELEGRAM_ENABLED"] == "true"
    finally:
        os.environ.pop("AYA_TELEGRAM_BOT_TOKEN", None)
        os.environ.pop("AYA_TELEGRAM_ENABLED", None)


def test_write_default_config(tmp_path):
    target = tmp_path / "cfg" / "config.toml"
    written = write_default_config(target)
    assert written == target
    text = written.read_text(encoding="utf-8")
    assert "[agent]" in text
    assert "deepseek-v4.1-flash" in text

    written.write_text("# alterado\n", encoding="utf-8")
    write_default_config(target)
    assert written.read_text(encoding="utf-8") == "# alterado\n"
    write_default_config(target, force=True)
    assert "deepseek-v4.1-flash" in written.read_text(encoding="utf-8")


def test_save_agent_model_preserva_comentarios_e_faz_backup(tmp_path):
    target = tmp_path / "config.toml"
    original = (
        "# topo\n"
        "[agent]\n"
        "# provedor em uso\n"
        'provider = "custom"  # comentario\n'
        'model = "antigo"\n'
        'api_key = "segredo"\n'
        'base_url = ""\n\n'
        "[tts]\n"
        'provider = "edge"\n'
    )
    target.write_text(original, encoding="utf-8")

    saved = save_agent_model("openai", "gpt-x", target)

    text = saved.read_text(encoding="utf-8")
    assert "# topo" in text
    assert "# provedor em uso" in text
    assert 'provider = "openai" # comentario' in text
    assert 'model = "gpt-x"' in text
    # nada alem das duas chaves muda: nem segredo, nem outras secoes.
    assert 'api_key = "segredo"' in text
    assert '[tts]\nprovider = "edge"' in text
    backup = target.with_name("config.toml.bak")
    assert backup.read_text(encoding="utf-8") == original

    cfg = Config.load(config_path=target, env={"AYA_DATA_DIR": str(tmp_path / "data")})
    assert cfg.agent.provider == "openai"
    assert cfg.agent.model_slug() == "openai/gpt-x"


def test_save_agent_model_adiciona_secao_quando_falta(tmp_path):
    target = tmp_path / "config.toml"
    target.write_text('[tts]\nprovider = "say"\n', encoding="utf-8")

    save_agent_model("deepseek", "deepseek-flash", target)

    text = target.read_text(encoding="utf-8")
    assert "[agent]" in text
    # a seção nova fica depois da existente, sem quebrar o TOML
    data = tomllib.loads(text)
    assert data["agent"] == {"provider": "deepseek", "model": "deepseek-flash"}
    assert data["tts"]["provider"] == "say"

    cfg = Config.load(config_path=target, env={"AYA_DATA_DIR": str(tmp_path / "data")})
    # Ao carregar, o par antigo (API direta) migra para a Command Code.
    assert cfg.agent.model_slug() == "commandcode/deepseek/deepseek-v4.1-flash"


def test_save_agent_model_exige_provider_e_model(tmp_path):
    with pytest.raises(ValueError, match="obrigatórios"):
        save_agent_model("", "x", tmp_path / "config.toml")
    with pytest.raises(ValueError, match="obrigatórios"):
        save_agent_model("openai", "  ", tmp_path / "config.toml")


def test_model_env_override_lista_apenas_variaveis_preenchidas():
    assert model_env_override({}) == []
    assert model_env_override({"AYA_AGENT_MODEL": "  "}) == []
    assert model_env_override({"AYA_AGENT_MODEL": "gpt-x"}) == ["AYA_AGENT_MODEL"]
    assert model_env_override(
        {"AYA_AGENT_PROVIDER": "openai", "AYA_AGENT_MODEL": "gpt-x"}
    ) == ["AYA_AGENT_PROVIDER", "AYA_AGENT_MODEL"]


def test_public_dict_redige_o_token_do_serve():
    cfg = Config()
    cfg.serve.token = "segredo-do-serve"
    cfg.agent.api_key = "chave-do-modelo"
    data = cfg.public_dict()
    assert data["serve"]["token"] == "***"
    assert data["agent"]["api_key"] == "***"


def test_serve_defaults_sao_loopback_e_sem_token():
    cfg = Config()
    assert cfg.serve.enabled is False
    assert cfg.serve.host == "127.0.0.1"
    assert cfg.serve.port == 8787
    assert cfg.serve.token == ""
    assert cfg.serve.telegram is True
    assert cfg.serve.voice_source == "browser"


def test_fonte_do_audio_do_modo_voz():
    """`voice_source` decide quem grava: o navegador (padrao) ou o motor."""
    assert ServeConfig().voice_source == "browser"
    assert ServeConfig(voice_source="server").voice_source == "server"
    assert ServeConfig(voice_source="SERVER").voice_source == "server"
    with pytest.raises(ValueError):
        ServeConfig(voice_source="microfone-do-vizinho")

    cfg = Config.load(env={"AYA_SERVE_VOICE_SOURCE": "server"})
    assert cfg.serve.voice_source == "server"


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", ""])
def test_serve_loopback_nunca_exige_token(host):
    assert ServeConfig(host=host).remote_bind_without_token() is False


def test_serve_recusa_escuta_na_rede_sem_token():
    assert ServeConfig(host="203.0.113.10").remote_bind_without_token() is True
    assert (
        ServeConfig(host="203.0.113.10", allow_remote=True).remote_bind_without_token()
        is True
    )
    assert (
        ServeConfig(
            host="203.0.113.10", allow_remote=True, token="segredo"
        ).remote_bind_without_token()
        is False
    )


def test_serve_vem_do_ambiente():
    cfg = Config.load(
        env={
            "AYA_SERVE_HOST": "203.0.113.10",
            "AYA_SERVE_PORT": "9000",
            "AYA_SERVE_TOKEN": "abc",
            "AYA_SERVE_ALLOW_REMOTE": "true",
            "AYA_SERVE_INSTANCE_ID": "mini",
        }
    )
    assert cfg.serve.host == "203.0.113.10"
    assert cfg.serve.port == 9000
    assert cfg.serve.token == "abc"
    assert cfg.serve.allow_remote is True
    assert cfg.serve.instance_id == "mini"


def test_template_padrao_traz_a_secao_serve(tmp_path):
    target = tmp_path / "config.toml"
    write_default_config(target)
    cfg = Config.load(config_path=target, env={"AYA_DATA_DIR": str(tmp_path)})
    assert cfg.serve.host == "127.0.0.1"
    assert cfg.serve.port == 8787
    assert cfg.serve.voice_source == "browser"
    assert "enabled = false" in target.read_text(encoding="utf-8")


def test_padrao_e_a_commandcode(isolated_env):
    cfg = Config.load(
        config_path=isolated_env / "missing.toml", env={"AYA_DATA_DIR": str(isolated_env / "data")}
    )
    assert cfg.agent.provider == "commandcode"
    assert cfg.agent.model == "deepseek/deepseek-v4.1-flash"
    assert cfg.agent.fast_model == "deepseek/deepseek-v4.1-flash-fast"
    assert cfg.agent.model_slug() == "commandcode/deepseek/deepseek-v4.1-flash"


def test_chave_de_outro_provedor_nao_vai_para_o_agente(isolated_env):
    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={
            "AYA_DATA_DIR": str(isolated_env / "data"),
            "AYA_AGENT_PROVIDER": "commandcode",
            "DEEPSEEK_API_KEY": "sk-da-deepseek",
        },
    )
    # Mandar a chave da DeepSeek no header da Command Code dava 401.
    assert cfg.agent.api_key == ""


def test_chave_do_provedor_configurado_chega_ao_agente(isolated_env):
    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={
            "AYA_DATA_DIR": str(isolated_env / "data"),
            "AYA_AGENT_PROVIDER": "commandcode",
            "COMMAND_CODE_API_KEY": "sk-da-commandcode",
            "DEEPSEEK_API_KEY": "sk-da-deepseek",
        },
    )
    assert cfg.agent.api_key == "sk-da-commandcode"


def test_escolha_da_deepseek_direta_sobrevive_ao_reload(isolated_env):
    """`/modelo ds` grava provider=deepseek; a migracao nao pode desfazer."""
    config_path = isolated_env / "config.toml"
    save_agent_model("deepseek", "deepseek-flash", config_path, fast_model="deepseek-flash")

    cfg = Config.load(
        config_path=config_path, env={"AYA_DATA_DIR": str(isolated_env / "data")}
    )

    assert cfg.agent.provider == "deepseek"
    assert cfg.agent.model == "deepseek-flash"


def test_migracao_de_config_antiga_acontece_uma_vez(isolated_env):
    config_path = isolated_env / "config.toml"
    config_path.write_text('[agent]\nprovider = "deepseek"\nmodel = "deepseek-flash"\n')

    primeira = Config.load(
        config_path=config_path, env={"AYA_DATA_DIR": str(isolated_env / "data")}
    )
    assert primeira.agent.provider == "commandcode"

    # Depois de escolher a direta, a config volta a valer como escrita.
    save_agent_model("deepseek", "deepseek-flash", config_path, fast_model="deepseek-flash")
    segunda = Config.load(
        config_path=config_path, env={"AYA_DATA_DIR": str(isolated_env / "data")}
    )
    assert segunda.agent.provider == "deepseek"


def test_config_legada_aponta_para_a_commandcode(isolated_env):
    config_path = isolated_env / "legacy.toml"
    config_path.write_text(
        '[agent]\nmodel = "deepseek/deepseek-flash"\n',
        encoding="utf-8",
    )
    cfg = Config.load(
        config_path=config_path, env={"AYA_DATA_DIR": str(isolated_env / "data")}
    )
    assert cfg.agent.provider == "commandcode"
    assert cfg.agent.model == "deepseek/deepseek-v4.1-flash"


def test_save_agent_model_grava_o_modelo_rapido(tmp_path):
    target = tmp_path / "config.toml"
    target.write_text(
        '[agent]\nprovider = "commandcode"\nmodel = "m"\nfast_model = "f"\n',
        encoding="utf-8",
    )

    saved = save_agent_model("deepseek", "deepseek-flash", target, fast_model="deepseek-flash")

    text = saved.read_text(encoding="utf-8")
    assert 'provider = "deepseek"' in text
    assert 'model = "deepseek-flash"' in text
    assert 'fast_model = "deepseek-flash"' in text


# ------------------------------------------------- privacidade do repo publico
def test_perfil_de_vagas_nasce_vazio_e_vem_do_toml(isolated_env):
    """O repo publico nao carrega cargos/cidade/piso de ninguem.

    Desde o Passo B `[career]` e secao do perfil: chega crua em
    `Config.extras` e quem valida e o schema que o perfil publica.
    """
    from tests.agenda_de_teste import career_config

    vazia = Config.load(
        config_path=isolated_env / "missing.toml",
        env={"AYA_DATA_DIR": str(isolated_env / "data")},
    )
    # O default vem do modelo do perfil (o nucleo nao carrega schema).
    perfil = career_config(vazia).profile or {}
    assert perfil.get("titles_primary") == []
    assert perfil.get("cities") == []
    assert perfil.get("salary_floor") == 0.0
    assert perfil.get("known_companies") == []

    toml = isolated_env / "perfil.toml"
    toml.write_text(
        "\n".join(
            [
                "[career.profile]",
                'titles_primary = ["analista de suporte"]',
                'cities = ["Recife"]',
                "salary_floor = 2500.0",
                "salary_good = 4000.0",
                'known_companies = ["acme"]',
            ]
        ),
        encoding="utf-8",
    )
    cfg = Config.load(config_path=toml, env={"AYA_DATA_DIR": str(isolated_env / "data")})
    perfil = career_config(cfg).profile or {}
    assert perfil.get("titles_primary") == ["analista de suporte"]
    assert perfil.get("cities") == ["Recife"]
    assert perfil.get("salary_floor") == 2500.0
    assert perfil.get("known_companies") == ["acme"]


def test_nome_de_quem_usa_vem_do_ambiente(isolated_env):
    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={
            "AYA_DATA_DIR": str(isolated_env / "data"),
            "AYA_UI_USER_NAME": "Ana",
        },
    )
    assert cfg.interface.user_name == "Ana"


def test_defaults_genericos_de_estudos_backlog_e_agenda(isolated_env, sem_perfil):
    from tests.agenda_de_teste import agenda_config, backlog_config, estudos_config

    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={"AYA_DATA_DIR": str(isolated_env / "data")},
    )
    # Sem perfil o nucleo nao carrega schema de dominio nenhum: `extras` vazio
    # e o leitor cai no default do modelo do perfil (que nao esta instalado).
    assert cfg.extras == {}
    # Nada de caminho de projeto pessoal nem de dono do GitHub no default.
    assert agenda_config(cfg).env_file == ""
    assert estudos_config(cfg).env_file == ""
    assert estudos_config(cfg).study_days == []  # vazio = todos os dias
    assert backlog_config(cfg).repos == {}
    assert backlog_config(cfg).fontes == []
    assert backlog_config(cfg).repo_for("aya") == ""


def test_template_publico_nao_traz_dado_pessoal(tmp_path):
    texto = write_default_config(tmp_path / "config.toml").read_text(encoding="utf-8")
    # Nenhum caminho de casa absoluto nem pasta de projeto pessoal.
    assert "/Users/" not in texto and "/home/" not in texto
    assert "\n[backlog.repos]" not in texto        # exemplo fica comentado
    assert "\n[career.profile]" not in texto
    assert "~/agenda-git" not in texto
    assert "~/abin-suite" not in texto
    # Nome nasce vazio.
    assert 'user_name = ""' in texto
    # As secoes do perfil (agenda, estudos, backlog, career, briefing, x,
    # focus) NAO ficam no molde do nucleo: quem as declara e o perfil.
    for secao in ("agenda", "estudos", "backlog", "career", "briefing", "focus"):
        assert f"\n[{secao}]" not in texto
    # O bloco do perfil esta documentado, comentado.
    assert "# [profile]" in texto
    assert "profile.toml" in texto


def test_doctor_avisa_quando_falta_perfil_sem_inventar(isolated_env, sem_perfil):
    """`aya doctor` aponta o que esta vazio; nunca preenche no lugar da pessoa."""
    from aya.cli_commands import _doctor_privacidade
    from aya.interface.terminal import TerminalUI

    cfg = Config.load(
        config_path=isolated_env / "missing.toml",
        env={"AYA_DATA_DIR": str(isolated_env / "data")},
    )
    dicas: list[str] = []
    ui = TerminalUI(quiet=True)
    ui.hint = dicas.append  # type: ignore[method-assign]

    _doctor_privacidade(cfg, ui)

    # Sem perfil nao ha secao de dominio: o doctor so avisa do que existe.
    texto = " ".join(dicas)
    assert "interface.user_name" in texto
    assert "career.profile" not in texto
    assert "agenda.env_file" not in texto
    assert "backlog.repos" not in texto
    # O aviso nao mexe na config: nada e inferido do ambiente.
    assert cfg.extras == {}


def test_doctor_avisa_das_secoes_do_perfil_quando_elas_existem(isolated_env):
    """Com o perfil instalado, a secao vazia continua gerando o aviso."""
    from aya.cli_commands import _doctor_privacidade
    from aya.interface.terminal import TerminalUI

    toml = isolated_env / "config.toml"
    toml.write_text(
        "\n".join(
            [
                "[career]",
                "enabled = true",
                "[agenda]",
                "enabled = true",
                "[estudos]",
                "enabled = true",
                "[backlog]",
                "enabled = true",
            ]
        ),
        encoding="utf-8",
    )
    cfg = Config.load(config_path=toml, env={"AYA_DATA_DIR": str(isolated_env / "data")})
    dicas: list[str] = []
    ui = TerminalUI(quiet=True)
    ui.hint = dicas.append  # type: ignore[method-assign]

    _doctor_privacidade(cfg, ui)

    texto = " ".join(dicas)
    assert "career.profile" in texto
    assert "agenda.env_file" in texto
    assert "estudos.env_file" in texto
    assert "backlog.repos" in texto


def test_thinking_do_env_e_do_toml(isolated_env):
    """`agent.thinking` aceita TOML, .env e valor invalido (cai no padrao)."""
    from aya.config import normalizar_thinking

    config_path = isolated_env / "config.toml"
    config_path.write_text('[agent]\nthinking = "alto"\n', encoding="utf-8")
    cfg = Config.load(
        config_path=config_path,
        env={"AYA_DATA_DIR": str(isolated_env / "data")},
    )
    assert cfg.agent.thinking == "alto"

    do_env = Config.load(
        config_path=config_path,
        env={
            "AYA_DATA_DIR": str(isolated_env / "data"),
            "AYA_AGENT_THINKING": "leve",
        },
    )
    # O ambiente vence o TOML (regra geral da config).
    assert do_env.agent.thinking == "leve"

    # Valor desconhecido nao vira erro de boot: o helper cai no padrao.
    assert normalizar_thinking("maximo") == ""
    assert normalizar_thinking(None) == ""
    assert normalizar_thinking("ALTO") == "alto"


def test_save_agent_thinking_preserva_comentarios(tmp_path):
    from aya.config import save_agent_thinking

    alvo = tmp_path / "config.toml"
    alvo.write_text(
        '[agent]\n# comentario do provedor\nprovider = "deepseek"\n\n[serve]\nport = 8787\n',
        encoding="utf-8",
    )
    save_agent_thinking("medio", alvo)
    texto = alvo.read_text(encoding="utf-8")
    assert '# comentario do provedor' in texto
    assert 'provider = "deepseek"' in texto
    assert 'thinking = "medio"' in texto
    assert "[serve]" in texto
    # Segunda gravacao e idempotente (nao duplica a chave).
    save_agent_thinking("", alvo)
    assert alvo.read_text(encoding="utf-8").count("thinking =") == 1
    assert 'thinking = ""' in alvo.read_text(encoding="utf-8")


# --------------------------------------------- migracao dos nomes antigos --


def test_db_path_migra_gaia_db_quando_o_destino_esta_vazio(tmp_path):
    """`aya.db` de 0 byte nao pode travar a migracao de `gaia.db`.

    Foi o que aconteceu no rename: uma execucao anterior criou o destino vazio
    e o banco real ficou no nome antigo (`~/.local/share/gaia/gaia.db`).
    """
    (tmp_path / "aya.db").write_bytes(b"")
    (tmp_path / "gaia.db").write_bytes(b"conversas-de-verdade")
    cfg = Config.load(env={"AYA_DATA_DIR": str(tmp_path)})
    caminho = cfg.db_path()
    assert caminho.name == "aya.db"
    assert caminho.read_bytes() == b"conversas-de-verdade"


def test_db_path_nao_sobrescreve_banco_com_dados(tmp_path):
    """Destino com conteudo vence o legado: nunca sobrescreve dados."""
    (tmp_path / "aya.db").write_bytes(b"banco-novo")
    (tmp_path / "gaia.db").write_bytes(b"banco-velho")
    cfg = Config.load(env={"AYA_DATA_DIR": str(tmp_path)})
    assert cfg.db_path().read_bytes() == b"banco-novo"


def test_db_path_migra_zaya_db(tmp_path):
    """O nome mais antigo (`zaya`) continua migrando."""
    (tmp_path / "zaya.db").write_bytes(b"zaya")
    cfg = Config.load(env={"AYA_DATA_DIR": str(tmp_path)})
    assert cfg.db_path().read_bytes() == b"zaya"


def test_config_e_dados_do_gaia_migram_para_o_aya(tmp_path, monkeypatch):
    """`~/.config/gaia` e `~/.local/share/gaia` viram `aya` quando nao existe."""
    from aya.config import env as env_mod

    home = tmp_path / "home"
    (home / ".config" / "gaia").mkdir(parents=True)
    (home / ".config" / "gaia" / "config.toml").write_text(
        'GAIA_SERVE_PORT = "9999"\n', encoding="utf-8"
    )
    (home / ".local" / "share" / "gaia").mkdir(parents=True)
    (home / ".local" / "share" / "gaia" / "gaia.db").write_bytes(b"dados")
    monkeypatch.setattr(env_mod.Path, "home", staticmethod(lambda: home))

    env_mod._migrate_legacy_locations()

    assert (home / ".config" / "aya" / "config.toml").is_file()
    assert (home / ".local" / "share" / "aya" / "gaia.db").read_bytes() == b"dados"
    # A variavel antiga vira a nova dentro do config copiado.
    assert "AYA_SERVE_PORT" in (home / ".config" / "aya" / "config.toml").read_text(
        encoding="utf-8"
    )


def test_alias_de_ambiente_espelha_zaya_e_gaia():
    from aya.config.env import _alias_legacy_env

    env = {"ZAYA_TELEGRAM_TOKEN": "a", "GAIA_SERVE_PORT": "8787", "AYA_OUTRO": "x"}
    _alias_legacy_env(env)
    assert env["AYA_TELEGRAM_TOKEN"] == "a"
    assert env["AYA_SERVE_PORT"] == "8787"
    assert env["AYA_OUTRO"] == "x"
