"""Mapa `AYA_*` -> campo do modelo e aplicacao do ambiente sobre o TOML.

Este modulo nao importa `aya.config.models` no topo: `models.py` importa
daqui o prefixo das variaveis, e a importacao de `Config` (usada so em
`_field_is_bool`) e tardia dentro da funcao.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

APP_NAME = "aya"
# Nomes que o app ja teve. `zaya` (o primeiro) e `gaia` (o anterior a este
# rename): as variaveis e os diretorios deles continuam valendo, espelhados e
# migrados na primeira execucao, para ninguem perder config nem conversas.
_LEGACY_NAMES = ("zaya", "gaia")
_LEGACY_PREFIXES = tuple(f"{nome.upper()}_" for nome in _LEGACY_NAMES)
# Compatibilidade: o prefixo mais antigo continua sendo o nome do modulo.
_LEGACY_PREFIX = _LEGACY_PREFIXES[0]
_ENV_PREFIX = f"{APP_NAME.upper()}_"

def _migrate_legacy_locations() -> None:
    """Copia config e dados dos nomes antigos na primeira execucao.

    Cada par so copia quando o destino **nao existe**: config do usuario nunca
    e sobrescrita. ``zaya`` vem antes de ``gaia`` porque e o mais antigo (se os
    dois existirem, o primeiro a aparecer ganha).
    """
    home = Path.home()
    for nome in _LEGACY_NAMES:
        for pasta in (".config", ".local/share"):
            old = home / pasta / nome
            new = home / pasta / APP_NAME
            if old.is_dir() and not new.exists():
                try:
                    shutil.copytree(old, new)
                except OSError:
                    continue
    config_dir = home / ".config" / APP_NAME
    for name in ("config.toml", ".env"):
        target = config_dir / name
        if not target.is_file():
            continue
        try:
            text = target.read_text(encoding="utf-8")
        except OSError:
            continue
        renamed = text
        for prefixo in _LEGACY_PREFIXES:
            renamed = renamed.replace(prefixo, _ENV_PREFIX)
        if renamed != text:
            target.write_text(renamed, encoding="utf-8")


def _alias_legacy_env(env: dict[str, str]) -> None:
    """Espelha ``ZAYA_*``/``GAIA_*`` para ``AYA_*`` quando o nome novo nao existe."""
    for prefixo in _LEGACY_PREFIXES:
        for key, value in list(env.items()):
            if key.startswith(prefixo):
                env.setdefault(_ENV_PREFIX + key[len(prefixo) :], value)


def _export_env(env: dict[str, str]) -> None:
    """Espelha o .env no ambiente do processo, sem sobrescrever o que ja existe."""
    for key, value in env.items():
        os.environ.setdefault(key, value)


def parse_dotenv(texto: str) -> dict[str, str]:
    """Le `KEY=VALUE` de um `.env`, com o que os arquivos reais tem.

    Uma regra so, usada pelo nucleo e pelos clientes de dominio (`agenda.client`,
    `estudos.client` importam daqui):

    * `#` inicia comentario — **no inicio da linha ou depois do valor**;
    * aspas (simples ou duplas) em volta do valor sao removidas, e dentro delas
      `#` e' literal (`TOKEN="a#b"` vale `a#b`);
    * `export KEY=...` e' aceito (arquivo colado de um shell);
    * linha sem `=` ou chave invalida e' ignorada.

    O caso que motivou isto: `CHAVE=valor-da-chave   # <<< PREENCHER` — o parser
    antigo devolvia o valor COM o comentario, a requisicao ia com a chave suja e
    o Supabase respondia 401 dizendo "chave nao registrada". O erro nao estava
    na chave: estava no leitor do arquivo.
    """
    dados: dict[str, str] = {}
    for linha in texto.splitlines():
        bruto = linha.strip()
        if not bruto or bruto.startswith("#") or "=" not in bruto:
            continue
        if bruto.startswith("export "):
            bruto = bruto[len("export ") :].lstrip()
        chave, _, resto = bruto.partition("=")
        chave = chave.strip()
        if not chave or not chave.replace("_", "").isalnum():
            continue
        dados[chave] = _valor_dotenv(resto.strip())
    return dados


def _valor_dotenv(resto: str) -> str:
    """Valor de uma linha de `.env`, sem aspas e sem comentario no fim."""
    if not resto:
        return ""
    if resto[0] in {"'", '"'}:
        fecho = resto.find(resto[0], 1)
        if fecho != -1:
            # Aspas fechadas: o que vem depois e' comentario (ou lixo ignorado).
            return resto[1:fecho]
        return resto[1:]
    for indice, chave in enumerate(resto):
        # Comentario embutido exige espaco antes do `#`: `a#b` e' valor (senha).
        if chave == "#" and indice > 0 and resto[indice - 1] in {" ", "\t"}:
            return resto[:indice].rstrip()
    return resto


def _load_dotenv(path: Path, env: dict[str, str]) -> None:
    """Carrega KEY=VALUE simples sem sobrescrever o ambiente existente."""
    if not path.is_file():
        return
    try:
        texto = path.read_text(encoding="utf-8")
    except OSError:
        return
    for key, value in parse_dotenv(texto).items():
        if key not in env:
            env[key] = value


_ENV_MAP: dict[str, tuple[str, str]] = {
    "AYA_AUDIO_AUTO_MUTE_SECONDS": ("audio", "auto_mute_seconds"),
    "AYA_AUDIO_CONTINUOUS": ("audio", "continuous"),
    "AYA_AUDIO_INPUT_DEVICE": ("audio", "input_device"),
    "AYA_AUDIO_MAX_SECONDS": ("audio", "max_seconds"),
    "AYA_AUDIO_SILENCE_MS": ("audio", "silence_ms"),
    "AYA_AUDIO_VAD_THRESHOLD": ("audio", "vad_threshold"),
    "AYA_PI_ENABLED": ("pi", "enabled"),
    "AYA_PI_BINARY": ("pi", "binary"),
    "AYA_PI_WORKSPACE": ("pi", "workspace"),
    "AYA_PI_MODEL": ("pi", "model"),
    "AYA_MCP_ENABLED": ("mcp", "enabled"),
    "AYA_MCP_STARTUP_TIMEOUT": ("mcp", "startup_timeout"),
    "AYA_BROWSER_ENABLED": ("browser", "enabled"),
    "AYA_BROWSER_HEADLESS": ("browser", "headless"),
    "AYA_BROWSER_PROFILE_DIR": ("browser", "profile_dir"),
    "AYA_BROWSER_TIMEOUT_MS": ("browser", "timeout_ms"),
    "AYA_SKILLS_ENABLED": ("skills", "enabled"),
    "AYA_SKILLS_DIR": ("skills", "dir"),
    "AYA_SKILLS_CATALOG_MAX": ("skills", "catalog_max"),
    "AYA_SECRETS_ENABLED": ("secrets", "enabled"),
    "AYA_SECRETS_DIR": ("secrets", "dir"),
    "AYA_CHINESE": ("interface", "chinese_echo"),
    "AYA_ECHO_LANGUAGE": ("interface", "echo_language"),
    "AYA_FAST": ("interface", "fast"),
    "AYA_FAST_SMALLTALK": ("interface", "fast_smalltalk"),
    "AYA_UI_DASHBOARD_COLLAPSED": ("interface", "dashboard_collapsed"),
    "AYA_UI_SHOW_DIFFS": ("interface", "show_diffs"),
    "AYA_UI_SHOW_METAS_ON_START": ("interface", "show_metas_on_start"),
    "AYA_UI_SHOW_REASONING": ("interface", "show_reasoning"),
    "AYA_TELEGRAM_SHOW_REASONING": ("telegram", "show_reasoning"),
    "AYA_SERVE_ENABLED": ("serve", "enabled"),
    "AYA_SERVE_HOST": ("serve", "host"),
    "AYA_SERVE_PORT": ("serve", "port"),
    "AYA_SERVE_TOKEN": ("serve", "token"),
    "AYA_CONTROL_TOKEN": ("serve", "control_token"),
    "AYA_SERVE_ALLOW_REMOTE": ("serve", "allow_remote"),
    "AYA_SERVE_INSTANCE_ID": ("serve", "instance_id"),
    "AYA_SERVE_TELEGRAM": ("serve", "telegram"),
    "AYA_SERVE_VOICE_SOURCE": ("serve", "voice_source"),
    "AYA_UI_SELECTION_MODE": ("interface", "selection_mode"),
    "AYA_UI_USER_NAME": ("interface", "user_name"),
    "AYA_UI_MARKDOWN": ("interface", "markdown_render"),
    "AYA_UI": ("interface", "ui"),
    "AYA_AGENT_ALLOW_OUTSIDE_PROJECT": ("agent", "allow_outside_project"),
    "AYA_AGENT_API_KEY": ("agent", "api_key"),
    "AYA_AGENT_AUTO_APPROVE": ("agent", "auto_approve"),
    "AYA_AGENT_BASE_URL": ("agent", "base_url"),
    "AYA_AGENT_CACHE_PROMPT": ("agent", "cache_prompt"),
    "AYA_AGENT_DIRECTORY": ("agent", "directory"),
    "AYA_AGENT_FAST_MODEL": ("agent", "fast_model"),
    "AYA_AGENT_HISTORY_SUMMARY": ("agent", "history_summary"),
    "AYA_AGENT_HISTORY_SUMMARY_MODEL": ("agent", "history_summary_model"),
    "AYA_AGENT_MAX_HISTORY_CHARS": ("agent", "max_history_chars"),
    "AYA_AGENT_MAX_HISTORY_MESSAGES": ("agent", "max_history_messages"),
    "AYA_AGENT_MAX_STEPS": ("agent", "max_steps"),
    "AYA_AGENT_MAX_TOKENS": ("agent", "max_tokens"),
    "AYA_AGENT_MODEL": ("agent", "model"),
    "AYA_AGENT_PROVIDER": ("agent", "provider"),
    "AYA_AGENT_REQUEST_TIMEOUT": ("agent", "request_timeout"),
    "AYA_AGENT_RESUME_SESSION": ("agent", "resume_session"),
    "AYA_AGENT_STALL_TIMEOUT": ("agent", "stall_timeout"),
    "AYA_AGENT_SUMMARY_CHARS": ("agent", "summary_chars"),
    "AYA_AGENT_TEMPERATURE": ("agent", "temperature"),
    "AYA_AGENT_THINKING": ("agent", "thinking"),
    "AYA_AGENT_TOOLS": ("agent", "tools"),
    "AYA_AGENT_TOOL_RESULT_CHARS": ("agent", "tool_result_chars"),
    "AYA_AGENT_USAGE": ("agent", "usage"),
    "AYA_MEMORY_AT": ("memory", "at"),
    "AYA_MEMORY_DREAM_AT": ("memory", "dream_at"),
    "AYA_MEMORY_DREAM_ENABLED": ("memory", "dream_enabled"),
    "AYA_MEMORY_DREAM_FOLDER": ("memory", "dream_folder"),
    "AYA_MEMORY_DREAM_NOTIFY": ("memory", "dream_notify"),
    "AYA_MEMORY_DREAM_NOTIFY_AT": ("memory", "dream_notify_at"),
    "AYA_MEMORY_DREAM_UNTIL": ("memory", "dream_until"),
    "AYA_MEMORY_ENABLED": ("memory", "enabled"),
    "AYA_MEMORY_FOLDER": ("memory", "folder"),
    "AYA_MEMORY_ON_EXIT": ("memory", "on_exit"),
    "AYA_MEMORY_RETRY_MINUTES": ("memory", "retry_minutes"),
    "AYA_MEMORY_USE_LLM": ("memory", "use_llm"),
    "AYA_PROACTIVE_CHECK_INTERVAL_SECONDS": ("proactive", "check_interval_seconds"),
    "AYA_PROACTIVE_DAILY_MAX": ("proactive", "daily_max"),
    "AYA_PROACTIVE_ENABLED": ("proactive", "enabled"),
    "AYA_PROACTIVE_GREETING_VIA_LLM": ("proactive", "greeting_via_llm"),
    "AYA_PROACTIVE_IDLE_CHECKIN": ("proactive", "idle_checkin"),
    "AYA_PROACTIVE_IDLE_MINUTES": ("proactive", "idle_minutes"),
    "AYA_PROACTIVE_MIN_INTERVAL_MINUTES": ("proactive", "min_interval_minutes"),
    "AYA_PROACTIVE_QUIET_HOURS": ("proactive", "quiet_hours"),
    "AYA_PROACTIVE_REMINDERS": ("proactive", "reminders"),
    "AYA_PROACTIVE_REMINDER_GRACE_HOURS": ("proactive", "reminder_grace_hours"),
    "AYA_PROACTIVE_STARTUP_GREETING": ("proactive", "startup_greeting"),
    "AYA_SB_AUTO_CONTEXT": ("secondbrain", "auto_context"),
    "AYA_SB_CONFIRM_CREATE": ("secondbrain", "confirm_create"),
    "AYA_SB_CONTEXT_CHARS": ("secondbrain", "context_chars"),
    "AYA_SB_CONTEXT_MAX_CHARS": ("secondbrain", "context_max_chars"),
    "AYA_SB_CONTEXT_RESULTS": ("secondbrain", "context_results"),
    "AYA_SECOND_BRAIN_INDEX": ("secondbrain", "index_db"),
    "AYA_SECOND_BRAIN_PATH": ("secondbrain", "path"),
    "AYA_SB_EMBED_API_KEY": ("secondbrain", "embed_api_key"),
    "AYA_SB_EMBED_BASE_URL": ("secondbrain", "embed_base_url"),
    "AYA_SB_EMBED_BATCH_SIZE": ("secondbrain", "embed_batch_size"),
    "AYA_SB_EMBED_MIN_SCORE": ("secondbrain", "embed_min_score"),
    "AYA_SB_EMBED_TIMEOUT": ("secondbrain", "embed_timeout"),
    "AYA_SB_EMBED_MODEL": ("secondbrain", "embed_model"),
    "AYA_SB_PREFERENCES_FILE": ("secondbrain", "preferences_file"),
    "AYA_SB_REINDEX_ON_START": ("secondbrain", "reindex_on_start"),
    "AYA_SB_REQUIRE_CONFIRMATION": ("secondbrain", "require_confirmation"),
    "AYA_STT_CONFIRM_TRANSCRIPT": ("stt", "confirm_transcript"),
    "AYA_STT_LANGUAGE": ("stt", "language"),
    "AYA_STT_MODEL": ("stt", "model"),
    "AYA_STT_PARTIAL_INTERVAL_SECONDS": ("stt", "partial_interval_seconds"),
    "AYA_STT_PARTIAL_TRANSCRIPTION": ("stt", "partial_transcription"),
    "AYA_STT_PARTIAL_WINDOW_SECONDS": ("stt", "partial_window_seconds"),
    "AYA_TELEGRAM_ALLOWED_CHAT_ID": ("telegram", "allowed_chat_id"),
    "AYA_TELEGRAM_API_BASE_URL": ("telegram", "api_base_url"),
    "AYA_TELEGRAM_AUTO_APPROVE": ("telegram", "auto_approve"),
    "AYA_TELEGRAM_BOT_TOKEN": ("telegram", "bot_token"),
    "AYA_TELEGRAM_ENABLED": ("telegram", "enabled"),
    "AYA_TELEGRAM_POLL_TIMEOUT": ("telegram", "poll_timeout"),
    "AYA_TELEGRAM_SHELL_ACCESS": ("telegram", "shell_access"),
    "AYA_TELEGRAM_VOICE_REPLIES": ("telegram", "voice_replies"),
    "AYA_AUDIOBOOK_ENABLED": ("audiobook", "enabled"),
    "AYA_AUDIOBOOK_INBOX": ("audiobook", "inbox"),
    "AYA_AUDIOBOOK_VOICE": ("audiobook", "voice"),
    "AYA_AUDIOBOOK_WATCH_MINUTES": ("audiobook", "watch_minutes"),
    "AYA_TTS_VOICE": ("tts", "edge_voice"),
    "AYA_TTS_ENABLED": ("tts", "enabled"),
    "AYA_TTS_PROVIDER": ("tts", "provider"),
    "AYA_TTS_SENTENCE_PAUSE_MS": ("tts", "sentence_pause_ms"),
    "AYA_WHATSAPP_ACCESS_TOKEN": ("whatsapp", "access_token"),
    "AYA_WHATSAPP_API_VERSION": ("whatsapp", "api_version"),
    "AYA_WHATSAPP_ENABLED": ("whatsapp", "enabled"),
    "AYA_WHATSAPP_PHONE_NUMBER_ID": ("whatsapp", "phone_number_id"),
    "AYA_WHATSAPP_RECIPIENT": ("whatsapp", "recipient"),
    "AYA_WHATSAPP_VERIFY_TOKEN": ("whatsapp", "verify_token"),
    "AYA_WHATSAPP_WEBHOOK_HOST": ("whatsapp", "webhook_host"),
    "AYA_WHATSAPP_WEBHOOK_PORT": ("whatsapp", "webhook_port"),
}




def _field_is_bool(section: str, field: str) -> bool:
    """True se o campo do modelo e booleano (parse dedicado de env)."""
    from aya.config.core import Config

    section_field = Config.model_fields.get(section)
    if section_field is None:
        return False
    field_info = getattr(section_field.annotation, "model_fields", {}).get(field)
    return field_info is not None and field_info.annotation is bool


def _parse_bool(value: str) -> bool:
    return value.strip().lower() in {"1", "true", "yes", "on", "y"}




_LEGACY_ENV_MAP: dict[str, str] = {
    "AYA_OPENCODE_AUTO_APPROVE": "auto_approve",
    "AYA_OPENCODE_DIRECTORY": "directory",
    "AYA_OPENCODE_MODEL": "model",
}

# Modelos do catalogo antigo que nao existem na API direta da DeepSeek.
# Chaves de API de cada provedor, na ordem em que sao procuradas no ambiente.
# A chave so serve ao SEU provedor: usar a lista inteira mandava o token da
# DeepSeek no header da Command Code (401 em todo turno).


_PROVIDER_API_KEYS: dict[str, tuple[str, ...]] = {
    "deepseek": ("DEEPSEEK_API_KEY",),
    "openai": ("OPENAI_API_KEY",),
    "openrouter": ("OPENROUTER_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "claude": ("ANTHROPIC_API_KEY",),
    "commandcode": ("COMMAND_CODE_API_KEY", "COMMANDCODE_API_KEY"),
    "commandcode-anthropic": ("COMMAND_CODE_API_KEY", "COMMANDCODE_API_KEY"),
    "opendesign": ("OPENDESIGN_API_KEY", "OPEN_DESIGN_API_KEY"),
    "opencode": ("OPENCODE_API_KEY", "OPENCODE_ZEN_API_KEY"),
    "groq": ("GROQ_API_KEY",),
    "mistral": ("MISTRAL_API_KEY",),
    "xai": ("XAI_API_KEY",),
}




def _apply_env(raw: dict[str, Any], env: dict[str, str]) -> None:
    # Import tardio: `migrate.py` importa `_PROVIDER_API_KEYS` daqui, entao o
    # topo deste arquivo nao pode importar de volta.
    from aya.config.migrate import _LEGACY_MODEL_ALIASES, _provider_env_keys

    for key, (section, field) in _ENV_MAP.items():
        value = env.get(key)
        if value is None or value == "":
            continue
        if _field_is_bool(section, field):
            raw.setdefault(section, {})[field] = _parse_bool(value)
        else:
            raw.setdefault(section, {})[field] = value

    agent = raw.setdefault("agent", {})
    if isinstance(agent, dict):
        for key, field in _LEGACY_ENV_MAP.items():
            value = env.get(key)
            if value and field not in agent:
                if field == "auto_approve":
                    agent[field] = _parse_bool(value)
                elif field == "model" and "/" in value:
                    provider, _, model = value.partition("/")
                    alias = _LEGACY_MODEL_ALIASES.get(value)
                    if alias:
                        provider, model = alias
                    agent.setdefault("provider", provider)
                    agent["model"] = model
                else:
                    agent[field] = value

    # A chave lida do .env precisa chegar ao agente: `resolve_api_key` consulta
    # o ambiente do processo, mas o .env e carregado numa copia local. A chave
    # e escolhida PELO PROVEDOR CONFIGURADO: varrer todos os nomes mandava a
    # DEEPSEEK_API_KEY no header da Command Code e o turno morria em 401.
    if isinstance(agent, dict) and not str(agent.get("api_key") or "").strip():
        provider = str(agent.get("provider") or "commandcode")
        for key in ("AYA_AGENT_API_KEY", *_provider_env_keys(provider)):
            if key and env.get(key):
                agent["api_key"] = env[key]
                break

    if env.get("AYA_DATA_DIR"):
        raw["data_dir"] = env["AYA_DATA_DIR"]
