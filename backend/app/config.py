"""Centralized settings for the CDC backend.

DB_URL defaults to a local SQLite file for zero-setup local dev/testing;
it's env-configurable so swapping to Postgres for deployment (per
addendum.md's recommended stack) is a config change, not a rewrite.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# backend/
BASE_DIR = Path(__file__).resolve().parent.parent


def _default_db_url() -> str:
    db_path = BASE_DIR / "data" / "app.db"
    return f"sqlite:///{db_path.as_posix()}"


@dataclass
class Settings:
    """Runtime settings, read from environment variables (with sane local defaults)."""

    db_url: str = field(default_factory=lambda: os.getenv("DB_URL", _default_db_url()))
    raw_data_dir: Path = field(
        default_factory=lambda: Path(os.getenv("RAW_DATA_DIR", str(BASE_DIR / "data" / "raw")))
    )
    # Seconds of wall-clock time per simulated day emitted by the Replay Engine (FR-3).
    replay_speed: float = field(default_factory=lambda: float(os.getenv("REPLAY_SPEED", "1.0")))

    # FR-5: minimum SKU-level (price, quantity) observation count required
    # before `estimate_elasticity` trusts a SKU-level regression. Below this,
    # it falls back to a category-level pooled estimate (cold-start guard,
    # per addendum's degradation guidance).
    min_sku_obs: int = field(default_factory=lambda: int(os.getenv("MIN_SKU_OBS", "30")))

    # FR-4: default number of days ahead `forecast_quantiles` predicts, and
    # the size (in days, from the end of a SKU's history) of the held-out
    # slice WAPE is computed against.
    forecast_horizon_days: int = field(default_factory=lambda: int(os.getenv("FORECAST_HORIZON_DAYS", "7")))
    forecast_holdout_days: int = field(default_factory=lambda: int(os.getenv("FORECAST_HOLDOUT_DAYS", "14")))

    # FR-11: Explanation Layer LLM (addendum: OpenAI primary, OpenRouter
    # fallback -- both are OpenAI-SDK-compatible via base_url). Empty
    # api_key means generate_rationale() always uses the templated fallback
    # (never blocks demo/tests on network access or a missing credential).
    openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    openai_base_url: str | None = field(default_factory=lambda: os.getenv("OPENAI_BASE_URL") or None)
    openai_model: str = field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini"))

    # FR-12: an MCP data source result older than this many days relative
    # to the Pricing Cycle's date is treated as stale -- the cycle fails
    # closed (last published price kept) rather than acting on it.
    max_data_staleness_days: int = field(default_factory=lambda: int(os.getenv("MAX_DATA_STALENESS_DAYS", "30")))

    # FR-22: default fraction of each Location's SKU catalog held out as
    # the Control Group, never repriced.
    control_group_fraction: float = field(default_factory=lambda: float(os.getenv("CONTROL_GROUP_FRACTION", "0.2")))

    # FR-17: single authenticated operator role (no RBAC -- PRD non-goal).
    # A write endpoint compares the request's Bearer token to this value.
    # The default is a placeholder for local/demo use; override via env for
    # any deployed instance.
    api_auth_token: str = field(default_factory=lambda: os.getenv("API_AUTH_TOKEN", "dev-token-change-me"))

    # FR-23: revenue-lift/forecast-accuracy in metrics.py fit a model per
    # SKU. At full-catalog scale (thousands of SKUs) that's minutes, not
    # seconds -- above this many SKUs, compute those two metrics from a
    # seeded random sample instead of the full catalog (disclosed via
    # `sampled`/`sample_size` on the result, not silently).
    metrics_sample_size: int = field(default_factory=lambda: int(os.getenv("METRICS_SAMPLE_SIZE", "40")))

    # Addendum's "in-process/in-memory cache for precomputed forecasts is
    # sufficient at this scale" -- compute_outcome_metrics() is expensive
    # per call (a model fit per sampled SKU); cache it for this many
    # seconds so the dashboard's ~20s poll interval doesn't pay that cost
    # on every tick.
    metrics_cache_seconds: float = field(default_factory=lambda: float(os.getenv("METRICS_CACHE_SECONDS", "45")))

    @property
    def is_sqlite(self) -> bool:
        return self.db_url.startswith("sqlite")


settings = Settings()
