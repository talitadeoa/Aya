"""App assembly: services, routers, WebSocket, static serving, CLI.

`aya serve` builds the FastAPI app around a single AppContext. Services are
constructed here (and only here) so feature modules stay independent.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .agent.runtime import AgentRuntime
from .agent.subagents import SubagentService
from .api.routes import router as api_router
from .config import Config
from .context import AppContext
from .db import Database
from .events import EventBus
from .features.automations import AutomationService
from .features.backup import BackupService
from .features.claude_hosts import ClaudeHostService
from .features.dreaming import DreamingService
from .features.github import GitHubService
from .features.integrations import IntegrationService
from .features.memory import MemoryService
from .features.notifications import NotificationService
from .features.onboarding import OnboardingService
from .features.proactivity import ProactivityService
from .features.projects import ProjectService
from .features.providers import ProviderService
from .features.runs import RunService, TERMINAL
from .features.scheduler import Scheduler
from .features.selfedit import SelfEditService
from .features.sessions import SessionService
from .features.settings import SettingsService
from .features.skills import SkillService
from .features.telegram import TelegramService
from .features.usage import usage_summary as usage_summary_fn
from .features.voice import VoiceService
from .llm.router import ModelRouter
from .security import Vault, audit

log = logging.getLogger("aya")

from .llm.providers import provider_catalog as _catalog

PROVIDER_CATALOG = _catalog()


def build_context(config: Config) -> AppContext:
    bus = EventBus()
    db = Database(config.db_path)
    ctx = AppContext(config, db, bus)
    ctx.settings = SettingsService(db, bus)
    ctx.vault = Vault(config.key_path, db)
    return ctx


async def wire(ctx: AppContext) -> AppContext:
    """Attach every service. Called at startup (and by tests)."""
    config = ctx.config
    config.ensure()
    await ctx.db.connect()
    await ctx.settings.load()

    ctx.router = ModelRouter(ctx.vault, ctx.settings, ctx.db, ctx.bus)
    ctx.sessions = SessionService(ctx.db, ctx.bus)
    ctx.runs = RunService(ctx.db, ctx.bus)
    ctx.projects = ProjectService(ctx.db, ctx.bus)
    ctx.providers = ProviderService(ctx)
    ctx.notifications = NotificationService(ctx)
    ctx.onboarding = OnboardingService(ctx)
    ctx.memory = MemoryService(ctx)
    ctx.skills = SkillService(ctx)
    ctx.automations = AutomationService(ctx)
    ctx.dreaming = DreamingService(ctx)
    ctx.voice = VoiceService(ctx)
    ctx.telegram = TelegramService(ctx)
    ctx.proactivity = ProactivityService(ctx)
    ctx.checkpoints = ctx.proactivity
    ctx.subagents = SubagentService(ctx)
    ctx.selfedit = SelfEditService(ctx)
    ctx.github = GitHubService(ctx)
    ctx.integrations = IntegrationService(ctx)
    ctx.claude_hosts = ClaudeHostService(ctx)
    ctx.backup = BackupService(ctx)
    ctx.runtime = AgentRuntime(ctx)
    ctx.scheduler = Scheduler(ctx)
    # Load the local STT model in the background: the first utterance should
    # not pay for a cold load, and nothing may block startup for it.
    try:
        ctx.voice.start_warmup()
    except Exception:
        log.exception("voice warmup could not start")

    await ctx.projects.load_cache()
    # Boot recovery: a process that stopped mid-run left tasks marked
    # `executing`; finalise them before anything renders.
    try:
        await ctx.projects.reconcile_stale_runs(live_run_ids=ctx.runs.live_run_ids(), stale_after_s=60)
    except Exception:
        log.exception("task reconciliation on boot failed")
    await _ensure_self_project(ctx)
    await ctx.providers.bootstrap()
    await ctx.memory.reindex()
    await ctx.skills.load_all()

    ctx.provider_status_fn = lambda: _provider_status(ctx)
    ctx.provider_catalog = lambda: PROVIDER_CATALOG
    ctx.usage_summary = lambda days=30: usage_summary_fn(ctx.db, days)
    ctx.security_audit = lambda action, detail=None: audit(ctx.db, action, detail)

    async def providers_ready() -> bool:
        status = await ctx.provider_status_fn()
        return any(s["configured"] for name, s in status.items() if name != "mock")

    ctx.providers_ready = providers_ready
    return ctx


async def _ensure_self_project(ctx: AppContext) -> None:
    """A reserved project pointing at Aya's own source tree.

    It makes self-editing (including the UI/layout) a first-class, visible
    project: runnable from the dashboard, with the self-edit checkpoint flow.
    """
    from .models import ProjectCreate, ProjectUpdate

    existing = await ctx.projects.get("p_self")
    if existing is not None:
        # Older installs named it "Aya (si mesma)". The reserved project is the
        # agent itself, so keep the plain name — and refresh the write-through
        # cache (created at boot) so every screen sees the same title.
        if existing.name != "Aya":
            await ctx.projects.update("p_self", ProjectUpdate(name="Aya"))
        return

    project = await ctx.projects.create(
        ProjectCreate(
            name="Aya",
            description=(
                "Projeto reservado: o próprio código da Aya — interface, layout, "
                "componentes e backend. Edições aqui seguem o AUTO_EDIT_CONTRACT.md "
                "(checkpoint → editar → validar → publicar/rollback)."
            ),
            category="software",
            local_path=str(ctx.config.repo_root),
            goals=[
                "Evoluir a própria interface e o layout com segurança",
                "Manter o design system e os contratos estáveis",
            ],
        )
    )
    # Re-key to the reserved id so tools and prompts can reference it stably.
    await ctx.db.execute(
        "UPDATE projects SET id='p_self' WHERE id=?", (project.id,)
    )
    ctx.projects._projects.pop(project.id, None)
    await ctx.projects.get("p_self")


async def _provider_status(ctx: AppContext) -> dict:
    out = {}
    for name, provider in ctx.router.providers.items():
        if name == "mock":
            continue
        out[name] = {"configured": await provider.is_configured()}
    return out


def build_app(config: Config | None = None) -> FastAPI:
    config = config or Config()
    ctx = build_context(config)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await wire(ctx)
        await ctx.scheduler.start()
        if await ctx.vault.get("TELEGRAM_BOT_TOKEN"):
            try:
                await ctx.telegram.start()
            except Exception:
                log.exception("telegram autostart failed")
        try:
            await ctx.integrations.autoload()
        except Exception:
            log.exception("mcp autoload failed")
        log.info("Aya %s ready on %s:%s", __version__, config.host, config.port)
        yield
        await ctx.scheduler.stop()
        await ctx.telegram.stop()
        await ctx.integrations.disconnect_all()
        if ctx.claude_hosts is not None:
            for host_id in ctx.claude_hosts.busy_hosts():
                await ctx.claude_hosts.cancel(host_id)
        await ctx.db.close()

    app = FastAPI(title="Aya", version=__version__, lifespan=lifespan)
    app.state.ctx = ctx
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(api_router(ctx))

    @app.get("/api/provider-status")
    async def provider_status():
        return await ctx.provider_status_fn()

    @app.websocket("/ws")
    async def websocket(ws: WebSocket):
        await ws.accept()
        queue = ctx.bus.subscribe()
        try:
            await ws.send_json({"type": "hello", "payload": {"version": __version__}, "seq": 0, "ts": 0})
            import asyncio

            async def pump():
                while True:
                    event = await queue.get()
                    if event.type == "__close__":
                        break
                    await ws.send_json(event.to_dict())

            pump_task = asyncio.create_task(pump())
            try:
                while True:
                    message = await ws.receive_json()
                    await _handle_ws_message(ctx, message, ws)
                    if pump_task.done():
                        break
            except WebSocketDisconnect:
                pass
            finally:
                pump_task.cancel()
        finally:
            ctx.bus.unsubscribe(queue)

    frontend = config.frontend_dir
    if (frontend / "index.html").exists():
        assets = frontend / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

        @app.get("/")
        async def index():
            return FileResponse(frontend / "index.html")

        @app.get("/{path:path}")
        async def spa(path: str):
            target = frontend / path
            if target.exists() and target.is_file():
                return FileResponse(target)
            return FileResponse(frontend / "index.html")
    else:
        @app.get("/")
        async def placeholder():
            return JSONResponse(
                {
                    "name": "Aya",
                    "version": __version__,
                    "hint": "Frontend not built. Run `npm run build` in frontend/, or use /api.",
                }
            )

    return app


async def _handle_ws_message(ctx: AppContext, message: dict, ws: WebSocket) -> None:
    """Dispatch one client frame. A bad frame must never kill the connection."""
    kind = message.get("type")
    payload = message.get("payload") or {}

    async def error(text: str) -> None:
        await ws.send_json({"type": "error", "payload": {"error": text}, "seq": 0, "ts": 0})

    try:
        if kind == "ping":
            await ws.send_json({"type": "pong", "payload": {}, "seq": 0, "ts": 0})
        elif kind == "chat.send":
            session_id = payload.get("session_id")
            text = (payload.get("text") or "").strip()
            if not session_id or not text:
                await error("chat.send requires session_id and text")
                return
            if await ctx.sessions.get(session_id) is None:
                await error("session not found")
                return
            try:
                run, _queue = await ctx.runtime.start_chat_run(
                    session_id=session_id,
                    text=text,
                    effort=payload.get("effort", "medium"),
                    project_id=payload.get("project_id"),
                )
            except Exception as exc:  # noqa: BLE001 - surface why the send failed
                log.exception("chat.send failed")
                await error(f"could not start the run: {exc}")
                return
            await ws.send_json(
                {
                    "type": "run.started",
                    "payload": {"run_id": run.id, "session_id": session_id,
                                "effort": run.effort, "model": run.model},
                    "seq": 0,
                    "ts": 0,
                }
            )
        elif kind == "run.cancel":
            run_id = payload.get("run_id")
            if not run_id:
                await error("run.cancel requires run_id")
                return
            await ctx.runs.cancel(run_id)
        else:
            await error(f"unknown message type: {kind}")
    except Exception as exc:
        log.exception("ws message failed: %s", kind)
        await error(str(exc)[:300])


# ------------------------------------------------------------------ CLI

def _setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)-7s %(name)s · %(message)s",
        datefmt="%H:%M:%S",
    )


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="aya", description="Aya — personal agent harness")
    parser.add_argument("--version", action="version", version=f"Aya {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve = sub.add_parser("serve", help="Run the web server")
    serve.add_argument("--host", default=None)
    serve.add_argument("--port", type=int, default=None)
    serve.add_argument(
        "--lan",
        action="store_true",
        help="Listen on 0.0.0.0 so a phone on the same Wi-Fi can open the UI",
    )
    serve.add_argument("--reload", action="store_true")

    chat = sub.add_parser("chat", help="Terminal chat (same backend, same state)")
    chat.add_argument("--session", default=None, help="Session id or title to resume")
    chat.add_argument("--effort", default="medium", choices=["low", "medium", "high", "xhigh"])
    chat.add_argument("--project", default=None)

    sub.add_parser("dream", help="Run the dreaming pass now")
    sub.add_parser("reindex", help="Rebuild the memory index")
    sub.add_parser("skills", help="List installed skills")

    task = sub.add_parser("task", help="Run a task by id")
    task.add_argument("task_id")
    task.add_argument("--effort", default=None, choices=["low", "medium", "high", "xhigh"])

    backup = sub.add_parser("backup", help="Export or import this installation's personal state")
    backup.add_argument(
        "mode", nargs="?", default="export", choices=["export", "inspect", "import"],
        help="export (default) · inspect FILE · import FILE",
    )
    backup.add_argument("file", nargs="?", default="", help="archive for inspect/import")
    backup.add_argument("--with-secrets", action="store_true", help="export: include the API keys")
    backup.add_argument("--out", default="", help="export: destination folder (default ~/Backups/aya)")

    args = parser.parse_args(argv)
    _setup_logging(os.environ.get("AYA_LOG", "INFO"))

    if args.command in (None, "serve"):
        import uvicorn

        config = Config()
        if getattr(args, "host", None):
            config.host = args.host
        if getattr(args, "lan", False):
            config.host = "0.0.0.0"
        if getattr(args, "port", None):
            config.port = args.port
        uvicorn.run(build_app(config), host=config.host, port=config.port, log_level="info")
        return 0

    # One-shot commands share the wired context.
    async def run_command() -> int:
        ctx = build_context(Config())
        await wire(ctx)
        try:
            if args.command == "chat":
                from .cli_chat import terminal_chat

                await terminal_chat(ctx, session_ref=args.session, effort=args.effort, project_id=args.project)
            elif args.command == "dream":
                print(json.dumps(await ctx.dreaming.dream(), ensure_ascii=False, indent=2))
            elif args.command == "reindex":
                count = await ctx.memory.reindex()
                print(f"indexed {count} notes")
            elif args.command == "skills":
                for skill in await ctx.skills.list():
                    print(f"{skill.name} v{skill.version} [{'on' if skill.enabled else 'off'}] {skill.description}")
            elif args.command == "backup":
                if args.mode == "export":
                    result = await ctx.backup.export(
                        include_secrets=args.with_secrets, destination=args.out
                    )
                    print(f"backup → {result['path']} ({result['bytes']} bytes)")
                elif args.mode == "inspect":
                    print(json.dumps(await ctx.backup.inspect(args.file), ensure_ascii=False, indent=2))
                else:
                    if not args.file:
                        print("usage: aya backup import FILE", file=sys.stderr)
                        return 2
                    result = await ctx.backup.import_archive(args.file)
                    print(f"restored {result['archive']} (rollback: {result['rollback']})")
            elif args.command == "task":
                task_obj = await ctx.projects.get_task(args.task_id)
                if task_obj is None:
                    print("task not found", file=sys.stderr)
                    return 2
                run = await ctx.runtime.start_task_run(task_obj, args.effort or task_obj.effort)
                while True:
                    await asyncio.sleep(1.5)
                    states = await ctx.runs.get(run.id)
                    if states and states.state in TERMINAL:
                        print(f"run {run.id} → {states.state}")
                        if states.result:
                            print(states.result)
                        print(json.dumps(states.usage, indent=2))
                        break
            return 0
        finally:
            await ctx.db.close()

    return asyncio.run(run_command())


if __name__ == "__main__":
    raise SystemExit(cli())
