---
title: 'Demand Analytics Agent: Quantile Forecast & Elasticity Estimation'
type: 'feature'
created: '2026-08-14'
status: 'in-review'
baseline_commit: 'eb5f8301d5555880e291246378c34ea76d85f971'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/prd.md', '{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/addendum.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The data layer (FR-1/2/3, done) has real demand and a synthetic SKU/price layer, but nothing yet turns that history into the forward-looking demand forecast and elasticity estimate every downstream agent (Price Optimiser, Guardrails, Explanation) depends on.

**Approach:** Build the Demand Analytics Agent: a quantile demand forecaster (p10/p50/p90) per SKU × Location, and a price-elasticity estimator with a confidence interval, computed from the real+synthetic data already in `backend/data/app.db`. Implements PRD FR-4, FR-5.

## Boundaries & Constraints

**Always:**
- Every forecast returns all three quantiles with `p10 <= p50 <= p90` (sort/clip if a model's raw output crosses).
- Every elasticity estimate carries a confidence interval, never a bare point number.
- Forecast accuracy (WAPE) is computed against a held-out time slice and returned alongside the forecast.
- A SKU with fewer than a configured minimum observation count (`MIN_SKU_OBS`, default 30) falls back to a category-level pooled elasticity estimate instead of failing.
- The estimator never reads `SKU.true_elasticity` as an input — it is generation-only ground truth (see `synthesize.py` docstring); tests may compare against it for validation only.
- This agent is read-only: no write to `DailyRecord`/`SKU`/`SKUDailyRecord`, no price/proposal writes (those are later features).

**Ask First:** Swapping the forecaster off gradient-boosted quantile regression (addendum's named choice) for a materially different model family.

**Never:** Do not build the Context/Price-Optimiser/Guardrail/Orchestrator agents here (later specs). Do not use `true_elasticity` as a regression feature or bias term.

## I/O & Edge-Case Matrix

| Scenario | Input / State | Expected Output / Behavior | Error Handling |
|----------|--------------|---------------------------|----------------|
| Normal forecast | SKU×Location with sufficient history | p10/p50/p90 returned, ordering holds, WAPE computed on held-out slice | N/A |
| Quantile crossing | Raw model output has p10 > p50 or p50 > p90 | Sorted into non-decreasing order before returning | N/A |
| Normal elasticity | SKU with >= MIN_SKU_OBS price/quantity observations | Point estimate + 95% CI returned from independent price variation | N/A |
| Thin SKU history | SKU with < MIN_SKU_OBS observations | Falls back to category-level pooled estimate (same Location's category peers, or cross-Location if still thin) | Fallback flagged in result, not silent |
| Degenerate price variance | SKU's synthetic price barely varies (near-zero variance) | Regression still returns a CI (wide, reflecting low identification) rather than raising | N/A |

</frozen-after-approval>

## Code Map

- `backend/app/models.py` -- read `Location`, `DailyRecord`, `SKU`, `SKUDailyRecord` (existing schema, no changes)
- `backend/app/db.py` -- reuse `get_session`/`init_db` (existing)
- `backend/app/config.py` -- add `MIN_SKU_OBS`, forecast horizon setting (env-overridable, same `Settings` dataclass pattern as `replay_speed`)
- `backend/app/demand_analytics.py` -- NEW: FR-4 (`forecast_quantiles`) + FR-5 (`estimate_elasticity`), one module per the `ingest.py`/`synthesize.py`/`replay.py` precedent
- `backend/pyproject.toml` -- add `lightgbm`, `statsmodels` (addendum's named stack: GBT quantile objective for FR-4, OLS on logged variables for FR-5)
- `backend/tests/conftest.py` -- existing `ingested_session` fixture's mini CSVs are too short (4 days) for forecast/elasticity training; add a fixture generating a longer synthetic history (e.g. via `synthesize_location` over an extended date range) for this feature's tests
- `backend/tests/test_demand_analytics.py` -- NEW: covers the I/O matrix above

## Tasks & Acceptance

**Execution:**
- [x] `backend/pyproject.toml` -- add `lightgbm`, `statsmodels` -- enables quantile GBT + OLS-with-CI
- [x] `backend/app/config.py` -- `MIN_SKU_OBS`, forecast horizon settings -- configurable per addendum's degradation/cold-start guidance
- [x] `backend/app/demand_analytics.py` -- `forecast_quantiles(session, sku_id, horizon)` -- FR-4: p10/p50/p90 + WAPE on held-out slice
- [x] `backend/app/demand_analytics.py` -- `estimate_elasticity(session, sku_id)` -- FR-5: point estimate + CI, category-level fallback below `MIN_SKU_OBS`
- [x] `backend/tests/conftest.py` -- longer-history fixture -- makes forecast/elasticity tests statistically meaningful
- [x] `backend/tests/test_demand_analytics.py` -- unit tests covering the I/O matrix -- verifies FR-4/FR-5 consequences

**Acceptance Criteria:**
- Given a SKU with ample history, when `forecast_quantiles` runs, then p10 <= p50 <= p90 holds and a WAPE value is returned.
- Given a SKU with >= MIN_SKU_OBS observations, when `estimate_elasticity` runs, then a point estimate and CI are returned, not read from `true_elasticity`.
- Given a SKU with < MIN_SKU_OBS observations, when `estimate_elasticity` runs, then it returns a category-level fallback estimate flagged as such, without raising.

## Design Notes

Elasticity: log(quantity) ~ log(price) + controls (day-of-week, promo, state/school holiday) via `statsmodels` OLS; CI from `.conf_int()`. The synthetic layer's independently-drawn price variation (per `synthesize.py`) is what makes this a genuine (if synthetic) identification rather than pure observational regression -- see addendum's "Synthetic SKU / price / cost layer" section and PRD FR-5's Notes.

Forecast: LightGBM with quantile objective (alpha=0.1/0.5/0.9), three models or one trained per quantile, on lag/calendar/promo features from `DailyRecord`/`SKUDailyRecord`.

## Verification

**Commands:**
- `cd backend && pytest tests/test_demand_analytics.py -v` -- expected: all tests pass, covering the I/O matrix scenarios above

**Manual checks (if no CLI):**
- Run `forecast_quantiles`/`estimate_elasticity` against a real SKU from `backend/data/app.db` (already populated) and sanity-check the elasticity sign/magnitude against that SKU's category (e.g. staples inelastic, discretionary elastic) without reading `true_elasticity` first.
