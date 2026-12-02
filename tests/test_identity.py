"""Nome de quem usa a Gaia: `interface.user_name` decide, o repo nao chuta."""

from __future__ import annotations

from gaia.config import Config, InterfaceConfig
from gaia.identity import AGENT_NAME, DEFAULT_USER_NAME, speaker_label, user_name


def test_sem_nome_configurado_o_rotulo_e_neutro():
    assert user_name(InterfaceConfig()) == DEFAULT_USER_NAME == "você"
    assert speaker_label("user", InterfaceConfig()) == "você"
    assert speaker_label("assistant", InterfaceConfig()) == AGENT_NAME == "Gaia"


def test_nome_do_toml_chega_ao_rotulo():
    cfg = Config()
    cfg.interface.user_name = "  Ana  "
    assert user_name(cfg) == "Ana"
    assert speaker_label("user", cfg) == "Ana"


def test_helper_aceita_a_subconfig_e_o_config_inteiro():
    interface = InterfaceConfig(user_name="Bia")
    assert user_name(interface) == "Bia"
    assert user_name(Config(interface=interface)) == "Bia"


def test_nome_em_branco_nao_vira_espaco():
    assert user_name(InterfaceConfig(user_name="   ")) == DEFAULT_USER_NAME
