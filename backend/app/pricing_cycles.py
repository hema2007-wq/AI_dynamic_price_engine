"""Pricing Cycle aggregation for the dashboard's Pricing Cycles page (UI
spec section 9). There is no dedicated PricingCycle table -- a "cycle" is
simply every SKU processed for a given `cycle_date`, which the
Orchestrator (orchestrator.py) already logs to `AuditLogEntry` (a
`cycle_started` entry for every SKU it touches that day, before any
control-group/failure branching) and to `Proposal` (one row per SKU that
reached the pricing-decision stage). This module reads those two existing
tables and groups them by date rather than introducing a new write path.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from sqlalchemy.orm import Session

from .models import AuditLogEntry, Proposal
from .schemas import PricingCycleDetailOut, PricingCycleSummaryOut


def _audit_sku_sets_by_date(
    session: Session, cycle_date: dt.date | None = None
) -> tuple[dict[dt.date, set[int]], dict[dt.date, set[int]], dict[dt.date, set[int]]]:
    query = session.query(AuditLogEntry.cycle_date, AuditLogEntry.event_type, AuditLogEntry.sku_id).filter(
        AuditLogEntry.cycle_date.isnot(None)
    )
    if cycle_date is not None:
        query = query.filter(AuditLogEntry.cycle_date == cycle_date)

    analyzed: dict[dt.date, set[int]] = defaultdict(set)
    control_skipped: dict[dt.date, set[int]] = defaultdict(set)
    failed_closed: dict[dt.date, set[int]] = defaultdict(set)
    for date, event_type, sku_id in query.all():
        if sku_id is None:
            continue
        if event_type == "cycle_started":
            analyzed[date].add(sku_id)
        elif event_type == "control_group_skipped":
            control_skipped[date].add(sku_id)
        elif event_type.startswith("cycle_failed_closed"):
            failed_closed[date].add(sku_id)
    return analyzed, control_skipped, failed_closed


def _proposals_by_date(session: Session, cycle_date: dt.date | None = None) -> dict[dt.date, list[Proposal]]:
    query = session.query(Proposal)
    if cycle_date is not None:
        query = query.filter(Proposal.cycle_date == cycle_date)
    by_date: dict[dt.date, list[Proposal]] = defaultdict(list)
    for p in query.all():
        by_date[p.cycle_date].append(p)
    return by_date


def _build_summary(
    date: dt.date,
    analyzed: set[int],
    control_skipped: set[int],
    failed_closed: set[int],
    proposals: list[Proposal],
) -> PricingCycleSummaryOut:
    return PricingCycleSummaryOut(
        cycle_date=date,
        skus_analyzed=len(analyzed),
        control_group_skipped=len(control_skipped),
        failed_closed=len(failed_closed),
        proposals_created=len(proposals),
        elasticity_reliable=sum(1 for p in proposals if not p.elasticity_is_fallback),
        elasticity_fallback=sum(1 for p in proposals if p.elasticity_is_fallback),
        guardrail_adjusted=sum(1 for p in proposals if p.final_price != p.candidate_price),
        guardrail_unchanged=sum(1 for p in proposals if p.final_price == p.candidate_price),
        suppressed_min_interval=sum(1 for p in proposals if p.suppressed_min_interval),
        auto_applied=sum(1 for p in proposals if p.route == "auto_apply"),
        recommendations_ready=sum(1 for p in proposals if p.status == "pending_approval"),
        explanations_llm=sum(1 for p in proposals if p.rationale_source == "llm"),
        explanations_template=sum(1 for p in proposals if p.rationale_source == "template"),
    )


def list_cycles(session: Session) -> list[PricingCycleSummaryOut]:
    """One summary per distinct `cycle_date` seen so far (in audit log or
    Proposal history), most recent first."""
    analyzed, control_skipped, failed_closed = _audit_sku_sets_by_date(session)
    proposals_by_date = _proposals_by_date(session)

    dates = set(analyzed) | set(control_skipped) | set(failed_closed) | set(proposals_by_date)
    summaries = [
        _build_summary(
            date,
            analyzed.get(date, set()),
            control_skipped.get(date, set()),
            failed_closed.get(date, set()),
            proposals_by_date.get(date, []),
        )
        for date in dates
    ]
    summaries.sort(key=lambda s: s.cycle_date, reverse=True)
    return summaries


def get_cycle(session: Session, cycle_date: dt.date) -> PricingCycleDetailOut | None:
    """Detail for one `cycle_date`, or None if nothing was logged for it."""
    analyzed, control_skipped, failed_closed = _audit_sku_sets_by_date(session, cycle_date)
    proposals = _proposals_by_date(session, cycle_date).get(cycle_date, [])

    if not analyzed.get(cycle_date) and not control_skipped.get(cycle_date) and not failed_closed.get(cycle_date) and not proposals:
        return None

    summary = _build_summary(
        cycle_date,
        analyzed.get(cycle_date, set()),
        control_skipped.get(cycle_date, set()),
        failed_closed.get(cycle_date, set()),
        proposals,
    )
    return PricingCycleDetailOut(**summary.model_dump())
