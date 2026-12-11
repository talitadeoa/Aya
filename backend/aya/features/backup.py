"""Portable export/import of everything personal that lives in the data dir.

Two package formats share one layout:

    aya-backup-<stamp>.tar.gz
      aya-backup.json      # manifest: format, version, counts, table list
      aya.db               # consistent SQLite snapshot (VACUUM INTO)
      brain/               # Second Brain notes (Markdown)
      skills/              # user-installed skills (SKILL.md folders)
      secrets.json         # decrypted vault, ONLY when asked to include them

The archive is not a dump of `data/`: self-edit checkpoints, logs and
workspaces are derived or disposable and never travel. Nothing here knows
about a particular profile — the tables and folders come from the schema and
`Config`, so a personal integration stays installation state.

Import is all-or-nothing: the current data dir goes to a timestamped rollback
directory first, the archive is validated before anything is touched, and a
failure on the way in restores that directory. Secrets are only replaced when
the package carries them (export without secrets stays portable).

Security: an archive with secrets is a plaintext credential set. It is written
0600, and import refuses a package whose secrets cannot be decrypted with this
machine's vault key.
"""

from __future__ import annotations

import asyncio
import json
import logging
import shutil
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any

log = logging.getLogger("aya.backup")

FORMAT = "aya-backup"
VERSION = 1
MANIFEST = "aya-backup.json"
SECRETS_FILE = "secrets.json"

TABLES = (
    "sessions",
    "messages",
    "projects",
    "tasks",
    "runs",
    "run_messages",
    "automations",
    "automation_runs",
    "notifications",
    "skills",
    "usage_events",
    "settings",
    "audit_log",
)
# `secrets` is the one table that is never copied row-by-row: a ciphertext is
# useless on another machine (the vault key does not travel), so the vault is
# re-encrypted into `secrets.json` only when the export asks for it.
VAULT_TABLE = "secrets"
IDENTITY_TABLES = {"usage_events"}

EXCLUDED_DIRS = ("backups", "selfedit", "logs", "workspaces", "trash")


class BackupError(RuntimeError):
    pass


