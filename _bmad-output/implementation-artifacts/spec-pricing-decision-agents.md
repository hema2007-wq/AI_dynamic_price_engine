---
title: 'Pricing Decision Agents: Context, Price Optimiser, Guardrails & Routing, Explanation'
type: 'feature'
created: '2026-08-15'
status: 'done'
baseline_commit: 'eb5f8301d5555880e291246378c34ea76d85f971'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/prd.md', '{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/addendum.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The Demand Analytics Agent (FR-4/5, in review) produces a forecast and elasticity estimate, but nothing yet turns that into a bounded, explainable price decision. Four PRD feature areas (§4.3–§4.6) are batched into one spec, given the Monday deadline, since they're small, sequential, pure-Python modules with no shared external dependency risk.

**Approach:** Four new read-mostly modules, each a thin deterministic function over already-computed inputs (no LLM/model training beyond FR-11's optional LLM call):
- `context_agent.py` — FR-6: calendar/promo/holiday features per SKU×Location×date, degraded-flag on missing data.
- `price_optimizer.py` — FR-7: Lerner-condition optimal price, confidence-linked move sizing.
- `guardrails.py` — FR-8/FR-9/FR-10: hard floor/ceiling/max-change/min-interval/rounding enforcement, confidence-based auto-apply/approval-queue routing, and the FR-10 fairness allow-list.
- `explanation.py` — FR-11: LLM rationale with templated fallback.

New DB schema: `PricingPolicyConfig` (singleton row, FR-20's live-editable guardrail/routing thresholds — no redeploy needed later), and `SKU.last_price_change_date` (drives FR-8's min-interval rule; nullable, set by the future publish path).

## Boundaries & Constraints

**Always:**
- Guardrail/routing thresholds are read from `PricingPolicyConfig` in the DB, never hardcoded, so FR-20's dashboard can edit them later without a backend redeploy.
- `apply_guardrails` never returns a price outside `[floor, ceiling]`, never a raw unrounded price, and never re-prices a SKU inside its configured minimum interval.
- `route_proposal` reads only Elasticity confidence width and expected revenue impact — the same inputs named in FR-9, nothing else.
- `generate_rationale` never blocks or raises on LLM failure — always falls back to a templated string. The price itself never depends on the LLM (guardrails/optimizer run first, independently).
- FR-10 fairness: no module here reads or accepts any per-customer or protected-characteristic field; `fairness.py`'s `ALLOWED_FEATURE_FIELDS` allow-list is the structural check other modules' feature lists are tested against.
- Price Optimiser is deterministic: identical elasticity/cost/forecast inputs always produce the identical candidate price.

**Ask First:** Changing the Lerner-condition formula or swapping the LLM provider named in the addendum.

**Never:** Do not build the Orchestrator or MCP tool servers here (next spec). Do not call `publish_price` or write to `SKU`/`DailyRecord`/`SKUDailyRecord` from any of these four modules — they are decision-computation only.

## Code Map

- `backend/app/models.py` — add `PricingPolicyConfig` (singleton, id=1); add `SKU.last_price_change_date: Date | None`
- `backend/app/config.py` — add `openai_api_key`, `openai_model` (env-overridable; empty default triggers template fallback)
- `backend/app/context_agent.py` — NEW: FR-6 `get_context(session, sku_id, date)`
- `backend/app/price_optimizer.py` — NEW: FR-7 `compute_optimal_price(sku, elasticity, forecast, current_price)`
- `backend/app/guardrails.py` — NEW: FR-8 `apply_guardrails(...)`, FR-9 `route_proposal(...)`, `get_policy_config(session)`
- `backend/app/fairness.py` — NEW: FR-10 `ALLOWED_FEATURE_FIELDS`, `assert_allowed_fields(columns)`
- `backend/app/explanation.py` — NEW: FR-11 `generate_rationale(context: RationaleContext)`
- `backend/tests/test_context_agent.py`, `test_price_optimizer.py`, `test_guardrails.py`, `test_fairness.py`, `test_explanation.py` — NEW

## Tasks & Acceptance

**Execution:**
- [x] `models.py` — `PricingPolicyConfig`, `SKU.last_price_change_date`
- [x] `config.py` — LLM settings
- [x] `context_agent.py` — FR-6, degraded-context flag on missing/stale day
- [x] `price_optimizer.py` — FR-7, deterministic Lerner price + confidence-linked move clamp
- [x] `guardrails.py` — FR-8 clip/round/interval, FR-9 routing
- [x] `fairness.py` — FR-10 allow-list + assertion helper
- [x] `explanation.py` — FR-11 LLM + templated fallback
- [x] tests for all five modules covering the I/O matrix below

**Acceptance Criteria:**
- Given a Context Agent call for a date with no `DailyRecord`, it returns the nearest prior date's features flagged `degraded=True`, never raises (unless the Location has no history at all).
- Given the same elasticity/cost/forecast inputs, `compute_optimal_price` returns the identical price on repeated calls.
- Given elasticity ε ≥ -1 (inelastic), the optimizer still returns a finite candidate price (no ZeroDivisionError/inf), left for Guardrails to bound.
- Given a candidate price outside `[floor, ceiling]`, `apply_guardrails` clips to the bound and flags the breach reason.
- Given a SKU repriced within `min_interval_days`, `apply_guardrails` suppresses the change (returns current price, flagged).
- Given low confidence width + low impact, `route_proposal` returns `auto_apply`; given high impact or wide confidence, returns `approval_queue`.
- Given no `OPENAI_API_KEY` configured (or a forced LLM failure), `generate_rationale` returns a non-blank templated rationale, never raises.
- `demand_analytics.FEATURE_COLUMNS` and `context_agent`'s feature keys are all members of `fairness.ALLOWED_FEATURE_FIELDS`.

## Design Notes

Lerner condition: `P* = C * ε / (1 + ε)` where `ε` is the (negative) elasticity point estimate. Guard `abs(1 + ε) < 1e-6` (near-unit-elastic singularity) by widening the denominator to `±1e-6` in the direction of `1+ε`'s sign (or `+1e-6` if exactly zero) rather than dividing by zero — the result is an extreme but finite price, which Guardrails then bound; this is a numerical safety clamp, not a business rule. Confidence-linked move sizing: `allowed_move_pct = BASE_MAX_MOVE_PCT * clamp(1 - normalized_ci_width, MIN_CONFIDENCE_FACTOR, 1.0)`, applied as a clamp on `(lerner_price - current_price)` before Guardrails apply their own independent `max_change_pct` bound (belt-and-suspenders, per FR-7 vs FR-8's separate consequences).

Rounding (FR-8): nearest configured psychological ending (default `.99`, `.95`) — round down to the integer below the clipped price, then take whichever configured ending keeps the result closest to (and not above, to stay inside `ceiling`) the clipped price.

`PricingPolicyConfig` defaults (overridable via the row, not code, once FR-20 ships): `floor_pct=0.7`, `ceiling_pct=1.3` (of `SKU.base_price`), `max_change_pct=0.10`, `min_interval_days=1`, `rounding_endings="0.99,0.95"`, `auto_apply_max_impact_pct=0.02`, `auto_apply_max_confidence_width=1.0` (in log-price-coefficient units, i.e. `ci_high - ci_low` from FR-5).

## Verification

**Commands:**
- `cd backend && pytest tests/test_context_agent.py tests/test_price_optimizer.py tests/test_guardrails.py tests/test_fairness.py tests/test_explanation.py -v`

</frozen-after-approval>
