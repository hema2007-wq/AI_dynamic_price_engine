"""Context Agent: FR-6 -- calendar/holiday/promotion-status features for a
given SKU x Location x date, on request from the (future) Orchestrator.

Draws only from dataset-native fields already in `DailyRecord` (promo,
state/school holiday, day-of-week) plus derived calendar features -- no
live external signal (weather/events/competitor feed), per the PRD's
`[ASSUMPTION]` in §4.3. Read-only, like the Demand Analytics Agent: never
writes to any table.

Degradation: if the requested date has no `DailyRecord` (the source spec's
"context agent times out"/"no data for the date" failure mode -- here
surfaced as missing data rather than a network timeout, since there's no
external call to time out), the most recent *prior* date's context is
reused and the result is flagged `degraded=True` per FR-6's consequence,
rather than blocking the Pricing Cycle.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from sqlalchemy.orm import Session

from .fairness import ALLOWED_FEATURE_FIELDS, assert_allowed_fields
from .models import SKU, DailyRecord

# Every field this module reads/returns as a feature must be in the FR-10
# allow-list -- asserted once at import time so a future edit here that
# adds a disallowed column fails immediately, not just in CI.
CONTEXT_FEATURE_COLUMNS = [
    "day_of_week",
    "is_weekend",
    "promo",
    "school_holiday",
    "state_holiday_flag",
]
assert_allowed_fields(CONTEXT_FEATURE_COLUMNS)
assert CONTEXT_FEATURE_COLUMNS and set(CONTEXT_FEATURE_COLUMNS) <= ALLOWED_FEATURE_FIELDS


class NoContextHistoryError(ValueError):
    """A Location has no `DailyRecord` history at all -- nothing to serve,
    even degraded."""


@dataclass
class ContextFeatures:
    """FR-6 result. `degraded=True` means these features were carried
    forward from `source_date` (the nearest prior date with data) rather
    than read directly for the requested `date`."""

    sku_id: int
    location_id: int
    date: dt.date
    source_date: dt.date
    day_of_week: int
    is_weekend: bool
    promo: bool
    school_holiday: bool
    state_holiday: str
    state_holiday_flag: bool
    degraded: bool
    degraded_reason: str | None = None


def _daily_record_for(session: Session, location_id: int, date: dt.date) -> DailyRecord | None:
    return (
        session.query(DailyRecord)
        .filter(DailyRecord.location_id == location_id, DailyRecord.date == date)
        .one_or_none()
    )


def _nearest_prior_record(session: Session, location_id: int, date: dt.date) -> DailyRecord | None:
    return (
        session.query(DailyRecord)
        .filter(DailyRecord.location_id == location_id, DailyRecord.date <= date)
        .order_by(DailyRecord.date.desc())
        .first()
    )


def _to_features(sku_id: int, location_id: int, requested_date: dt.date, record: DailyRecord, degraded: bool, reason: str | None) -> ContextFeatures:
    return ContextFeatures(
        sku_id=sku_id,
        location_id=location_id,
        date=requested_date,
        source_date=record.date,
        day_of_week=record.day_of_week,
        is_weekend=record.day_of_week in (6, 7),
        promo=bool(record.promo),
        school_holiday=bool(record.school_holiday),
        state_holiday=record.state_holiday,
        state_holiday_flag=record.state_holiday not in ("0", None),
        degraded=degraded,
        degraded_reason=reason,
    )


def get_context(session: Session, sku_id: int, date: dt.date) -> ContextFeatures:
    """FR-6: calendar/holiday/promotion-status features for `sku_id` on
    `date`. Falls back to the nearest prior date's features (flagged
    `degraded=True`) if `date` has no `DailyRecord`; raises only if the
    SKU/Location has no history at all to fall back to.
    """
    sku = session.get(SKU, sku_id)
    if sku is None:
        raise NoContextHistoryError(f"SKU {sku_id} not found")

    record = _daily_record_for(session, sku.location_id, date)
    if record is not None:
        return _to_features(sku_id, sku.location_id, date, record, degraded=False, reason=None)

    fallback = _nearest_prior_record(session, sku.location_id, date)
    if fallback is None:
        raise NoContextHistoryError(
            f"Location {sku.location_id} has no DailyRecord on or before {date}"
        )
    reason = f"no DailyRecord for {date}; carried forward from {fallback.date}"
    return _to_features(sku_id, sku.location_id, date, fallback, degraded=True, reason=reason)
