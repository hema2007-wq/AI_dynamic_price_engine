from __future__ import annotations

import datetime as dt

import pytest

from app.guardrails import apply_guardrails, get_policy_config, route_proposal
from app.models import SKU, Location


@pytest.fixture()
def sku(db_session) -> SKU:
    location = Location(id=7001, store_type="a", assortment="a", source="real")
    db_session.add(location)
    db_session.flush()
    sku = SKU(
        location_id=7001,
        sku_code="SKU-G1",
        category="Dairy",
        base_price=10.0,
        base_cost=6.0,
        true_elasticity=-1.5,
        source="synthetic",
    )
    db_session.add(sku)
    db_session.commit()
    return sku


def test_default_policy_config_matches_spec(db_session):
    config = get_policy_config(db_session)
    assert config.floor_pct == 0.7
    assert config.ceiling_pct == 1.3
    assert config.max_change_pct == 0.10
    assert config.min_interval_days == 1


def test_price_within_bounds_only_rounded(db_session, sku):
    result = apply_guardrails(db_session, sku, candidate_price=10.05, current_price=10.0, cycle_date=dt.date(2014, 6, 1))

    assert not result.breach_reasons
    assert result.floor <= result.final_price <= result.ceiling
    # Rounded to a configured psychological ending.
    assert round(result.final_price % 1, 2) in (0.99, 0.95)


def test_candidate_above_ceiling_is_clipped_and_flagged(db_session, sku):
    # ceiling = 13.0
    result = apply_guardrails(db_session, sku, candidate_price=20.0, current_price=10.0, cycle_date=dt.date(2014, 6, 1))

    assert result.final_price <= result.ceiling + 1e-6
    assert any("ceiling" in r or "max_change_pct" in r for r in result.breach_reasons)


def test_candidate_below_floor_is_clipped_and_flagged(db_session, sku):
    # floor = 7.0
    result = apply_guardrails(db_session, sku, candidate_price=2.0, current_price=10.0, cycle_date=dt.date(2014, 6, 1))

    assert result.final_price >= result.floor - 1e-6
    assert any("floor" in r or "max_change_pct" in r for r in result.breach_reasons)


def test_max_change_pct_clips_large_single_cycle_move(db_session, sku):
    # Within floor/ceiling but a +50% jump exceeds max_change_pct=0.10.
    result = apply_guardrails(db_session, sku, candidate_price=15.0, current_price=10.0, cycle_date=dt.date(2014, 6, 1))

    assert result.final_price <= 10.0 * 1.10 + 0.5  # + slack for rounding to nearest .99/.95
    assert any("max_change_pct" in r for r in result.breach_reasons)


def test_reprice_within_min_interval_is_suppressed(db_session, sku):
    sku.last_price_change_date = dt.date(2014, 6, 1)
    result = apply_guardrails(db_session, sku, candidate_price=10.5, current_price=10.0, cycle_date=dt.date(2014, 6, 1))

    assert result.suppressed_min_interval is True
    assert result.final_price == result.current_price
    assert not result.was_changed


def test_never_publishes_unrounded_price(db_session, sku):
    result = apply_guardrails(db_session, sku, candidate_price=10.333333, current_price=10.0, cycle_date=dt.date(2014, 6, 1))
    cents = round((result.final_price * 100) % 100)
    assert cents in (99, 95)


def test_routing_low_impact_low_confidence_auto_applies(db_session):
    decision = route_proposal(db_session, expected_revenue_impact_pct=0.005, confidence_width=0.3)
    assert decision.route == "auto_apply"


def test_routing_high_impact_routes_to_approval_queue(db_session):
    decision = route_proposal(db_session, expected_revenue_impact_pct=0.10, confidence_width=0.3)
    assert decision.route == "approval_queue"


def test_routing_wide_confidence_routes_to_approval_queue(db_session):
    decision = route_proposal(db_session, expected_revenue_impact_pct=0.005, confidence_width=5.0)
    assert decision.route == "approval_queue"


def test_routing_thresholds_configurable_not_hardcoded(db_session):
    config = get_policy_config(db_session)
    config.auto_apply_max_impact_pct = 0.5
    db_session.commit()

    decision = route_proposal(db_session, expected_revenue_impact_pct=0.10, confidence_width=0.3)
    assert decision.route == "auto_apply"
