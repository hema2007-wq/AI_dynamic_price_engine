from __future__ import annotations

import datetime as dt

import pytest

from app.demand_analytics import ElasticityEstimate, QuantileForecast
from app.models import SKU
from app.price_optimizer import compute_optimal_price


def _sku(base_cost=1.0, base_price=2.0) -> SKU:
    return SKU(
        id=1,
        location_id=1,
        sku_code="SKU-1",
        category="Dairy",
        base_price=base_price,
        base_cost=base_cost,
        true_elasticity=-1.5,
        source="synthetic",
    )


def _forecast(p50=100.0) -> QuantileForecast:
    return QuantileForecast(
        sku_id=1,
        location_id=1,
        horizon_days=7,
        as_of_date=dt.date(2014, 1, 1),
        forecast_date=dt.date(2014, 1, 8),
        p10=p50 * 0.8,
        p50=p50,
        p90=p50 * 1.2,
        wape=0.1,
        pinball_loss=0.05,
        n_train_obs=100,
        n_holdout_obs=14,
    )


def _elasticity(point=-1.5, ci_low=-1.8, ci_high=-1.2, n_obs=50) -> ElasticityEstimate:
    return ElasticityEstimate(sku_id=1, point_estimate=point, ci_low=ci_low, ci_high=ci_high, n_obs=n_obs)


def test_deterministic_same_inputs_same_price():
    sku = _sku()
    elasticity = _elasticity()
    forecast = _forecast()

    r1 = compute_optimal_price(sku, elasticity, forecast, current_price=1.99)
    r2 = compute_optimal_price(sku, elasticity, forecast, current_price=1.99)

    assert r1.candidate_price == r2.candidate_price
    assert r1.unclipped_lerner_price == r2.unclipped_lerner_price


def test_normal_elastic_demand_produces_finite_price():
    sku = _sku(base_cost=1.0)
    elasticity = _elasticity(point=-2.0, ci_low=-2.3, ci_high=-1.7)
    forecast = _forecast()

    result = compute_optimal_price(sku, elasticity, forecast, current_price=1.99)

    assert result.candidate_price > 0
    assert result.unclipped_lerner_price == pytest.approx(1.0 * -2.0 / (1 + -2.0))


def test_inelastic_demand_does_not_raise_and_returns_finite_price():
    """FR-7: eps >= -1 (inelastic) is the 'raise the price indefinitely'
    mathematical optimum -- must still return a finite candidate, left for
    Guardrails to bound."""
    sku = _sku(base_cost=1.0)
    elasticity = _elasticity(point=-0.5, ci_low=-0.9, ci_high=-0.1)
    forecast = _forecast()

    result = compute_optimal_price(sku, elasticity, forecast, current_price=1.99)

    assert result.candidate_price == result.candidate_price  # not NaN
    assert abs(result.candidate_price) < float("inf")


def test_unit_elastic_singularity_does_not_raise():
    sku = _sku(base_cost=1.0)
    elasticity = _elasticity(point=-1.0, ci_low=-1.1, ci_high=-0.9)
    forecast = _forecast()

    result = compute_optimal_price(sku, elasticity, forecast, current_price=1.99)

    assert abs(result.candidate_price) < float("inf")


def test_wide_confidence_interval_shrinks_allowed_move_vs_narrow():
    sku = _sku(base_cost=1.0)
    forecast = _forecast()
    narrow = compute_optimal_price(sku, _elasticity(ci_low=-1.51, ci_high=-1.49), forecast, current_price=1.99)
    wide = compute_optimal_price(sku, _elasticity(ci_low=-3.0, ci_high=0.0), forecast, current_price=1.99)

    assert wide.allowed_move_pct < narrow.allowed_move_pct
    assert abs(wide.candidate_price - wide.current_price) <= abs(narrow.candidate_price - narrow.current_price) + 1e-9
