"""SQLite access. One connection guarded by a lock; WAL; FTS5 for memory search."""

from __future__ import annotations

import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import aiosqlite

log = logging.getLogger("aya.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  project_id TEXT,
  language TEXT NOT NULL DEFAULT 'pt',
  archived INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  last_message_at TEXT,
  message_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
  id TEXT PRIMARY KEY,
  session_id TEXT NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  translated TEXT,
  lang TEXT,
  run_id TEXT,
  meta TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, created_at);

CREATE TABLE IF NOT EXISTS projects (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  category TEXT NOT NULL DEFAULT 'general',
  status TEXT NOT NULL DEFAULT 'active',
  goals TEXT NOT NULL DEFAULT '[]',
  repo_url TEXT,
  local_path TEXT,
  github_sync INTEGER NOT NULL DEFAULT 0,
  color TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY,
  project_id TEXT,
  parent_id TEXT,
  title TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'todo',
  priority INTEGER NOT NULL DEFAULT 2,
  effort TEXT NOT NULL DEFAULT 'medium',
  depends_on TEXT NOT NULL DEFAULT '[]',
  milestone TEXT,
  position INTEGER NOT NULL DEFAULT 0,
  due_at TEXT,
  run_status TEXT,
  last_run_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id, position);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);

CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  ref_id TEXT,
  session_id TEXT,
  state TEXT NOT NULL DEFAULT 'queued',
  effort TEXT NOT NULL DEFAULT 'medium',
  model TEXT,
  steps INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  usage TEXT NOT NULL DEFAULT '{}',
  result TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_runs_state ON runs(state);
CREATE INDEX IF NOT EXISTS idx_runs_ref ON runs(kind, ref_id);

