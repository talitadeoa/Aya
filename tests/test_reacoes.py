"""Ferramenta `reagir`: o canal reage a mensagem, o nucleo so repassa."""

from __future__ import annotations

from pathlib import Path

import pytest

from aya.agent.tools import ToolContext, build_tools
from aya.agent.tools.reacoes import reagir


def _ctx(tmp_path, callback=None) -> ToolContext:
    return ToolContext(tmp_path, reaction_watch=callback)


def test_ferramenta_so_existe_com_canal_que_reage(tmp_path):
    sem = build_tools(ToolContext(tmp_path))
    assert "reagir" not in sem.names()
    com = build_tools(_ctx(tmp_path, lambda emoji: None))
    ferramenta = com.get("reagir")
    assert ferramenta is not None
    # Reagir nao altera arquivo, config nem historico: nao pede confirmacao.
    assert ferramenta.requires_approval is False


def test_reagir_entrega_o_emoji_ao_canal(tmp_path):
    recebidos: list[str] = []
    resultado = reagir({"emoji": "🎉"}, _ctx(tmp_path, recebidos.append))
    assert resultado.ok
    assert "🎉" in resultado.content
    assert recebidos == ["🎉"]


def test_reagir_sem_canal_falha(tmp_path):
    resultado = reagir({"emoji": "🔥"}, _ctx(tmp_path))
    assert resultado.ok is False
    assert "canal" in resultado.content


def test_reagir_sem_emoji_falha(tmp_path):
    resultado = reagir({}, _ctx(tmp_path, lambda emoji: None))
    assert resultado.ok is False
    assert "emoji vazio" in resultado.content


def test_reagir_com_varios_emojis_falha(tmp_path):
    """A reacao e UM emoji, como num app de mensagens."""
    recebidos: list[str] = []
    resultado = reagir({"emoji": "🔥" * 10}, _ctx(tmp_path, recebidos.append))
    assert resultado.ok is False
    assert "mais de um emoji" in resultado.content
    assert recebidos == []


@pytest.mark.parametrize("emoji", ["😄", "❤️", "👨‍💻", "🤷‍♀️", "❤️‍🔥", "👍🏽", "🇧🇷"])
def test_reagir_aceita_um_emoji_composto(tmp_path, emoji):
    """ZWJ, seletor, tom de pele e bandeira sao UM emoji, nao varios."""
    recebidos: list[str] = []
    resultado = reagir({"emoji": emoji}, _ctx(tmp_path, recebidos.append))
    assert resultado.ok is True, resultado.content
    assert recebidos == [emoji]


def test_reagir_recusa_texto(tmp_path):
    recebidos: list[str] = []
    resultado = reagir({"emoji": "kkkk"}, _ctx(tmp_path, recebidos.append))
    assert resultado.ok is False
    assert recebidos == []


def test_erro_do_canal_vira_falha_da_ferramenta(tmp_path):
    def explode(_emoji: str) -> None:
        raise RuntimeError("sem permissao")

    resultado = reagir({"emoji": "🔥"}, _ctx(tmp_path, explode))
    assert resultado.ok is False
    assert "sem permissao" in resultado.content


def test_agent_client_liga_a_ferramenta_ao_canal(tmp_path):
    from aya.agent.runtime import AgentClient
    from aya.config import Config

    cfg = Config()
    client = AgentClient(cfg, tmp_path / "proj")
    assert "reagir" not in client.tools.names()
    client.set_reaction_watch(lambda emoji: None)
    assert "reagir" in client.tools.names()
    # Idempotente
    client.set_reaction_watch(lambda emoji: None)
    assert client.tools.names().count("reagir") == 1
    # Desligar (fim do turno) tira a ferramenta do catalogo.
    client.set_reaction_watch(None)
    assert "reagir" not in client.tools.names()


def test_agent_client_respeita_agent_tools_desligado(tmp_path):
    from aya.agent.runtime import AgentClient
    from aya.config import Config

    cfg = Config()
    cfg.agent.tools = False
    client = AgentClient(cfg, tmp_path / "proj")
    client.set_reaction_watch(lambda emoji: None)
    assert client.tools.names() == ()


def test_catalogo_padrao_continua_igual(tmp_path):
    """Sem canal, o catalogo do nucleo nao ganha ferramenta nova."""
    assert build_tools(ToolContext(Path("."))).names() == (
        "read",
        "write",
        "edit",
        "list",
        "glob",
        "grep",
        "bash",
    )
