"""Orchestration & MCP Integration Layer: FR-13 -- typed, discoverable MCP
tool servers over each data source and the pricing write-side, per the
source spec's architecture (addendum: "Official MCP Python SDK (FastMCP or
equivalent)").

Two servers, matching FR-13's permission boundary:
- `read_server` -- sales/cost snapshot, context/calendar, elasticity/
  forecast features. Read-only.
- `write_server` -- `propose_price_change`, `publish_price`,
  `rollback_price`. The only server that can move a live price or persist
  a Proposal.

Each public tool (the `@read_server.tool()` / `@write_server.tool()`
functions below) has a plain, JSON-schema-friendly signature (no SQLAlchemy
Session parameter) and opens/commits/closes its own session -- this is
what makes it genuinely ddiscoverable over the real MCP protocol
(`list_tools()`/`call_tool()`), not just an internal function. Each
delegates to a `_*_impl(session, ...)` twin that takes an explicit
Session, matching every other module in this codebase (ingest/synthesize/
replay/demand_analytics/context_agent/guardrails) -- the Orchestrator
(next module) calls these `_impl` functions directly, in its own already-
open session, for per-cycle transactional cohesion and to avoid a DB
round-trip per tool call. Both entry points run the identical logic, so
FR-13's "same MCP tool interface used by the live Pricing Cycle is
callable by the Replay Engine/evaluation path" holds structurally: there
is exactly one implementation, not two.

Permission boundary (FR-13's other consequence): `context_agent.py` and
`demand_analytics.py` -- the read-only agents -- never import this module
at all, so they hold no path to `publish_price`/`rollback_price` even
in-process. Asserted in `tests/test_mcp_tools.py` via import-graph
inspection (same technique the codebase already uses for the
`true_elasticity` boundary in `demand_analytics.py`).
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import asdict

from mcp.server.mcpserver import MCPServer
from sqlalchemy.orm import Session

from . import context_agent, demand_analytics
from .config import settings
from .db import get_session
from .guardrails import get_policy_config
from .models import SKU, AuditLogEntry, Proposal

logger = logging.getLogger(__name__)

read_server = MCPServer("cdc-read-tools")
write_server = MCPServer("cdc-write-tools")


class StaleDataError(RuntimeError):
    """FR-12: an MCP read source's most recent data is older than
    `settings.max_data_staleness_days` relative to the requested date."""


class DataQualityError(RuntimeError):
    """FR-12: an MCP source failed a basic sanity check (negative price,
    zero/negative cost)."""


class ControlGroupViolationError(RuntimeError):
    """FR-22: a write-side tool was called against a Control Group SKU.
    Structural enforcement -- this is the one place that can move a live
    price, so this is where the FR-22 consequence is guaranteed, not just
    the Orchestrator's own bookkeeping."""


def _log_audit(session: Session, event_type: str, *, sku_id: int | None = None, proposal_id: int | None = None, cycle_date: dt.date | None = None, detail: str = "") -> None:
    session.add(
        AuditLogEntry(
            sku_id=sku_id,
            proposal_id=proposal_id,
            cycle_date=cycle_date,
            event_type=event_type,
            detail=detail,
        )
    )


# ---------------------------------------------------------------------------
# Read tools: sales/cost, context/calendar, elasticity/forecast
# ---------------------------------------------------------------------------


def _get_sku_snapshot_impl(session: Session, sku_id: int) -> dict:
    sku = session.get(SKU, sku_id)
    if sku is None:
        raise ValueError(f"SKU {sku_id} not found")
    if sku.base_cost <= 0 or sku.live_price <= 0:
        raise DataQualityError(f"SKU {sku_id}: non-positive cost or price (cost={sku.base_cost}, price={sku.live_price})")
    return {
        "sku_id": sku.id,
        "location_id": sku.location_id,
        "sku_code": sku.sku_code,
        "category": sku.category,
        "base_price": sku.base_price,
        "base_cost": sku.base_cost,
        "current_price": sku.live_price,
        "is_control_group": sku.is_control_group,
        "last_price_change_date": sku.last_price_change_date.isoformat() if sku.last_price_change_date else None,
    }


