"""FR-3: timed replay of the combined real + synthesized dataset.

Emits ingested/synthesized rows in original date order at a configurable
speed (seconds of wall-clock time per simulated day), as if the data were
arriving live. Supports pause/resume/reset so a demo is repeatable.

Deliberately has no knowledge of Pricing Cycles, agents, or FastAPI --
this spec only builds the engine itself (FR-3). `on_emit` is a plain
callback hook a later spec can wire up to trigger Pricing Cycles; here
it's also how tests observe what got emitted.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
from dataclasses import dataclass, field
from typing import Callable

from sqlalchemy.orm import Session

from .models import DailyRecord, SKUDailyRecord

logger = logging.getLogger(__name__)


@dataclass
class ReplayEvent:
    date: dt.date
    daily_records: list[DailyRecord]
    sku_daily_records: list[SKUDailyRecord]


OnEmit = Callable[[ReplayEvent], None]


class ReplayEngine:
    """Replays ingested/synthesized rows in date order at a configurable speed.

    `session_factory` is a zero-arg callable returning a new Session --
    the engine runs its emit loop on a background thread, so it needs to
    open its own DB session there rather than share the caller's.
    """

    def __init__(
        self,
        session_factory: Callable[[], Session],
        speed: float | None = None,
        on_emit: OnEmit | None = None,
    ):
        from .config import settings

        self.session_factory = session_factory
        self.speed = settings.replay_speed if speed is None else speed
        self.on_emit = on_emit or (lambda event: None)

        self._dates: list[dt.date] = self._load_dates()
        self._idx = 0
        self._running = threading.Event()  # set = actively emitting; clear = paused
        self._stop_flag = threading.Event()
        self._thread: threading.Thread | None = None
        self._state_lock = threading.Lock()

        # Observation history for callers/tests: dates emitted so far, in order.
        self.history: list[dt.date] = []

    def _load_dates(self) -> list[dt.date]:
        session = self.session_factory()
        try:
            rows = session.query(DailyRecord.date).distinct().order_by(DailyRecord.date).all()
            return [r[0] for r in rows]
        finally:
            session.close()

    @property
    def total_ticks(self) -> int:
        return len(self._dates)

    @property
    def current_index(self) -> int:
        with self._state_lock:
            return self._idx

    @property
    def is_running(self) -> bool:
        return self._running.is_set() and not self._stop_flag.is_set()

    @property
    def is_finished(self) -> bool:
        with self._state_lock:
            return self._idx >= len(self._dates)

    def _fetch_event(self, session: Session, day: dt.date) -> ReplayEvent:
        daily_records = session.query(DailyRecord).filter_by(date=day).all()
        sku_records = session.query(SKUDailyRecord).filter_by(date=day).all()
        return ReplayEvent(date=day, daily_records=daily_records, sku_daily_records=sku_records)

    def _run(self) -> None:
        session = self.session_factory()
        try:
            while not self._stop_flag.is_set():
                self._running.wait()  # blocks here while paused
                if self._stop_flag.is_set():
                    break

                with self._state_lock:
                    if self._idx >= len(self._dates):
                        break
                    day = self._dates[self._idx]

                event = self._fetch_event(session, day)
                try:
                    self.on_emit(event)
                except Exception:  # noqa: BLE001 - a bad callback must not kill the replay thread
                    logger.exception("on_emit callback raised for date %s", day)

                with self._state_lock:
                    self.history.append(day)
                    self._idx += 1

                self._stop_flag.wait(self.speed)  # sleep, but wake immediately on stop()
        finally:
            session.close()

    def start(self) -> None:
        """Start (or resume, if paused) emitting from the current position."""
        if self._thread is not None and self._thread.is_alive():
            self._running.set()
            return
        self._stop_flag.clear()
        self._running.set()
        self._thread = threading.Thread(target=self._run, daemon=True, name="replay-engine")
        self._thread.start()

    def pause(self) -> None:
        self._running.clear()

    def resume(self) -> None:
        self._running.set()

    def reset(self) -> None:
        """Stop replay and rewind to the start of the dataset's date range."""
        self.stop()
        with self._state_lock:
            self._idx = 0
            self.history = []

    def stop(self) -> None:
        was_running = self._thread is not None and self._thread.is_alive()
        self._stop_flag.set()
        self._running.set()  # wake the thread if it's blocked in _running.wait()
        if was_running:
            self._thread.join(timeout=max(self.speed, 1.0) + 2.0)
        self._thread = None

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout=timeout)
