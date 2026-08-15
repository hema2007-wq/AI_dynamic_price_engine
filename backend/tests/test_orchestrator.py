from __future__ import annotations

import datetime as dt

from app.models import AuditLogEntry, Proposal
from app.orchestrator import Orchestrator


def test_full_cycle_runs_and_creates_proposal(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    orch = Orchestrator()

    result = orch.run_cycle(db_session, sku.id, dt.date(2014, 6, 1))

    assert result.status in ("auto_applied", "queued", "suppressed")
    assert result.proposal_id is not None
    proposal = db_session.get(Proposal, result.proposal_id)
    assert proposal is not None
    assert proposal.rationale_text.strip() != ""

    audit_entries = db_session.query(AuditLogEntry).filter_by(sku_id=sku.id).all()
    assert any(e.event_type == "cycle_started" for e in audit_entries)


def test_auto_applied_cycle_publishes_price(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    orch = Orchestrator()
    # Loosen routing thresholds so this cycle is guaranteed to auto-apply.
    from app.guardrails import get_policy_config

    config = get_policy_config(db_session)
    config.auto_apply_max_impact_pct = 1.0
    config.auto_apply_max_confidence_width = 100.0
    db_session.commit()

    result = orch.run_cycle(db_session, sku.id, dt.date(2014, 6, 1))

    assert result.status == "auto_applied"
    db_session.refresh(sku)
    assert sku.current_price == result.final_price
    assert sku.last_price_change_date == dt.date(2014, 6, 1)


def test_control_group_sku_is_skipped_never_priced(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    sku.is_control_group = True
    db_session.commit()
    orch = Orchestrator()

    result = orch.run_cycle(db_session, sku.id, dt.date(2014, 6, 1))

    assert result.status == "control_group_skipped"
    assert result.proposal_id is None
    db_session.refresh(sku)
    assert sku.current_price is None  # never published


def test_min_interval_suppresses_reprice(db_session, long_history_session):
    location, skus = long_history_session
    sku = skus[0]
    cycle_date = dt.date(2014, 6, 1)
    sku.last_price_change_date = cycle_date  # repriced today already
    db_session.commit()
    orch = Orchestrator()

    result = orch.run_cycle(db_session, sku.id, cycle_date)

    assert result.status == "suppressed"


def test_insufficient_history_fails_closed(db_session):
    """A SKU with no synthesized daily history at all -- both the context
    lookup and the demand-analytics calls have nothing to work with, so the
    cycle must fail closed rather than raise out of run_cycle."""
    from app.models import Location, SKU

    location = Location(id=6501, store_type="a", assortment="a", source="real")
    db_session.add(location)
    db_session.flush()
    sku = SKU(location_id=6501, sku_code="EMPTY-1", category="Dairy", base_price=5.0, base_cost=3.0, true_elasticity=-1.0, source="synthetic")
    db_session.add(sku)
    db_session.commit()

    orch = Orchestrator()
    result = orch.run_cycle(db_session, sku.id, dt.date(2014, 1, 1))

    assert result.status == "failed_closed"
    assert result.proposal_id is None
