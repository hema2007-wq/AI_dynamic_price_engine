"""Orchestrator: FR-12 -- runs one full Pricing Cycle (trigger -> Demand
Analytics -> Context -> Price Optimiser -> Guardrail check -> Explanation
-> Auto-apply/Queue) with correct step ordering, per-step degradation, and
a complete Audit Trail entry for every cycle regardless of outcome.

Data-source and write-side steps go through `mcp_tools`'s `_impl`
functions (FR-13's "same MCP tool interface... callable by the Replay
Engine/evaluation path" -- see that module's docstring for why the
Orchestrator calls the `_impl` twins directly rather than the
session-less public tool wrappers). Pure decision computation
(price_optimizer, guardrails, explanation) is not a data source per FR-13
and is called directly.

One session per cycle, matching every other module's convention -- the
whole cycle's Proposal + Audit Trail writes commit together at the end, or
not at all if a step fails closed.
"""

from __future__ import annotations

import datetime as dt
import logging
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from . import guardrails, mcp_tools, price_optimizer
from .context_agent import ContextFeatures, NoContextHistoryError
from .demand_analytics import ElasticityEstimate, InsufficientDataError, QuantileForecast
from .explanation import RationaleContext, generate_rationale
from .mcp_tools import ControlGroupViolationError, DataQualityError, StaleDataError
from .models import SKU

logger = logging.getLogger(__name__)


@dataclass
class CycleResult:
    sku_id: int
    cycle_date: dt.date
    status: str  # "control_group_skipped" | "failed_closed" | "suppressed" | "auto_applied" | "queued"
    final_price: float | None
    proposal_id: int | None = None
    reasons: list[str] = field(default_factory=list)


