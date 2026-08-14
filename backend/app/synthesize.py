"""FR-2: synthetic SKU catalog and price/cost/quantity layer generation.

Implements addendum.md's "Synthetic SKU / price / cost layer" algorithm
exactly as documented there:

  1. SKU catalog per Location: 8-12 SKUs from a fixed category list,
     catalog size/mix varies by Assortment/StoreType.
  2. Base price + cost per SKU: category-typical price, cost gives a
     realistic gross margin (20-40%, category-dependent).
  3. Quantity split: each Location's real daily Sales is distributed
     across its SKUs by category demand-share weight + per-day noise,
     converted to a per-SKU quantity via that SKU's price. Constructed to
     sum back to the real daily Sales within +/-2%.
  4. Independent randomized price variation: small per-SKU price
     movements over time, drawn independently of the day's demand-share
     noise term (occasionally larger on synthetic "guardrail test" days).
  5. Source tagging: every SKU/SKUDailyRecord row is source="synthetic".

Design note on step 3+4 interaction (revised after review -- see below):
quantity is NOT computed as revenue_share/price. That earlier version was
an accounting identity (revenue_share = quantity * price by construction)
rather than a demand response to price: it would have forced every SKU's
observed price elasticity to converge to exactly -1.0, mechanically,
regardless of category -- a generator artifact that defeats the entire
point of injecting independent price variation (FR-5 is supposed to
recover a *genuine* elasticity from it).

The corrected mechanism:

  1. Each SKU is assigned a hidden `true_elasticity` at catalog-generation
     time (step 1-2, category-typical range -- see CATEGORY_PROFILES).
     It's stored on the SKU row as a synthetic-only diagnostic field, never
     read by anything downstream of generation.
  2. Per day, `baseline_qty_i = (norm_weight_i * demand_noise_i * sales) /
     base_price_i` -- what quantity would be at each SKU's *base* price,
     under the same independent demand-noise draw as before.
  3. The price response is applied explicitly:
     `qty_i = baseline_qty_i * (price_i / base_price_i) ** true_elasticity_i`,
     where price_i comes from the same independently-drawn price_variation
     term as before. This is a real functional relationship between price
     and quantity, not an identity -- a later log(qty) ~ log(price)
     regression now recovers something close to `true_elasticity_i`,
     not a fixed -1.
  4. Reconciliation to real Sales happens with a single **day-level
     scalar** `k = sales / sum(qty_i * price_i)` applied to every SKU that
     day (`qty_i *= k`), not a per-SKU division. This preserves each SKU's
     relative price-response shape (so the elasticity signal survives)
     while still tying the day's total revenue back to real Sales within
     the +/-2% tolerance. `k` acts like a day fixed-effect that a later
     regression should control for -- consistent with day/store fixed
     effects already being a documented control variable class in the
     PRD -- and is a disclosed modeling choice, not a hidden confound.
  5. `demand_noise` and `price_variation` remain independently drawn
     exactly as before -- only the quantity formula changed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
from sqlalchemy import insert
from sqlalchemy.orm import Session

from .models import SKU, DailyRecord, Location, SKUDailyRecord

logger = logging.getLogger(__name__)

RECONCILIATION_TOLERANCE = 0.02  # +/-2%, per FR-2 / I/O matrix

# The fixed category list from addendum.md step 1, in the order given there.
# First 6 are treated as "core" (near-universal staples); last 6 are
# "extended" categories a smaller/basic-assortment store may not carry.
#
# "elasticity" is the (low, high) range `true_elasticity` is drawn from --
# category-typical price elasticity of demand, always negative (higher
# price -> lower quantity). Three tiers, per category economics:
#   staples (necessities, few substitutes)     -> -0.7 .. -0.2  (inelastic)
#   mid (habitual but somewhat swappable)       -> -1.2 .. -0.6
#   discretionary (optional, easy to defer/skip)-> -2.2 .. -1.0 (elastic)
# Frozen and Meat/Deli aren't necessities in the same way as Dairy/Produce/
# Bakery but are still everyday staples for most shoppers -- Meat/Deli is
# grouped with staples, Frozen with mid, as a disclosed extension of the
# same three-tier taxonomy to the two categories it didn't explicitly cover.
CATEGORY_PROFILES: dict[str, dict] = {
    "Dairy":          {"price": (1.5, 4.5),  "margin": (0.20, 0.28), "weight": 1.4, "core": True,  "elasticity": (-0.7, -0.2)},
    "Bakery":         {"price": (2.0, 6.0),  "margin": (0.25, 0.35), "weight": 1.1, "core": True,  "elasticity": (-0.7, -0.2)},
    "Produce":        {"price": (1.0, 3.5),  "margin": (0.18, 0.25), "weight": 1.5, "core": True,  "elasticity": (-0.7, -0.2)},
    "Beverages":      {"price": (1.5, 5.0),  "margin": (0.25, 0.35), "weight": 1.2, "core": True,  "elasticity": (-1.2, -0.6)},
    "Household":      {"price": (3.0, 12.0), "margin": (0.30, 0.40), "weight": 0.8, "core": True,  "elasticity": (-1.2, -0.6)},
    "Snacks":         {"price": (1.5, 5.0),  "margin": (0.28, 0.38), "weight": 1.0, "core": True,  "elasticity": (-1.2, -0.6)},
    "Frozen":         {"price": (2.5, 8.0),  "margin": (0.25, 0.33), "weight": 0.7, "core": False, "elasticity": (-1.2, -0.6)},
    "Meat/Deli":      {"price": (4.0, 15.0), "margin": (0.20, 0.28), "weight": 0.9, "core": False, "elasticity": (-0.7, -0.2)},
    "Personal Care":  {"price": (3.0, 10.0), "margin": (0.32, 0.40), "weight": 0.5, "core": False, "elasticity": (-2.2, -1.0)},
    "Baby":           {"price": (4.0, 14.0), "margin": (0.28, 0.36), "weight": 0.3, "core": False, "elasticity": (-2.2, -1.0)},
    "Pet":            {"price": (3.0, 12.0), "margin": (0.28, 0.36), "weight": 0.25, "core": False, "elasticity": (-2.2, -1.0)},
    "Seasonal":       {"price": (2.0, 10.0), "margin": (0.30, 0.40), "weight": 0.2, "core": False, "elasticity": (-2.2, -1.0)},
}

CORE_CATEGORIES = [c for c, p in CATEGORY_PROFILES.items() if p["core"]]
EXTENDED_CATEGORIES = [c for c, p in CATEGORY_PROFILES.items() if not p["core"]]

# Assortment (a=basic, b=extra, c=extended, per Rossmann docs) biases catalog
# size within the 8-12 range the addendum specifies.
ASSORTMENT_CATALOG_SIZE: dict[str, tuple[int, int]] = {
    "a": (8, 9),
    "b": (9, 11),
    "c": (10, 12),
}
DEFAULT_CATALOG_SIZE = (8, 12)

# StoreType nudges which extended categories a Location is more likely to
# carry (e.g. a supercenter-like format leans Baby/Pet/Seasonal). Weights
# are relative, not absolute probabilities -- normalized at use time.
# This is a disclosed heuristic filling in addendum step 1's "varies by
# StoreType" direction; it does not change the category list or the 8-12
# catalog-size shape the addendum specifies.
STORE_TYPE_EXTENDED_BIAS: dict[str, dict[str, float]] = {
    "a": {"Frozen": 1.3, "Meat/Deli": 1.2, "Personal Care": 1.0, "Baby": 0.8, "Pet": 0.8, "Seasonal": 0.9},
    "b": {"Frozen": 1.0, "Meat/Deli": 0.9, "Personal Care": 1.1, "Baby": 1.3, "Pet": 1.2, "Seasonal": 1.1},
    "c": {"Frozen": 1.1, "Meat/Deli": 1.0, "Personal Care": 1.2, "Baby": 1.0, "Pet": 1.0, "Seasonal": 1.2},
    "d": {"Frozen": 1.2, "Meat/Deli": 1.1, "Personal Care": 0.9, "Baby": 0.9, "Pet": 0.9, "Seasonal": 1.0},
}

PRICE_VARIATION_STD_RANGE = (0.02, 0.08)  # normal day: +/-2-8%
SPIKE_PROBABILITY = 0.05  # occasional "guardrail test" days
SPIKE_RANGE = (0.15, 0.25)  # larger spike magnitude
DEMAND_NOISE_STD = 0.15  # per-SKU per-day multiplicative demand-share noise


@dataclass
class SynthesizeStats:
    location_id: int
    sku_count: int
    daily_records_synthesized: int
    max_reconciliation_pct_diff: float


def _extended_weights(store_type: str) -> np.ndarray:
    bias = STORE_TYPE_EXTENDED_BIAS.get(store_type.lower(), {})
    raw = np.array([bias.get(c, 1.0) for c in EXTENDED_CATEGORIES], dtype=float)
    return raw / raw.sum()


def _catalog_size(assortment: str, rng: np.random.Generator) -> int:
    lo, hi = ASSORTMENT_CATALOG_SIZE.get(assortment.lower(), DEFAULT_CATALOG_SIZE)
    return int(rng.integers(lo, hi + 1))


def generate_catalog(location: Location, rng: np.random.Generator) -> list[SKU]:
    """FR-2 steps 1-2: pick a Location's SKU categories and assign base price/cost."""
    size = _catalog_size(location.assortment, rng)

    chosen = list(CORE_CATEGORIES[: min(len(CORE_CATEGORIES), size)])
    remaining = size - len(chosen)
    if remaining > 0:
        weights = _extended_weights(location.store_type)
        n_pick = min(remaining, len(EXTENDED_CATEGORIES))
        picks = rng.choice(EXTENDED_CATEGORIES, size=n_pick, replace=False, p=weights)
        chosen.extend(picks.tolist())
    if len(chosen) > size:
        chosen = list(rng.choice(chosen, size=size, replace=False))

    skus: list[SKU] = []
    for i, category in enumerate(chosen):
        profile = CATEGORY_PROFILES[category]
        price = round(float(rng.uniform(*profile["price"])), 2)
        margin = float(rng.uniform(*profile["margin"]))
        cost = round(price * (1 - margin), 2)
        elasticity = float(rng.uniform(*profile["elasticity"]))
        code_category = category.upper().replace("/", "-").replace(" ", "")
        sku_code = f"STORE{location.id}-{code_category}-{i + 1}"
        skus.append(
            SKU(
                location_id=location.id,
                sku_code=sku_code,
                category=category,
                base_price=price,
                base_cost=cost,
                true_elasticity=elasticity,
                source="synthetic",
            )
        )
    return skus


