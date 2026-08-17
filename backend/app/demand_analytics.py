"""Demand Analytics Agent: FR-4 (quantile demand forecast) and FR-5 (price
elasticity with a confidence interval).

Read-only module: never writes to `DailyRecord`/`SKU`/`SKUDailyRecord` (per
the spec's frozen "Always" list) and never reads `SKU.true_elasticity` as a
model input anywhere below -- that column is generation-only ground truth
written by `synthesize.py` for the synthetic layer's own bookkeeping and
post-hoc test validation only (see that module's docstring). Every
estimate here is recovered purely from the observed (price, quantity)
series plus calendar/promo controls, exactly like a real elasticity
estimator would have to.

FR-4 -- `forecast_quantiles`: LightGBM with a quantile objective
(alpha=0.1/0.5/0.9), one model per quantile, on lag/calendar/promo
features built from `SKUDailyRecord` joined to its Location's
`DailyRecord`. Forecasts are produced recursively out to `horizon` days
past the SKU's latest known day (each step's predicted p50 feeds the next
step's lag features -- the addendum's Context Agent would supply real
future calendar/promo features in a later spec; here they're held at
their last-known value, a disclosed simplification). WAPE is computed
separately, on a held-out slice of *actual* history (true lags, not
recursive predictions) so it measures real one-step-ahead accuracy.

FR-5 -- `estimate_elasticity`: OLS of log(quantity) on log(price) plus
day-of-week/promo/holiday controls (`statsmodels`), which is what the
addendum's Design Notes specify. The synthetic layer's independently-drawn
per-SKU price variation (`synthesize.py`) is what makes this a genuine (if
synthetic) identification rather than pure observational regression --
see addendum's "Synthetic SKU / price / cost layer" section. Falls back to
a category-level pooled estimate when a SKU has fewer than
`settings.min_sku_obs` observations (cold-start guard), first pooling the
same category within the SKU's own Location, then across Locations if
still thin -- always flagged via `ElasticityEstimate.is_fallback`, never
silent.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
import weakref
from dataclasses import dataclass

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
from lightgbm import LGBMRegressor
from sqlalchemy.orm import Session

from .config import settings
from .models import SKU, DailyRecord, SKUDailyRecord

# Both estimators are pure functions of a SKU's historical (price, quantity)
# series (see module docstring: never reads SKU.current_price or
# true_elasticity), which is synthesized once up front and never mutated
# afterwards -- so re-fitting a LightGBM/OLS model for the same SKU within
# a short window is wasted work, not freshness. This cache is what keeps
# the dashboard (drilldown clicks, outcome metrics) and the replay engine's
# own pricing cycles from re-training identical models for the same SKU
# many times over. TTL is a safety margin, not a correctness requirement.
_CACHE_TTL_SECONDS = 300.0
_cache_lock = threading.Lock()
# Keyed on the session's actual bound engine object (weakly -- entries
# disappear when the engine does), not just sku_id: tests spin up isolated
# per-test databases that reassign the same small integer SKU ids, and a
# bare sku_id key would leak a cached result from one test's database into
# another's. Weak keys (rather than id(engine)) also avoid a theoretical
# id-reuse collision once a short-lived test engine is garbage collected.
# The production app has exactly one long-lived engine, so this costs
# nothing there.
_forecast_cache: "weakref.WeakKeyDictionary[object, dict[tuple[int, int], tuple[float, QuantileForecast]]]" = (
    weakref.WeakKeyDictionary()
)
_elasticity_cache: "weakref.WeakKeyDictionary[object, dict[int, tuple[float, ElasticityEstimate]]]" = (
    weakref.WeakKeyDictionary()
)

logger = logging.getLogger(__name__)

QUANTILE_ALPHAS: tuple[float, float, float] = (0.1, 0.5, 0.9)
LAG_DAYS: tuple[int, int] = (1, 7)
ROLLING_WINDOW = 7

FEATURE_COLUMNS = [
    "price",
    "day_of_week",
    "month",
    "is_weekend",
    "promo",
    "school_holiday",
    "state_holiday_flag",
    "lag_1",
    "lag_7",
    "rolling_mean_7",
    "rolling_std_7",
]

# Below this the log(price) column carries essentially no identifying
# variance -- fitting OLS on it would either be numerically unstable or
# (via pinv) silently collapse to an artificially *narrow* interval, which
# is the opposite of the I/O matrix's "degenerate price variance" row
# ("still returns a CI (wide, reflecting low identification)"). So this
# case is detected up front and routed straight to a deliberately widened
# estimate rather than trusted to statsmodels' default behavior.
PRICE_LOG_STD_DEGENERATE_THRESHOLD = 1e-3

# Controls named directly in the addendum's Design Notes: day-of-week,
# promo, state/school holiday.
CONTROL_FORMULA = "C(day_of_week) + promo + school_holiday + state_holiday_flag"

# Cap on peer SKUs pooled for the cross-Location fallback -- bounded so a
# pathological cold-start case can't drag in the entire real dataset's
# history (1,000+ Locations x ~800 days) for one thin SKU. Same-Location
# pooling needs no cap: a Location's catalog is 8-12 SKUs by construction.
CROSS_LOCATION_POOL_LIMIT = 20


class InsufficientDataError(ValueError):
    """A SKU has no (or too little) synthesized history to model at all."""


@dataclass
class QuantileForecast:
    """FR-4 result: p10/p50/p90 always satisfy p10 <= p50 <= p90 (sorted/
    clipped if the underlying models' raw output crosses -- I/O matrix's
    "Quantile crossing" row), plus WAPE from a held-out time slice."""

    sku_id: int
    location_id: int
    horizon_days: int
    as_of_date: dt.date
    forecast_date: dt.date
    p10: float
    p50: float
    p90: float
    wape: float | None
    pinball_loss: float | None  # FR-23: mean pinball loss at p10/p90 over the held-out slice
    n_train_obs: int
    n_holdout_obs: int


@dataclass
class ElasticityEstimate:
    """FR-5 result: a point estimate that always carries a confidence
    interval (never a bare number), with fallback provenance surfaced
    rather than hidden when SKU-level history is too thin."""

    sku_id: int
    point_estimate: float
    ci_low: float
    ci_high: float
    n_obs: int
    is_fallback: bool = False
    fallback_level: str | None = None  # "category_same_location" | "category_cross_location"
    fallback_note: str | None = None


def _sort_quantiles(p10: np.ndarray, p50: np.ndarray, p90: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Force non-decreasing (p10, p50, p90) at every row, regardless of
    what order the three independently-fit quantile models predicted in.
    """
    stacked = np.vstack([p10, p50, p90])
    stacked.sort(axis=0)
    return stacked[0], stacked[1], stacked[2]


