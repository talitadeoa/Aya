"""Catalogo de skills do painel: nucleo + o que o perfil instalar.

O repo publico conhece so as capacidades do nucleo. As de um perfil (Agenda,
estudos, carteira, vagas, briefing com dados do dia) entram por
``Capability.skills`` e aparecem em ``describe_skills`` do mesmo jeito — o
painel nao muda.
"""

from __future__ import annotations

import pytest

from gaia import capabilities
from gaia.capabilities import Capability
from gaia.control.skills import (
    SKILLS,
    Skill,
    all_skills,
    clear_extra,
    describe_skills,
    find_skill,
    register,
    skill_status,
)


@pytest.fixture
def cfg(cfg):
    """Config isolada (conftest), com Telegram ligado e token presente."""
    cfg.telegram.enabled = True
    cfg.telegram.bot_token = "123:abc"
    return cfg


@pytest.fixture(autouse=True)
def sem_perfil(monkeypatch):
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    clear_extra()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    clear_extra()
    capabilities.reset_loaded()


SKILL_DE_TESTE = Skill(
    id="carreira",
    name="Pesquisa de vagas",
    description="busca vagas e entrega no Telegram",
    kind="routine",
    requires=("telegram.enabled",),
    module="pacote_pessoal/career.py",
    tags=("carreira", "notificacao"),
)


def test_registry_do_nucleo_nao_tem_skill_pessoal():
    ids = {skill.id for skill in SKILLS}
    assert ids == {
        "memory",
        "dream",
        "initiative",
        "audiobook",
        "automations",
        "planilhas",
        "tools",
    }


def test_ids_sao_unicos():
    ids = [skill.id for skill in all_skills()]
    assert len(ids) == len(set(ids))


def test_toda_skill_tem_descricao_e_modulo():
    for skill in all_skills():
        assert skill.description.strip()
        assert skill.name.strip()
        assert skill.kind in {"routine", "tool_group"}


def test_perfil_instala_skill_no_painel(cfg, store):
    register(SKILL_DE_TESTE)
    assert find_skill("carreira") is not None
    lista = {item["id"]: item for item in describe_skills(cfg, store)}
    assert lista["carreira"]["status"] == "active"


def test_skill_do_perfil_respeita_config_e_token(cfg, store):
    register(SKILL_DE_TESTE)
    cfg.telegram.enabled = False
    lista = {item["id"]: item for item in describe_skills(cfg, store)}
    assert lista["carreira"]["status"] == "disabled"

    cfg.telegram.enabled = True
    cfg.telegram.bot_token = ""
    lista = {item["id"]: item for item in describe_skills(cfg, store)}
    assert lista["carreira"]["status"] == "error"
    assert "telegram" in lista["carreira"]["reason"].lower()


def test_register_substitui_pelo_id(cfg):
    register(SKILL_DE_TESTE)
    novo = Skill(id="carreira", name="Vagas v2", description="d", kind="routine")
    register(novo)
    assert [s.name for s in all_skills() if s.id == "carreira"] == ["Vagas v2"]


def test_tool_group_tambem_respeita_config(cfg, store):
    cfg.agent.tools = False
    lista = {item["id"]: item for item in describe_skills(cfg, store)}
    assert lista["tools"]["status"] == "disabled"


def test_ultima_execucao_aparece(cfg, store):
    register(SKILL_DE_TESTE)
    antes = {item["id"]: item for item in describe_skills(cfg, store)}
    assert antes["carreira"]["last_run"] is None

    run = store.begin_run(kind="carreira", automation="carreira:semanal")
    store.finish_run(run, status="completed", detail="3 itens")

    depois = {item["id"]: item for item in describe_skills(cfg, store)}
    assert depois["carreira"]["last_run"]["status"] == "completed"
    assert depois["carreira"]["last_run"]["detail"] == "3 itens"


def test_tool_group_nao_busca_ultima_execucao(cfg, store):
    store.begin_run(kind="tools")
    lista = {item["id"]: item for item in describe_skills(cfg, store)}
    assert lista["tools"]["last_run"] is None


def test_find_skill():
    register(SKILL_DE_TESTE)
    assert find_skill("carreira") is not None
    assert find_skill("nao-existe") is None


def test_skill_status_isolado(cfg):
    skill = find_skill("memory")
    assert skill is not None
    status, motivo = skill_status(cfg, skill)
    assert status == "active"
    assert motivo == ""


def test_capability_skills_do_perfil_entram_so_no_boot(cfg, store):
    """Sem passar por ``ensure_loaded``, nada do perfil aparece no painel."""
    capabilities.register(Capability(id="p", skills=(SKILL_DE_TESTE,)))
    assert find_skill("carreira") is None
    capabilities._install_skills()  # o boot chama isto; o teste, aqui
    assert find_skill("carreira") is not None