@read_server.tool()
def get_sku_snapshot(sku_id: int) -> dict:
    """Sales/cost data source (FR-13): current price, base cost, category, Control Group status for a SKU."""
    session = get_session()
    try:
        return _get_sku_snapshot_impl(session, sku_id)
    finally:
        session.close()


def _get_context_impl(session: Session, sku_id: int, date: dt.date) -> dict:
    ctx = context_agent.get_context(session, sku_id, date)
    staleness_days = (date - ctx.source_date).days
    if staleness_days > settings.max_data_staleness_days:
        raise StaleDataError(
            f"SKU {sku_id}: nearest context is {staleness_days}d stale "
            f"(> max_data_staleness_days={settings.max_data_staleness_days})"
        )
    return {**asdict(ctx), "date": ctx.date.isoformat(), "source_date": ctx.source_date.isoformat()}


@read_server.tool()
def get_context_features(sku_id: int, date: str) -> dict:
    """Context/calendar data source (FR-13, wraps FR-6): calendar/holiday/promo features for a SKU x date."""
    session = get_session()
    try:
        return _get_context_impl(session, sku_id, dt.date.fromisoformat(date))
    finally:
        session.close()


def _get_forecast_impl(session: Session, sku_id: int, horizon: int | None) -> dict:
    forecast = demand_analytics.forecast_quantiles(session, sku_id, horizon)
    return {
        **asdict(forecast),
        "as_of_date": forecast.as_of_date.isoformat(),
        "forecast_date": forecast.forecast_date.isoformat(),
    }


@read_server.tool()
def get_demand_forecast(sku_id: int, horizon: int | None = None) -> dict:
    """Elasticity/features data source (FR-13, wraps FR-4): p10/p50/p90 demand forecast for a SKU."""
    session = get_session()
    try:
        return _get_forecast_impl(session, sku_id, horizon)
    finally:
        session.close()


def _get_elasticity_impl(session: Session, sku_id: int) -> dict:
    return asdict(demand_analytics.estimate_elasticity(session, sku_id))


@read_server.tool()
def get_elasticity_estimate(sku_id: int) -> dict:
    """Elasticity/features data source (FR-13, wraps FR-5): price elasticity + CI for a SKU."""
    session = get_session()
    try:
        return _get_elasticity_impl(session, sku_id)
    finally:
        session.close()


# ---------------------------------------------------------------------------
# Write tools: propose_price_change, publish_price, rollback_price
# ---------------------------------------------------------------------------


def _propose_price_change_impl(session: Session, **fields) -> int:
    sku = session.get(SKU, fields["sku_id"])
    if sku is None:
        raise ValueError(f"SKU {fields['sku_id']} not found")
    if sku.is_control_group:
        raise ControlGroupViolationError(f"SKU {sku.id} is in the Control Group -- no Proposal permitted (FR-22)")

    status = "suppressed" if fields["suppressed_min_interval"] else (
        "auto_applied" if fields["route"] == "auto_apply" else "pending_approval"
    )
    proposal = Proposal(status=status, **fields)
    session.add(proposal)
    session.flush()
    _log_audit(
        session,
        "proposal_created",
        sku_id=sku.id,
        proposal_id=proposal.id,
        cycle_date=fields["cycle_date"],
        detail=f"route={fields['route']} status={status} final_price={fields['final_price']:.2f}",
    )
    return proposal.id


