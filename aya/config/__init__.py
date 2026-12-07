"""Configuracao da Aya: pacote com reexport (o import publico nao mudou).

Antes era um `aya/config.py` de 1408 linhas com cinco assuntos no mesmo
arquivo; agora:

* ``models.py``   — sub-configs pydantic + ``Config`` (paths, load, public_dict)
* ``env.py``      — ``_ENV_MAP``/``_apply_env``, parse de bool, aliases legados
* ``migrate.py``  — ``[opencode]`` -> ``[agent]`` e slugs de modelo antigos
* ``template.py`` — ``_DEFAULT_CONFIG_TEMPLATE`` e ``write_default_config``
* ``edit.py``     — edicao linha a linha do TOML (``save_agent_model``)

Nada aqui muda comportamento: as funcoes foram movidas inteiras.
"""

from __future__ import annotations

from aya.config.core import Config
from aya.config.edit import (
    _agent_section_bounds,
    _replace_agent_key,
    model_env_override,
    save_agent_model,
    save_agent_thinking,
)
from aya.config.env import (
    _ENV_MAP,
    _LEGACY_ENV_MAP,
    _PROVIDER_API_KEYS,
    _alias_legacy_env,
    _apply_env,
    _export_env,
    _field_is_bool,
    _load_dotenv,
    _migrate_legacy_locations,
    _parse_bool,
    parse_dotenv,
)
from aya.config.env import _ENV_PREFIX as _ENV_PREFIX
from aya.config.env import _LEGACY_PREFIX as _LEGACY_PREFIX
from aya.config.migrate import (
    _LEGACY_MODEL_ALIASES,
    _migrate_legacy_config,
    _migrate_legacy_model,
    _preset_fast_model,
    _provider_env_keys,
)
from aya.config.models import (
    APP_NAME,
    ECHO_LABELS,
    ECHO_LANGUAGES,
    ECHO_NAMES,
    THINKING_LABELS,
    THINKING_LEVELS,
    AgentConfig,
    AudioConfig,
    BrowserConfig,
    InterfaceConfig,
    MemoryConfig,
    ProactiveConfig,
    SecondBrainConfig,
    SecretsConfig,
    ServeConfig,
    SkillsConfig,
    STTConfig,
    TelegramConfig,
    TTSConfig,
    WhatsAppConfig,
    normalizar_thinking,
)
from aya.config.template import _DEFAULT_CONFIG_TEMPLATE, write_default_config

# Nomes internos reexportados por compatibilidade: `control/settings.py` le
# `_ENV_MAP` e os testes das migracoes tocam os helpers. Sem eles em `__all__`
# o ruff acusa F401 (import que parece morto, mas e a API do pacote).
__all__ = [
    "APP_NAME",
    "ECHO_LABELS",
    "ECHO_LANGUAGES",
    "ECHO_NAMES",
    "THINKING_LABELS",
    "THINKING_LEVELS",
    "_DEFAULT_CONFIG_TEMPLATE",
    "_ENV_MAP",
    "_ENV_PREFIX",
    "_LEGACY_ENV_MAP",
    "_LEGACY_MODEL_ALIASES",
    "_LEGACY_PREFIX",
    "_PROVIDER_API_KEYS",
    "AgentConfig",
    "AudioConfig",
    "BrowserConfig",
    "Config",
    "InterfaceConfig",
    "MemoryConfig",
    "ProactiveConfig",
    "STTConfig",
    "SecondBrainConfig",
    "SecretsConfig",
    "ServeConfig",
    "SkillsConfig",
    "TTSConfig",
    "TelegramConfig",
    "WhatsAppConfig",
    "_agent_section_bounds",
    "_alias_legacy_env",
    "_apply_env",
    "_export_env",
    "_field_is_bool",
    "_load_dotenv",
    "_migrate_legacy_config",
    "_migrate_legacy_locations",
    "_migrate_legacy_model",
    "_parse_bool",
    "_preset_fast_model",
    "_provider_env_keys",
    "_replace_agent_key",
    "model_env_override",
    "normalizar_thinking",
    "parse_dotenv",
    "save_agent_model",
    "save_agent_thinking",
    "write_default_config",
]
