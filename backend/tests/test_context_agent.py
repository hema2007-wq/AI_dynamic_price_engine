from __future__ import annotations

import datetime as dt

import pytest

from app.context_agent import NoContextHistoryError, get_context
from app.models import Location, SKU


def test_normal_context_returns_features_for_exact_date(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    ctx = get_context(db_session, sku.id, dt.date(2014, 3, 1))

    assert ctx.degraded is False
    assert ctx.source_date == dt.date(2014, 3, 1)
    assert ctx.day_of_week in range(1, 8)
    assert isinstance(ctx.promo, bool)
    assert isinstance(ctx.school_holiday, bool)
    assert isinstance(ctx.state_holiday_flag, bool)


def test_missing_date_falls_back_to_nearest_prior_and_flags_degraded(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    # long_history_session covers 200 days from 2014-01-01; a date well past
    # the end has no DailyRecord.
    future_date = dt.date(2015, 1, 1)
    ctx = get_context(db_session, sku.id, future_date)

    assert ctx.degraded is True
    assert ctx.date == future_date
    assert ctx.source_date < future_date
    assert "no DailyRecord" in ctx.degraded_reason


def test_unknown_sku_raises(db_session, long_history_session):
    with pytest.raises(NoContextHistoryError):
        get_context(db_session, sku_id=999999, date=dt.date(2014, 1, 1))


def test_location_with_no_history_raises(db_session):
    location = Location(id=8001, store_type="a", assortment="a", source="real")
    sku = SKU(
        location_id=8001,
        sku_code="TEST-1",
        category="Dairy",
        base_price=2.0,
        base_cost=1.2,
        true_elasticity=-1.5,
        source="synthetic",
    )
    db_session.add(location)
    db_session.flush()
    db_session.add(sku)
    db_session.commit()

    with pytest.raises(NoContextHistoryError):
        get_context(db_session, sku.id, dt.date(2014, 1, 1))
