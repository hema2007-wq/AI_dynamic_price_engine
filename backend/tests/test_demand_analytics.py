from __future__ import annotations

import ast
import datetime as dt
import inspect

import numpy as np
import pandas as pd
import pytest

from app import demand_analytics
from app.config import settings
from app.demand_analytics import (
    InsufficientDataError,
    _fit_ols_elasticity,
    _sku_feature_frame,
    _sort_quantiles,
    estimate_elasticity,
    forecast_quantiles,
)
from app.models import SKU, DailyRecord, Location, SKUDailyRecord


# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


def test_config_defaults_match_spec():
    assert settings.min_sku_obs == 30
    assert settings.forecast_horizon_days >= 1
    assert settings.forecast_holdout_days >= 1


# ---------------------------------------------------------------------------
# Shared: the estimator never reads SKU.true_elasticity as an input
# ---------------------------------------------------------------------------


def test_module_never_accesses_true_elasticity_attribute():
    """Frozen Intent: 'The estimator never reads SKU.true_elasticity as an
    input -- it is generation-only ground truth ... tests may compare
    against it for validation only.' Checked via the AST (not a raw string
    search) so the module's own docstrings/comments explaining *why* it's
    excluded don't trip a naive substring check -- this asserts no actual
    `x.true_elasticity` attribute-access node exists anywhere in the code."""
    source = inspect.getsource(demand_analytics)
    tree = ast.parse(source)
    accesses = [
        node for node in ast.walk(tree) if isinstance(node, ast.Attribute) and node.attr == "true_elasticity"
    ]
    assert not accesses, "demand_analytics.py must never read SKU.true_elasticity as a model input"


# ---------------------------------------------------------------------------
# FR-4: forecast_quantiles -- "Normal forecast" / "Quantile crossing" rows
# ---------------------------------------------------------------------------


def test_forecast_quantiles_orders_and_returns_wape_for_ample_history(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]

    result = forecast_quantiles(db_session, sku.id, horizon=7)

    assert result.sku_id == sku.id
    assert result.location_id == location.id
    assert result.p10 <= result.p50 <= result.p90
    assert result.wape is not None
    assert result.wape >= 0.0
    assert result.n_train_obs > 0
    assert result.n_holdout_obs > 0
    assert result.forecast_date == result.as_of_date + dt.timedelta(days=7)


def test_forecast_quantiles_uses_configured_default_horizon(db_session, long_history_session):
    _, skus = long_history_session
    result = forecast_quantiles(db_session, skus[0].id, horizon=None)
    assert result.horizon_days == settings.forecast_horizon_days


def test_forecast_quantiles_rejects_non_positive_horizon(db_session, long_history_session):
    _, skus = long_history_session
    with pytest.raises(ValueError):
        forecast_quantiles(db_session, skus[0].id, horizon=0)


def test_forecast_quantiles_raises_for_unknown_sku(db_session):
    with pytest.raises(InsufficientDataError):
        forecast_quantiles(db_session, sku_id=999999)


def test_sort_quantiles_fixes_crossing():
    """Directly exercises the sorting guard the I/O matrix's 'Quantile
    crossing' row requires: raw model output crossing p10 > p50 or
    p50 > p90 must come out non-decreasing."""
    p10 = np.array([5.0, 10.0, 1.0])
    p50 = np.array([3.0, 12.0, 1.0])  # crossed on row 0 (below p10)
    p90 = np.array([4.0, 8.0, 1.0])  # crossed on rows 0 and 1 (below p50)

    sorted_p10, sorted_p50, sorted_p90 = _sort_quantiles(p10, p50, p90)

    assert np.all(sorted_p10 <= sorted_p50)
    assert np.all(sorted_p50 <= sorted_p90)
    # Same multiset of values per row, just reordered -- not fabricated.
    for i in range(len(p10)):
        assert sorted(
            [sorted_p10[i], sorted_p50[i], sorted_p90[i]]
        ) == sorted([p10[i], p50[i], p90[i]])


# ---------------------------------------------------------------------------
# FR-5: estimate_elasticity -- "Normal elasticity" row
# ---------------------------------------------------------------------------


def test_estimate_elasticity_normal_returns_point_and_ci_not_fallback(db_session, long_history_session):
    _, skus = long_history_session
    sku = skus[0]

    result = estimate_elasticity(db_session, sku.id)

    assert result.is_fallback is False
    assert result.fallback_level is None
    assert result.ci_low <= result.point_estimate <= result.ci_high
    assert result.n_obs >= settings.min_sku_obs
    # Plausible range for a demand elasticity recovered from noisy data --
    # not asserted against true_elasticity (would violate the "never used
    # as model input, comparison-only" boundary, and this is a smoke test,
    # not a calibration test).
    assert -10.0 < result.point_estimate < 10.0


def test_estimate_elasticity_raises_for_unknown_sku(db_session):
    with pytest.raises(InsufficientDataError):
        estimate_elasticity(db_session, sku_id=999999)


