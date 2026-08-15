"""Wires the Replay Engine (FR-3) to the Orchestrator (FR-12): each replay
tick triggers one Pricing Cycle per SKU that has synthesized data for that
day, and publishes FR-16's streaming events (`cycle_result` per SKU,
`replay_tick` once per day) to the `EventBus`.

Kept as a thin adapter, per `replay.py`'s own docstring ("`on_emit` is a
plain callback hook a later spec can wire up") -- the Replay Engine still
has no knowledge of agents/orchestration, and the Orchestrator still has
no knowledge of replay/timers.
"""

from __future__ import annotations

import logging
from typing import Callable

from sqlalchemy.orm import Session

from .events import EventBus
from .orchestrator import Orchestrator
from .replay import OnEmit, ReplayEvent

logger = logging.getLogger(__name__)


def make_replay_on_emit(
    session_factory: Callable[[], Session],
    orchestrator: Orchestrator,
    event_bus: EventBus,
) -> OnEmit:
    def on_emit(event: ReplayEvent) -> None:
        session = session_factory()
        try:
            sku_ids = sorted({r.sku_id for r in event.sku_daily_records})
            for sku_id in sku_ids:
                try:
                    result = orchestrator.run_cycle(session, sku_id, event.date)
                except Exception:  # noqa: BLE001 - one SKU's failure must not stop the day's replay
                    logger.exception("Pricing Cycle raised for SKU %s on %s", sku_id, event.date)
                    continue
                event_bus.publish(
                    {
                        "type": "cycle_result",
                        "sku_id": sku_id,
                        "date": event.date.isoformat(),
                        "status": result.status,
                        "final_price": result.final_price,
                        "proposal_id": result.proposal_id,
                    }
                )
            event_bus.publish(
                {"type": "replay_tick", "date": event.date.isoformat(), "sku_count": len(sku_ids)}
            )
        finally:
            session.close()

    return on_emit
