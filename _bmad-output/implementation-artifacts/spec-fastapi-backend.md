---
title: 'FastAPI Backend & Backtest Metrics'
type: 'feature'
created: '2026-08-15'
status: 'done'
baseline_commit: 'eb5f8301d5555880e291246378c34ea76d85f971'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/prd.md', '{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/addendum.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The Orchestrator (prior spec) can run a Pricing Cycle and persist Proposals/audit entries, but nothing exposes any of this over HTTP yet, nothing streams live events to a client, and there's no metrics computation for the Outcome view. The React dashboard (next spec) has nothing to call.

**Approach:** A FastAPI app (`api.py`) exposing every FR-14 read surface (prices, proposals, forecast/elasticity detail, demand curve, guardrail config, audit log, outcome metrics) and every FR-15 write action (approve/reject/override/bulk, guardrail-config edit), gated by FR-17's single-operator bearer-token auth. FR-16 streaming is a small in-process `EventBus` (`events.py`) bridging the ReplayEngine's background thread to WebSocket subscribers on the asyncio loop. `replay_wiring.py` connects the ReplayEngine to the Orchestrator so a replay tick actually drives Pricing Cycles end to end. `metrics.py` implements all six FR-23 Outcome-view metrics from addendum's named methods, reusing data already captured by the `Proposal` table (elasticity stability) rather than a separate tracking mechanism.

**Small extension to a frozen upstream spec:** `demand_analytics.QuantileForecast` gained one new field, `pinball_loss`, computed alongside the existing WAPE step in `forecast_quantiles` (same held-out predictions, no new model fit) -- needed for FR-23's calibration metric per addendum's explicit naming of pinball loss as "the metric that actually judges calibration." Additive, backward-compatible, doesn't touch that spec's frozen boundaries (model family, `true_elasticity` exclusion).

## Boundaries & Constraints

**Always:**
- Every dashboard-facing value (§4.9 FRs) has a documented endpoint here — nothing the (next spec's) dashboard shows may be hardcoded/mocked (FR-14).
- Every write endpoint (`/proposals/*`, `PUT /guardrail-config`, `/admin/*`, `/replay/*` mutations) requires a valid Bearer token (FR-17); reads never do.
- Approve/override call the same `mcp_tools._publish_price_impl` the Orchestrator's own auto-apply path uses — one code path for "the system published a price," regardless of who/what triggered it.
- A Proposal not in `pending_approval` can't be approved/rejected/overridden again (409, not a silent overwrite) — protects the audit trail's meaning.
- `GET /metrics/outcome` and every other read endpoint compute live from the DB on each call — no cached/precomputed snapshot that could drift from the underlying Proposals/audit log.

**Ask First:** none beyond the `pinball_loss` field addition above (disclosed, not asked, given "move fast" pacing already agreed for this phase).

**Never:** No endpoint bypasses `guardrails.apply_guardrails`/`route_proposal` to construct a price outside the agent pipeline — even `override` publishes the operator's chosen price via the same write-side `_publish_price_impl` that enforces the Control Group check.

## Code Map

- `backend/app/demand_analytics.py` — add `QuantileForecast.pinball_loss`
- `backend/app/config.py` — `max_data_staleness_days` (already added prior spec), `api_auth_token`
- `backend/app/auth.py` — NEW: `require_operator` bearer-token dependency
- `backend/app/events.py` — NEW: `EventBus` (thread-safe publish, asyncio subscribers)
- `backend/app/replay_wiring.py` — NEW: `make_replay_on_emit`
- `backend/app/metrics.py` — NEW: `compute_outcome_metrics` (FR-23, all six metrics)
- `backend/app/schemas.py` — NEW: Pydantic request/response models
- `backend/app/api.py` — NEW: the FastAPI app, all FR-14/15/16/17 endpoints
- `backend/pyproject.toml` — add `fastapi`, `uvicorn[standard]`, `httpx`, `websockets`
- `backend/tests/test_api.py` — NEW

## Tasks & Acceptance

**Execution:**
- [x] `demand_analytics.py` — `pinball_loss` field + computation
- [x] `auth.py`, `events.py`, `replay_wiring.py`, `metrics.py`, `schemas.py`, `api.py`
- [x] All FR-14 read endpoints, FR-15 write endpoints, FR-16 WebSocket, FR-17 auth
- [x] Tests covering auth enforcement, the full propose→approve/reject/override loop, guardrail-config edit, audit log, outcome metrics shape, replay status, and one live WebSocket event

**Acceptance Criteria:**
- An unauthenticated write request to any write endpoint returns 401.
- Approving a `pending_approval` Proposal publishes its `final_price` and is immediately reflected in `GET /prices`.
- Rejecting a Proposal leaves the SKU's price unchanged.
- Overriding a Proposal publishes the operator-supplied price, not the original `final_price`.
- A second decision on an already-decided Proposal returns 409.
- `PUT /guardrail-config` changes are read back immediately by `GET /guardrail-config` and by the next `Orchestrator.run_cycle` (guardrails.py always re-reads from DB, per the prior spec).
- `GET /metrics/outcome` returns all six metric sections without raising, even on a fresh/near-empty DB.
- A client connected to `/ws/events` receives a `proposal_decided` event when a Proposal is rejected/approved/overridden via the REST endpoints.

## Verification

**Commands:**
- `cd backend && pytest tests/test_api.py -v`

</frozen-after-approval>
