"""FastAPI backend: FR-14 (read endpoints), FR-15 (write/approve-reject-
override), FR-16 (live streaming), FR-17 (auth + audit log). Exposes the
pricing pipeline built in the prior specs to the (future) React dashboard.

Every value the dashboard will show is backed by a documented endpoint
here -- nothing is hardcoded/mocked (FR-14's consequence).
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import AsyncGenerator, Generator

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session, joinedload

from . import demand_analytics, metrics, pricing_cycles
from .auth import require_operator
from .config import settings
from .control_group import assign_control_group
from .db import SessionLocal, init_db
from .events import event_bus
from .guardrails import get_policy_config
from .mcp_tools import _publish_price_impl, _rollback_price_impl, _log_audit
from .models import SKU, AuditLogEntry, Location, Proposal
from .orchestrator import Orchestrator
from .replay import ReplayEngine
from .replay_wiring import make_replay_on_emit
from .schemas import (
    AuditLogOut,
    BulkActionRequest,
    DemandCurveOut,
    DemandCurvePoint,
    ElasticityOut,
    ElasticityWeekPoint,
    ForecastOut,
    GuardrailConfigIn,
    GuardrailConfigOut,
    LocationOut,
    OverrideRequest,
    PriceGridItem,
    PricingCycleDetailOut,
    PricingCycleSummaryOut,
    ProposalOut,
    RejectRequest,
    ReplaySpeedRequest,
    ReplayStatusOut,
)

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncGenerator[None, None]:
    init_db()
    event_bus.bind_loop(asyncio.get_running_loop())
    yield


app = FastAPI(title="CDC Dynamic Pricing Engine", lifespan=lifespan)

# Frontend (React dashboard) and backend are deployed to separate origins
# per addendum.md's hosting plan (Vercel + Render/Railway). Single-tenant
# academic demo with no session cookies/PII in play -- permissive CORS is
# an acceptable, documented trade-off here, not an oversight.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_orchestrator = Orchestrator()
_replay_engine: ReplayEngine | None = None


def get_db() -> Generator[Session, None, None]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _get_replay_engine() -> ReplayEngine:
    global _replay_engine
    if _replay_engine is None:
        on_emit = make_replay_on_emit(SessionLocal, _orchestrator, event_bus)
        _replay_engine = ReplayEngine(session_factory=SessionLocal, on_emit=on_emit)
    return _replay_engine


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# FR-14: read endpoints
# ---------------------------------------------------------------------------


@app.get("/prices", response_model=list[PriceGridItem])
def list_prices(db: Session = Depends(get_db)) -> list[PriceGridItem]:
    skus = db.query(SKU).order_by(SKU.location_id, SKU.sku_code).all()
    return [
        PriceGridItem(
            sku_id=s.id,
            sku_code=s.sku_code,
            location_id=s.location_id,
            category=s.category,
            base_price=s.base_price,
            current_price=s.live_price,
            is_control_group=s.is_control_group,
            last_price_change_date=s.last_price_change_date,
        )
        for s in skus
    ]


def _expected_impact(p: Proposal) -> tuple[float, float, float]:
    """(expected_demand_units, expected_revenue_impact_per_day,
    expected_margin_impact_per_day) at the proposal's final price vs. its
    current price, via the same qty(p) = forecast_p50 * (p/current_price)
    ** elasticity formula GET /skus/{id}/demand-curve already uses."""
    qty_current = max(p.forecast_p50, 0.0)
    if p.current_price > 0:
        qty_final = max(qty_current * (p.final_price / p.current_price) ** p.elasticity_point, 0.0)
    else:
        qty_final = qty_current
    revenue_impact = p.final_price * qty_final - p.current_price * qty_current
    margin_impact = (p.final_price - p.cost) * qty_final - (p.current_price - p.cost) * qty_current
    return qty_final, revenue_impact, margin_impact


def _proposal_out(p: Proposal, sku: SKU) -> ProposalOut:
    qty_final, revenue_impact, margin_impact = _expected_impact(p)
    return ProposalOut(
        id=p.id,
        sku_id=p.sku_id,
        sku_code=sku.sku_code,
        category=sku.category,
        location_id=sku.location_id,
        cycle_date=p.cycle_date,
        current_price=p.current_price,
        candidate_price=p.candidate_price,
        final_price=p.final_price,
        elasticity_point=p.elasticity_point,
        elasticity_ci_low=p.elasticity_ci_low,
        elasticity_ci_high=p.elasticity_ci_high,
        elasticity_is_fallback=p.elasticity_is_fallback,
        forecast_p10=p.forecast_p10,
        forecast_p50=p.forecast_p50,
        forecast_p90=p.forecast_p90,
        guardrail_breach_reasons=p.guardrail_breach_reasons,
        suppressed_min_interval=p.suppressed_min_interval,
        context_degraded=p.context_degraded,
        route=p.route,
        routing_reason=p.routing_reason,
        rationale_text=p.rationale_text,
        rationale_source=p.rationale_source,
        status=p.status,
        created_at=p.created_at,
        decided_at=p.decided_at,
        decided_by=p.decided_by,
        decision_reason=p.decision_reason,
        cost=p.cost,
        unclipped_lerner_price=p.unclipped_lerner_price,
        floor_price=p.floor_price,
        ceiling_price=p.ceiling_price,
        confidence=p.confidence,
        expected_demand_units=qty_final,
        expected_revenue_impact_per_day=revenue_impact,
        expected_margin_impact_per_day=margin_impact,
    )


@app.get("/proposals", response_model=list[ProposalOut])
def list_proposals(
    status: str | None = Query(default=None),
    cycle_date: dt.date | None = Query(default=None),
    sku_id: int | None = Query(default=None),
    limit: int = Query(default=500, le=2000),
    db: Session = Depends(get_db),
) -> list[ProposalOut]:
    # joinedload avoids one extra SELECT per proposal for `p.sku.sku_code`
    # below (N+1) -- with hundreds of proposals in the queue that's the
    # difference between a single query and hundreds of round trips.
    query = db.query(Proposal).options(joinedload(Proposal.sku)).order_by(Proposal.created_at.desc())
    if status is not None:
        query = query.filter(Proposal.status == status)
    if sku_id is not None:
        query = query.filter(Proposal.sku_id == sku_id)
    if cycle_date is not None:
        query = query.filter(Proposal.cycle_date == cycle_date)
    proposals = query.limit(limit).all()
    return [_proposal_out(p, p.sku) for p in proposals]


@app.get("/proposals/{proposal_id}", response_model=ProposalOut)
def get_proposal(proposal_id: int, db: Session = Depends(get_db)) -> ProposalOut:
    proposal = db.get(Proposal, proposal_id)
    if proposal is None:
        raise HTTPException(status_code=404, detail="proposal not found")
    return _proposal_out(proposal, proposal.sku)


@app.get("/skus/{sku_id}/forecast", response_model=ForecastOut)
def get_forecast(sku_id: int, horizon: int | None = None, db: Session = Depends(get_db)) -> ForecastOut:
    try:
        forecast = demand_analytics.forecast_quantiles(db, sku_id, horizon)
    except demand_analytics.InsufficientDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ForecastOut(**{**asdict(forecast)})


@app.get("/skus/{sku_id}/elasticity", response_model=ElasticityOut)
def get_elasticity(sku_id: int, db: Session = Depends(get_db)) -> ElasticityOut:
    try:
        elasticity = demand_analytics.estimate_elasticity(db, sku_id)
    except demand_analytics.InsufficientDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return ElasticityOut(**asdict(elasticity))


@app.get("/skus/{sku_id}/demand-curve", response_model=DemandCurveOut)
def get_demand_curve(sku_id: int, n_points: int = 9, db: Session = Depends(get_db)) -> DemandCurveOut:
    """FR-20: where the proposed price sits on the SKU's estimated demand
    curve. Derived from the same forecast p50 + elasticity point estimate
    the Price Optimiser uses (`qty(p) = p50 * (p/current_price)**eps`), swept
    across the configured guardrail floor/ceiling -- not a separately
    fitted curve, so it's guaranteed consistent with the Proposal shown
    alongside it.
    """
    sku = db.get(SKU, sku_id)
    if sku is None:
        raise HTTPException(status_code=404, detail="SKU not found")
    try:
        forecast = demand_analytics.forecast_quantiles(db, sku_id)
        elasticity = demand_analytics.estimate_elasticity(db, sku_id)
    except demand_analytics.InsufficientDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    current_price = sku.live_price
    config = get_policy_config(db)
    floor = sku.base_price * config.floor_pct
    ceiling = sku.base_price * config.ceiling_pct
    n_points = max(2, n_points)
    prices = [floor + (ceiling - floor) * i / (n_points - 1) for i in range(n_points)]

    points = []
    for price in prices:
        if price <= 0 or current_price <= 0:
            qty = forecast.p50
        else:
            qty = forecast.p50 * (price / current_price) ** elasticity.point_estimate
        points.append(DemandCurvePoint(price=round(price, 2), predicted_quantity=max(qty, 0.0)))

    return DemandCurveOut(sku_id=sku_id, current_price=current_price, points=points)


@app.get("/guardrail-config", response_model=GuardrailConfigOut)
def get_guardrail_config(db: Session = Depends(get_db)) -> GuardrailConfigOut:
    config = get_policy_config(db)
    return GuardrailConfigOut(
        floor_pct=config.floor_pct,
        ceiling_pct=config.ceiling_pct,
        max_change_pct=config.max_change_pct,
        min_interval_days=config.min_interval_days,
        rounding_endings=config.rounding_endings,
        auto_apply_max_impact_pct=config.auto_apply_max_impact_pct,
        auto_apply_max_confidence_width=config.auto_apply_max_confidence_width,
    )


@app.get("/audit-log", response_model=list[AuditLogOut])
def list_audit_log(
    sku_id: int | None = None,
    event_type: str | None = None,
    cycle_date: dt.date | None = None,
    limit: int = 200,
    db: Session = Depends(get_db),
) -> list[AuditLogOut]:
    query = db.query(AuditLogEntry).order_by(AuditLogEntry.created_at.desc())
    if sku_id is not None:
        query = query.filter(AuditLogEntry.sku_id == sku_id)
    if event_type is not None:
        query = query.filter(AuditLogEntry.event_type == event_type)
    if cycle_date is not None:
        query = query.filter(AuditLogEntry.cycle_date == cycle_date)
    entries = query.limit(min(limit, 1000)).all()
    return [AuditLogOut(**{k: getattr(e, k) for k in AuditLogOut.model_fields}) for e in entries]


@app.get("/locations", response_model=list[LocationOut])
def list_locations(db: Session = Depends(get_db)) -> list[LocationOut]:
    locations = db.query(Location).order_by(Location.id).all()
    skus = db.query(SKU.location_id, SKU.is_control_group).all()
    counts: dict[int, int] = {}
    control_counts: dict[int, int] = {}
    for location_id, is_control in skus:
        counts[location_id] = counts.get(location_id, 0) + 1
        if is_control:
            control_counts[location_id] = control_counts.get(location_id, 0) + 1
    return [
        LocationOut(
            id=loc.id,
            store_type=loc.store_type,
            assortment=loc.assortment,
            competition_distance=loc.competition_distance,
            promo2=loc.promo2,
            sku_count=counts.get(loc.id, 0),
            control_group_sku_count=control_counts.get(loc.id, 0),
        )
        for loc in locations
    ]


@app.get("/pricing-cycles", response_model=list[PricingCycleSummaryOut])
def list_pricing_cycles(db: Session = Depends(get_db)) -> list[PricingCycleSummaryOut]:
    return pricing_cycles.list_cycles(db)


@app.get("/pricing-cycles/{cycle_date}", response_model=PricingCycleDetailOut)
def get_pricing_cycle(cycle_date: dt.date, db: Session = Depends(get_db)) -> PricingCycleDetailOut:
    result = pricing_cycles.get_cycle(db, cycle_date)
    if result is None:
        raise HTTPException(status_code=404, detail="no pricing cycle recorded for that date")
    return result


@app.get("/metrics/outcome")
def get_outcome_metrics(refresh: bool = False, db: Session = Depends(get_db)) -> dict:
    result = metrics.compute_outcome_metrics(db, force_refresh=refresh)
    return {
        "revenue_lift": asdict(result.revenue_lift),
        "forecast_accuracy": asdict(result.forecast_accuracy),
        "elasticity_stability": asdict(result.elasticity_stability),
        "routing": asdict(result.routing),
        "decision_latency": asdict(result.decision_latency),
        "computed_at": result.computed_at.isoformat(),
    }


@app.get("/metrics/elasticity-timeseries", response_model=list[ElasticityWeekPoint])
def get_elasticity_timeseries(db: Session = Depends(get_db)) -> list[ElasticityWeekPoint]:
    return [ElasticityWeekPoint(**point) for point in metrics.elasticity_timeseries(db)]


# ---------------------------------------------------------------------------
# FR-15: write endpoints (approve/reject/override, bulk) -- auth required
# ---------------------------------------------------------------------------


def _require_pending(proposal: Proposal | None) -> Proposal:
    if proposal is None:
        raise HTTPException(status_code=404, detail="proposal not found")
    if proposal.status not in ("pending_approval",):
        raise HTTPException(status_code=409, detail=f"proposal is '{proposal.status}', not pending_approval")
    return proposal


@app.post("/proposals/{proposal_id}/approve", response_model=ProposalOut)
def approve_proposal(proposal_id: int, db: Session = Depends(get_db), operator: str = Depends(require_operator)) -> ProposalOut:
    proposal = _require_pending(db.get(Proposal, proposal_id))
    _publish_price_impl(db, proposal.sku_id, proposal.final_price, dt.date.today(), proposal.id, decided_by=operator)
    proposal.status = "approved"
    proposal.decided_at = dt.datetime.now(dt.timezone.utc)
    proposal.decided_by = operator
    db.commit()
    event_bus.publish({"type": "proposal_decided", "proposal_id": proposal.id, "status": "approved"})
    return _proposal_out(proposal, proposal.sku)


@app.post("/proposals/{proposal_id}/reject", response_model=ProposalOut)
def reject_proposal(proposal_id: int, body: RejectRequest = RejectRequest(), db: Session = Depends(get_db), operator: str = Depends(require_operator)) -> ProposalOut:
    proposal = _require_pending(db.get(Proposal, proposal_id))
    proposal.status = "rejected"
    proposal.decided_at = dt.datetime.now(dt.timezone.utc)
    proposal.decided_by = operator
    proposal.decision_reason = body.reason
    detail = f"rejected by {operator}" + (f": {body.reason}" if body.reason else "")
    _log_audit(db, "rejected", sku_id=proposal.sku_id, proposal_id=proposal.id, cycle_date=proposal.cycle_date, detail=detail)
    db.commit()
    event_bus.publish({"type": "proposal_decided", "proposal_id": proposal.id, "status": "rejected"})
    return _proposal_out(proposal, proposal.sku)


@app.post("/proposals/{proposal_id}/override", response_model=ProposalOut)
def override_proposal(proposal_id: int, body: OverrideRequest, db: Session = Depends(get_db), operator: str = Depends(require_operator)) -> ProposalOut:
    proposal = _require_pending(db.get(Proposal, proposal_id))
    _publish_price_impl(db, proposal.sku_id, body.override_price, dt.date.today(), proposal.id, decided_by=operator)
    proposal.status = "overridden"
    proposal.final_price = body.override_price
    proposal.decided_at = dt.datetime.now(dt.timezone.utc)
    proposal.decided_by = operator
    proposal.decision_reason = body.reason
    if body.reason:
        _log_audit(db, "override_reason", sku_id=proposal.sku_id, proposal_id=proposal.id, cycle_date=proposal.cycle_date, detail=body.reason)
    db.commit()
    event_bus.publish({"type": "proposal_decided", "proposal_id": proposal.id, "status": "overridden"})
    return _proposal_out(proposal, proposal.sku)


@app.post("/proposals/bulk-action")
def bulk_action(body: BulkActionRequest, db: Session = Depends(get_db), operator: str = Depends(require_operator)) -> dict:
    results = {}
    for proposal_id in body.proposal_ids:
        try:
            proposal = _require_pending(db.get(Proposal, proposal_id))
        except HTTPException as exc:
            results[proposal_id] = f"error: {exc.detail}"
            continue
        if body.action == "approve":
            _publish_price_impl(db, proposal.sku_id, proposal.final_price, dt.date.today(), proposal.id, decided_by=operator)
            proposal.status = "approved"
        else:
            proposal.status = "rejected"
            _log_audit(db, "rejected", sku_id=proposal.sku_id, proposal_id=proposal.id, cycle_date=proposal.cycle_date, detail=f"bulk-rejected by {operator}")
        proposal.decided_at = dt.datetime.now(dt.timezone.utc)
        proposal.decided_by = operator
        results[proposal_id] = proposal.status
    db.commit()
    for proposal_id, outcome in results.items():
        event_bus.publish({"type": "proposal_decided", "proposal_id": proposal_id, "status": outcome})
    return {"results": results}


@app.put("/guardrail-config", response_model=GuardrailConfigOut)
def update_guardrail_config(body: GuardrailConfigIn, db: Session = Depends(get_db), operator: str = Depends(require_operator)) -> GuardrailConfigOut:
    config = get_policy_config(db)
    updates = body.model_dump(exclude_none=True)
    for key, value in updates.items():
        setattr(config, key, value)
    _log_audit(db, "guardrail_config_updated", detail=f"by {operator}: {updates}")
    db.commit()
    return get_guardrail_config(db)


@app.post("/admin/assign-control-group")
def admin_assign_control_group(fraction: float | None = None, db: Session = Depends(get_db), operator: str = Depends(require_operator)) -> dict:
    assigned = assign_control_group(db, fraction=fraction)
    return {"control_group_sku_ids": assigned, "count": len(assigned)}


# ---------------------------------------------------------------------------
# FR-16: live streaming channel
# ---------------------------------------------------------------------------


@app.websocket("/ws/events")
async def ws_events(websocket: WebSocket) -> None:
    await websocket.accept()
    queue = event_bus.subscribe()
    try:
        while True:
            event = await queue.get()
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    finally:
        event_bus.unsubscribe(queue)


# ---------------------------------------------------------------------------
# Replay controls (FR-3 engine, wired to the Orchestrator + event bus)
# ---------------------------------------------------------------------------


@app.post("/replay/start")
def replay_start(operator: str = Depends(require_operator)) -> ReplayStatusOut:
    engine = _get_replay_engine()
    engine.start()
    return _replay_status(engine)


@app.post("/replay/pause")
def replay_pause(operator: str = Depends(require_operator)) -> ReplayStatusOut:
    engine = _get_replay_engine()
    engine.pause()
    return _replay_status(engine)


@app.post("/replay/resume")
def replay_resume(operator: str = Depends(require_operator)) -> ReplayStatusOut:
    engine = _get_replay_engine()
    engine.resume()
    return _replay_status(engine)


@app.post("/replay/reset")
def replay_reset(operator: str = Depends(require_operator)) -> ReplayStatusOut:
    engine = _get_replay_engine()
    engine.reset()
    return _replay_status(engine)


@app.post("/replay/speed")
def replay_speed(body: ReplaySpeedRequest, operator: str = Depends(require_operator)) -> ReplayStatusOut:
    engine = _get_replay_engine()
    engine.speed = body.speed
    return _replay_status(engine)


@app.get("/replay/status", response_model=ReplayStatusOut)
def replay_status() -> ReplayStatusOut:
    engine = _get_replay_engine()
    return _replay_status(engine)


def _replay_status(engine: ReplayEngine) -> ReplayStatusOut:
    return ReplayStatusOut(
        is_running=engine.is_running,
        is_finished=engine.is_finished,
        current_index=engine.current_index,
        total_ticks=engine.total_ticks,
        speed=engine.speed,
    )
