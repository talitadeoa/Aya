"""Comandos locais da CLI: config, index, search, note e doctor."""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from aya.agent import AgentClient, AgentError
from aya.audio.player import find_player
from aya.audio.recorder import Recorder
from aya.config import Config, write_default_config
from aya.interface.terminal import TerminalUI
from aya.secondbrain.index import SecondBrainIndex, open_index
from aya.secondbrain.notes import SecondBrain


def _config_command(cfg: Config, ui: TerminalUI, init: bool, force: bool) -> None:
    if init:
        path = write_default_config(Path(cfg.config_file) if cfg.config_file else None, force=force)
        ui.success(f"config criado em {path}")
        return
    ui.info(f"config: {cfg.config_file or '(nenhum arquivo; usando defaults)'}")
    ui.info(f"dados: {cfg.resolved_data_dir()}")
    ui.console.print(json.dumps(cfg.public_dict(), indent=2, ensure_ascii=False))


def _profile_command(
    cfg: Config,
    ui: TerminalUI,
    action: str,
    origem: str,
    destino: str,
    force: bool,
) -> None:
    """`aya profile`: mostrar, exportar, importar e apontar a pasta do perfil."""
    from pathlib import Path as _Path

    from aya import profile as profile_mod

    pasta = profile_mod.resolve_dir(cfg)
    if action in {"show", ""}:
        dados = profile_mod.resumo(cfg)
        ui.info(f"perfil: {dados['dir']}")
        ui.info(f"arquivo: {dados['file']} ({'existe' if dados['exists'] else 'nao existe'})")
        ui.info(f"pacote: {dados['package'] or '(nenhum: nucleo generico)'}")
        if dados["sections"]:
            ui.info("secoes: " + ", ".join(dados["sections"]))
        else:
            ui.info("secoes: (nenhuma: o perfil nao declara nada)")
        return
    if action == "export":
        alvo = profile_mod.exportar(cfg, _Path(destino).expanduser() if destino else None)
        ui.success(f"perfil exportado em {alvo}")
        return
    if action == "import":
        if not origem:
            ui.warning("uso: aya profile import <arquivo.toml>")
            return
        alvo = profile_mod.importar(_Path(origem).expanduser(), cfg)
        ui.success(f"perfil importado em {alvo}")
        return
    if action == "dir":
        pasta.mkdir(parents=True, exist_ok=True)
        ui.success(str(pasta))
        return
    ui.warning(f"acao desconhecida: {action} (show|export|import|dir)")


def _index_command(cfg: Config, ui: TerminalUI, force: bool) -> None:
    index = open_index(cfg.secondbrain, cfg.index_path())
    brain = SecondBrain(cfg.secondbrain, index)
    try:
        ui.info(f"indexando {brain.root} ...")
        # reindex() tambem embeda o que falta quando secondbrain.embed_model
        # esta configurado; sem ele, "embedded" fica 0 e nada muda.
        stats = index.reindex(force=force)
        ui.success(json.dumps(stats, ensure_ascii=False))
    finally:
        index.close()


def _ensure_indexed(index: SecondBrainIndex, cfg: Config) -> None:
    root = cfg.second_brain_path()
    if index.count() == 0 and root.exists():
        index.reindex()


def _search_command(cfg: Config, ui: TerminalUI, query: str) -> None:
    index = open_index(cfg.secondbrain, cfg.index_path())
    try:
        _ensure_indexed(index, cfg)
        hits = index.search(query, limit=8)
        ui.search_results(hits)
    finally:
        index.close()


def _note_command(cfg: Config, ui: TerminalUI, name: str) -> None:
    index = open_index(cfg.secondbrain, cfg.index_path())
    brain = SecondBrain(cfg.secondbrain, index)
    try:
        _ensure_indexed(index, cfg)
        ui.print_note(brain.read_note(name))
    finally:
        index.close()


