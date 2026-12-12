"""Application settings: typed defaults, JSON persistence, change events."""

from __future__ import annotations

import copy
import json
import logging
from typing import Any

from ..events import EventBus
from ..models import now_iso

log = logging.getLogger("aya.settings")

DEFAULTS: dict[str, Any] = {
    "user_name": "there",
    "language": "pt",
    "theme": "aya",
    "models": {
        "economical": "anthropic:claude-haiku-5-5",
        "main": "anthropic:claude-opus-5-5",
        "complex": "anthropic:claude-opus-5-5",
        "subagent": "anthropic:claude-sonnet-5-5",
        "classifier": "anthropic:claude-haiku-5-5",
    },
    "provider_base_urls": {},
    # Providers the user explicitly added in Settings/onboarding (beyond those
    # that merely have a key from the environment). Keeps the panel to the
    # providers this person actually uses.
    "providers_added": [],
    "default_effort": "medium",
    "chat_max_tokens": 16000,
    "agent_max_tokens": 32000,
    "server_fallbacks": True,
    # Run brakes. Effort no longer caps steps; these do. 0 disables a budget.
    "agent_step_cap": 120,
    "run_max_cost_usd": 0.0,
    "run_max_seconds": 0,
    "proactivity": {
        "enabled": True,
        "min_interval_min": 120,
        "max_per_day": 4,
        "quiet_start": "23:00",
        "quiet_end": "07:30",
        "channels": ["web"],
    },
    "dreaming": {"enabled": True, "time": "02:02", "max_input_chars": 60000},
    "voice": {
        "silence_end_s": 2.2,
        "silence_exit_s": 25.0,
        "stt_provider": "auto",
        "tts_provider": "auto",
        "voice": "",
        "language": "",
        "rate": 1.0,
        # Local engine (faster-whisper): which model size to run. `small` is
        # the default — fast enough on a laptop, accurate enough for pt-BR.
        "stt_model": "small",
    },
    "memory": {"enabled": True, "recall_limit": 5, "context_chars": 24000},
    "telegram": {"allowed_user_ids": [], "reply_with_voice": True},
    "automations": {"tick_seconds": 30},
    "workspaces": {"default_dir": ""},
    "checkpoints": {"enabled": True, "max_per_day": 6},
    # Dock customization: sections the user chose to hide from the navigation.
    # Everything stays reachable (dock editor / mobile "Mais" / split pickers).
    "dock": {"hidden": []},
}


class SettingsService:
    def __init__(self, db, bus: EventBus):
        self.db = db
        self.bus = bus
        self._cache: dict[str, Any] = copy.deepcopy(DEFAULTS)
        self._loaded = False

    async def load(self) -> None:
        rows = await self.db.fetchall("SELECT key, value FROM settings")
        for row in rows:
            try:
                self._cache[row["key"]] = json.loads(row["value"])
            except (TypeError, ValueError):
                log.warning("bad settings value for %s", row["key"])
        self._loaded = True

    def get(self, key: str, default: Any = None) -> Any:
        if key in self._cache:
            return copy.deepcopy(self._cache[key])
        return copy.deepcopy(DEFAULTS.get(key, default))

    def all(self) -> dict[str, Any]:
        merged = copy.deepcopy(DEFAULTS)
        merged.update(copy.deepcopy(self._cache))
        return merged

    async def set(self, key: str, value: Any, *, publish: bool = True) -> None:
        self._cache[key] = value
        await self.db.execute(
            "INSERT INTO settings(key, value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        if publish:
            self.bus.publish("settings.updated", {"key": key, "value": value, "ts": now_iso()})

    async def patch(self, changes: dict[str, Any]) -> dict[str, Any]:
        for key, value in changes.items():
            if isinstance(value, dict) and isinstance(self.get(key), dict):
                merged = {**self.get(key), **value}
                await self.set(key, merged, publish=False)
            else:
                await self.set(key, value, publish=False)
        self.bus.publish("settings.updated", {"changes": list(changes), "ts": now_iso()})
        return self.all()
