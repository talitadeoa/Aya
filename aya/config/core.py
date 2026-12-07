"""`Config`: junta as sub-configs, resolve paths e le o TOML.

Ordem de precedencia (maior vence): ambiente/`.env` > TOML > defaults.
Segredos nunca sao gravados no config.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from aya import capabilities
from aya import profile as profile_mod
from aya.audiobook.config import AudiobookConfig
from aya.config.env import (
    _ENV_PREFIX,
    _LEGACY_PREFIX,
    _alias_legacy_env,
    _apply_env,
    _export_env,
    _load_dotenv,
    _migrate_legacy_locations,
)
from aya.config.migrate import _migrate_legacy_config, _migrate_legacy_model
from aya.config.models import (
    APP_NAME,
    AgentConfig,
    AudioConfig,
    BrowserConfig,
    InterfaceConfig,
    MemoryConfig,
    ProactiveConfig,
    ProfileConfig,
    SecondBrainConfig,
    SecretsConfig,
    ServeConfig,
    SkillsConfig,
    STTConfig,
    TelegramConfig,
    TTSConfig,
    WhatsAppConfig,
)
from aya.mcp.config import McpConfig
from aya.pi.config import PiConfig


class Config(BaseModel):
    model_config = ConfigDict(extra="ignore")

    agent: AgentConfig = Field(default_factory=AgentConfig)
    stt: STTConfig = Field(default_factory=STTConfig)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    secondbrain: SecondBrainConfig = Field(default_factory=SecondBrainConfig)
    interface: InterfaceConfig = Field(default_factory=InterfaceConfig)
    proactive: ProactiveConfig = Field(default_factory=ProactiveConfig)
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    whatsapp: WhatsAppConfig = Field(default_factory=WhatsAppConfig)
    telegram: TelegramConfig = Field(default_factory=TelegramConfig)
    browser: BrowserConfig = Field(default_factory=BrowserConfig)
    serve: ServeConfig = Field(default_factory=ServeConfig)
    audiobook: AudiobookConfig = Field(default_factory=AudiobookConfig)
    pi: PiConfig = Field(default_factory=PiConfig)
    mcp: McpConfig = Field(default_factory=McpConfig)
    secrets: SecretsConfig = Field(default_factory=SecretsConfig)
    profile: ProfileConfig = Field(default_factory=ProfileConfig)
    skills: SkillsConfig = Field(default_factory=SkillsConfig)

    # Secoes de topo do TOML que o nucleo nao conhece (`[agenda]`, `[estudos]`,
    # `[backlog]`, `[career]`, `[briefing]`...). Ficam aqui, cruas, e o pacote
    # do perfil as interpreta com os modelos dele
    # (``aya_personal/config.py::secao``). Sem perfil, ficam vazias: o nucleo
    # nao carrega schema nem default de dominio.
    extras: dict[str, Any] = Field(default_factory=dict)

    data_dir: str = ""

    # Caminho de onde o config foi carregado (informativo).
    config_file: str = ""

    # ------------------------------------------------------------------ paths
    @staticmethod
    def _env_path(suffix: str) -> str:
        for key in (f"{_ENV_PREFIX}{suffix}", f"{_LEGACY_PREFIX}{suffix}"):
            value = os.environ.get(key)
            if value:
                return value
        return ""

    @staticmethod
    def default_config_path() -> Path:
        env = Config._env_path("CONFIG")
        if env:
            return Path(env).expanduser()
        return Path.home() / ".config" / APP_NAME / "config.toml"

    @staticmethod
    def default_dotenv_path() -> Path:
        env = Config._env_path("DOTENV")
        if env:
            return Path(env).expanduser()
        return Path.home() / ".config" / APP_NAME / ".env"

    @staticmethod
    def default_data_dir() -> Path:
        env = Config._env_path("DATA_DIR")
        if env:
            return Path(env).expanduser()
        return Path.home() / ".local" / "share" / APP_NAME

    def resolved_data_dir(self) -> Path:
        base = Path(self.data_dir).expanduser() if self.data_dir else self.default_data_dir()
        return base.resolve()

    def db_path(self) -> Path:
        """Banco da Aya, migrando ``zaya.db``/``gaia.db`` na primeira execucao.

        A migracao tambem cobre o caso do ``aya.db`` **vazio** que uma execucao
        anterior pode ter deixado: antes deste ajuste, `db_path()` so olhava
        `zaya` e um arquivo de 0 byte no destino travava a migracao para
        sempre (o banco real ficava no nome antigo e o app subia vazio).
        """
        path = self.resolved_data_dir() / f"{APP_NAME}.db"
        for antigo in ("zaya.db", "gaia.db"):
            legado = path.with_name(antigo)
            if not legado.exists():
                continue
            if path.exists() and path.stat().st_size > 0:
                break
            # Destino ausente ou vazio: o legado e que tem os dados.
            for sufixo in ("", "-wal", "-shm"):
                origem = Path(str(legado) + sufixo)
                if origem.exists():
                    destino = Path(str(path) + sufixo)
                    try:
                        if destino.exists():
                            destino.unlink()
                        origem.replace(destino)
                    except OSError:
                        break
            break
        return path

    def index_path(self) -> Path:
        if self.secondbrain.index_db:
            return Path(self.secondbrain.index_db).expanduser().resolve()
        return self.resolved_data_dir() / "sb_index.db"

    def log_dir(self) -> Path:
        return self.resolved_data_dir() / "logs"

    def browser_profile_dir(self) -> Path:
        if self.browser.profile_dir:
            return Path(self.browser.profile_dir).expanduser().resolve()
        return self.resolved_data_dir() / "browser"

    def second_brain_path(self) -> Path:
        return Path(self.secondbrain.path).expanduser().resolve()

    def preferences_path(self) -> Path:
        if self.secondbrain.preferences_file:
            return Path(self.secondbrain.preferences_file).expanduser().resolve()
        return self.second_brain_path() / "preferences.md"

    def project_directory(self) -> Path:
        if self.agent.directory:
            return Path(self.agent.directory).expanduser().resolve()
        return Path.cwd().resolve()

    def audiobook_inbox(self) -> Path:
        return self.audiobook.inbox_path(self.resolved_data_dir())

    def audiobook_outbox(self) -> Path:
        return self.audiobook.outbox_path(self.resolved_data_dir())

    def skills_path(self) -> Path:
        """Pasta das skills aprendidas (``[skills] dir`` ou dados/skills)."""
        if self.skills.dir.strip():
            return Path(self.skills.dir).expanduser().resolve()
        return self.resolved_data_dir() / "skills"

    def secrets_dir(self) -> Path:
        if self.secrets.dir.strip():
            return Path(self.secrets.dir).expanduser().resolve()
        from aya.secrets import default_dir

        return default_dir()

    def ensure_dirs(self) -> None:
        dirs = [self.resolved_data_dir(), self.log_dir()]
        if self.audiobook.enabled:
            # A pasta de entrada precisa existir para a pessoa simplesmente
            # arrastar PDFs para ela.
            dirs += [self.audiobook_inbox(), self.audiobook_outbox()]
        for path in dirs:
            path.mkdir(parents=True, exist_ok=True)

    def public_dict(self) -> dict[str, Any]:
        data = self.model_dump()
        if data.get("agent", {}).get("api_key"):
            data["agent"]["api_key"] = "***"
        for field in ("access_token", "verify_token"):
            if data.get("whatsapp", {}).get(field):
                data["whatsapp"][field] = "***"
        if data.get("telegram", {}).get("bot_token"):
            data["telegram"]["bot_token"] = "***"
        if data.get("secondbrain", {}).get("embed_api_key"):
            data["secondbrain"]["embed_api_key"] = "***"
        if data.get("serve", {}).get("token"):
            data["serve"]["token"] = "***"
        if data.get("serve", {}).get("control_token"):
            data["serve"]["control_token"] = "***"
        return data

    # ------------------------------------------------------------------ load
    @classmethod
    def load(
        cls, config_path: str | Path | None = None, env: dict[str, str] | None = None
    ) -> Config:
        real_env = env is None
        if real_env:
            _migrate_legacy_locations()
        env = dict(os.environ if env is None else env)
        _load_dotenv(cls.default_dotenv_path(), env)
        _alias_legacy_env(env)
        if real_env:
            # Deixa o que veio do .env visivel para subprocessos (ferramenta
            # de shell, CLIs filhas) sem sobrescrever o ambiente existente.
            _export_env(env)

        path = Path(config_path).expanduser() if config_path else cls.default_config_path()
        raw: dict[str, Any] = {}
        if path.is_file():
            with path.open("rb") as fh:
                raw = tomllib.load(fh)

        _migrate_legacy_config(raw)
        _migrate_legacy_model(raw)
        _apply_env(raw, env)

        # Perfil pessoal (``profile.toml``): secoes que o nucleo nao conhece.
        # O config local ganha secao por secao, entao ajuste de maquina nao e
        # sobrescrito pelo arquivo portatil.
        try:
            do_perfil = profile_mod.load(cls())
        except ValueError:
            # Perfil quebrado nao impede o app de abrir: o `aya doctor` mostra
            # o erro. O config local continua valendo.
            do_perfil = {}
        if do_perfil:
            raw = profile_mod.merge(do_perfil, raw)

        # Perfil pessoal (repo privado) registra as capacidades opcionais aqui:
        # personas extras, ferramentas, skills, automacoes e mixins. Sem ele, o
        # nucleo segue generico — ver ``aya/capabilities.py``. A config so
        # passa adiante na segunda chamada (a primeira, no `cli.main`, monta o
        # parser antes de existir config).
        capabilities.ensure_loaded()

        conhecidas = set(cls.model_fields)
        extras = {k: v for k, v in raw.items() if k not in conhecidas and isinstance(v, dict)}
        cfg = cls.model_validate({k: v for k, v in raw.items() if k not in extras})
        cfg.extras = extras
        cfg.config_file = str(path)
        # As secoes do perfil recebem os defaults e o override do ambiente/.env
        # aqui, quando existem; sem perfil e no-op.
        capabilities.configure(cfg)
        cfg.ensure_dirs()
        return cfg
