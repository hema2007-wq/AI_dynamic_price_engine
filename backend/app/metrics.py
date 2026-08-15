"""FR-23: backtested lift and accuracy metrics, computed per addendum's
"Metric computation methods" section. Powers the Outcome view (FR-21).

Every number here is a modeled backtest against replayed historical/
synthetic data, not a live A/B result (PRD §4.10's `[ASSUMPTION]`) -- the
revenue-lift counterfactual in particular is a projection via the same
elasticity model used to price, not an observed alternate-universe number.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy.orm import Session

from . import demand_analytics
from .models import SKU, Proposal, SKUDailyRecord


@dataclass
class RevenueLift:
    treatment_realized_revenue: float
    treatment_counterfactual_revenue: float
    lift_pct: float | None
    control_realized_revenue: float
    n_treatment_skus: int
    n_control_skus: int


@dataclass
class ForecastAccuracy:
    mean_wape: float | None
    mean_pinball_loss: float | None
    n_skus: int


@dataclass
class ElasticityStability:
    mean_std: float | None
    max_abs_delta: float | None
    n_skus_tracked: int


@dataclass
class RoutingStats:
    auto_apply_rate: float | None
    override_rate: float | None
    n_proposals: int


@dataclass
class DecisionLatency:
    p50_seconds: float | None
    p90_seconds: float | None
    n_decided: int


@dataclass
class OutcomeMetrics:
    revenue_lift: RevenueLift
    forecast_accuracy: ForecastAccuracy
    elasticity_stability: ElasticityStability
    routing: RoutingStats
    decision_latency: DecisionLatency
    computed_at: dt.datetime = field(default_factory=lambda: dt.datetime.now(dt.timezone.utc))


def _revenue_lift(session: Session) -> RevenueLift:
    """Realized revenue (from the actual synthesized price/quantity
    series) vs. a counterfactual projected at each SKU's `base_price`
    using its own elasticity point estimate: `qty_cf = qty_actual *
    (base_price / price_actual) ** elasticity`. Control Group SKUs are
    reported at their own realized revenue only, as the sanity
    cross-check the addendum names (never repriced, so there's no
    "treatment" counterfactual to project for them).
    """
    treatment_realized = 0.0
    treatment_counterfactual = 0.0
    control_realized = 0.0
    n_treatment = 0
    n_control = 0

    for sku in session.query(SKU).all():
        rows = session.query(SKUDailyRecord).filter_by(sku_id=sku.id).all()
        if not rows:
            continue
        realized = sum(r.price * r.quantity for r in rows)

        if sku.is_control_group:
            control_realized += realized
            n_control += 1
            continue

        n_treatment += 1
        treatment_realized += realized
        try:
            elasticity = demand_analytics.estimate_elasticity(session, sku.id)
        except demand_analytics.InsufficientDataError:
            treatment_counterfactual += realized  # no model available -- fall back to realized (zero implied lift for this SKU)
            continue

        eps = elasticity.point_estimate
        cf_revenue = 0.0
        for r in rows:
            if r.price <= 0:
                continue
            ratio = sku.base_price / r.price
            cf_qty = r.quantity * (ratio**eps)
            cf_revenue += sku.base_price * cf_qty
        treatment_counterfactual += cf_revenue

    lift_pct = (
        (treatment_realized - treatment_counterfactual) / treatment_counterfactual
        if treatment_counterfactual > 0
        else None
    )

    return RevenueLift(
        treatment_realized_revenue=treatment_realized,
        treatment_counterfactual_revenue=treatment_counterfactual,
        lift_pct=lift_pct,
        control_realized_revenue=control_realized,
        n_treatment_skus=n_treatment,
        n_control_skus=n_control,
    )


def _forecast_accuracy(session: Session) -> ForecastAccuracy:
    wapes: list[float] = []
    pinballs: list[float] = []
    n = 0
    for sku in session.query(SKU).filter_by(is_control_group=False).all():
        try:
            forecast = demand_analytics.forecast_quantiles(session, sku.id)
        except demand_analytics.InsufficientDataError:
            continue
        n += 1
        if forecast.wape is not None:
            wapes.append(forecast.wape)
        if forecast.pinball_loss is not None:
            pinballs.append(forecast.pinball_loss)

    return ForecastAccuracy(
        mean_wape=float(np.mean(wapes)) if wapes else None,
        mean_pinball_loss=float(np.mean(pinballs)) if pinballs else None,
        n_skus=n,
    )


def _elasticity_stability(session: Session) -> ElasticityStability:
    """Rolling std / max delta between consecutive Proposal.elasticity_point
    values per SKU, ordered by cycle_date -- reuses the elasticity already
    recorded on every Proposal (including suppressed ones) rather than
    requiring a separate re-estimation pass."""
    by_sku: dict[int, list[float]] = {}
    rows = session.query(Proposal.sku_id, Proposal.cycle_date, Proposal.elasticity_point).order_by(Proposal.sku_id, Proposal.cycle_date).all()
    for sku_id, _cycle_date, point in rows:
        by_sku.setdefault(sku_id, []).append(point)

    stds: list[float] = []
    max_deltas: list[float] = []
    for points in by_sku.values():
        if len(points) < 2:
            continue
        arr = np.array(points)
        stds.append(float(np.std(arr)))
        max_deltas.append(float(np.max(np.abs(np.diff(arr)))))

    return ElasticityStability(
        mean_std=float(np.mean(stds)) if stds else None,
        max_abs_delta=float(np.max(max_deltas)) if max_deltas else None,
        n_skus_tracked=len(stds),
    )


def _routing_stats(session: Session) -> RoutingStats:
    proposals = session.query(Proposal).all()
    n = len(proposals)
    if n == 0:
        return RoutingStats(auto_apply_rate=None, override_rate=None, n_proposals=0)

    auto_applied = sum(1 for p in proposals if p.status == "auto_applied")
    decided = [p for p in proposals if p.status in ("approved", "rejected", "overridden")]
    overridden = sum(1 for p in decided if p.status == "overridden")

    return RoutingStats(
        auto_apply_rate=auto_applied / n,
        override_rate=(overridden / len(decided)) if decided else None,
        n_proposals=n,
    )


def _decision_latency(session: Session) -> DecisionLatency:
    proposals = session.query(Proposal).filter(Proposal.decided_at.isnot(None)).all()
    latencies = []
    for p in proposals:
        created = p.created_at if p.created_at.tzinfo else p.created_at.replace(tzinfo=dt.timezone.utc)
        decided = p.decided_at if p.decided_at.tzinfo else p.decided_at.replace(tzinfo=dt.timezone.utc)
        latencies.append((decided - created).total_seconds())

    if not latencies:
        return DecisionLatency(p50_seconds=None, p90_seconds=None, n_decided=0)

    arr = np.array(latencies)
    return DecisionLatency(
        p50_seconds=float(np.percentile(arr, 50)),
        p90_seconds=float(np.percentile(arr, 90)),
        n_decided=len(latencies),
    )


def compute_outcome_metrics(session: Session) -> OutcomeMetrics:
    """FR-23: all six Outcome-view metrics in one pass."""
    return OutcomeMetrics(
        revenue_lift=_revenue_lift(session),
        forecast_accuracy=_forecast_accuracy(session),
        elasticity_stability=_elasticity_stability(session),
        routing=_routing_stats(session),
        decision_latency=_decision_latency(session),
    )