@write_server.tool()
def propose_price_change(
    sku_id: int,
    cycle_date: str,
    current_price: float,
    candidate_price: float,
    final_price: float,
    elasticity_point: float,
    elasticity_ci_low: float,
    elasticity_ci_high: float,
    forecast_p50: float,
    guardrail_breach_reasons: str,
    suppressed_min_interval: bool,
    context_degraded: bool,
    route: str,
    routing_reason: str,
    rationale_text: str,
    rationale_source: str,
    cost: float = 0.0,
    unclipped_lerner_price: float = 0.0,
    floor_price: float = 0.0,
    ceiling_price: float = 0.0,
    confidence: float = 0.0,
    forecast_p10: float = 0.0,
    forecast_p90: float = 0.0,
    elasticity_is_fallback: bool = False,
) -> int:
    """Pricing write-side (FR-13, FR-15): persist a Proposal (and its audit entry). Returns the Proposal id."""
    session = get_session()
    try:
        proposal_id = _propose_price_change_impl(
            session,
            sku_id=sku_id,
            cycle_date=dt.date.fromisoformat(cycle_date),
            current_price=current_price,
            candidate_price=candidate_price,
            final_price=final_price,
            elasticity_point=elasticity_point,
            elasticity_ci_low=elasticity_ci_low,
            elasticity_ci_high=elasticity_ci_high,
            forecast_p50=forecast_p50,
            guardrail_breach_reasons=guardrail_breach_reasons,
            suppressed_min_interval=suppressed_min_interval,
            context_degraded=context_degraded,
            route=route,
            routing_reason=routing_reason,
            rationale_text=rationale_text,
            rationale_source=rationale_source,
            cost=cost,
            unclipped_lerner_price=unclipped_lerner_price,
            floor_price=floor_price,
            ceiling_price=ceiling_price,
            confidence=confidence,
            forecast_p10=forecast_p10,
            forecast_p90=forecast_p90,
            elasticity_is_fallback=elasticity_is_fallback,
        )
        session.commit()
        return proposal_id
    finally:
        session.close()


def _publish_price_impl(session: Session, sku_id: int, price: float, cycle_date: dt.date, proposal_id: int | None, decided_by: str | None) -> None:
    sku = session.get(SKU, sku_id)
    if sku is None:
        raise ValueError(f"SKU {sku_id} not found")
    if sku.is_control_group:
        raise ControlGroupViolationError(f"SKU {sku.id} is in the Control Group -- publish_price refused (FR-22)")
    if price <= 0:
        raise DataQualityError(f"refusing to publish non-positive price {price} for SKU {sku_id}")

    previous_price = sku.live_price
    sku.current_price = price
    sku.last_price_change_date = cycle_date

    if proposal_id is not None:
        proposal = session.get(Proposal, proposal_id)
        if proposal is not None:
            proposal.status = "auto_applied" if proposal.status != "approved" else "approved"
            proposal.decided_at = dt.datetime.now(dt.timezone.utc)
            proposal.decided_by = decided_by

    _log_audit(
        session,
        "published",
        sku_id=sku_id,
        proposal_id=proposal_id,
        cycle_date=cycle_date,
        detail=f"{previous_price:.2f} -> {price:.2f}",
    )


@write_server.tool()
def publish_price(sku_id: int, price: float, cycle_date: str, proposal_id: int | None = None, decided_by: str | None = None) -> dict:
    """Pricing write-side (FR-13, FR-15): move a SKU's live price. Refuses Control Group SKUs (FR-22) and non-positive prices."""
    session = get_session()
    try:
        _publish_price_impl(session, sku_id, price, dt.date.fromisoformat(cycle_date), proposal_id, decided_by)
        session.commit()
        return {"sku_id": sku_id, "published_price": price}
    finally:
        session.close()


def _rollback_price_impl(session: Session, sku_id: int, to_price: float, cycle_date: dt.date, reason: str) -> None:
    sku = session.get(SKU, sku_id)
    if sku is None:
        raise ValueError(f"SKU {sku_id} not found")
    previous_price = sku.live_price
    sku.current_price = to_price
    sku.last_price_change_date = cycle_date
    _log_audit(
        session,
        "rollback",
        sku_id=sku_id,
        cycle_date=cycle_date,
        detail=f"{previous_price:.2f} -> {to_price:.2f}; reason={reason}",
    )


@write_server.tool()
def rollback_price(sku_id: int, to_price: float, cycle_date: str, reason: str) -> dict:
    """Pricing write-side (FR-13): revert a SKU's live price (e.g. after a rejected Auto-apply)."""
    session = get_session()
    try:
        _rollback_price_impl(session, sku_id, to_price, dt.date.fromisoformat(cycle_date), reason)
        session.commit()
        return {"sku_id": sku_id, "rolled_back_to": to_price}
    finally:
        session.close()