def _sku_feature_frame(session: Session, sku_id: int) -> pd.DataFrame:
    """A SKU's daily (price, quantity) series joined to its Location's
    calendar/promo features (`DailyRecord`), sorted by date."""
    sku = session.get(SKU, sku_id)
    if sku is None:
        raise InsufficientDataError(f"SKU {sku_id} not found")

    rows = (
        session.query(SKUDailyRecord, DailyRecord)
        .join(
            DailyRecord,
            (DailyRecord.location_id == sku.location_id) & (DailyRecord.date == SKUDailyRecord.date),
        )
        .filter(SKUDailyRecord.sku_id == sku_id)
        .order_by(SKUDailyRecord.date)
        .all()
    )
    if not rows:
        raise InsufficientDataError(f"SKU {sku_id} has no synthesized daily history")

    records = [
        {
            "date": sku_day.date,
            "price": sku_day.price,
            "quantity": sku_day.quantity,
            "day_of_week": daily.day_of_week,
            "promo": int(daily.promo),
            "school_holiday": int(daily.school_holiday),
            "state_holiday_flag": 0 if daily.state_holiday in ("0", None) else 1,
        }
        for sku_day, daily in rows
    ]
    return pd.DataFrame.from_records(records).sort_values("date").reset_index(drop=True)


