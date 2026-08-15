"""FR-16: live streaming channel event bus.

The Orchestrator/replay wiring runs synchronously, often on the
ReplayEngine's background thread (see `replay.py`), while FastAPI's
WebSocket subscribers live on the asyncio event loop. `EventBus.publish`
is safe to call from any thread: it always records to `history` (a
REST-fallback/testable log, no event loop required) and, if a loop has
been registered via `bind_loop` (done at FastAPI startup), hands the event
to each subscriber queue with `call_soon_threadsafe` rather than assuming
the caller is already on that loop.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from typing import Any

HISTORY_LIMIT = 500


class EventBus:
    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue] = set()
        self._lock = threading.Lock()
        self.history: deque[dict[str, Any]] = deque(maxlen=HISTORY_LIMIT)

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            self.history.append(event)
            subscribers = list(self._subscribers)
        if self._loop is None:
            return
        for queue in subscribers:
            self._loop.call_soon_threadsafe(queue.put_nowait, event)

    def subscribe(self) -> asyncio.Queue:
        queue: asyncio.Queue = asyncio.Queue()
        with self._lock:
            self._subscribers.add(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue) -> None:
        with self._lock:
            self._subscribers.discard(queue)


event_bus = EventBus()
