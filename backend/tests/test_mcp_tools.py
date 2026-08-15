from __future__ import annotations

import ast
import datetime as dt
import inspect

import pytest

from app import context_agent, demand_analytics, mcp_tools
from app.mcp_tools import (
    ControlGroupViolationError,
    DataQualityError,
    StaleDataError,
    _get_context_impl,
    _get_sku_snapshot_impl,
    _propose_price_change_impl,
    _publish_price_impl,
    _rollback_price_impl,
)
from app.models import SKU


# ---------------------------------------------------------------------------
# FR-13: permission boundary -- read-only agents can't reach the write side
# ---------------------------------------------------------------------------


def _referenced_names(module) -> set[str]:
    source = inspect.getsource(module)
    tree = ast.parse(source)
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name)} | {
        node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
    }


def test_context_agent_has_no_path_to_mcp_write_tools():
    names = _referenced_names(context_agent)
    assert "mcp_tools" not in names
    assert "publish_price" not in names
    assert "rollback_price" not in names


def test_demand_analytics_has_no_path_to_mcp_write_tools():
    names = _referenced_names(demand_analytics)
    assert "mcp_tools" not in names
    assert "publish_price" not in names
    assert "rollback_price" not in names


def test_read_and_write_tools_are_on_separate_mcp_servers():
    read_tool_names = {t.__name__ for t in [mcp_tools.get_sku_snapshot, mcp_tools.get_context_features, mcp_tools.get_demand_forecast, mcp_tools.get_elasticity_estimate]}
    write_tool_names = {t.__name__ for t in [mcp_tools.propose_price_change, mcp_tools.publish_price, mcp_tools.rollback_price]}
    assert read_tool_names.isdisjoint(write_tool_names)
    assert mcp_tools.read_server is not mcp_tools.write_server


# ---------------------------------------------------------------------------
# get_sku_snapshot: FR-12 sanity-check consequence (negative price / zero cost)
# ---------------------------------------------------------------------------


def test_snapshot_zero_cost_raises_data_quality_error(db_session):
    from app.models import Location

    db_session.add(Location(id=6001, store_type="a", assortment="a", source="real"))
    db_session.flush()
    sku = SKU(location_id=6001, sku_code="BAD-1", category="Dairy", base_price=2.0, base_cost=0.0, true_elasticity=-1.0, source="synthetic")
    db_session.add(sku)
    db_session.commit()

    with pytest.raises(DataQualityError):
        _get_sku_snapshot_impl(db_session, sku.id)


def test_snapshot_normal_sku_returns_dict(db_session, long_history_session):
    location, skus = long_history_session
    snapshot = _get_sku_snapshot_impl(db_session, skus[0].id)
    assert snapshot["sku_id"] == skus[0].id
    assert snapshot["current_price"] > 0


# ---------------------------------------------------------------------------
# get_context_features: FR-12 staleness consequence
# ---------------------------------------------------------------------------


def test_context_within_freshness_window_ok(db_session, long_history_session):
    location, skus = long_history_session
    ctx = _get_context_impl(db_session, skus[0].id, dt.date(2014, 3, 1))
    assert ctx["degraded"] is False


def test_context_beyond_staleness_threshold_raises(db_session, long_history_session):
    location, skus = long_history_session
    # long_history_session spans 200 days from 2014-01-01 (ends 2014-07-19).
    far_future = dt.date(2014, 7, 19) + dt.timedelta(days=60)
    with pytest.raises(StaleDataError):
        _get_context_impl(db_session, skus[0].id, far_future)


# ---------------------------------------------------------------------------
# Write side: propose_price_change / publish_price / rollback_price
# ---------------------------------------------------------------------------


def _propose_kwargs(sku_id: int, cycle_date: dt.date, route: str = "approval_queue") -> dict:
    return dict(
        sku_id=sku_id,
        cycle_date=cycle_date,
        current_price=10.0,
        candidate_price=10.5,
        final_price=10.99,
        elasticity_point=-1.2,
        elasticity_ci_low=-1.5,
        elasticity_ci_high=-0.9,
        forecast_p50=100.0,
        guardrail_breach_reasons="",
        suppressed_min_interval=False,
        context_degraded=False,
        route=route,
        routing_reason="test",
        rationale_text="Because reasons.",
        rationale_source="template",
    )


def test_propose_price_change_writes_proposal_and_audit_entry(db_session, long_history_session):
    location, skus = long_history_session
    proposal_id = _propose_price_change_impl(db_session, **_propose_kwargs(skus[0].id, dt.date(2014, 3, 1)))
    db_session.commit()

    from app.models import AuditLogEntry, Proposal

    proposal = db_session.get(Proposal, proposal_id)
    assert proposal is not None
    assert proposal.status == "pending_approval"

    audit_entries = db_session.query(AuditLogEntry).filter_by(proposal_id=proposal_id).all()
    assert any(e.event_type == "proposal_created" for e in audit_entries)


def test_propose_price_change_on_control_group_sku_raises(db_session, long_history_session):
    location, skus = long_history_session
    skus[0].is_control_group = True
    db_session.commit()

    with pytest.raises(ControlGroupViolationError):
        _propose_price_change_impl(db_session, **_propose_kwargs(skus[0].id, dt.date(2014, 3, 1)))


def test_publish_price_updates_sku_and_never_targets_control_group(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    _publish_price_impl(db_session, sku.id, 12.99, dt.date(2014, 3, 1), proposal_id=None, decided_by="test")
    db_session.commit()
    db_session.refresh(sku)
    assert sku.current_price == 12.99
    assert sku.last_price_change_date == dt.date(2014, 3, 1)

    sku.is_control_group = True
    db_session.commit()
    with pytest.raises(ControlGroupViolationError):
        _publish_price_impl(db_session, sku.id, 5.0, dt.date(2014, 3, 2), proposal_id=None, decided_by="test")


def test_publish_price_refuses_non_positive_price(db_session, long_history_session):
    location, skus = long_history_session
    with pytest.raises(DataQualityError):
        _publish_price_impl(db_session, skus[0].id, -1.0, dt.date(2014, 3, 1), proposal_id=None, decided_by="test")


def test_rollback_price_restores_previous_price(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    original = sku.live_price
    _publish_price_impl(db_session, sku.id, original + 5, dt.date(2014, 3, 1), proposal_id=None, decided_by="test")
    _rollback_price_impl(db_session, sku.id, original, dt.date(2014, 3, 2), reason="bad proposal")
    db_session.commit()
    db_session.refresh(sku)
    assert sku.current_price == original
