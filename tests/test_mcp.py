"""Cliente MCP: handshake, `tools/list`, `tools/call` e a ponte com o agente.

Nada de rede e nada de Node: o servidor dos testes e um script Python que fala
JSON-RPC por stdio, como os servidores MCP reais (Node/npx/uvx). O que se
prova aqui e o contrato que um servidor de verdade precisa cumprir.
"""

from __future__ import annotations

import json
import sys
import textwrap
from pathlib import Path

import pytest

from aya.agent.tools import ToolContext, build_tools
from aya.agent.tools.base import ToolContext as Ctx
from aya.config import Config
from aya.mcp.client import McpClient, McpError
from aya.mcp.config import McpConfig, McpServerConfig, expandir
from aya.mcp.session import McpSession
from aya.mcp.tools import build_mcp_tools

SERVIDOR = textwrap.dedent(
    '''
    """Servidor MCP minimo: uma tool de leitura, uma de escrita, uma que falha."""

    import json
    import sys

    TOOLS = [
        {
            "name": "agenda_today",
            "title": "Resumo do dia",
            "description": "Notas e tarefas de hoje.",
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True},
        },
        {
            "name": "agenda_add_task",
            "description": "Cria uma tarefa.",
            "inputSchema": {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
            },
        },
        {
            "name": "quebrada",
            "description": "Sempre responde com isError.",
            "inputSchema": {"type": "object", "properties": {}},
            "annotations": {"readOnlyHint": True},
        },
    ]


    def responder(pedido, result=None, error=None):
        saida = {"jsonrpc": "2.0", "id": pedido["id"]}
        if error:
            saida["error"] = {"code": -32000, "message": error}
        else:
            saida["result"] = result
        print(json.dumps(saida), flush=True)


    for linha in sys.stdin:
        if not linha.strip():
            continue
        pedido = json.loads(linha)
        metodo = pedido.get("method")
        if metodo == "initialize":
            responder(
                pedido,
                {
                    "protocolVersion": "2025-06-18",
                    "serverInfo": {"name": "fake", "version": "1"},
                    "instructions": "servidor de teste",
                },
            )
        elif metodo == "notifications/initialized":
            continue
        elif metodo == "tools/list":
            responder(pedido, {"tools": TOOLS})
        elif metodo == "tools/call":
            nome = pedido["params"]["name"]
            argumentos = pedido["params"].get("arguments") or {}
            if nome == "agenda_today":
                responder(
                    pedido,
                    {"content": [{"type": "text", "text": "hoje: 2 tarefas"}]},
                )
            elif nome == "agenda_add_task":
                responder(
                    pedido,
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": "criada: " + str(argumentos.get("text")),
                            },
                            {"type": "image", "mimeType": "image/png", "data": "xx"},
                        ]
                    },
                )
            elif nome == "quebrada":
                responder(
                    pedido,
                    {
                        "content": [{"type": "text", "text": "sem dados"}],
                        "isError": True,
                    },
                )
            elif nome == "explode":
                responder(pedido, error="tabela desconhecida")
            else:
                responder(pedido, error=f"tool desconhecida: {nome}")
        else:
            responder(pedido, error=f"metodo desconhecido: {metodo}")
    '''
)


def _script(tmp_path: Path) -> Path:
    caminho = tmp_path / "servidor_fake.py"
    caminho.write_text(SERVIDOR, encoding="utf-8")
    return caminho


def _servidor(tmp_path: Path, **extra) -> McpServerConfig:
    dados = {
        "name": "agenda",
        "command": sys.executable,
        "args": [str(_script(tmp_path))],
        "timeout": 15.0,
    }
    dados.update(extra)
    return McpServerConfig(**dados)


# ------------------------------------------------------------------ config
def test_config_desligado_por_padrao():
    config = McpConfig()
    assert config.enabled is False
    assert config.ativos() == []


def test_config_filtra_servidor_desligado():
    config = McpConfig(
        enabled=True,
        servers=[
            McpServerConfig(name="agenda", command="node"),
            McpServerConfig(name="outro", command="node", enabled=False),
        ],
    )
    assert [item.name for item in config.ativos()] == ["agenda"]


def test_config_recusa_nome_invalido():
    with pytest.raises(ValueError):
        McpServerConfig(name="nome invalido", command="node")


def test_expandir_env():
    assert expandir("${HOME}/x", {"HOME": "/tmp"}) == "/tmp/x"
    # Variavel ausente vira vazio: o servidor recusa na hora, com a mensagem dele.
    assert expandir("${NAO_EXISTE}", {}) == ""


