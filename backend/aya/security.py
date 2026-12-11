"""Secrets vault (Fernet at rest), path confinement and permission checks."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from .models import now_iso

log = logging.getLogger("aya.security")

# Secrets that configured providers need, by provider name.
PROVIDER_SECRETS = {
    "anthropic": ["ANTHROPIC_API_KEY"],
    "openai": ["OPENAI_API_KEY"],
    "google": ["GOOGLE_API_KEY"],
    "openrouter": ["OPENROUTER_API_KEY"],
    "commandcode": ["COMMANDCODE_API_KEY"],
    "opencode": ["OPENCODE_API_KEY"],
    "deepseek": ["DEEPSEEK_API_KEY"],
    "opendesign": ["OPENDESIGN_API_KEY"],
}
TELEGRAM_SECRETS = ["TELEGRAM_BOT_TOKEN"]
VOICE_SECRETS = ["OPENAI_API_KEY", "DEEPGRAM_API_KEY", "ELEVENLABS_API_KEY"]


class Vault:
    """Encrypted key/value store. The key file is created 0600 on first use."""

    def __init__(self, key_path: Path, db):
        self.db = db
        self.key_path = Path(key_path)

    def _fernet(self) -> Fernet:
        key = os.environ.get("AYA_SECRET_KEY")
        if not key:
            if self.key_path.exists():
                key = self.key_path.read_bytes().strip().decode()
            else:
                key = Fernet.generate_key().decode()
                self.key_path.parent.mkdir(parents=True, exist_ok=True)
                self.key_path.write_text(key)
                os.chmod(self.key_path, 0o600)
        return Fernet(key.encode() if isinstance(key, str) else key)

    async def set(self, name: str, value: str) -> None:
        token = self._fernet().encrypt(value.encode()).decode()
        await self.db.execute(
            "INSERT INTO secrets(name, ciphertext, updated_at) VALUES(?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET ciphertext=excluded.ciphertext, updated_at=excluded.updated_at",
            (name, token, now_iso()),
        )

    async def get(self, name: str) -> str | None:
        row = await self.db.fetchone("SELECT ciphertext FROM secrets WHERE name=?", (name,))
        if row is None:
            return None
        try:
            return self._fernet().decrypt(row["ciphertext"].encode()).decode()
        except InvalidToken:
            log.error("could not decrypt secret %s (key changed?)", name)
            return None

    async def delete(self, name: str) -> bool:
        await self.db.execute("DELETE FROM secrets WHERE name=?", (name,))
        return True

    async def names(self) -> list[str]:
        rows = await self.db.fetchall("SELECT name, updated_at FROM secrets ORDER BY name")
        return [r["name"] for r in rows]

    async def presence(self) -> dict[str, dict]:
        rows = await self.db.fetchall("SELECT name, updated_at FROM secrets ORDER BY name")
        return {r["name"]: {"set": True, "updated_at": r["updated_at"]} for r in rows}

    async def any_value(self, names: list[str]) -> str | None:
        for n in names:
            v = await self.get(n)
            if v:
                return v
        return None


def confine_path(root: Path, relative: str) -> Path:
    """Resolve `relative` under `root`; raise ValueError on escape."""
    root = Path(root).resolve()
    target = (root / relative).resolve()
    if target != root and root not in target.parents:
        raise ValueError(f"path escapes workspace: {relative}")
    return target


def safe_relpath(relative: str) -> str:
    """Normalise a brain-relative path; reject absolute and parent traversal."""
    p = Path(relative.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(f"invalid path: {relative}")
    return p.as_posix()


def redact(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "••••"
    return f"{value[:4]}…{value[-4:]}"


async def audit(db, action: str, detail: dict | None = None) -> None:
    await db.execute(
        "INSERT INTO audit_log(action, detail, created_at) VALUES(?,?,?)",
        (action, json.dumps(detail or {}, ensure_ascii=False), now_iso()),
    )