# ---------------------------------------------------------------------------
# FR-5: "Thin SKU history" row -- category-level pooled fallback
# ---------------------------------------------------------------------------


def test_estimate_elasticity_thin_sku_falls_back_to_category_cross_location(db_session, long_history_factory):
    # Dairy is a "core" category (synthesize.py's CORE_CATEGORIES), so both
    # Locations are guaranteed to carry exactly one Dairy SKU each --
    # keeping the same-Location peer pool deterministically equal to just
    # the thin SKU itself (still thin), forcing the cross-Location branch.
    thin_location, thin_skus = long_history_factory(n_days=10, location_id=9101, seed=101)
    rich_location, rich_skus = long_history_factory(n_days=200, location_id=9102, seed=102)
    assert rich_location.id != thin_location.id

    thin_dairy = next(s for s in thin_skus if s.category == "Dairy")
    rich_dairy = next(s for s in rich_skus if s.category == "Dairy")
    assert rich_dairy.location_id != thin_dairy.location_id

    thin_df = _sku_feature_frame(db_session, thin_dairy.id)
    assert len(thin_df) < settings.min_sku_obs, "fixture should genuinely be thin for this test to mean anything"

    result = estimate_elasticity(db_session, thin_dairy.id)

    assert result.is_fallback is True
    assert result.fallback_level == "category_cross_location"
    assert result.fallback_note is not None
    assert "MIN_SKU_OBS" in result.fallback_note
    assert result.n_obs >= settings.min_sku_obs
    assert result.ci_low <= result.point_estimate <= result.ci_high


def test_estimate_elasticity_thin_sku_does_not_raise(db_session, long_history_factory):
    """I/O matrix: thin history must be flagged, never raise."""
    _, skus = long_history_factory(n_days=10, location_id=9201, seed=201)
    result = estimate_elasticity(db_session, skus[0].id)
    assert result.is_fallback is True


# ---------------------------------------------------------------------------
# FR-5: "Degenerate price variance" row
# ---------------------------------------------------------------------------


def test_fit_ols_elasticity_degenerate_price_variance_returns_wide_ci_without_raising():
    rng = np.random.default_rng(7)
    n = 60
    dates = [dt.date(2014, 1, 1) + dt.timedelta(days=i) for i in range(n)]
    price = 2.00 + rng.normal(0, 0.0001, size=n)  # near-zero variance
    quantity = np.maximum(50 + rng.normal(0, 5, size=n), 1.0)

    df = pd.DataFrame(
        {
            "date": dates,
            "price": price,
            "quantity": quantity,
            "day_of_week": [d.isoweekday() for d in dates],
            "promo": (np.arange(n) % 5 == 0).astype(int),
            "school_holiday": (np.arange(n) % 11 == 0).astype(int),
            "state_holiday_flag": (np.arange(n) % 20 == 0).astype(int),
        }
    )

    point, ci_low, ci_high, n_obs = _fit_ols_elasticity(df)

    assert n_obs == n
    assert np.isfinite(point)
    assert np.isfinite(ci_low) and np.isfinite(ci_high)
    assert ci_low <= point <= ci_high
    assert (ci_high - ci_low) > 5.0, "near-zero price variance should yield a deliberately wide CI"


def test_estimate_elasticity_degenerate_price_variance_end_to_end_does_not_raise(db_session):
    location = Location(id=9301, store_type="a", assortment="a", source="real")
    db_session.add(location)
    db_session.flush()

    sku = SKU(
        location_id=location.id,
        sku_code="STORE9301-DAIRY-1",
        category="Dairy",
        base_price=2.0,
        base_cost=1.5,
        true_elasticity=-0.4,
        source="synthetic",
    )
    db_session.add(sku)
    db_session.flush()

    rng = np.random.default_rng(55)
    base_date = dt.date(2014, 1, 1)
    for i in range(60):
        date = base_date + dt.timedelta(days=i)
        db_session.add(
            DailyRecord(
                location_id=location.id,
                date=date,
                day_of_week=date.isoweekday(),
                sales=1000.0,
                customers=100,
                open=1,
                promo=int(i % 5 == 0),
                state_holiday=("a" if i % 20 == 0 else "0"),
                school_holiday=int(i % 11 == 0),
                source="real",
            )
        )
        price = 2.00 + float(rng.normal(0, 0.0001))  # near-zero variance
        qty = max(50 + float(rng.normal(0, 5)), 1.0)
        db_session.add(
            SKUDailyRecord(
                sku_id=sku.id,
                date=date,
                price=round(price, 4),
                quantity=qty,
                price_variation_pct=0.0,
                demand_noise=1.0,
                source="synthetic",
            )
        )
    db_session.commit()

    result = estimate_elasticity(db_session, sku.id)

    assert result.is_fallback is False  # 60 obs >= default MIN_SKU_OBS=30
    assert np.isfinite(result.point_estimate)
    assert np.isfinite(result.ci_low) and np.isfinite(result.ci_high)
    assert result.ci_low <= result.ci_high
