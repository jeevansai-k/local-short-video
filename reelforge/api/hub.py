"""In-process event hub + background pumps for Server-Sent Events.

* job events: the worker writes rows into ``job_events``; one pump task polls the
  table and fans new rows out to all subscribers.
* resources / worker status: sampled every 2 s.
* downloads / scans: published directly by in-server services (thread-safe).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from typing import Any

from ..db import Database, loads

log = logging.getLogger(__name__)


class EventHub:
    def __init__(self, db: Database) -> None:
        self.db = db
        self.subscribers: set[asyncio.Queue] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.last_event_id = 0
        self.latest: dict[str, Any] = {}

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop
        row = self.db.query_one("SELECT MAX(id) AS m FROM job_events")
        self.last_event_id = int(row["m"] or 0) if row else 0

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=2000)
        self.subscribers.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.subscribers.discard(q)

    def _deliver(self, msg: dict[str, Any]) -> None:
        if msg.get("type") in ("resources", "worker"):
            self.latest[msg["type"]] = msg
        for q in list(self.subscribers):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:
                pass  # slow client: drop (it will resync via REST)

    def publish(self, msg: dict[str, Any]) -> None:
        """Thread-safe publish."""
        if self.loop is None:
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self._deliver(msg)
        else:
            self.loop.call_soon_threadsafe(self._deliver, msg)

    async def pump_job_events(self, stop: asyncio.Event, interval: float = 0.3) -> None:
        while not stop.is_set():
            try:
                rows = await asyncio.to_thread(
                    self.db.query, "SELECT * FROM job_events WHERE id > ? ORDER BY id LIMIT 500",
                    (self.last_event_id,))
                for r in rows:
                    self.last_event_id = max(self.last_event_id, int(r["id"]))
                    self._deliver({"type": "job_event", "id": r["id"], "job_id": r["job_id"], "ts": r["ts"],
                                   "event": r["type"], "stage": r["stage"], "level": r["level"],
                                   "message": r["message"], "data": loads(r["data"], {})})
            except Exception as exc:  # pragma: no cover
                log.debug("event pump error: %s", exc)
            try:
                await asyncio.wait_for(stop.wait(), timeout=interval)
            except TimeoutError:
                pass


def sse_format(msg: dict[str, Any], event: str | None = None, event_id: int | None = None) -> str:
    out = []
    if event_id is not None:
        out.append(f"id: {event_id}")
    if event:
        out.append(f"event: {event}")
    data = json.dumps(msg, ensure_ascii=False, default=str)
    out.append(f"data: {data}")
    return "\n".join(out) + "\n\n"


async def sse_stream(request, hub: EventHub, *, initial: list[str] | None = None,
                     filter_fn=None, keepalive: float = 15.0) -> AsyncIterator[str]:
    q = hub.subscribe()
    try:
        yield "retry: 3000\n\n"
        for chunk in initial or []:
            yield chunk
        last_ping = time.monotonic()
        while True:
            if await request.is_disconnected():
                break
            try:
                msg = await asyncio.wait_for(q.get(), timeout=1.0)
            except TimeoutError:
                if time.monotonic() - last_ping > keepalive:
                    last_ping = time.monotonic()
                    yield ": ping\n\n"
                continue
            if filter_fn is not None and not filter_fn(msg):
                continue
            event_id = msg.get("id") if msg.get("type") == "job_event" else None
            yield sse_format(msg, event=msg.get("type"), event_id=event_id)
    finally:
        hub.unsubscribe(q)
