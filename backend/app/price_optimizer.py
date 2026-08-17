"""Price Optimiser Agent: FR-7 -- deterministic profit-maximizing price via
the Lerner condition, before Guardrails clip it (guardrails.py, next).

`P* = C * eps / (1 + eps)` where `eps` is the (typically negative)
elasticity point estimate from `demand_analytics.estimate_elasticity`. Pure
arithmetic -- no LLM, no randomness, no DB write. Given the same
elasticity/cost/forecast inputs this always returns the same price
(FR-7's determinism consequence).

Confidence-linked sizing (FR-7's other named consequence): a wider
elasticity confidence interval means less certainty in `eps`, so the
allowed move away from `current_price` shrinks -- independent of, and in
addition to, Guardrails' own separate `max_change_pct` bound (FR-8).
"""

from __future__ import annotations

from dataclasses import dataclass

from .demand_analytics import ElasticityEstimate, QuantileForecast
from .models import SKU

# Denominator safety clamp for the Lerner formula's `1 + eps` term when
# eps is near -1 (unit-elastic singularity). This is a numerical guard, not
# a business rule -- the resulting extreme-but-finite price is left for
# Guardrails to bound (FR-7's "still bounded by Guardrails" consequence for
# the inelastic case).
DENOMINATOR_EPSILON = 1e-6

# Base maximum move (as a fraction of current_price) the Optimiser itself
# will propose in one cycle, before confidence-linked shrinkage and before
# Guardrails' independent max_change_pct clip.
BASE_MAX_MOVE_PCT = 0.20

# A confidence-interval width (ci_high - ci_low, in log-price-coefficient
# units) at or above this is treated as "no meaningful confidence" for
# move-sizing purposes -- the allowed move shrinks to MIN_CONFIDENCE_FACTOR
# of BASE_MAX_MOVE_PCT rather than further, so the optimizer never proposes
# a literally-zero move (that's Guardrails'/routing's job, not this one's).
CI_WIDTH_FOR_ZERO_CONFIDENCE = 2.0
MIN_CONFIDENCE_FACTOR = 0.25


@dataclass
class OptimalPriceResult:
    sku_id: int
    current_price: float
    candidate_price: float
    unclipped_lerner_price: float
    elasticity_used: float
    confidence_width: float
    confidence_factor: float
    allowed_move_pct: float
    forecast_p50: float


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _lerner_price(cost: float, eps: float) -> float:
    denom = 1.0 + eps
    if abs(denom) < DENOMINATOR_EPSILON:
        denom = DENOMINATOR_EPSILON if denom >= 0 else -DENOMINATOR_EPSILON
    return cost * eps / denom


def compute_optimal_price(
    sku: SKU,
    elasticity: ElasticityEstimate,
    forecast: QuantileForecast,
    current_price: float,
) -> OptimalPriceResult:
    """FR-7: candidate optimal price for `sku` from `elasticity`,
    `sku.base_cost`, and `forecast` (confidence-linked move sizing).
    Deterministic: no randomness, no I/O.
    """
    cost = sku.base_cost
    eps = elasticity.point_estimate
    lerner_price = _lerner_price(cost, eps)

    ci_width = max(elasticity.ci_high - elasticity.ci_low, 0.0)
    normalized_width = _clamp(ci_width / CI_WIDTH_FOR_ZERO_CONFIDENCE, 0.0, 1.0)
    confidence_factor = _clamp(1.0 - normalized_width, MIN_CONFIDENCE_FACTOR, 1.0)
    allowed_move_pct = BASE_MAX_MOVE_PCT * confidence_factor

    max_delta = current_price * allowed_move_pct
    raw_delta = lerner_price - current_price
    clamped_delta = _clamp(raw_delta, -max_delta, max_delta)
    candidate_price = current_price + clamped_delta

    return OptimalPriceResult(
        sku_id=sku.id,
        current_price=current_price,
        candidate_price=candidate_price,
        unclipped_lerner_price=lerner_price,
        elasticity_used=eps,
        confidence_width=ci_width,
        confidence_factor=confidence_factor,
        allowed_move_pct=allowed_move_pct,
        forecast_p50=forecast.p50,
    )
