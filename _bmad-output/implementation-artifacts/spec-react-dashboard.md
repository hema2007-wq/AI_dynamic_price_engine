---
title: 'React Dashboard'
type: 'feature'
created: '2026-08-15'
status: 'done'
baseline_commit: 'eb5f8301d5555880e291246378c34ea76d85f971'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/prd.md', '{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/addendum.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The full backend pipeline (ingestion → synthesis → replay → agents → orchestrator → FastAPI) is done and tested, but a category manager has no window into it -- FR-18 through FR-21 are unbuilt, and this is the surface evaluators actually watch during the demo (SM-1).

**Approach:** A Vite + React + TypeScript single-page app (`frontend/`), addendum's named stack (React, native WebSocket -- "avoids an extra dependency like Socket.IO"). Four views behind a tab nav: live price grid (FR-18), approval queue with rationale/confidence/actions (FR-19), SKU demand-curve drill-down + guardrail config editor (FR-20), and the outcome/backtest view (FR-21). A thin typed `api.ts` client mirrors every Pydantic schema in `backend/app/schemas.py` 1:1 -- every value on screen traces to a real endpoint call, never a hardcoded/mocked number (FR-14's consequence, now visible in the UI layer too). `useEvents.ts` is a reconnecting WebSocket hook consuming FR-16's `/ws/events` stream to flash price-grid rows and refresh the approval queue live.

## Boundaries & Constraints

**Always:**
- Every number/table cell on screen is fetched from an `api.ts` call — no hardcoded demo data, ever, including in loading/empty states (those show a message, not fabricated rows).
- Write actions (approve/reject/override/bulk, guardrail-config save, replay start/pause/resume/reset) always send the operator's Bearer token (`api.ts`'s `auth` flag) and surface a clear error if the backend rejects it (401), rather than failing silently.
- The demand curve shown for a SKU (FR-20) is fetched from `GET /skus/{id}/demand-curve`, which is derived from the *same* forecast/elasticity numbers the Price Optimiser used -- the dashboard never independently recomputes it, so it can't drift from the Proposal shown alongside it.
- A guardrail-config save is followed by a re-fetch (`GET /guardrail-config`) so the form reflects what the server actually persisted, not just the local draft.

**Ask First:** none for this batch — pure frontend build on top of an already-frozen backend contract.

**Never:** No component calls a write endpoint without the auth flag set. No polling interval is fast enough to hammer the backend (15-20s for prices/outcome, 10s for the queue, replay status 5s) -- the WebSocket stream is the primary live-update path, polling is the fallback/safety net per FR-16's own "without a manual page refresh" wording (not "without any polling").

## Code Map

- `frontend/` — NEW Vite + React + TS project
  - `src/api.ts` — typed client, 1:1 with `backend/app/schemas.py`
  - `src/useEvents.ts` — reconnecting `/ws/events` WebSocket hook
  - `src/components/PriceGrid.tsx` — FR-18
  - `src/components/ApprovalQueue.tsx` — FR-19
  - `src/components/SkuDrilldown.tsx`, `GuardrailConfigPanel.tsx` — FR-20
  - `src/components/OutcomeView.tsx` — FR-21
  - `src/components/ReplayBar.tsx` — replay engine controls (operational, supports the demo flow)
  - `src/App.tsx`, `src/main.tsx`, `src/styles.css` — shell, tab nav, top bar (connection pill + operator token field)

## Tasks & Acceptance

**Execution:**
- [x] Scaffold Vite + React + TypeScript project, `recharts` for the demand curve
- [x] `api.ts` — full typed client (read + write + WebSocket URL)
- [x] `useEvents.ts` — reconnecting WebSocket hook
- [x] `PriceGrid.tsx` — FR-18 grid with flash-on-change indicator
- [x] `ApprovalQueue.tsx` — FR-19 rationale/confidence/guardrail display + approve/reject/override/bulk
- [x] `SkuDrilldown.tsx` + `GuardrailConfigPanel.tsx` — FR-20
- [x] `OutcomeView.tsx` — FR-21, all six FR-23 metrics rendered as stat tiles
- [x] `ReplayBar.tsx`, `App.tsx` shell wiring
- [x] `tsc --noEmit` clean, `vite build` succeeds
- [x] Manual end-to-end verification against a live backend (real Rossmann ingest + synthesis + replay + orchestrator running)

**Acceptance Criteria:**
- `npm run build` produces a working production bundle with no type errors.
- Against a running backend, the price grid loads real SKUs and rows flash when an `auto_applied` cycle event arrives over the WebSocket.
- The approval queue shows a non-blank rationale for every listed Proposal and Approve/Reject/Override all round-trip to the backend and refresh the list.
- The SKU drill-down chart's current-price point matches the SKU's live price shown in the price grid.
- A guardrail-config edit persists across a page reload (re-fetched from the backend, not just local state).
- The outcome view renders all six metric sections without a hardcoded fallback value standing in for missing data (shows "n/a" instead).

## Verification

**Commands:**
- `cd frontend && npm run lint && npm run build`
- Manual: `cd backend && uvicorn app.api:app --reload` + `cd frontend && npm run dev`, exercise all four tabs against real replayed data.

</frozen-after-approval>
