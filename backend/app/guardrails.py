"""Guardrail & Policy Layer (FR-8) and Confidence-Based Routing (FR-9).

Applies hard commercial bounds to every candidate price before it can
become a live Proposal, then decides -- from Elasticity confidence and
expected revenue impact -- whether a Proposal Auto-applies or queues for
the category manager. Thresholds live in `PricingPolicyConfig` (DB), so
FR-20's dashboard can edit them later without a backend redeploy (per that
FR's consequence) -- nothing here is hardcoded.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from .models import SKU, PricingPolicyConfig


def get_policy_config(session: Session) -> PricingPolicyConfig:
    """The singleton (id=1) policy row, creating it with defaults on first
    use so callers never have to special-case "no config yet"."""
    config = session.get(PricingPolicyConfig, 1)
    if config is None:
        config = PricingPolicyConfig(id=1)
        session.add(config)
        session.flush()
    return config


def _rounding_endings(config: PricingPolicyConfig) -> list[float]:
    return [float(x) for x in config.rounding_endings.split(",") if x.strip()]


def _round_to_price_point(price: float, endings: list[float], ceiling: float) -> float:
    """Nearest configured psychological ending (e.g. .99/.95) at or below
    `price`'s integer part, without exceeding `ceiling` -- FR-8's "no raw
    unrounded optimizer output is ever published" plus "no Proposal ever
    has a published price outside its ceiling" both hold simultaneously.
    """
    if price <= 0:
        return 0.0
    base = float(int(price))
    candidates = sorted((base + e for e in endings), reverse=True)
    for candidate in candidates:
        if candidate <= price + 1e-9 and candidate <= ceiling + 1e-9:
            return round(candidate, 2)
    # Every candidate exceeded price or ceiling (e.g. price/ceiling near an
    # integer boundary) -- fall back to the smallest ending one integer down.
    fallback = base - 1.0 + min(endings)
    return round(max(fallback, 0.0), 2)


@dataclass
class GuardrailResult:
    sku_id: int
    input_price: float
    current_price: float
    floor: float
    ceiling: float
    final_price: float
    suppressed_min_interval: bool
    breach_reasons: list[str] = field(default_factory=list)

    @property
    def was_changed(self) -> bool:
        return self.final_price != self.current_price


def apply_guardrails(
    session: Session,
    sku: SKU,
    candidate_price: float,
    current_price: float,
    cycle_date: dt.date,
) -> GuardrailResult:
    """FR-8: clip `candidate_price` to configured floor/ceiling/max-change,
    suppress the change entirely if `sku` was repriced within the
    configured minimum interval, then round to the configured psychological
    price point. Every branch is flagged in `breach_reasons`, never silent.
    """
    config = get_policy_config(session)
    floor = sku.base_price * config.floor_pct
    ceiling = sku.base_price * config.ceiling_pct
    breach_reasons: list[str] = []

    if sku.last_price_change_date is not None:
        days_since = (cycle_date - sku.last_price_change_date).days
        if days_since < config.min_interval_days:
            return GuardrailResult(
                sku_id=sku.id,
                input_price=candidate_price,
                current_price=current_price,
                floor=floor,
                ceiling=ceiling,
                final_price=current_price,
                suppressed_min_interval=True,
                breach_reasons=[
                    f"min_interval: repriced {days_since}d ago, min_interval_days={config.min_interval_days}"
                ],
            )

    price = candidate_price
    if price < floor:
        breach_reasons.append(f"floor: {candidate_price:.2f} < floor {floor:.2f}")
        price = floor
    elif price > ceiling:
        breach_reasons.append(f"ceiling: {candidate_price:.2f} > ceiling {ceiling:.2f}")
        price = ceiling

    max_delta = current_price * config.max_change_pct
    delta = price - current_price
    if delta > max_delta:
        breach_reasons.append(
            f"max_change_pct: requested +{delta / current_price:.1%} > cap +{config.max_change_pct:.1%}"
        )
        price = current_price + max_delta
    elif delta < -max_delta:
        breach_reasons.append(
            f"max_change_pct: requested {delta / current_price:.1%} < cap -{config.max_change_pct:.1%}"
        )
        price = current_price - max_delta

    endings = _rounding_endings(config)
    final_price = _round_to_price_point(price, endings, ceiling)
    # Rounding must never push the price back below the floor.
    if final_price < floor:
        final_price = round(floor, 2)

    return GuardrailResult(
        sku_id=sku.id,
        input_price=candidate_price,
        current_price=current_price,
        floor=floor,
        ceiling=ceiling,
        final_price=final_price,
        suppressed_min_interval=False,
        breach_reasons=breach_reasons,
    )


@dataclass
class RoutingDecision:
    route: str  # "auto_apply" | "approval_queue"
    reason: str


def route_proposal(
    session: Session,
    expected_revenue_impact_pct: float,
    confidence_width: float,
) -> RoutingDecision:
    """FR-9: route to Auto-apply only when BOTH the expected revenue impact
    and the elasticity confidence-interval width are below the configured
    thresholds; otherwise the Approval Queue. Thresholds are read from
    `PricingPolicyConfig`, never hardcoded (FR-9's consequence).
    """
    config = get_policy_config(session)
    impact_ok = abs(expected_revenue_impact_pct) <= config.auto_apply_max_impact_pct
    confidence_ok = confidence_width <= config.auto_apply_max_confidence_width

    if impact_ok and confidence_ok:
        return RoutingDecision(
            route="auto_apply",
            reason=(
                f"impact {expected_revenue_impact_pct:.2%} <= {config.auto_apply_max_impact_pct:.2%} "
                f"and confidence width {confidence_width:.3f} <= {config.auto_apply_max_confidence_width:.3f}"
            ),
        )

    reasons = []
    if not impact_ok:
        reasons.append(f"impact {expected_revenue_impact_pct:.2%} > {config.auto_apply_max_impact_pct:.2%}")
    if not confidence_ok:
        reasons.append(f"confidence width {confidence_width:.3f} > {config.auto_apply_max_confidence_width:.3f}")
    return RoutingDecision(route="approval_queue", reason="; ".join(reasons))