def _check_reconciliation(
    quantities: np.ndarray,
    prices: np.ndarray,
    sales: float,
    location_id: int,
    date,
    tolerance: float = RECONCILIATION_TOLERANCE,
) -> float:
    """Raise if the synthesized per-SKU quantities*prices don't sum back to
    real Sales within `tolerance`. Returns the pct diff (0.0 when sales==0)."""
    reconciled = float(np.sum(quantities * prices))
    if sales <= 0:
        return 0.0
    pct_diff = abs(reconciled - sales) / sales
    if pct_diff > tolerance:
        raise ValueError(
            f"Quantity split for location {location_id} on {date} reconstructs "
            f"revenue {reconciled:.2f} vs real Sales {sales:.2f} "
            f"({pct_diff:.2%} diff), exceeding the +/-{tolerance:.0%} tolerance"
        )
    return pct_diff


def _elasticity_response(price_ratio: np.ndarray, elasticity: np.ndarray) -> np.ndarray:
    """The genuine price-response multiplier: (price/base_price) ** elasticity.

    Extracted as its own function so the core generation mechanism is
    directly, deterministically testable (see test_synthesize.py) --
    independent of demand_noise, day-level reconciliation, and every other
    stochastic piece around it. A negative `elasticity` means the response
    is < 1 when price_ratio > 1 (price up -> quantity down) and > 1 when
    price_ratio < 1 (price down -> quantity up).
    """
    return np.power(price_ratio, elasticity)