CREATE TABLE IF NOT EXISTS automations (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'schedule',
  trigger TEXT NOT NULL DEFAULT '{}',
  action TEXT NOT NULL DEFAULT '{}',
  enabled INTEGER NOT NULL DEFAULT 1,
  last_run_at TEXT,
  next_run_at TEXT,
  last_status TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS automation_runs (
  id TEXT PRIMARY KEY,
  automation_id TEXT NOT NULL,
  state TEXT NOT NULL,
  output TEXT NOT NULL DEFAULT '',
  run_id TEXT,
  created_at TEXT NOT NULL,
  finished_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_automation_runs ON automation_runs(automation_id, created_at);

CREATE TABLE IF NOT EXISTS usage_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT,
  session_id TEXT,
  provider TEXT NOT NULL,
  model TEXT NOT NULL,
  input_tokens INTEGER NOT NULL DEFAULT 0,
  output_tokens INTEGER NOT NULL DEFAULT 0,
  cache_read_tokens INTEGER NOT NULL DEFAULT 0,
  cache_write_tokens INTEGER NOT NULL DEFAULT 0,
  cost_usd REAL NOT NULL DEFAULT 0,
  latency_ms INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL DEFAULT 'chat',
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_usage_created ON usage_events(created_at);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS secrets (
  name TEXT PRIMARY KEY,
  ciphertext TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notifications (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  body TEXT NOT NULL DEFAULT '',
  level TEXT NOT NULL DEFAULT 'info',
  source TEXT NOT NULL DEFAULT 'aya',
  read INTEGER NOT NULL DEFAULT 0,
  session_id TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notifications_read ON notifications(read, created_at);

CREATE TABLE IF NOT EXISTS skills (
  id TEXT PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  description TEXT NOT NULL DEFAULT '',
  version TEXT NOT NULL DEFAULT '0.1.0',
  enabled INTEGER NOT NULL DEFAULT 1,
  path TEXT NOT NULL DEFAULT '',
  tools TEXT NOT NULL DEFAULT '[]',
  permissions TEXT NOT NULL DEFAULT '[]',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS memory_fts (
  path TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '',
  updated_at TEXT,
  UNIQUE(path)
);

CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts_idx USING fts5(
  path UNINDEXED, title, body, category, tokenize='unicode61 remove_diacritics 2'
);

-- Conversation search: one indexed row per message (title is denormalised so a
-- Conversation search: one title row per session plus one row per message
-- (title kept empty there, so a title match is listed once, not per message).
-- Kept in sync by triggers, so every write path (REST, WS, CLI, Telegram)
-- indexes itself without service code.
CREATE TABLE IF NOT EXISTS sessions_fts_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);

CREATE VIRTUAL TABLE IF NOT EXISTS sessions_fts_idx USING fts5(
  session_id UNINDEXED, message_id UNINDEXED, role UNINDEXED, title, body,
  tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS sessions_fts_ai AFTER INSERT ON sessions BEGIN
  INSERT INTO sessions_fts_idx(session_id, message_id, role, title, body)
  VALUES (new.id, '', 'session', new.title, '');
END;

CREATE TRIGGER IF NOT EXISTS sessions_fts_au AFTER UPDATE OF title ON sessions BEGIN
  UPDATE sessions_fts_idx SET title = new.title WHERE session_id = new.id AND message_id = '';
END;

CREATE TRIGGER IF NOT EXISTS sessions_fts_ad AFTER DELETE ON sessions BEGIN
  DELETE FROM sessions_fts_idx WHERE session_id = old.id;
END;

CREATE TRIGGER IF NOT EXISTS messages_fts_ai AFTER INSERT ON messages BEGIN
  INSERT INTO sessions_fts_idx(session_id, message_id, role, title, body)
  VALUES (new.session_id, new.id, new.role, '', new.content);
END;

CREATE TRIGGER IF NOT EXISTS messages_fts_au AFTER UPDATE OF content ON messages BEGIN
  UPDATE sessions_fts_idx SET body = new.content WHERE message_id = old.id;
END;

CREATE TRIGGER IF NOT EXISTS messages_fts_ad AFTER DELETE ON messages BEGIN
  DELETE FROM sessions_fts_idx WHERE message_id = old.id;
END;

CREATE TABLE IF NOT EXISTS llm_cache (
  hash TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  value TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_llm_cache_kind ON llm_cache(kind);

CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  action TEXT NOT NULL,
  detail TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS run_messages (
  run_id TEXT NOT NULL,
  seq INTEGER NOT NULL,
  role TEXT NOT NULL,
  content TEXT NOT NULL,
  PRIMARY KEY(run_id, seq)
);
"""


class Database:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        if self._conn is not None:
            return
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(self.path)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL")
        await conn.execute("PRAGMA foreign_keys=ON")
        await conn.execute("PRAGMA busy_timeout=5000")
        self._conn = conn
        await self.migrate()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database not connected")
        return self._conn

    async def migrate(self) -> None:
        await self.conn.executescript(SCHEMA)
        await self.conn.commit()
        await self._column_migrations()
        await self._backfill_fts()
        await self._sync_sessions_fts()

    async def _column_migrations(self) -> None:
        # Additive migrations for databases created by earlier versions.
        wanted = {
            "sessions": {"language": "TEXT NOT NULL DEFAULT 'pt'"},
            "messages": {"translated": "TEXT", "lang": "TEXT"},
            "projects": {"color": "TEXT"},
            "automations": {"next_run_at": "TEXT"},
            "tasks": {"due_at": "TEXT"},
            "notifications": {"session_id": "TEXT"},
        }
        for table, cols in wanted.items():
            async with self.conn.execute(f"PRAGMA table_info({table})") as cur:
                have = {r["name"] for r in await cur.fetchall()}
            for col, decl in cols.items():
                if col not in have:
                    await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
                    log.info("migrated %s: added %s", table, col)
        await self.conn.commit()

    async def _backfill_fts(self) -> None:
        # memory_fts is filled by MemoryService on boot; nothing to do here.
        return None

    _sessions_fts_ready = False

    async def _sync_sessions_fts(self) -> None:
        """Build the conversation index once, for databases predating it.

        Triggers keep it current from then on; the flag also covers databases
        that already had the tables (empty index, no flag)."""
        if self._sessions_fts_ready:
            return
        self._sessions_fts_ready = True
        done = await self.scalar("SELECT value FROM sessions_fts_meta WHERE key='built'")
        if done == "2":
            return
        await self.conn.execute("DELETE FROM sessions_fts_idx")
        await self.conn.execute(
            "INSERT INTO sessions_fts_idx(session_id, message_id, role, title, body)"
            " SELECT m.session_id, m.id, m.role, '', m.content FROM messages m"
        )
        await self.conn.execute(
            "INSERT INTO sessions_fts_idx(session_id, message_id, role, title, body)"
            " SELECT id, '', 'session', title, '' FROM sessions"
        )
        await self.conn.execute(
            "INSERT OR REPLACE INTO sessions_fts_meta(key, value) VALUES('built', '2')"
        )
        await self.conn.commit()
        log.info("built conversation search index")

    # ------------------------------------------------------------ helpers

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> int:
        cur = await self.conn.execute(sql, tuple(params))
        await self.conn.commit()
        return cur.lastrowid or 0

    async def executemany(self, sql: str, seq: Iterable[Iterable[Any]]) -> None:
        await self.conn.executemany(sql, [tuple(p) for p in seq])
        await self.conn.commit()

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        async with self.conn.execute(sql, tuple(params)) as cur:
            return await cur.fetchone()

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        async with self.conn.execute(sql, tuple(params)) as cur:
            return list(await cur.fetchall())

    async def scalar(self, sql: str, params: Iterable[Any] = (), default: Any = None) -> Any:
        row = await self.fetchone(sql, params)
        if row is None:
            return default
        return row[0] if row[0] is not None else default
