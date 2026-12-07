"""Subcomando `aya mcp`: status e chamada direta de servidores MCP.

Serve para diagnosticar sem passar pelo modelo: `aya mcp list` mostra o que
subiu, o que falhou e o que cada servidor anuncia; `aya mcp call` executa uma
tool e imprime o texto. E o mesmo caminho do turno (`McpSession`), nao um
atalho paralelo — se aqui funciona, a ferramenta do agente funciona.
"""

from __future__ import annotations

import json

from aya.config import Config
from aya.interface.terminal import TerminalUI
from aya.mcp.config import McpConfig
from aya.mcp.session import McpSession


def _mcp_config(cfg: Config) -> McpConfig:
    config = getattr(cfg, "mcp", None)
    return config if isinstance(config, McpConfig) else McpConfig()


def _mcp_command(cfg: Config, ui: TerminalUI, acao: str, args: object) -> None:
    config = _mcp_config(cfg)
    if not config.enabled:
        ui.hint("[mcp] enabled = false: nada ligado (ligue no config.toml)")
    if not config.servers:
        ui.hint("nenhum servidor em [[mcp.servers]] — exemplo no docs/mcp.md")
    sessao = McpSession(config, cfg.project_directory())
    sessao.start()
    try:
        if acao == "call":
            _chamar(sessao, ui, args)
            return
        _listar(sessao, ui)
    finally:
        sessao.stop()


def _listar(sessao: McpSession, ui: TerminalUI) -> None:
    console = ui.console
    console.print("[bold magenta]AYA mcp[/]")
    if not sessao.servidores():
        ui.hint("nenhum servidor ativo")
        return
    for servidor in sessao.servidores():
        falha = sessao.falhas.get(servidor.name, "")
        marca = "[red]falhou[/]" if falha else "[green]conectado[/]"
        console.print(f"  {marca} {servidor.name} ({len(sessao.tools_of(servidor.name))} tools)")
        if falha:
            console.print(f"    [red]{falha}[/]")
            continue
        for bruto in sessao.tools_of(servidor.name):
            nome = str(bruto.get("name") or "")
            titulo = str(bruto.get("title") or bruto.get("description") or "").strip()
            titulo = titulo.splitlines()[0][:90] if titulo else ""
            console.print(f"    · {nome}")
            if titulo:
                console.print(f"      [dim]{titulo}[/]")


def _chamar(sessao: McpSession, ui: TerminalUI, args: object) -> None:
    servidor = str(getattr(args, "server", "") or "").strip()
    ferramenta = str(getattr(args, "tool", "") or "").strip()
    bruto = {}
    texto = str(getattr(args, "args", "") or "").strip()
    if texto:
        try:
            carregado = json.loads(texto)
        except json.JSONDecodeError as exc:
            ui.error(f"--args nao e JSON valido: {exc}")
            return
        if not isinstance(carregado, dict):
            ui.error("--args precisa ser um objeto JSON")
            return
        bruto = carregado
    if not servidor or not ferramenta:
        ui.error("uso: aya mcp call <servidor> <tool> --args '{\"table\":\"notes\"}'")
        return
    falha = sessao.falhas.get(servidor)
    if falha:
        ui.error(f"servidor '{servidor}' fora: {falha}")
        return
    try:
        resposta, erro = sessao.call(servidor, ferramenta, bruto)
    except Exception as exc:  # McpError herda de RuntimeError; message e a nossa
        ui.error(str(exc))
        return
    if erro:
        ui.error(resposta)
        return
    ui.console.print(resposta)
