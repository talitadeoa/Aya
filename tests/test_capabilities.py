"""O nucleo e generico: nenhuma capacidade pessoal sem perfil.

Este arquivo e o contrato do repo publico. Se um destes testes quebrar, alguma
coisa do perfil pessoal vazou para o nucleo — e o repo publico passaria a
carregar dado de alguem.
"""

from __future__ import annotations

import pytest

from gaia import capabilities
from gaia.agent.tools import build_tools
from gaia.agent.tools.base import Tool, ToolContext, ToolResult, schema
from gaia.capabilities import Capability
from gaia.config import Config
from gaia.controller import modes


@pytest.fixture
def sem_perfil(monkeypatch):
    """Desliga o perfil e volta ao estado de nucleo puro."""
    monkeypatch.setenv(capabilities.PROFILE_ENV, "")
    capabilities.clear()
    capabilities.reset_loaded()
    yield
    capabilities.clear()
    capabilities.reset_loaded()


def test_sem_perfil_o_registro_fica_vazio(sem_perfil):
    capabilities.ensure_loaded()
    assert capabilities.capabilities() == ()
    assert capabilities.personas() == ()
    assert capabilities.mixins() == ()
    assert capabilities.persona_aliases() == {}


def test_pacote_ausente_nao_e_erro(monkeypatch, sem_perfil):
    """O repo publico nao instala `gaia_personal`: o boot nao pode quebrar."""
    monkeypatch.setenv(capabilities.PROFILE_ENV, "perfil_que_nao_existe")
    capabilities.reset_loaded()
    capabilities.ensure_loaded()  # nao levanta
    assert capabilities.capabilities() == ()


def test_erro_do_perfil_nao_e_engolido(monkeypatch, sem_perfil, tmp_path):
    """Bug dentro do perfil sobe: rodar sem metade das capacidades e pior."""
    pacote = tmp_path / "perfil_quebrado"
    pacote.mkdir()
    (pacote / "__init__.py").write_text("import modulo_que_nao_existe\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv(capabilities.PROFILE_ENV, "perfil_quebrado")
    capabilities.reset_loaded()
    with pytest.raises(ModuleNotFoundError):
        capabilities.ensure_loaded()


def test_nucleo_tem_so_o_modo_assistente(sem_perfil):
    assert list(modes.all_personas()) == ["assistente"]
    assert modes.DEFAULT_MODE == "assistente"
    assert modes.get_persona("pesquisadora") is None


def test_perfil_acrescenta_persona_e_sinonimo(sem_perfil):
    class Pesquisadora:
        key = "pesquisadora"
        name = "Pesquisadora"
        summary = "pesquisa"
        directive = "Voce e a Pesquisadora."

    capabilities.register(
        Capability(
            id="perfil_teste",
            personas=(Pesquisadora(),),
            aliases={"academica": "pesquisadora"},
        )
    )
    assert set(modes.all_personas()) == {"assistente", "pesquisadora"}
    assert modes.get_persona("academica") is not None
    assert modes.get_persona("academica").key == "pesquisadora"


def test_config_load_carrega_o_perfil_uma_vez(monkeypatch, sem_perfil, tmp_path):
    """`Config.load()` e a porta: boot, serve, TUI e testes veem o mesmo."""
    pacote = tmp_path / "perfil_teste_cfg"
    pacote.mkdir()
    (pacote / "__init__.py").write_text(
        "from gaia.capabilities import Capability, register\n"
        "register(Capability(id='teste_cfg'))\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setenv(capabilities.PROFILE_ENV, "perfil_teste_cfg")
    capabilities.reset_loaded()
    Config.load(config_path=tmp_path / "config.toml", env={"GAIA_DATA_DIR": str(tmp_path)})
    assert capabilities.get("teste_cfg") is not None


def _ferramenta(nome: str = "do_perfil") -> Tool:
    return Tool(
        name=nome,
        description="ferramenta de teste",
        parameters=schema({}, []),
        handler=lambda arguments, ctx: ToolResult.success("ok"),
    )


def test_ferramentas_do_perfil_entram_no_agente(sem_perfil, tmp_path):
    capabilities.register(Capability(id="t", tools=lambda ctx: (_ferramenta(),)))
    ctx = ToolContext(directory=tmp_path)
    assert "do_perfil" in build_tools(ctx).names()


def test_ferramenta_do_perfil_quebrada_nao_derruba_o_nucleo(sem_perfil, tmp_path):
    def explode(ctx):
        raise RuntimeError("config faltando")

    capabilities.register(Capability(id="quebrada", tools=explode))
    ctx = ToolContext(directory=tmp_path)
    assert "read" in build_tools(ctx).names()  # as do nucleo continuam la
