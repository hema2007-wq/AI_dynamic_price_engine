from __future__ import annotations

import datetime as dt
import time

import numpy as np
import pytest

from app.replay import ReplayEngine
from app.synthesize import synthesize_all

SPEED = 0.05  # seconds per simulated day -- fast enough to keep tests quick


def wait_until(predicate, timeout=3.0, interval=0.01):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


@pytest.fixture()
def replayable_session_factory(ingested_session, session_factory):
    # ingested_session already has the fixture ingested against the shared engine;
    # also synthesize so replay events carry SKU-level rows too.
    synthesize_all(ingested_session, seed=7)
    ingested_session.commit()
    return session_factory


def test_replay_emits_rows_in_original_date_order(replayable_session_factory):
    engine = ReplayEngine(replayable_session_factory, speed=SPEED)
    assert engine.total_ticks == 4  # 4 distinct dates in the mini fixture

    engine.start()
    wait_until(lambda: len(engine.history) == engine.total_ticks, timeout=5.0)
    engine.stop()

    assert engine.history == sorted(engine.history)
    assert engine.history == [
        dt.date(2015, 7, 31),
        dt.date(2015, 8, 1),
        dt.date(2015, 8, 2),
        dt.date(2015, 8, 3),
    ]


def test_replay_emits_bundled_daily_and_sku_records(replayable_session_factory):
    events = []
    engine = ReplayEngine(replayable_session_factory, speed=SPEED, on_emit=events.append)

    engine.start()
    wait_until(lambda: len(events) == engine.total_ticks, timeout=5.0)
    engine.stop()

    first = events[0]
    assert first.date == dt.date(2015, 7, 31)
    assert len(first.daily_records) == 3  # all 3 stores traded that day
    assert len(first.sku_daily_records) > 0
    assert all(r.source == "real" for r in first.daily_records)
    assert all(r.source == "synthetic" for r in first.sku_daily_records)


def test_replay_configurable_speed_without_code_change(replayable_session_factory):
    fast = ReplayEngine(replayable_session_factory, speed=0.02)
    slow_start = time.time()
    fast.start()
    wait_until(lambda: len(fast.history) == fast.total_ticks, timeout=5.0)
    fast.stop()
    fast_elapsed = time.time() - slow_start

    # A larger `speed` value should take noticeably longer for the same
    # number of ticks -- proving speed is a runtime parameter, not baked in.
    slow = ReplayEngine(replayable_session_factory, speed=0.15)
    slow_start = time.time()
    slow.start()
    wait_until(lambda: len(slow.history) == slow.total_ticks, timeout=5.0)
    slow.stop()
    slow_elapsed = time.time() - slow_start

    assert slow_elapsed > fast_elapsed


def test_replay_pause_and_resume(replayable_session_factory):
    engine = ReplayEngine(replayable_session_factory, speed=SPEED)
    engine.start()

    wait_until(lambda: len(engine.history) >= 1, timeout=3.0)
    engine.pause()
    count_after_pause = len(engine.history)

    time.sleep(SPEED * 4)  # would have advanced multiple ticks if still running
    assert len(engine.history) == count_after_pause

    engine.resume()
    wait_until(lambda: len(engine.history) == engine.total_ticks, timeout=5.0)
    engine.stop()

    assert len(engine.history) == engine.total_ticks


def test_replay_reset_rewinds_to_start(replayable_session_factory):
    engine = ReplayEngine(replayable_session_factory, speed=SPEED)
    engine.start()

    wait_until(lambda: len(engine.history) >= 2, timeout=3.0)
    engine.reset()

    assert engine.current_index == 0
    assert engine.history == []

    # A repeatable demo: replay again from the start after reset.
    engine.start()
    wait_until(lambda: len(engine.history) == engine.total_ticks, timeout=5.0)
    engine.stop()
    assert engine.history[0] == dt.date(2015, 7, 31)