def synthesize_daily_records(
    session: Session,
    location: Location,
    skus: list[SKU],
    rng: np.random.Generator,
) -> SynthesizeStats:
    """FR-2 steps 3-4: split each real daily Sales across `skus` via a genuine
    price-elasticity response, and inject independent per-SKU price
    variation. Assumes `skus` are already flushed (have primary keys).

    Quantity is NOT revenue_share/price (that's an accounting identity, see
    module docstring). Instead: baseline quantity comes from demand-share
    weights + independent demand noise at each SKU's *base* price; the
    independently-varied day price is applied through that SKU's hidden
    true_elasticity as a genuine response function; then a single
    day-level scalar reconciles the day's total synthesized revenue back
    to real Sales, preserving each SKU's relative price-response shape.
    """
    if not skus:
        return SynthesizeStats(location.id, 0, 0, 0.0)

    base_weights = np.array([CATEGORY_PROFILES[s.category]["weight"] for s in skus], dtype=float)
    base_weights = base_weights / base_weights.sum()
    base_prices = np.array([s.base_price for s in skus], dtype=float)
    true_elasticities = np.array([s.true_elasticity for s in skus], dtype=float)
    n = len(skus)

    daily_records = (
        session.query(DailyRecord)
        .filter_by(location_id=location.id)
        .order_by(DailyRecord.date)
        .all()
    )

    max_pct_diff = 0.0
    count = 0
    records: list[dict] = []
    for day in daily_records:
        sales = day.sales

        # Demand-shock noise: independent draw, one per SKU per day.
        demand_noise = np.clip(rng.normal(1.0, DEMAND_NOISE_STD, size=n), 0.05, None)
        raw_weights = base_weights * demand_noise
        norm_weights = raw_weights / raw_weights.sum()
        # Baseline quantity: what each SKU would sell at its own base price,
        # under this day's demand-share noise. Not a revenue/price identity --
        # price hasn't entered yet.
        baseline_qty = (norm_weights * sales) / base_prices

        # Price-shock noise: independent draw, uncorrelated with demand_noise
        # (separate rng.* calls, no shared inputs).
        is_spike = rng.random(n) < SPIKE_PROBABILITY
        spike_magnitude = rng.uniform(*SPIKE_RANGE, size=n) * rng.choice([-1.0, 1.0], size=n)
        normal_magnitude = rng.uniform(-PRICE_VARIATION_STD_RANGE[1], PRICE_VARIATION_STD_RANGE[1], size=n)
        price_variation = np.where(is_spike, spike_magnitude, normal_magnitude)

        prices = np.maximum(base_prices * (1 + price_variation), 0.01)
        prices = np.round(prices, 2)

        # Genuine price response through each SKU's hidden true_elasticity.
        price_ratio = prices / base_prices
        qty_response = baseline_qty * _elasticity_response(price_ratio, true_elasticities)

        # Day-level reconciliation: one scalar shared by every SKU that day,
        # not a per-SKU division. Acts like a day fixed-effect a later
        # regression should control for (documented, not a hidden confound).
        if sales <= 0:
            quantities = np.zeros(n)
        else:
            revenue_pre_scale = float(np.sum(qty_response * prices))
            k = (sales / revenue_pre_scale) if revenue_pre_scale > 0 else 0.0
            quantities = qty_response * k
        quantities = np.round(quantities, 4)

        pct_diff = _check_reconciliation(quantities, prices, sales, location.id, day.date)
        max_pct_diff = max(max_pct_diff, pct_diff)

        for sku, qty, price, pv, dn in zip(skus, quantities, prices, price_variation, demand_noise):
            records.append(
                {
                    "sku_id": sku.id,
                    "date": day.date,
                    "price": float(price),
                    "quantity": float(qty),
                    "price_variation_pct": float(pv),
                    "demand_noise": float(dn),
                    "source": "synthetic",
                }
            )
        count += 1

    # Bulk INSERT (executemany) rather than one `session.add()` per
    # SKU-day: at Rossmann's real scale (~1,000+ stores x ~2-3yr date
    # range x 8-12 SKUs) that's millions of individually-tracked ORM
    # objects, which is minutes-to-hours slower than batched inserts for
    # the same rows.
    if records:
        session.execute(insert(SKUDailyRecord), records)

    return SynthesizeStats(location.id, len(skus), count, max_pct_diff)


