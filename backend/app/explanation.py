"""Explanation Layer: FR-11 -- a short, plain-language rationale per
Proposal, via an LLM call, degrading to a templated (non-LLM) fallback on
any failure or missing credential. This is the only agent allowed to use
an LLM (per the source spec's deterministic-optimizer principle, echoed in
PRD FR-11's Notes) -- the price itself (price_optimizer.py, guardrails.py)
never depends on this module or its output.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .config import settings

logger = logging.getLogger(__name__)

MAX_TOKENS = 120


@dataclass
class RationaleContext:
    """Everything the Explanation Layer needs, already computed by the
    upstream agents -- this module reads no DB itself (FR-11 is purely a
    text-rendering step over structured inputs)."""

    sku_code: str
    location_id: int
    current_price: float
    proposed_price: float
    key_driver: str
    elasticity_point: float
    confidence_width: float
    guardrail_status: str  # e.g. "within bounds" | "clipped to ceiling" | "suppressed: min interval"
    route: str  # "auto_apply" | "approval_queue"


@dataclass
class Rationale:
    sku_code: str
    text: str
    source: str  # "llm" | "template"
    degraded: bool
    degraded_reason: str | None = None


def _pct_change(current: float, proposed: float) -> float:
    if current == 0:
        return 0.0
    return (proposed - current) / current


def _template_rationale(ctx: RationaleContext) -> str:
    pct = _pct_change(ctx.current_price, ctx.proposed_price)
    direction = "up" if pct > 0 else "down" if pct < 0 else "unchanged"
    confidence_label = "high" if ctx.confidence_width < 0.5 else "moderate" if ctx.confidence_width < 1.0 else "low"
    return (
        f"{ctx.sku_code}: price moves {direction} from {ctx.current_price:.2f} to "
        f"{ctx.proposed_price:.2f} ({pct:+.1%}), driven by {ctx.key_driver} "
        f"(elasticity {ctx.elasticity_point:.2f}, {confidence_label} confidence). "
        f"Guardrail status: {ctx.guardrail_status}. Routed to {ctx.route.replace('_', ' ')}."
    )


def _llm_prompt(ctx: RationaleContext) -> str:
    pct = _pct_change(ctx.current_price, ctx.proposed_price)
    return (
        "Write a 2-4 sentence plain-language rationale for a category manager "
        "reviewing an AI-proposed supermarket price change. Be specific and factual, "
        "no hedging filler.\n"
        f"SKU: {ctx.sku_code} (location {ctx.location_id})\n"
        f"Current price: {ctx.current_price:.2f}\n"
        f"Proposed price: {ctx.proposed_price:.2f} ({pct:+.1%})\n"
        f"Key driver: {ctx.key_driver}\n"
        f"Elasticity estimate: {ctx.elasticity_point:.2f} (confidence interval width {ctx.confidence_width:.2f})\n"
        f"Guardrail status: {ctx.guardrail_status}\n"
        f"Routing: {ctx.route}\n"
    )


def _call_llm(ctx: RationaleContext) -> str:
    """May raise -- callers must catch. Lazy-imports `openai` so the
    package is only required when an API key is actually configured."""
    from openai import OpenAI  # type: ignore[import-not-found]

    client = OpenAI(api_key=settings.openai_api_key, base_url=settings.openai_base_url)
    response = client.chat.completions.create(
        model=settings.openai_model,
        max_tokens=MAX_TOKENS,
        messages=[{"role": "user", "content": _llm_prompt(ctx)}],
    )
    text = (response.choices[0].message.content or "").strip()
    if not text:
        raise ValueError("empty LLM response")
    return text


def generate_rationale(ctx: RationaleContext) -> Rationale:
    """FR-11: rationale for `ctx`, via LLM if `OPENAI_API_KEY` is
    configured, else a templated fallback. Never raises -- any LLM failure
    (missing key, network error, import error, empty response) degrades to
    the template rather than blocking the Proposal (FR-11's consequence).
    """
    if not settings.openai_api_key:
        return Rationale(
            sku_code=ctx.sku_code,
            text=_template_rationale(ctx),
            source="template",
            degraded=True,
            degraded_reason="no OPENAI_API_KEY configured",
        )

    try:
        text = _call_llm(ctx)
        return Rationale(sku_code=ctx.sku_code, text=text, source="llm", degraded=False)
    except Exception as exc:  # noqa: BLE001 - any LLM failure degrades, never raises
        logger.warning("LLM rationale generation failed; falling back to template", exc_info=True)
        return Rationale(
            sku_code=ctx.sku_code,
            text=_template_rationale(ctx),
            source="template",
            degraded=True,
            degraded_reason=f"LLM call failed: {exc}",
        )
