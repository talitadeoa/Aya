"""CLI da Aya: `aya`, `aya doctor`, `aya config`, `aya index`, ..."""

from __future__ import annotations

import asyncio

from aya import capabilities
from aya.agent import AgentError
from aya.cli_commands import (
    _config_command,
    _doctor,
    _index_command,
    _note_command,
    _profile_command,
    _search_command,
)
from aya.cli_integrations import (
    _browser_command,
    _telegram_command,
    _whatsapp_command,
)
from aya.cli_mcp import _mcp_command
from aya.cli_parser import build_parser
from aya.cli_runtime import _ask_command, _run_app, _watch_mode
from aya.cli_serve import _serve_command
from aya.client.remote_client import RemoteClient, RemoteError
from aya.config import Config
from aya.interface.terminal import TerminalUI


def main() -> None:
    # Carrega o perfil ANTES do parser: os subcomandos dele (`career`, ...)
    # entram por `Capability.cli_parser` e precisam existir quando o argparse
    # for montado. `Config.load()` faz o mesmo, mas tarde demais para o parser.
    capabilities.ensure_loaded()
    parser = build_parser()
    args = parser.parse_args()
    if args.watch:
        _watch_mode()
        return
    cfg = Config.load(args.config)
    if args.ui:
        cfg.interface.ui = args.ui
    if args.tui:
        cfg.interface.ui = "textual"
    if args.old:
        cfg.interface.ui = "terminal"
    ui = TerminalUI(user_name=cfg.interface.user_name)

    try:
        # `--remote` vem PRIMEIRO: o cliente fino nao pode construir o motor
        # local. Com `ask` antes deste ramo, `aya --remote ... ask` rodava
        # tudo no Mac — inclusive abrindo e indexando o banco local.
        if args.command == "ask" and args.remote:
            cliente = RemoteClient(args.remote, cfg.serve.token, ui=ui)
            resposta = cliente.pedir_um_turno(" ".join(args.message))
            if not resposta:
                raise SystemExit(1)
        elif args.remote and args.command is None:
            RemoteClient(args.remote, cfg.serve.token, ui=ui).run()
        elif args.command == "doctor":
            asyncio.run(_doctor(cfg, ui, args.verbose))
        elif args.command == "config":
            _config_command(cfg, ui, args.init, args.force)
        elif args.command == "profile":
            _profile_command(
                cfg,
                ui,
                getattr(args, "profile_action", None) or "show",
                args.origin or "",
                args.dest or "",
                getattr(args, "force", False),
            )
        elif args.command == "index":
            _index_command(cfg, ui, args.force)
        elif args.command == "search":
            _search_command(cfg, ui, " ".join(args.query))
        elif args.command == "note":
            _note_command(cfg, ui, " ".join(args.name))
        elif args.command == "ask":
            asyncio.run(_ask_command(cfg, args, args.verbose, args.no_voice))
        elif args.command == "whatsapp":
            asyncio.run(_whatsapp_command(cfg, args, ui))
        elif args.command == "telegram":
            asyncio.run(_telegram_command(cfg, args, ui))
        elif args.command == "browser":
            asyncio.run(_browser_command(cfg, args, ui))
        elif args.command == "mcp":
            _mcp_command(cfg, ui, getattr(args, "mcp_command", None) or "list", args)
        elif (comando := capabilities.cli_command(args.command)) is not None:
            # Subcomando do perfil: o nucleo so chama o handler que ele deu.
            asyncio.run(comando(cfg, args, ui))
        elif args.command == "serve":
            codigo = asyncio.run(_serve_command(cfg, args))
            if codigo:
                raise SystemExit(codigo)
        elif args.remote:
            # Subcomando que nao e `ask` com --remote: ainda assim remoto.
            RemoteClient(args.remote, cfg.serve.token, ui=ui).run()
        else:
            asyncio.run(_run_app(cfg, args.verbose))
    except KeyboardInterrupt:
        ui.info("até logo.")
    except RemoteError as exc:
        ui.error(str(exc))
        raise SystemExit(1) from None
    except AgentError as exc:
        ui.error(str(exc))
        raise SystemExit(1) from None
    except Exception as exc:  # pragma: no cover - fallback amigavel
        if args.verbose:
            raise
        ui.error(f"{type(exc).__name__}: {exc}")
        ui.hint("rode com --verbose para detalhes ou `aya doctor`")
        raise SystemExit(1) from None