def synthesize_location(
    session: Session,
    location: Location,
    rng: np.random.Generator | None = None,
    regenerate: bool = True,
) -> SynthesizeStats:
    """Generate (or regenerate) the full synthetic layer for one Location."""
    rng = rng or np.random.default_rng()

    if regenerate:
        existing = session.query(SKU).filter_by(location_id=location.id).all()
        for sku in existing:
            session.delete(sku)
        session.flush()

    skus = generate_catalog(location, rng)
    session.add_all(skus)
    session.flush()  # assign SKU.id before generating SKUDailyRecord rows

    stats = synthesize_daily_records(session, location, skus, rng)
    session.commit()
    logger.info(
        "Synthesized location %s: %d SKUs, %d daily records, max reconciliation diff %.4f%%",
        location.id,
        stats.sku_count,
        stats.daily_records_synthesized,
        stats.max_reconciliation_pct_diff * 100,
    )
    return stats


def synthesize_all(
    session: Session,
    seed: int | None = None,
    regenerate: bool = True,
) -> list[SynthesizeStats]:
    """Synthesize the SKU/price/cost/quantity layer for every ingested Location."""
    rng = np.random.default_rng(seed)
    results = []
    for location in session.query(Location).order_by(Location.id).all():
        results.append(synthesize_location(session, location, rng=rng, regenerate=regenerate))
    return results