# ---------------------------------------------------------------------------
# FR-4: quantile demand forecast
# ---------------------------------------------------------------------------


def _build_forecast_features(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out["month"] = pd.to_datetime(out["date"]).dt.month
    out["is_weekend"] = out["day_of_week"].isin([6, 7]).astype(int)
    for lag in LAG_DAYS:
        out[f"lag_{lag}"] = out["quantity"].shift(lag)
    prior = out["quantity"].shift(1)
    out["rolling_mean_7"] = prior.rolling(ROLLING_WINDOW, min_periods=1).mean()
    out["rolling_std_7"] = prior.rolling(ROLLING_WINDOW, min_periods=1).std().fillna(0.0)
    return out


def _fit_quantile_models(train_df: pd.DataFrame) -> dict[float, LGBMRegressor]:
    n = len(train_df)
    models: dict[float, LGBMRegressor] = {}
    for alpha in QUANTILE_ALPHAS:
        model = LGBMRegressor(
            objective="quantile",
            alpha=alpha,
            n_estimators=min(200, max(20, n * 2)),
            max_depth=4,
            num_leaves=min(31, max(4, n // 2)),
            min_child_samples=max(1, min(20, n // 5)),
            verbosity=-1,
        )
        model.fit(train_df[FEATURE_COLUMNS], train_df["quantity"])
        models[alpha] = model
    return models


def _predict_row(models: dict[float, LGBMRegressor], row: pd.DataFrame) -> tuple[float, float, float]:
    raw = {a: float(models[a].predict(row[FEATURE_COLUMNS])[0]) for a in QUANTILE_ALPHAS}
    p10, p50, p90 = _sort_quantiles(
        np.array([raw[0.1]]), np.array([raw[0.5]]), np.array([raw[0.9]])
    )
    return float(p10[0]), float(p50[0]), float(p90[0])


def forecast_quantiles(session: Session, sku_id: int, horizon: int | None = None) -> QuantileForecast:
    """Cached FR-4 entry point -- see `_forecast_quantiles_uncached` for the
    actual model fit. Cache key includes horizon since a different horizon
    is a genuinely different forecast."""
    horizon = settings.forecast_horizon_days if horizon is None else horizon
    engine = session.get_bind()
    key = (sku_id, horizon)
    now = time.monotonic()
    with _cache_lock:
        cached = _forecast_cache.get(engine, {}).get(key)
        if cached is not None and now - cached[0] < _CACHE_TTL_SECONDS:
            return cached[1]
    result = _forecast_quantiles_uncached(session, sku_id, horizon)
    with _cache_lock:
        _forecast_cache.setdefault(engine, {})[key] = (now, result)
    return result


def _forecast_quantiles_uncached(session: Session, sku_id: int, horizon: int) -> QuantileForecast:
    """FR-4: p10/p50/p90 demand forecast `horizon` days past a SKU's latest
    known day, plus WAPE against a held-out slice of actual history.
    """
    if horizon < 1:
        raise ValueError("horizon must be >= 1")

    df = _sku_feature_frame(session, sku_id)
    sku = session.get(SKU, sku_id)

    feat = _build_forecast_features(df)
    usable = feat.dropna(subset=["lag_1", "lag_7"]).reset_index(drop=True)
    if len(usable) < 5:
        raise InsufficientDataError(
            f"SKU {sku_id} has only {len(usable)} usable observations after lag "
            "warmup; need at least 5 to fit a quantile forecast"
        )

    holdout_days = min(settings.forecast_holdout_days, max(len(usable) // 3, 0))
    if len(usable) - holdout_days < 5:
        holdout_days = max(len(usable) - 5, 0)

    train_df = usable.iloc[: len(usable) - holdout_days] if holdout_days else usable
    holdout_df = usable.iloc[len(usable) - holdout_days :] if holdout_days else usable.iloc[0:0]

    models = _fit_quantile_models(train_df)

    wape: float | None = None
    pinball_loss: float | None = None
    n_holdout = len(holdout_df)
    if n_holdout > 0:
        raw_p10 = models[0.1].predict(holdout_df[FEATURE_COLUMNS])
        raw_p50 = models[0.5].predict(holdout_df[FEATURE_COLUMNS])
        raw_p90 = models[0.9].predict(holdout_df[FEATURE_COLUMNS])
        p10_h, p50_h, p90_h = _sort_quantiles(raw_p10, raw_p50, raw_p90)
        p50_h = np.maximum(p50_h, 0.0)
        actual = holdout_df["quantity"].to_numpy()
        denom = float(np.sum(np.abs(actual)))
        wape = float(np.sum(np.abs(actual - p50_h)) / denom) if denom > 0 else None

        # FR-23: mean pinball (quantile) loss at p10/p90 -- the metric that
        # actually judges calibration, per addendum's metric-methods note,
        # rather than just point accuracy (WAPE, p50 only).
        def _pinball(actual: np.ndarray, pred: np.ndarray, alpha: float) -> np.ndarray:
            diff = actual - pred
            return np.maximum(alpha * diff, (alpha - 1) * diff)

        pinball_loss = float(
            np.mean(np.concatenate([_pinball(actual, p10_h, 0.1), _pinball(actual, p90_h, 0.9)]))
        )

    # Recursive multi-step forecast out to `horizon`: each step's predicted
    # p50 feeds the next step's lag/rolling features (real future
    # calendar/promo features are the Context Agent's job, FR-6, out of
    # scope here -- held at the last known value, disclosed above).
    history_qty = list(usable["quantity"])
    last_row = usable.iloc[-1]
    last_date = df["date"].iloc[-1]

    p10 = p50 = p90 = float(history_qty[-1])
    for step in range(1, horizon + 1):
        step_date = last_date + dt.timedelta(days=step)
        lag_1 = history_qty[-1]
        lag_7 = history_qty[-7] if len(history_qty) >= 7 else history_qty[0]
        recent = history_qty[-ROLLING_WINDOW:]
        row = pd.DataFrame(
            [
                {
                    "price": last_row["price"],
                    "day_of_week": step_date.isoweekday(),
                    "month": step_date.month,
                    "is_weekend": 1 if step_date.isoweekday() in (6, 7) else 0,
                    "promo": last_row["promo"],
                    "school_holiday": last_row["school_holiday"],
                    "state_holiday_flag": last_row["state_holiday_flag"],
                    "lag_1": lag_1,
                    "lag_7": lag_7,
                    "rolling_mean_7": float(np.mean(recent)),
                    "rolling_std_7": float(np.std(recent)) if len(recent) > 1 else 0.0,
                }
            ]
        )
        p10, p50, p90 = _predict_row(models, row)
        history_qty.append(p50)  # feed the median forward for the next step's lags

    return QuantileForecast(
        sku_id=sku_id,
        location_id=sku.location_id,
        horizon_days=horizon,
        as_of_date=last_date,
        forecast_date=last_date + dt.timedelta(days=horizon),
        p10=max(p10, 0.0),
        pinball_loss=pinball_loss,
        p50=max(p50, 0.0),
        p90=max(p90, 0.0),
        wape=wape,
        n_train_obs=len(train_df),
        n_holdout_obs=n_holdout,
    )


# ---------------------------------------------------------------------------
# FR-5: price elasticity with confidence interval
# ---------------------------------------------------------------------------


def _naive_log_log_slope(log_price: np.ndarray, log_qty: np.ndarray) -> float:
    if np.std(log_price) < 1e-9:
        return 0.0
    slope, _ = np.polyfit(log_price, log_qty, 1)
    return float(slope)


def _degenerate_estimate(valid: pd.DataFrame) -> tuple[float, float, float]:
    """Near-zero price variance: the log(price) coefficient isn't
    meaningfully identified. Return a low-confidence point estimate with a
    deliberately widened CI (I/O matrix: "Regression still returns a CI
    (wide, reflecting low identification) rather than raising") instead of
    trusting an OLS fit that could numerically collapse to a falsely
    narrow interval on a near-collinear column.
    """
    point = _naive_log_log_slope(valid["log_price"].to_numpy(), valid["log_qty"].to_numpy())
    spread = max(abs(point) * 5.0, 10.0)
    return point, point - spread, point + spread


def _fit_ols_elasticity(df: pd.DataFrame, extra_terms: str = "") -> tuple[float, float, float, int]:
    """log(quantity) ~ log(price) + day-of-week + promo + holiday controls
    [+ extra_terms, e.g. C(sku_id) fixed effects when pooling multiple
    SKUs]. Returns (point_estimate, ci_low, ci_high, n_obs). Never raises:
    a degenerate/near-singular design routes to `_degenerate_estimate`
    instead of propagating a statsmodels linear-algebra error.
    """
    valid = df[(df["price"] > 0) & (df["quantity"] > 0)].copy()
    n_obs = len(valid)
    if n_obs < 3:
        raise InsufficientDataError("fewer than 3 usable (price, quantity) observations to fit elasticity")

    valid["log_price"] = np.log(valid["price"])
    valid["log_qty"] = np.log(valid["quantity"])

    if valid["log_price"].std() < PRICE_LOG_STD_DEGENERATE_THRESHOLD:
        point, ci_low, ci_high = _degenerate_estimate(valid)
        return point, ci_low, ci_high, n_obs

    formula = f"log_qty ~ log_price + {CONTROL_FORMULA}"
    if extra_terms:
        formula += f" + {extra_terms}"

    try:
        model = smf.ols(formula, data=valid).fit()
        point = float(model.params["log_price"])
        ci = model.conf_int(alpha=0.05)
        ci_low, ci_high = float(ci.loc["log_price", 0]), float(ci.loc["log_price", 1])
        if not (np.isfinite(point) and np.isfinite(ci_low) and np.isfinite(ci_high)):
            raise ValueError("non-finite OLS result")
    except Exception:  # noqa: BLE001 - any fit failure degrades to a wide CI, never raises
        logger.warning("OLS elasticity fit failed/degenerate; falling back to widened estimate", exc_info=True)
        point, ci_low, ci_high = _degenerate_estimate(valid)

    return point, ci_low, ci_high, n_obs


def _pooled_frame(
    session: Session, category: str, location_id: int | None
) -> tuple[pd.DataFrame, int, list[int]]:
    """Combine the (price, quantity, controls) history of every SKU sharing
    `category` (optionally scoped to one Location) into one frame, tagged
    with `sku_id` so a pooled fit can absorb per-SKU price-level
    differences via `C(sku_id)` fixed effects rather than confounding them
    with the elasticity slope.
    """
    query = session.query(SKU).filter(SKU.category == category)
    if location_id is not None:
        query = query.filter(SKU.location_id == location_id)
    else:
        query = query.limit(CROSS_LOCATION_POOL_LIMIT)
    peer_skus = query.all()

    frames = []
    for peer in peer_skus:
        try:
            peer_df = _sku_feature_frame(session, peer.id)
        except InsufficientDataError:
            continue
        peer_df["sku_id"] = peer.id
        frames.append(peer_df)

    if not frames:
        return pd.DataFrame(), 0, []

    combined = pd.concat(frames, ignore_index=True)
    n = int(((combined["price"] > 0) & (combined["quantity"] > 0)).sum())
    return combined, n, [p.id for p in peer_skus]


def estimate_elasticity(session: Session, sku_id: int) -> ElasticityEstimate:
    """Cached FR-5 entry point -- see `_estimate_elasticity_uncached` for
    the actual regression."""
    engine = session.get_bind()
    now = time.monotonic()
    with _cache_lock:
        cached = _elasticity_cache.get(engine, {}).get(sku_id)
        if cached is not None and now - cached[0] < _CACHE_TTL_SECONDS:
            return cached[1]
    result = _estimate_elasticity_uncached(session, sku_id)
    with _cache_lock:
        _elasticity_cache.setdefault(engine, {})[sku_id] = (now, result)
    return result


def _estimate_elasticity_uncached(session: Session, sku_id: int) -> ElasticityEstimate:
    """FR-5: price elasticity point estimate + 95% CI for a SKU.

    Never reads `SKU.true_elasticity` -- see module docstring. Falls back
    to a category-level pooled estimate (same Location's category peers
    first, then cross-Location if that pool is still thin) when the SKU
    has fewer than `settings.min_sku_obs` observations, flagged via
    `is_fallback`/`fallback_level`/`fallback_note` rather than silently.
    """
    sku = session.get(SKU, sku_id)
    if sku is None:
        raise InsufficientDataError(f"SKU {sku_id} not found")

    df = _sku_feature_frame(session, sku_id)
    n_obs = int(((df["price"] > 0) & (df["quantity"] > 0)).sum())

    if n_obs >= settings.min_sku_obs:
        point, ci_low, ci_high, used_n = _fit_ols_elasticity(df)
        return ElasticityEstimate(
            sku_id=sku_id,
            point_estimate=point,
            ci_low=ci_low,
            ci_high=ci_high,
            n_obs=used_n,
            is_fallback=False,
        )

    # Fallback 1: same category, same Location.
    peer_df, peer_n, peer_ids = _pooled_frame(session, category=sku.category, location_id=sku.location_id)
    if peer_n >= settings.min_sku_obs:
        point, ci_low, ci_high, used_n = _fit_ols_elasticity(
            peer_df, extra_terms="C(sku_id)" if len(peer_ids) > 1 else ""
        )
        return ElasticityEstimate(
            sku_id=sku_id,
            point_estimate=point,
            ci_low=ci_low,
            ci_high=ci_high,
            n_obs=used_n,
            is_fallback=True,
            fallback_level="category_same_location",
            fallback_note=(
                f"SKU {sku_id} has only {n_obs} observation(s) (< MIN_SKU_OBS="
                f"{settings.min_sku_obs}); pooled {len(peer_ids)} {sku.category!r} "
                f"SKU(s) at Location {sku.location_id} ({peer_n} obs)."
            ),
        )

    # Fallback 2: same category, across Locations.
    cross_df, cross_n, cross_ids = _pooled_frame(session, category=sku.category, location_id=None)
    if cross_n == 0:
        raise InsufficientDataError(
            f"SKU {sku_id}: no category-level history available for fallback (category={sku.category!r})"
        )
    point, ci_low, ci_high, used_n = _fit_ols_elasticity(
        cross_df, extra_terms="C(sku_id)" if len(cross_ids) > 1 else ""
    )
    return ElasticityEstimate(
        sku_id=sku_id,
        point_estimate=point,
        ci_low=ci_low,
        ci_high=ci_high,
        n_obs=used_n,
        is_fallback=True,
        fallback_level="category_cross_location",
        fallback_note=(
            f"SKU {sku_id} has only {n_obs} observation(s) (< MIN_SKU_OBS={settings.min_sku_obs}); "
            f"same-Location {sku.category!r} pool was still thin ({peer_n} obs); "
            f"pooled {len(cross_ids)} {sku.category!r} SKU(s) across Locations ({cross_n} obs)."
        ),
    )