def test_env_expandido_vai_para_o_processo(tmp_path, monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://exemplo.supabase.co")
    servidor = _servidor(tmp_path, env={"URL": "${SUPABASE_URL}", "FIXO": "1"})
    ambiente = servidor.ambiente()
    assert ambiente["URL"] == "https://exemplo.supabase.co"
    assert ambiente["FIXO"] == "1"


# ------------------------------------------------------------------ cliente
def test_handshake_e_list_tools(tmp_path):
    cliente = McpClient(_servidor(tmp_path), tmp_path)
    cliente.start()
    try:
        nomes = [tool["name"] for tool in cliente.list_tools()]
        assert nomes == ["agenda_today", "agenda_add_task", "quebrada"]
        assert cliente.instructions == "servidor de teste"
        assert cliente.server_info["serverInfo"]["name"] == "fake"
    finally:
        cliente.stop()


def test_call_tool_junta_blocos_e_marca_imagem(tmp_path):
    cliente = McpClient(_servidor(tmp_path), tmp_path)
    cliente.start()
    try:
        texto, erro = cliente.call_tool("agenda_add_task", {"text": "estudar"}, 10.0)
        assert erro is False
        assert "criada: estudar" in texto
        assert "[image image/png" in texto
    finally:
        cliente.stop()


def test_call_tool_iserror_vira_erro(tmp_path):
    cliente = McpClient(_servidor(tmp_path), tmp_path)
    cliente.start()
    try:
        texto, erro = cliente.call_tool("quebrada", {}, 10.0)
        assert erro is True
        assert "sem dados" in texto
    finally:
        cliente.stop()


def test_erro_jsonrpc_vira_mcperror(tmp_path):
    cliente = McpClient(_servidor(tmp_path), tmp_path)
    cliente.start()
    try:
        with pytest.raises(McpError, match="tabela desconhecida"):
            cliente.call_tool("explode", {}, 10.0)
    finally:
        cliente.stop()


def test_comando_inexistente_nao_estoura_fora_do_mcperror(tmp_path):
    servidor = McpServerConfig(name="x", command="binario-que-nao-existe-aya")
    with pytest.raises(McpError, match="nao encontrado"):
        McpClient(servidor, tmp_path).start(timeout=5.0)


def test_stop_encerra_o_processo(tmp_path):
    cliente = McpClient(_servidor(tmp_path), tmp_path)
    cliente.start()
    processo = cliente._proc
    assert processo is not None
    cliente.stop()
    assert processo.poll() is not None
    assert cliente.vivo is False


# ------------------------------------------------------------------- sessao
def test_sessao_sobe_e_expoe_tools(tmp_path):
    config = McpConfig(enabled=True, servers=[_servidor(tmp_path)])
    sessao = McpSession(config, tmp_path)
    sessao.start()
    try:
        assert list(sessao.falhas) == []
        assert len(sessao.tools_of("agenda")) == 3
        texto, erro = sessao.call("agenda", "agenda_today", {})
        assert erro is False and "hoje" in texto
    finally:
        sessao.stop()


def test_servidor_que_falha_nao_derruba_os_outros(tmp_path):
    quebrado = McpServerConfig(name="quebrado", command="binario-que-nao-existe-aya")
    config = McpConfig(enabled=True, servers=[quebrado, _servidor(tmp_path)])
    sessao = McpSession(config, tmp_path)
    sessao.start()
    try:
        assert "quebrado" in sessao.falhas
        assert len(sessao.tools_of("quebrado")) == 0
        assert len(sessao.tools_of("agenda")) == 3
    finally:
        sessao.stop()


def test_chamar_servidor_fora_da_erro_claro(tmp_path):
    config = McpConfig(enabled=True, servers=[McpServerConfig(name="fora", command="nada")])
    sessao = McpSession(config, tmp_path)
    sessao.start()
    try:
        with pytest.raises(McpError, match="fora"):
            sessao.call("fora", "qualquer", {})
    finally:
        sessao.stop()


# -------------------------------------------------------------------- tools
def _ctx(tmp_path: Path, sessao: McpSession | None) -> ToolContext:
    return ToolContext(tmp_path, mcp=sessao)


def test_ferramentas_prefixadas_e_permissao_pelo_hint(tmp_path):
    config = McpConfig(enabled=True, servers=[_servidor(tmp_path)])
    sessao = McpSession(config, tmp_path)
    sessao.start()
    try:
        tools = {tool.name: tool for tool in build_mcp_tools(_ctx(tmp_path, sessao))}
        assert set(tools) == {
            "agenda_agenda_today",
            "agenda_agenda_add_task",
            "agenda_quebrada",
        }
        # readOnlyHint = true => sem aprovacao; sem hint => exige.
        assert tools["agenda_agenda_today"].requires_approval is False
        assert tools["agenda_agenda_add_task"].requires_approval is True
        assert tools["agenda_agenda_today"].description.startswith("[mcp agenda]")
    finally:
        sessao.stop()


def test_handler_devolve_texto_e_falha(tmp_path):
    config = McpConfig(enabled=True, servers=[_servidor(tmp_path)])
    sessao = McpSession(config, tmp_path)
    sessao.start()
    try:
        tools = {tool.name: tool for tool in build_mcp_tools(_ctx(tmp_path, sessao))}
        ctx = _ctx(tmp_path, sessao)
        ok = tools["agenda_agenda_today"].handler({}, ctx)
        assert ok.ok and "hoje" in ok.content
        erro = tools["agenda_quebrada"].handler({}, ctx)
        assert erro.ok is False and "sem dados" in erro.content
    finally:
        sessao.stop()


def test_servidor_read_only_dispensa_aprovacao(tmp_path):
    """`read_only = true` no servidor vale para toda tool que ele anuncia.

    Servidor somente leitura que nao anota as tools pediria aprovacao em toda
    chamada; `read_only = true` na entrada resolve sem mentir sobre a tool.
    """
    servidor = _servidor(tmp_path, read_only=True)
    sessao = McpSession(McpConfig(enabled=True, servers=[servidor]), tmp_path)
    sessao.start()
    try:
        tools = {tool.name: tool for tool in build_mcp_tools(_ctx(tmp_path, sessao))}
        assert all(tool.requires_approval is False for tool in tools.values())
    finally:
        sessao.stop()


def test_sem_mcp_nao_ha_ferramenta(tmp_path):
    nomes = build_tools(_ctx(tmp_path, None)).names()
    assert not any(nome.startswith("agenda_") for nome in nomes)


def test_build_tools_inclui_as_do_mcp(tmp_path):
    config = McpConfig(enabled=True, servers=[_servidor(tmp_path)])
    sessao = McpSession(config, tmp_path)
    sessao.start()
    try:
        nomes = build_tools(_ctx(tmp_path, sessao)).names()
        assert "agenda_agenda_today" in nomes
        # Nome repetido nao apaga ferramenta do nucleo: o ToolSet e por nome.
        assert "read" in nomes
    finally:
        sessao.stop()


# ------------------------------------------------------------------ no boot
def test_agent_client_nao_abre_mcp_desligado(monkeypatch, tmp_path):
    from aya.agent.runtime import AgentClient

    monkeypatch.setenv("AYA_DOTENV", str(tmp_path / "nao-existe.env"))
    cfg = Config.load(config_path=tmp_path / "config.toml", env={"AYA_DATA_DIR": str(tmp_path)})
    cliente = AgentClient(cfg, tmp_path)
    try:
        assert cliente.mcp is None
        assert not any(nome.startswith("agenda_") for nome in cliente.tools.names())
    finally:
        import asyncio

        asyncio.run(cliente.aclose())


def test_agent_client_abre_e_fecha_os_servidores(monkeypatch, tmp_path):
    from aya.agent.runtime import AgentClient

    servidor = _servidor(tmp_path)
    toml = tmp_path / "config.toml"
    toml.write_text(
        textwrap.dedent(
            f"""
            [mcp]
            enabled = true

            [[mcp.servers]]
            name = "{servidor.name}"
            command = "{servidor.command}"
            args = ["{servidor.args[0]}"]
            timeout = 15.0
            """
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("AYA_DOTENV", str(tmp_path / "nao-existe.env"))
    cfg = Config.load(config_path=toml, env={"AYA_DATA_DIR": str(tmp_path)})
    cliente = AgentClient(cfg, tmp_path)
    try:
        assert cliente.mcp is not None
        assert "agenda_agenda_today" in cliente.tools.names()
        processo = cliente.mcp.client("agenda")
        assert processo is not None and processo.vivo
    finally:
        import asyncio

        asyncio.run(cliente.aclose())
    assert processo is not None and processo.vivo is False


def test_ctx_mcp_aceita_none():
    assert Ctx(Path(".")).mcp is None


def test_json_do_servidor_nao_precisa_de_indentacao(tmp_path):
    """Linha unica por mensagem: JSON compacto e o formato real do SDK."""
    cliente = McpClient(_servidor(tmp_path), tmp_path)
    cliente.start()
    try:
        assert json.loads(json.dumps(cliente.list_tools()))[0]["name"] == "agenda_today"
    finally:
        cliente.stop()