def _doctor_dados(cfg: Config, ui: TerminalUI) -> None:
    """Onde os dados moram agora, e em qual dos dois modos (H7).

    O launcher usa `./data` no repo (`AYA_DATA_DIR`); a instalacao normal usa
    `~/.local/share/aya`. Mostrar qual esta valendo evita olhar os dados do
    modo errado e concluir que "sumiram".
    """
    ui.check(cfg.resolved_data_dir().is_dir(), "diretório de dados", str(cfg.resolved_data_dir()))
    origem = (
        "launcher (AYA_DATA_DIR)"
        if os.environ.get("AYA_DATA_DIR")
        else "padrao (~/.local/share/aya)"
    )
    ui.check(True, "modo de dados", origem)


async def _doctor(cfg: Config, ui: TerminalUI, verbose: bool) -> None:
    console = ui.console
    console.print(f"[bold magenta]AYA doctor[/] · dados em {cfg.resolved_data_dir()}")

    py_ok = sys.version_info[:2] == (3, 12)
    ui.check(
        py_ok,
        f"Python {sys.version_info.major}.{sys.version_info.minor}",
        "" if py_ok else "recomendado 3.12 (wheels de faster-whisper/ctranslate2)",
    )

    cfg_path = Path(cfg.config_file) if cfg.config_file else None
    ui.check(
        bool(cfg_path and cfg_path.is_file()),
        "arquivo de config",
        str(cfg_path or "usando defaults"),
    )
    _doctor_dados(cfg, ui)

    ui.check(
        bool(cfg.agent.provider and cfg.agent.model),
        "provedor do agente",
        f"{cfg.agent.provider}/{cfg.agent.model}",
    )

    client = AgentClient(cfg, cfg.project_directory())
    try:
        try:
            await client.ensure_ready()
            health = await client.health()
            ui.check(
                bool(health),
                f"API {cfg.agent.provider}",
                f"{client.endpoint} · {health or 'sem resposta'}",
            )
            try:
                models = await client.list_models()
                configured = cfg.agent.model
                ui.check(
                    configured in models,
                    f"modelo {configured}",
                    "disponível" if configured in models else "não listado",
                )
                if verbose and models:
                    sample = [model for model in models if cfg.agent.provider in model]
                    if sample:
                        console.print(f"  modelos: {', '.join(sorted(sample)[:20])}")
            except AgentError as exc:
                ui.check(False, "lista de modelos", str(exc))
        except AgentError as exc:
            ui.check(False, f"API {cfg.agent.provider}", str(exc))
    finally:
        await client.aclose()

    ui.check(bool(shutil.which("ffmpeg")), "ffmpeg", shutil.which("ffmpeg") or "não encontrado")
    player = find_player()
    ui.check(
        player is not None,
        "player de áudio",
        player[0] if player else "não encontrado (instale ffmpeg ou pulseaudio-utils)",
    )
    if sys.platform == "darwin":
        ui.check(bool(shutil.which("say")), "say", shutil.which("say") or "não encontrado")
    elif cfg.tts.provider == "say":
        ui.check(False, "TTS say", "só existe no macOS; use provider = \"edge\"")
    if sys.platform.startswith("linux"):
        ui.check(
            bool(shutil.which("wl-copy") or shutil.which("xclip") or shutil.which("xsel")),
            "clipboard (wl-copy/xclip)",
            "opcional: instale wl-clipboard ou xclip para copiar do chat",
        )

    audio_ok, audio_msg = Recorder.available()
    ui.check(audio_ok, "microfone (sounddevice/PortAudio)", audio_msg)

    try:
        import faster_whisper  # noqa: F401

        ui.check(True, "faster-whisper", "importável")
    except Exception as exc:
        ui.check(False, "faster-whisper", str(exc))

    try:
        import edge_tts  # noqa: F401

        ui.check(True, "edge-tts", "importável")
    except Exception as exc:
        ui.check(False, "edge-tts", str(exc))

    root = cfg.second_brain_path()
    ui.check(root.exists(), "Second Brain", str(root) if root.exists() else f"não existe: {root}")
    if root.exists():
        index = open_index(cfg.secondbrain, cfg.index_path())
        try:
            ui.check(True, "índice do Second Brain", f"{index.count()} nota(s) indexada(s)")
        finally:
            index.close()

    _doctor_mcp(cfg, ui)
    _doctor_privacidade(cfg, ui)


