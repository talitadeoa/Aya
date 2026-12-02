"""Modos: o nucleo tem so `assistente`; o resto vem do perfil.

O contrato do repo publico e este arquivo: sem perfil, existe **um** modo,
generico. Personas de um perfil (academica, profissional, investidora...) sao
testadas aqui com um perfil de mentira registrado na hora — nunca importando o
pacote pessoal.
"""

from __future__ import annotations

import pytest

from gaia import capabilities
from gaia.capabilities import Capability
from gaia.controller.modes import (
    DEFAULT_MODE,
    Persona,
    all_personas,
    get_persona,
    normalize_mode_key,
    parse_mode_switch,
    persona_block,
    resolve_mode,
)


@pytest.fixture(autouse=True)
def sem_perfil(monkeypatch):
    """Cada teste comeca no nucleo puro: nenhuma persona emprestada."""
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()


PERFIL_DE_TESTE = Capability(
    id="perfil_de_teste",
    personas=(
        Persona(
            key="pesquisadora",
            name="Pesquisadora",
            summary="pesquisa e escrita",
            directive="Voce e a Pesquisadora.",
        ),
        Persona(
            key="investidora",
            name="Investidora",
            summary="mercado e orcamento",
            directive="Voce e a Investidora.",
        ),
    ),
    aliases={
        "pesquisador": "pesquisadora",
        "academica": "pesquisadora",
        "investidor": "investidora",
    },
)


def test_nucleo_tem_so_assistente():
    assert set(all_personas()) == {"assistente"}
    assert DEFAULT_MODE == "assistente"


def test_perfil_acrescenta_personas():
    capabilities.register(PERFIL_DE_TESTE)
    assert set(all_personas()) == {"assistente", "pesquisadora", "investidora"}


def test_resolve_por_chave_acentos_e_sinonimo_do_perfil():
    capabilities.register(PERFIL_DE_TESTE)
    assert get_persona("pesquisadora").key == "pesquisadora"
    assert get_persona("PESQUISADORA").key == "pesquisadora"
    assert get_persona("acadêmica").key == "pesquisadora"
    assert normalize_mode_key("Investidora") == "investidora"


def test_desconhecido_cai_no_padrao():
    assert resolve_mode("inexistente").key == "assistente"
    assert resolve_mode(None).key == "assistente"


def test_persona_block_menciona_modo_e_idioma():
    bloco = persona_block(resolve_mode("assistente"), user_name="Ana")
    assert "Assistente" in bloco
    assert "Ana" in bloco
    assert "português do Brasil" in bloco


def test_bloco_nao_carrega_persona_nao_instalada():
    bloco = persona_block(resolve_mode("pesquisadora"))
    assert "Pesquisadora" not in bloco


def test_parse_mode_switch_so_reconhece_modo_instalado():
    assert parse_mode_switch("muda para o modo pesquisadora") is None
    capabilities.register(PERFIL_DE_TESTE)
    assert parse_mode_switch("muda para o modo pesquisadora") == "pesquisadora"
    assert parse_mode_switch("modo investidora") == "investidora"
    assert parse_mode_switch("bom dia") is None