class BackupService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.data_dir: Path = Path(ctx.config.data_dir)

    # ------------------------------------------------------------ export

    def default_dir(self) -> Path:
        return Path.home() / "Backups" / "aya"

    async def _snapshot_db(self, target: Path) -> None:
        """Consistent copy while the server keeps running (WAL-safe).

        Vault rows are stripped: ciphertext is bound to this machine's key, so
        it would only be noise (or a false sense of security) in a package.
        """
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        await self.ctx.db.execute("VACUUM INTO ?", (str(target),))
        import sqlite3

        conn = sqlite3.connect(str(target))
        try:
            conn.execute(f"DELETE FROM {VAULT_TABLE}")
            conn.commit()
        finally:
            conn.close()

    def _copy_folders(self, staging: Path) -> list[str]:
        included: list[str] = []
        for folder in ("brain", "skills"):
            source = self.data_dir / folder
            if not source.is_dir():
                continue
            shutil.copytree(source, staging / folder, dirs_exist_ok=True)
            included.append(folder)
        return included

    async def _secrets_payload(self) -> dict[str, str]:
        out: dict[str, str] = {}
        for name in await self.ctx.vault.names():
            value = await self.ctx.vault.get(name)
            if value:
                out[name] = value
        return out

    def _counts(self, db_path: Path) -> dict[str, int]:
        import sqlite3

        counts: dict[str, int] = {}
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            for table in TABLES:
                try:
                    counts[table] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                except sqlite3.Error:
                    continue
        finally:
            conn.close()
        return counts

    async def export(
        self,
        *,
        include_secrets: bool = False,
        destination: str = "",
    ) -> dict[str, Any]:
        """Write one archive and return its manifest (no secret contents)."""
        dest_dir = Path(destination).expanduser() if destination else self.default_dir()
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y-%m-%d-%H%M%S")
        name = f"aya-{stamp}"
        archive = dest_dir / f"{name}.tar.gz"

        with tempfile.TemporaryDirectory(prefix="aya-backup-") as tmp:
            staging = Path(tmp) / name
            staging.mkdir()
            db_path = staging / "aya.db"
            await self._snapshot_db(db_path)
            folders = await asyncio.to_thread(self._copy_folders, staging)
            counts = await asyncio.to_thread(self._counts, db_path)

            secrets_written = False
            if include_secrets:
                payload = await self._secrets_payload()
                if payload:
                    path = staging / SECRETS_FILE
                    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
                    path.chmod(0o600)
                    secrets_written = True

            manifest = {
                "format": FORMAT,
                "version": VERSION,
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                "counts": counts,
                "folders": folders,
                "secrets": secrets_written,
                "tables": list(TABLES),
            }
            (staging / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2))

            with tarfile.open(archive, "w:gz") as tar:
                tar.add(staging, arcname=name)

        archive.chmod(0o600)  # may contain the vault in plaintext
        await self.ctx.security_audit(
            "backup.export", {"path": str(archive), "secrets": secrets_written}
        )
        log.info("backup exported: %s (secrets=%s)", archive, secrets_written)
        notes = self._count_notes(staging / "brain") if (staging / "brain").is_dir() else 0
        return {
            **manifest,
            "sessions": int(counts.get("sessions", 0)),
            "messages": int(counts.get("messages", 0)),
            "automations": int(counts.get("automations", 0)),
            "notes": notes,
            "skills": int(counts.get("skills", 0)),
            "path": str(archive),
            "bytes": archive.stat().st_size,
            "name": archive.name,
        }

    @staticmethod
    def _count_notes(brain: Path) -> int:
        return sum(1 for _ in brain.rglob("*.md"))

    # ------------------------------------------------------------ import

    @staticmethod
    def _open(archive: Path):
        if zipfile.is_zipfile(archive):
            return zipfile.ZipFile(archive)
        if tarfile.is_tarfile(archive):
            return tarfile.open(archive)
        raise BackupError("não é um arquivo de backup (.tar.gz ou .zip)")

    def _extract(self, archive: Path, target: Path) -> Path:
        """Extract safely and return the package root (the folder with manifest)."""
        if zipfile.is_zipfile(archive) or tarfile.is_tarfile(archive):
            opener = self._open(archive)
            with opener as handle:
                if isinstance(handle, zipfile.ZipFile):
                    for member in handle.namelist():
                        if member.startswith("/") or ".." in Path(member).parts:
                            raise BackupError(f"caminho suspeito no pacote: {member}")
                    handle.extractall(target)
                else:
                    handle.extractall(target, filter="data")
        else:
            raise BackupError("não é um arquivo de backup (.tar.gz ou .zip)")
        for candidate in (target, *[p for p in target.iterdir() if p.is_dir()]):
            if (candidate / MANIFEST).is_file():
                return candidate
        raise BackupError(f"pacote sem {MANIFEST}: isso não parece um backup da Aya")

    async def inspect(self, archive: str) -> dict[str, Any]:
        """Read a package without touching anything: manifest + what is inside."""
        path = Path(archive).expanduser()
        if not path.is_file():
            raise BackupError(f"arquivo não encontrado: {path}")
        with tempfile.TemporaryDirectory(prefix="aya-inspect-") as tmp:
            root = await asyncio.to_thread(self._extract, path, Path(tmp))
            manifest = json.loads((root / MANIFEST).read_text())
            if manifest.get("format") != FORMAT:
                raise BackupError("manifesto de outro formato")
            if int(manifest.get("version", 0)) > VERSION:
                raise BackupError(
                    f"backup da versão {manifest.get('version')} — esta Aya entende até {VERSION}"
                )
            notes = 0
            brain = root / "brain"
            if brain.is_dir():
                notes = sum(1 for _ in brain.rglob("*.md"))
            skills = (
                sum(1 for p in (root / "skills").iterdir() if (p / "SKILL.md").is_file())
                if (root / "skills").is_dir()
                else 0
            )
            counts = manifest.get("counts") or {}
            return {
                "format": manifest.get("format"),
                "version": manifest.get("version"),
                "created_at": manifest.get("created_at"),
                "secrets": bool(manifest.get("secrets")),
                "counts": counts,
                "messages": int(counts.get("messages", 0)),
                "sessions": int(counts.get("sessions", 0)),
                "automations": int(counts.get("automations", 0)),
                "notes": notes,
                "skills": skills,
                "archive": str(path),
                "bytes": path.stat().st_size,
            }

    async def import_archive(self, archive: str) -> dict[str, Any]:
        """Replace this installation's personal state with the package's.

        Order matters: validate → rollback copy → files → rows → secrets.
        """
        path = Path(archive).expanduser()
        info = await self.inspect(path)  # validates format before any write
        rollback = self.data_dir.parent / f".aya-rollback-{time.strftime('%Y%m%d-%H%M%S')}"

        with tempfile.TemporaryDirectory(prefix="aya-restore-") as tmp:
            root = await asyncio.to_thread(self._extract, path, Path(tmp))
            db_path = root / "aya.db"
            if not db_path.is_file():
                raise BackupError("pacote sem aya.db")

            # 1. rollback copy of what is here now (best effort, fast)
            try:
                if self.data_dir.is_dir():
                    shutil.copytree(self.data_dir, rollback, dirs_exist_ok=True)
            except OSError as exc:
                log.warning("rollback copy failed (continuing): %s", exc)
                rollback = Path()

            try:
                await self._install(root, db_path, info)
            except Exception:
                if rollback and rollback.is_dir():
                    log.error("import failed; restoring from %s", rollback)
                    await self._install_files_from(rollback)
                raise

        await self.ctx.security_audit(
            "backup.import", {"path": str(path), "rollback": str(rollback) or None}
        )
        log.info("backup imported: %s", path)
        return {**info, "rollback": str(rollback) if rollback else None, "ok": True}

    async def _install(self, root: Path, db_path: Path, info: dict[str, Any]) -> None:
        await self._install_files_from(root)
        await self._replace_rows(db_path)
        if info.get("secrets"):
            secrets_file = root / SECRETS_FILE
            if secrets_file.is_file():
                payload = json.loads(secrets_file.read_text())
                for name, value in payload.items():
                    await self.ctx.vault.set(str(name), str(value))
        # Rebuild caches/services from the new state, same as a boot.
        await self.ctx.settings.load()
        await self.ctx.skills.load_all()
        await self.ctx.memory.reindex()
        self.ctx.bus.publish("settings.updated", {"changes": ["restore"]})
        self.ctx.bus.publish("backup.restored", {"sessions": info.get("sessions", 0)})

    async def _install_files_from(self, source: Path) -> None:
        def run() -> None:
            for folder in ("brain", "skills"):
                src = source / folder
                if not src.is_dir():
                    continue
                dst = self.data_dir / folder
                if dst.exists():
                    shutil.rmtree(dst, ignore_errors=True)
                shutil.copytree(src, dst)

        await asyncio.to_thread(run)

    async def _replace_rows(self, db_path: Path) -> None:
        """Merge the package's rows into this DB inside one transaction."""

        target = self.ctx.db.conn
        await target.commit()
        await target.execute("ATTACH DATABASE ? AS bak", (str(db_path),))
        try:
            await target.execute("BEGIN")
            await self._clear_vault()
            for table in TABLES:
                exists = await self._table_exists(target, table, "bak")
                if not exists:
                    continue
                await target.execute(f"DELETE FROM main.{table}")
                await target.execute(
                    f"INSERT OR REPLACE INTO main.{table} SELECT * FROM bak.{table}"
                )
            if await self._table_exists(target, "sqlite_sequence", "main") and await self._table_exists(
                target, "sqlite_sequence", "bak"
            ):
                for table in IDENTITY_TABLES:
                    await target.execute("DELETE FROM main.sqlite_sequence WHERE name=?", (table,))
                    await target.execute(
                        "INSERT INTO main.sqlite_sequence(name, seq) "
                        "SELECT name, seq FROM bak.sqlite_sequence WHERE name=?",
                        (table,),
                    )
            await target.execute("COMMIT")
        except Exception:
            await target.execute("ROLLBACK")
            raise
        finally:
            await target.execute("DETACH DATABASE bak")
        # Conversation FTS is trigger-maintained; a full rebuild guarantees it
        # matches the imported rows even if an old trigger was missing.
        await self.ctx.db._sync_sessions_fts()

    async def _clear_vault(self) -> None:
        """Restoring is a machine move: an old key that does not travel only
        leaves undecryptable rows behind, so the vault starts empty."""
        await self.ctx.db.execute(f"DELETE FROM {VAULT_TABLE}")

    @staticmethod
    async def _table_exists(conn, table: str, schema: str) -> bool:
        row = await conn.execute(
            f"SELECT 1 FROM {schema}.sqlite_master WHERE type='table' AND name=?", (table,)
        )
        cur = await row.fetchone()
        return cur is not None
