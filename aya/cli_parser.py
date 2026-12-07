"""Construção do parser de argumentos da CLI."""

from __future__ import annotations

import argparse

from aya import __version__, capabilities


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aya",
        description="Aya: assistente pessoal de voz com agente próprio e Second Brain.",
    )
    parser.add_argument("--config", help="caminho do config TOML", default=None)
    parser.add_argument("--verbose", action="store_true", help="logs também no terminal")
    parser.add_argument(
        "--ui",
        choices=["terminal", "textual"],
        help="interface: terminal (padrão) ou textual",
    )
    parser.add_argument(
        "-tui",
        "--tui",
        action="store_true",
        help="abre a interface textual (padrão)",
    )
    parser.add_argument(
        "-old",
        "--old",
        action="store_true",
        help="abre a interface antiga (terminal)",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="reinicia sozinha quando arquivos .py da Aya mudam",
    )
    parser.add_argument(
        "--remote",
        metavar="URL",
        help="usa um `aya serve` remoto em vez do motor local (ex.: http://aya:8787)",
    )
    parser.add_argument("--version", action="version", version=f"aya {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve_parser = sub.add_parser(
        "serve", help="sobe o motor e o streaming para clientes remotos"
    )
    serve_parser.add_argument("--host", help="endereco de escuta (padrao: serve.host)")
    serve_parser.add_argument("--port", type=int, help="porta (padrao: serve.port)")
    serve_parser.add_argument(
        "--token", help="token de acesso (padrao: AYA_SERVE_TOKEN)"
    )
    serve_parser.add_argument(
        "--control-token",
        dest="control_token",
        help=(
            "token do Control Center (padrao: AYA_CONTROL_TOKEN); sem ele o "
            "painel fica desativado"
        ),
    )
    serve_parser.add_argument(
        "--no-telegram", action="store_true", help="nao sobe o poller do Telegram"
    )

    sub.add_parser("doctor", help="diagnostica ambiente, servidor, voz e Second Brain")

    mcp_parser = sub.add_parser("mcp", help="servidores MCP: lista, conecta e chama tools")
    mcp_sub = mcp_parser.add_subparsers(dest="mcp_command")
    mcp_sub.add_parser("list", help="conecta e lista servidores, tools e falhas")
    mcp_call = mcp_sub.add_parser("call", help="chama uma tool de um servidor MCP")
    mcp_call.add_argument("server", help="nome do servidor (ex.: agenda)")
    mcp_call.add_argument("tool", help="nome da tool como o servidor anuncia")
    mcp_call.add_argument(
        "--args",
        default="{}",
        help="argumentos em JSON (padrão: {})",
    )

    config_parser = sub.add_parser("config", help="mostra ou cria a configuração")
    config_parser.add_argument("--init", action="store_true", help="cria config padrão")
    config_parser.add_argument("--force", action="store_true", help="sobrescreve config")

    profile_parser = sub.add_parser(
        "profile", help="perfil pessoal: mostra, exporta, importa e aponta a pasta"
    )
    profile_sub = profile_parser.add_subparsers(dest="profile_action")
    profile_show = profile_sub.add_parser("show", help="mostra o perfil carregado")
    profile_show.add_argument("origin", nargs="?", default="")
    profile_show.add_argument("dest", nargs="?", default="")
    profile_export = profile_sub.add_parser("export", help="exporta o perfil para um TOML")
    profile_export.add_argument("dest", nargs="?", default="")
    profile_export.add_argument("origin", nargs="?", default="")
    profile_export.add_argument("--force", action="store_true", default=False)
    profile_import = profile_sub.add_parser("import", help="importa um profile.toml")
    profile_import.add_argument("origin", nargs="?", default="")
    profile_import.add_argument("dest", nargs="?", default="")
    profile_import.add_argument("--force", action="store_true", default=False)
    profile_dir = profile_sub.add_parser("dir", help="cria e mostra a pasta do perfil")
    profile_dir.add_argument("origin", nargs="?", default="")
    profile_dir.add_argument("dest", nargs="?", default="")
    profile_dir.add_argument("--force", action="store_true", default=False)

    index_parser = sub.add_parser("index", help="reindexa o Second Brain")
    index_parser.add_argument("--force", action="store_true", help="reindexa tudo")

    search_parser = sub.add_parser("search", help="pesquisa no Second Brain")
    search_parser.add_argument("query", nargs="+")

    note_parser = sub.add_parser("note", help="lê uma nota do Second Brain")
    note_parser.add_argument("name", nargs="+")

    ask_parser = sub.add_parser("ask", help="executa uma instrução única e encerra")
    ask_parser.add_argument("message", nargs="+")
    ask_parser.add_argument("--no-voice", action="store_true", help="não fala a resposta")

    whatsapp_parser = sub.add_parser("whatsapp", help="integração com o WhatsApp Cloud API")
    whatsapp_sub = whatsapp_parser.add_subparsers(dest="whatsapp_command")
    wa_send = whatsapp_sub.add_parser("send", help="envia uma mensagem de texto")
    wa_send.add_argument("message", nargs="+")
    wa_send.add_argument("--to", help="número de destino (padrão: whatsapp.recipient)")
    wa_audio = whatsapp_sub.add_parser("audio", help="envia um arquivo de áudio")
    wa_audio.add_argument("path")
    wa_audio.add_argument("--to", help="número de destino (padrão: whatsapp.recipient)")
    wa_serve = whatsapp_sub.add_parser("serve", help="sobe o webhook para receber mensagens")
    wa_serve.add_argument("--host")
    wa_serve.add_argument("--port", type=int)

    telegram_parser = sub.add_parser("telegram", help="integração com o Telegram")
    telegram_sub = telegram_parser.add_subparsers(dest="telegram_command")
    tg_send = telegram_sub.add_parser("send", help="envia uma mensagem de texto")
    tg_send.add_argument("message", nargs="+")
    tg_send.add_argument("--chat", help="chat de destino (padrão: telegram.allowed_chat_id)")
    tg_audio = telegram_sub.add_parser("audio", help="envia um arquivo de áudio")
    tg_audio.add_argument("path")
    tg_audio.add_argument("--chat", help="chat de destino")
    tg_audio.add_argument("--voice", action="store_true", help="envia como mensagem de voz")
    tg_updates = telegram_sub.add_parser("updates", help="busca atualizações uma vez")
    tg_updates.add_argument("--offset", type=int)
    tg_updates.add_argument("--timeout", type=int)
    tg_poll = telegram_sub.add_parser("poll", help="fica ouvindo mensagens (long polling)")
    tg_poll.add_argument("--echo", action="store_true", help="responde ecoando o texto")
    telegram_sub.add_parser("serve", help="escuta e executa as mensagens na Aya")
    telegram_sub.add_parser("me", help="mostra dados do bot")

    browser_parser = sub.add_parser("browser", help="automação de navegador (Playwright)")
    browser_sub = browser_parser.add_subparsers(dest="browser_command")
    for name in ("open", "text", "html"):
        item = browser_sub.add_parser(name)
        item.add_argument("url")
        item.add_argument("--headless", action="store_true")
        item.add_argument("--headed", action="store_true")
    browser_shot = browser_sub.add_parser("screenshot")
    browser_shot.add_argument("url")
    browser_shot.add_argument("path")
    browser_shot.add_argument("--headless", action="store_true")
    browser_shot.add_argument("--headed", action="store_true")
    browser_login = browser_sub.add_parser("login", help="abre o navegador para login persistente")
    browser_login.add_argument("url")

    # Subcomandos do perfil (`Capability.cli_parser`): o nucleo nao conhece
    # `career`, `agenda` nem o que mais ele declarar. Recebe o grupo de
    # subcomandos, nao o parser raiz.
    capabilities.install_cli(sub)
    return parser
