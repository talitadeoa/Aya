"""Sessions and messages: persistence + event emission."""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel

from ..events import EventBus
from ..models import (
    Message,
    Session,
    SessionCreate,
    SessionUpdate,
    dumps,
    map_message,
    map_session,
    new_id,
    now_iso,
)
from .memory import _tokens

log = logging.getLogger("aya.sessions")

DEFAULT_TITLE = "Nova conversa"
CONTEXT_WINDOW=40  # messages sent to the model


class SessionSearchHit(BaseModel):
    session_id: str
    session_title: str
    message_id: str = ""
    role: str = ""
    excerpt: str = ""
    created_at: str | None = None
    score: float = 0.0


def _excerpt(query: str, text: str, width: int = 150) -> str:
    """One line of context centred on the first matched term."""
    flat = " ".join(text.split())
    if not flat:
        return ""
    lowered = flat.lower()
    hits = [found for found in (lowered.find(term) for term in _tokens(query)) if found >= 0]
    start = max(0, (min(hits) if hits else 0) - width // 3)
    end = min(len(flat), start + width)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(flat) else ""
    return f"{prefix}{flat[start:end].strip()}{suffix}"


class SessionService:
    def __init__(self, db, bus: EventBus):
        self.db = db
        self.bus = bus
        # Built on boot, triggered after a backfill in databases without it.
        self._search_ready = False

    async def _ensure_search_index(self) -> None:
        if self._search_ready:
            return
        await self.db._sync_sessions_fts()
        self._search_ready = True

    async def list(self, include_archived: bool = False) -> list[Session]:
        sql = "SELECT * FROM sessions"
        if not include_archived:
            sql += " WHERE archived=0"
        sql += " ORDER BY COALESCE(last_message_at, updated_at) DESC"
        return [map_session(r) for r in await self.db.fetchall(sql)]

    async def get(self, session_id: str) -> Session | None:
        row = await self.db.fetchone("SELECT * FROM sessions WHERE id=?", (session_id,))
        return map_session(row) if row else None

    async def search(self, query: str, limit: int = 12) -> list[SessionSearchHit]:
        """Full-text search over titles and message bodies (`sessions_fts_idx`).

        One row per session title plus one per message; a session whose title
        matched is reported once (with an empty `message_id`) and can then
        repeat for messages that also matched. Task threads (`task:<id>`) are
        machinery, not conversations, and are left out."""
        terms = _tokens(query)
        if not terms:
            return []
        await self._ensure_search_index()
        match = " OR ".join(f'"{term}"*' for term in terms)
        sql = (
            "SELECT f.session_id, f.message_id, f.role, s.title AS session_title, f.body, m.created_at,"
            " snippet(sessions_fts_idx, 4, '', '', '…', 22) AS excerpt,"
            " bm25(sessions_fts_idx, 0, 0, 0, 2.0, 1.0) AS score"
            " FROM sessions_fts_idx f"
            " JOIN sessions s ON s.id = f.session_id"
            " LEFT JOIN messages m ON m.id = f.message_id"
            " WHERE sessions_fts_idx MATCH ? AND s.archived = 0 AND s.title NOT LIKE 'task:%'"
            " ORDER BY score LIMIT ?"
        )
        try:
            rows = await self.db.fetchall(sql, (match, limit * 3))
        except Exception as exc:  # malformed FTS query fallback
            log.warning("session search failed: %s", exc)
            return []

        hits: list[SessionSearchHit] = []
        titled: set[str] = set()
        for row in rows:
            is_title_row = not row["message_id"]
            if is_title_row:
                if row["session_id"] in titled:
                    continue
                titled.add(row["session_id"])
            hits.append(
                SessionSearchHit(
                    session_id=row["session_id"],
                    session_title=row["session_title"],
                    message_id=row["message_id"] or "",
                    role=row["role"] or "",
                    excerpt="" if is_title_row else _excerpt(query, row["excerpt"] or row["body"] or ""),
                    created_at=row["created_at"],
                    score=-float(row["score"] or 0),
                )
            )
            if len(hits) >= limit:
                break
        return hits

    async def create(self, data: SessionCreate) -> Session:
        from ..models import now_iso as ts

        sid = new_id("s")
        now = ts()
        await self.db.execute(
            "INSERT INTO sessions(id,title,project_id,language,archived,created_at,updated_at)"
            " VALUES(?,?,?,?,0,?,?)",
            (sid, (data.title or DEFAULT_TITLE)[:200], data.project_id, data.language or "pt", now, now),
        )
        session = await self.get(sid)
        assert session is not None
        self.bus.publish("session.created", session.model_dump())
        return session

    async def update(self, session_id: str, data: SessionUpdate) -> Session | None:
        fields = data.model_dump(exclude_none=True)
        if fields:
            sets = ", ".join(f"{k}=?" for k in fields)
            await self.db.execute(
                f"UPDATE sessions SET {sets}, updated_at=? WHERE id=?",
                (*fields.values(), now_iso(), session_id),
            )
        session = await self.get(session_id)
        if session:
            self.bus.publish("session.updated", session.model_dump())
        return session

    async def delete(self, session_id: str) -> None:
        await self.db.execute("DELETE FROM messages WHERE session_id=?", (session_id,))
        await self.db.execute("DELETE FROM sessions WHERE id=?", (session_id,))
        self.bus.publish("session.deleted", {"id": session_id})

    async def touch_title(self, session_id: str, title: str) -> None:
        await self.db.execute(
            "UPDATE sessions SET title=?, updated_at=? WHERE id=?",
            (title[:200], now_iso(), session_id),
        )
        self.bus.publish("session.updated", {"id": session_id, "title": title[:200]})

    # ------------------------------------------------------------ messages

    async def messages(self, session_id: str, limit: int | None = None) -> list[Message]:
        sql = "SELECT * FROM messages WHERE session_id=? ORDER BY created_at ASC, rowid ASC"
        rows = await self.db.fetchall(sql, (session_id,))
        msgs = [map_message(r) for r in rows]
        return msgs[-limit:] if limit else msgs

    async def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        run_id: str | None = None,
        meta: dict[str, Any] | None = None,
        translated: str | None = None,
        lang: str | None = None,
    ) -> Message:
        mid = new_id("m")
        now = now_iso()
        await self.db.execute(
            "INSERT INTO messages(id,session_id,role,content,translated,lang,run_id,meta,created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (mid, session_id, role, content, translated, lang, run_id, dumps(meta or {}), now),
        )
        await self.db.execute(
            "UPDATE sessions SET updated_at=?, last_message_at=?, message_count=message_count+1 WHERE id=?",
            (now, now, session_id),
        )
        row = await self.db.fetchone("SELECT * FROM messages WHERE id=?", (mid,))
        assert row is not None
        message = map_message(row)
        self.bus.publish("message.created", message.model_dump())
        return message

    async def update_message(self, message_id: str, **fields: Any) -> None:
        if not fields:
            return
        if "meta" in fields and not isinstance(fields["meta"], str):
            fields["meta"] = dumps(fields["meta"])
        sets = ", ".join(f"{k}=?" for k in fields)
        await self.db.execute(f"UPDATE messages SET {sets} WHERE id=?", (*fields.values(), message_id))
        row = await self.db.fetchone("SELECT * FROM messages WHERE id=?", (message_id,))
        if row:
            self.bus.publish("message.updated", map_message(row).model_dump())

    async def delete_message(self, message_id: str) -> None:
        await self.db.execute("DELETE FROM messages WHERE id=?", (message_id,))

    async def context_messages(self, session_id: str, limit: int = CONTEXT_WINDOW) -> list[Message]:
        return await self.messages(session_id, limit=limit)

    async def count_for_project(self, project_id: str) -> int:
        return int(
            await self.db.scalar("SELECT COUNT(*) FROM sessions WHERE project_id=? AND archived=0", (project_id,), 0)
        )
