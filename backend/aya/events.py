"""In-process pub/sub used by WS, SSE and internal listeners."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from dataclasses import dataclass, field
from typing import Any

log = logging.getLogger("aya.events")

QUEUE_SIZE = 1024


@dataclass
class Event:
    type: str
    payload: dict[str, Any]
    seq: int = 0
    ts: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {"type": self.type, "payload": self.payload, "seq": self.seq, "ts": self.ts}


class EventBus:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue[Event]] = set()
        self._seq = 0
        self._listeners: list = []  # async callables(event) for internal taps

    def subscribe(self) -> asyncio.Queue[Event]:
        q: asyncio.Queue[Event] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue[Event]) -> None:
        self._subs.discard(q)

    def on(self, callback) -> None:
        """Register a fire-and-forget internal listener (async callable)."""
        self._listeners.append(callback)

    def publish(self, type: str, payload: dict[str, Any] | None = None) -> None:
        self._seq += 1
        event = Event(type=type, payload=payload or {}, seq=self._seq)
        for q in list(self._subs):
            with contextlib.suppress(asyncio.QueueFull):  # slow consumer; drop oldest
                q.put_nowait(event)
        for cb in self._listeners:
            try:
                result = cb(event)
                if asyncio.iscoroutine(result):
                    task = asyncio.ensure_future(result)
                    task.add_done_callback(_log_listener_error)
            except Exception:  # never let a listener break the publisher
                log.exception("listener failed for %s", type)

    async def close(self) -> None:
        for q in list(self._subs):
            with contextlib.suppress(asyncio.QueueFull):
                q.put_nowait(Event(type="__close__", payload={}))
        self._subs.clear()


def _log_listener_error(task: asyncio.Task) -> None:
    if task.cancelled():
        return
    exc = task.exception()
    if exc:
        log.error("event listener error: %s", exc)
