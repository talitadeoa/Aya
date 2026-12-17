"""Notifications: the one channel through which Aya interrupts the user."""

from __future__ import annotations

from ..models import Notification, map_notification, new_id, now_iso


class NotificationService:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db
        self.bus = ctx.bus

    async def create(self, *, title: str, body: str = "", level: str = "info",
                     source: str = "aya", session_id: str | None = None) -> Notification:
        nid = new_id("n")
        await self.db.execute(
            "INSERT INTO notifications(id,title,body,level,source,read,session_id,created_at)"
            " VALUES(?,?,?,?,?,0,?,?)",
            (nid, title[:200], body, level, source, session_id, now_iso()),
        )
        row = await self.db.fetchone("SELECT * FROM notifications WHERE id=?", (nid,))
        note = map_notification(row)
        self.bus.publish("notification.created", note.model_dump())
        return note

    async def get(self, notification_id: str) -> Notification | None:
        row = await self.db.fetchone("SELECT * FROM notifications WHERE id=?", (notification_id,))
        return map_notification(row) if row else None

    async def list(self, *, unread_only: bool = False, limit: int = 50) -> list[Notification]:
        sql = "SELECT * FROM notifications"
        if unread_only:
            sql += " WHERE read=0"
        sql += " ORDER BY created_at DESC LIMIT ?"
        return [map_notification(r) for r in await self.db.fetchall(sql, (limit,))]

    async def mark_read(self, notification_id: str) -> None:
        await self.db.execute("UPDATE notifications SET read=1 WHERE id=?", (notification_id,))
        self.bus.publish("notification.updated", {"id": notification_id, "read": 1})

    async def link_session(self, notification_id: str, session_id: str) -> None:
        await self.db.execute(
            "UPDATE notifications SET session_id=? WHERE id=?", (session_id, notification_id)
        )
        self.bus.publish("notification.updated", {"id": notification_id, "session_id": session_id})

    async def mark_all_read(self) -> None:
        await self.db.execute("UPDATE notifications SET read=1 WHERE read=0")
        self.bus.publish("notification.updated", {"all": True})

    async def unread_count(self) -> int:
        return int(await self.db.scalar("SELECT COUNT(*) FROM notifications WHERE read=0", (), 0))