class Orchestrator:
    """Owns the per-SKU last-good-context cache (FR-12's degraded-context
    fallback) across cycles. One instance is long-lived (e.g. wired to a
    ReplayEngine's `on_emit`), not recreated per cycle.
    """

    def __init__(self) -> None:
        self._context_cache: dict[int, ContextFeatures] = {}

    def _fail_closed(self, session: Session, sku: SKU, cycle_date: dt.date, event_type: str, reason: str) -> CycleResult:
        mcp_tools._log_audit(session, event_type, sku_id=sku.id, cycle_date=cycle_date, detail=reason)
        session.commit()
        logger.info("Pricing Cycle failed closed for SKU %s on %s: %s", sku.id, cycle_date, reason)
        return CycleResult(sku_id=sku.id, cycle_date=cycle_date, status="failed_closed", final_price=sku.live_price, reasons=[reason])

    def _resolve_context(self, session: Session, sku: SKU, cycle_date: dt.date) -> tuple[dict | None, bool, str | None]:
        """Returns (context_dict_or_None, degraded, note). None context
        means both the live lookup AND the cache failed -- caller fails
        closed."""
        try:
            ctx = mcp_tools._get_context_impl(session, sku.id, cycle_date)
            self._context_cache[sku.id] = ContextFeatures(
                sku_id=sku.id,
                location_id=sku.location_id,
                date=cycle_date,
                source_date=dt.date.fromisoformat(ctx["source_date"]),
                day_of_week=ctx["day_of_week"],
                is_weekend=ctx["is_weekend"],
                promo=ctx["promo"],
                school_holiday=ctx["school_holiday"],
                state_holiday=ctx["state_holiday"],
                state_holiday_flag=ctx["state_holiday_flag"],
                degraded=ctx["degraded"],
                degraded_reason=ctx["degraded_reason"],
            )
            return ctx, ctx["degraded"], ctx.get("degraded_reason")
        except (NoContextHistoryError, StaleDataError) as exc:
            cached = self._context_cache.get(sku.id)
            if cached is None:
                return None, True, str(exc)
            note = f"context agent failed ({exc}); using last cached context from {cached.source_date}"
            mcp_tools._log_audit(session, "context_agent_degraded", sku_id=sku.id, cycle_date=cycle_date, detail=note)
            return (
                {
                    "day_of_week": cached.day_of_week,
                    "is_weekend": cached.is_weekend,
                    "promo": cached.promo,
                    "school_holiday": cached.school_holiday,
                    "state_holiday": cached.state_holiday,
                    "state_holiday_flag": cached.state_holiday_flag,
                },
                True,
                note,
            )

    def run_cycle(self, session: Session, sku_id: int, cycle_date: dt.date) -> CycleResult:
        sku = session.get(SKU, sku_id)
        if sku is None:
            raise ValueError(f"SKU {sku_id} not found")

        mcp_tools._log_audit(session, "cycle_started", sku_id=sku_id, cycle_date=cycle_date)

        if sku.is_control_group:
            mcp_tools._log_audit(session, "control_group_skipped", sku_id=sku_id, cycle_date=cycle_date)
            session.commit()
            return CycleResult(sku_id=sku_id, cycle_date=cycle_date, status="control_group_skipped", final_price=sku.live_price)

        try:
            snapshot = mcp_tools._get_sku_snapshot_impl(session, sku_id)
        except DataQualityError as exc:
            return self._fail_closed(session, sku, cycle_date, "cycle_failed_closed_data_quality", str(exc))
        current_price = snapshot["current_price"]

        context, context_degraded, context_note = self._resolve_context(session, sku, cycle_date)
        if context is None:
            return self._fail_closed(session, sku, cycle_date, "cycle_failed_closed_no_context", context_note or "no context available")

        try:
            forecast_dict = mcp_tools._get_forecast_impl(session, sku_id, None)
            elasticity_dict = mcp_tools._get_elasticity_impl(session, sku_id)
        except InsufficientDataError as exc:
            return self._fail_closed(session, sku, cycle_date, "cycle_failed_closed_insufficient_data", str(exc))

        forecast = QuantileForecast(
            sku_id=sku_id,
            location_id=sku.location_id,
            horizon_days=forecast_dict["horizon_days"],
            as_of_date=dt.date.fromisoformat(forecast_dict["as_of_date"]),
            forecast_date=dt.date.fromisoformat(forecast_dict["forecast_date"]),
            p10=forecast_dict["p10"],
            p50=forecast_dict["p50"],
            p90=forecast_dict["p90"],
            wape=forecast_dict["wape"],
            pinball_loss=forecast_dict["pinball_loss"],
            n_train_obs=forecast_dict["n_train_obs"],
            n_holdout_obs=forecast_dict["n_holdout_obs"],
        )
        elasticity = ElasticityEstimate(**elasticity_dict)

        optimizer_result = price_optimizer.compute_optimal_price(sku, elasticity, forecast, current_price)
        guardrail_result = guardrails.apply_guardrails(session, sku, optimizer_result.candidate_price, current_price, cycle_date)

        expected_revenue_impact_pct = abs(guardrail_result.final_price / current_price - 1.0) if current_price else 0.0
        confidence_width = max(elasticity.ci_high - elasticity.ci_low, 0.0)
        routing = guardrails.route_proposal(session, expected_revenue_impact_pct, confidence_width)

        guardrail_status = (
            "suppressed: min interval"
            if guardrail_result.suppressed_min_interval
            else ("; ".join(guardrail_result.breach_reasons) if guardrail_result.breach_reasons else "within bounds")
        )
        rationale = generate_rationale(
            RationaleContext(
                sku_code=sku.sku_code,
                location_id=sku.location_id,
                current_price=current_price,
                proposed_price=guardrail_result.final_price,
                key_driver="demand forecast" if abs(forecast.p50) > 0 else "elasticity",
                elasticity_point=elasticity.point_estimate,
                confidence_width=confidence_width,
                guardrail_status=guardrail_status,
                route=routing.route,
            )
        )

        proposal_id = mcp_tools._propose_price_change_impl(
            session,
            sku_id=sku_id,
            cycle_date=cycle_date,
            current_price=current_price,
            candidate_price=optimizer_result.candidate_price,
            final_price=guardrail_result.final_price,
            elasticity_point=elasticity.point_estimate,
            elasticity_ci_low=elasticity.ci_low,
            elasticity_ci_high=elasticity.ci_high,
            forecast_p50=forecast.p50,
            guardrail_breach_reasons="; ".join(guardrail_result.breach_reasons),
            suppressed_min_interval=guardrail_result.suppressed_min_interval,
            context_degraded=context_degraded,
            route=routing.route,
            routing_reason=routing.reason,
            rationale_text=rationale.text,
            rationale_source=rationale.source,
            cost=sku.base_cost,
            unclipped_lerner_price=optimizer_result.unclipped_lerner_price,
            floor_price=guardrail_result.floor,
            ceiling_price=guardrail_result.ceiling,
            confidence=optimizer_result.confidence_factor,
            forecast_p10=forecast.p10,
            forecast_p90=forecast.p90,
            elasticity_is_fallback=elasticity.is_fallback,
        )

        if guardrail_result.suppressed_min_interval:
            session.commit()
            return CycleResult(sku_id=sku_id, cycle_date=cycle_date, status="suppressed", final_price=current_price, proposal_id=proposal_id, reasons=guardrail_result.breach_reasons)

        if routing.route == "auto_apply":
            mcp_tools._publish_price_impl(session, sku_id, guardrail_result.final_price, cycle_date, proposal_id, decided_by="orchestrator:auto_apply")
            session.commit()
            return CycleResult(sku_id=sku_id, cycle_date=cycle_date, status="auto_applied", final_price=guardrail_result.final_price, proposal_id=proposal_id)

        session.commit()
        return CycleResult(sku_id=sku_id, cycle_date=cycle_date, status="queued", final_price=current_price, proposal_id=proposal_id, reasons=[routing.reason])
