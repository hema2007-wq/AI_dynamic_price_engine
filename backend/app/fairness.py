"""FR-10: structural fairness constraint.

The system prices only on demand/supply/market signals present in the
dataset -- never on any individual-customer or protected-characteristic
field. This is enforced structurally rather than by policy: the canonical
schema (`models.py`) never ingests a customer-identifying or
protected-characteristic column in the first place (FR-1/FR-2 only bring in
Location/store/demand fields), and `ALLOWED_FEATURE_FIELDS` below is the
allow-list every feature-building function's column list is tested against
(see `tests/test_fairness.py`), so a future accidental addition of a
disallowed field is caught rather than silently shipped.
"""

from __future__ import annotations

# Every column any agent (FR-4 forecast, FR-5 elasticity, FR-6 context,
# FR-7 optimizer) is allowed to read as a model feature or pricing input.
# All of it traces to Location-level real demand drivers (FR-1) or the
# synthetic SKU/price/cost layer (FR-2) -- never a customer/order-level or
# protected-characteristic field, because no such field exists in the
# canonical schema to begin with.
ALLOWED_FEATURE_FIELDS: frozenset[str] = frozenset(
    {
        # Price / cost / demand (SKU, SKUDailyRecord)
        "price",
        "cost",
        "quantity",
        "base_price",
        "base_cost",
        # Calendar / promo (DailyRecord, derived)
        "day_of_week",
        "month",
        "is_weekend",
        "promo",
        "school_holiday",
        "state_holiday",
        "state_holiday_flag",
        # Store metadata (Location)
        "store_type",
        "assortment",
        "competition_distance",
        # Derived model features
        "lag_1",
        "lag_7",
        "rolling_mean_7",
        "rolling_std_7",
        "sku_id",
        "category",
    }
)


class DisallowedFeatureError(ValueError):
    """Raised when a feature-building function references a field outside
    the FR-10 allow-list."""


def assert_allowed_fields(columns: list[str]) -> None:
    """Structural check: every column in `columns` must be in
    `ALLOWED_FEATURE_FIELDS`. Raises `DisallowedFeatureError` naming the
    offending field(s) otherwise -- fails loudly rather than silently
    admitting a protected-characteristic or customer-identifying field.
    """
    disallowed = sorted(set(columns) - ALLOWED_FEATURE_FIELDS)
    if disallowed:
        raise DisallowedFeatureError(
            f"Feature column(s) not in FR-10 allow-list: {disallowed}"
        )