def _doctor_mcp(cfg: Config, ui: TerminalUI) -> None:
    """Servidores MCP: conecta uma vez por doctor e mostra tools e falhas.

    Sem isto, o sintoma de `[mcp]` mal configurado e "a Agenda nao existe mais":
    o servidor que nao sobe fica fora e nenhuma ferramenta aparece. Aqui a
    falha (comando errado, `.env` faltando) e dita em voz alta.
    """
    from aya.mcp.config import McpConfig
    from aya.mcp.session import McpSession

    config = getattr(cfg, "mcp", None)
    if not isinstance(config, McpConfig) or not config.servers:
        return
    if not config.enabled:
        ui.check(False, "servidores MCP", "[mcp] enabled = false")
        return
    sessao = McpSession(config, cfg.project_directory())
    sessao.start()
    try:
        for servidor in sessao.servidores():
            falha = sessao.falhas.get(servidor.name, "")
            achadas = len(sessao.tools_of(servidor.name))
            ui.check(not falha, f"mcp {servidor.name}", falha or f"{achadas} tool(s)")
    finally:
        sessao.stop()


def _doctor_privacidade(cfg: Config, ui: TerminalUI) -> None:
    """Avisa sobre capacidade ligada sem o dado pessoal que ela precisa.

    O repo e publico, entao cargo/cidade/piso e caminho de projeto nascem
    vazios. Sem este aviso a rotina parece quebrada quando na verdade so falta
    configurar; e ele nunca inventa perfil no lugar de ninguem.

    As secoes de dominio sao do **perfil** (`Config.extras` desde o Passo B):
    sem perfil nao ha o que checar, e o doctor nao inventa aviso de secao que
    nao existe nesta instalacao.
    """
    career = _secao(cfg, "career")
    bruto = career.get("profile")
    perfil: dict[str, Any] = bruto if isinstance(bruto, dict) else {}
    tem_perfil = bool(perfil.get("titles_primary") or perfil.get("titles_secondary"))
    if career.get("enabled") and not tem_perfil:
        ui.hint(
            "[career.profile] vazio: a rotina de vagas busca e ordena, mas nao "
            "filtra por cargo, cidade nem salario"
        )
    agenda = _secao(cfg, "agenda")
    if agenda.get("enabled") and not str(agenda.get("env_file") or "").strip():
        ui.hint("agenda.env_file vazio: ferramentas e briefings da Agenda ficam desligados")
    estudos = _secao(cfg, "estudos")
    if estudos.get("enabled") and not str(estudos.get("env_file") or "").strip():
        ui.hint("estudos.env_file vazio: progresso de estudos fica desligado")
    backlog = _secao(cfg, "backlog")
    if backlog.get("enabled") and not backlog.get("repos"):
        ui.hint("[backlog.repos] vazio: o card pede o repositorio de cada projeto")
    if not cfg.interface.user_name.strip():
        ui.hint("interface.user_name vazio: o agente trata a pessoa por 'voce'")


def _secao(cfg: Config, nome: str) -> dict[str, Any]:
    """Secao de dominio crua (`Config.extras`), vazia quando o perfil nao a tem.

    O nucleo nao conhece o schema: quem da default e o perfil. Aqui so
    interessa "existe e esta ligada", e secao ausente nao gera aviso.
    """
    extras: Any = getattr(cfg, "extras", {}) or {}
    dados = extras.get(nome) if isinstance(extras, dict) else None
    return dados if isinstance(dados, dict) else {}
