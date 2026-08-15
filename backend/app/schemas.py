"""Pydantic request/response models for the FastAPI backend (FR-14/FR-15).
Kept separate from `models.py` (the SQLAlchemy ORM schema) so the wire
contract can evolve independently of storage."""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field


class PriceGridItem(BaseModel):
    sku_id: int
    sku_code: str
    location_id: int
    category: str
    base_price: float
    current_price: float
    is_control_group: bool
    last_price_change_date: dt.date | None


class ProposalOut(BaseModel):
    id: int
    sku_id: int
    sku_code: str
    cycle_date: dt.date
    current_price: float
    candidate_price: float
    final_price: float
    elasticity_point: float
    elasticity_ci_low: float
    elasticity_ci_high: float
    forecast_p50: float
    guardrail_breach_reasons: str
    suppressed_min_interval: bool
    context_degraded: bool
    route: str
    routing_reason: str
    rationale_text: str
    rationale_source: str
    status: str
    created_at: dt.datetime
    decided_at: dt.datetime | None
    decided_by: str | None


class ForecastOut(BaseModel):
    sku_id: int
    location_id: int
    horizon_days: int
    as_of_date: dt.date
    forecast_date: dt.date
    p10: float
    p50: float
    p90: float
    wape: float | None
    pinball_loss: float | None
    n_train_obs: int
    n_holdout_obs: int


class ElasticityOut(BaseModel):
    sku_id: int
    point_estimate: float
    ci_low: float
    ci_high: float
    n_obs: int
    is_fallback: bool
    fallback_level: str | None
    fallback_note: str | None


class DemandCurvePoint(BaseModel):
    price: float
    predicted_quantity: float


class DemandCurveOut(BaseModel):
    sku_id: int
    current_price: float
    points: list[DemandCurvePoint]


class GuardrailConfigOut(BaseModel):
    floor_pct: float
    ceiling_pct: float
    max_change_pct: float
    min_interval_days: int
    rounding_endings: str
    auto_apply_max_impact_pct: float
    auto_apply_max_confidence_width: float


class GuardrailConfigIn(BaseModel):
    floor_pct: float | None = None
    ceiling_pct: float | None = None
    max_change_pct: float | None = None
    min_interval_days: int | None = None
    rounding_endings: str | None = None
    auto_apply_max_impact_pct: float | None = None
    auto_apply_max_confidence_width: float | None = None


class OverrideRequest(BaseModel):
    override_price: float = Field(gt=0)


class BulkActionRequest(BaseModel):
    proposal_ids: list[int]
    action: Literal["approve", "reject"]


class AuditLogOut(BaseModel):
    id: int
    sku_id: int | None
    proposal_id: int | None
    cycle_date: dt.date | None
    event_type: str
    detail: str
    created_at: dt.datetime


class ReplayStatusOut(BaseModel):
    is_running: bool
    is_finished: bool
    current_index: int
    total_ticks: int
    speed: float


class ReplaySpeedRequest(BaseModel):
    speed: float = Field(gt=0)
