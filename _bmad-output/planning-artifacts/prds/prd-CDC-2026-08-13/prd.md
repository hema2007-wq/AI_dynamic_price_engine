---
title: Dynamic Pricing Multi-Agent Engine — Supermarket Edition
status: final
created: 2026-08-13
updated: 2026-08-13
---

# PRD: Dynamic Pricing Multi-Agent Engine — Supermarket Edition

## 0. Document Purpose

This PRD scopes a solo-built, four-day college project (CDC) due Monday 2026-08-17: a working AI-driven dynamic pricing system for a supermarket, built as a multi-agent pipeline behind a FastAPI backend with a React operator dashboard. It is written for one audience acting in two roles — Hp as the builder deciding what to cut, and Hp's college evaluators judging the finished demo. The source technical specification (`Dynamic_Pricing_Multi_Agent_Use_Case.docx`) is the design authority for the architecture and math; this PRD translates it into what will actually exist by Monday, and what is explicitly deferred. Features are grouped with FRs nested and globally numbered; inferred decisions are tagged `[ASSUMPTION]` inline and indexed in §10 for confirmation. Technology choices, rejected alternatives, and the synthetic-data generation method live in `addendum.md`, not here.

## 1. Vision

Supermarkets today set prices with weekly manual review or a fixed margin rule — leaving money on the table during demand spikes, letting inventory age during troughs, and never learning from last week's decision. This project builds a working, demonstrable version of the alternative described in the source spec: a continuous pricing loop where specialized agents forecast demand, estimate price elasticity, propose an optimal price under hard commercial guardrails, and explain that proposal in plain language for a human to approve.

It runs against a **real historical supermarket demand signal** — the Rossmann Store Sales dataset (real daily revenue, footfall, promotions, and holidays across 1,000+ stores) — with a **synthesized SKU-level product and pricing layer** built on top of it (Rossmann has no per-product data), replayed on a timer so the system behaves and feels live. What's real and what's synthesized is disclosed transparently throughout this document, not blurred.

The point of this build is not to out-perform a real pricing team — it's to prove, end to end, that the architecture in the source document actually works: that a multi-agent pipeline reached through typed MCP tools can turn sales data into a trustworthy, explainable, guardrailed pricing decision, visible live on a dashboard. That is the deliverable a college evaluator can watch happen in front of them.

## 2. Target User

### 2.1 Jobs To Be Done

- As a **category manager** (the in-product persona this system is built for, per the source spec), I want to see AI-proposed price changes with the reasoning behind them, so I can approve or reject in seconds instead of running a manual weekly review.
- As a category manager, I want hard guardrails I control (floors, ceilings, max change velocity) enforced automatically, so an automated system can never publish a price I'd have to explain to legal or a furious customer.
- As **Hp, the builder/presenter**, I want every layer of the source spec's architecture (agents, MCP tools, guardrails, dashboard) visibly represented and working, so the demo proves the design rather than just producing a plausible-looking number.
- As Hp, I want a guided 2–3 minute demo flow *and* a dashboard clear enough to explore unguided, so evaluators can either watch me walk through it or click around it themselves.

### 2.2 Non-Users (v1)

- Consumers/shoppers — this is a back-office pricing tool, not a customer-facing app.
- Multi-tenant retail chains — v1 is scoped to a single supermarket dataset, single tenant, no per-client isolation.
- Finance/legal reviewers as a distinct role — v1 has one operator role (category manager); no separate approval-chain hierarchy.

### 2.3 Key User Journeys

- **UJ-1. The category manager clears the morning queue.**
  - **Persona + context:** A category manager starting their day, responsible for a set of SKUs across stores.
  - **Entry state:** Authenticated into the dashboard, landing on the pending-approval queue.
  - **Path:** Sees a list of proposals generated overnight from the replayed data stream. Opens one flagged "high impact / needs approval" for a SKU at a store heading into a promo/holiday period. Reads the rationale card: current price, proposed price, expected demand lift, elasticity confidence, and the guardrail bounds it respects. Drills into the SKU's demand curve to see where the proposed price sits.
  - **Climax:** Clicks Approve. The price publishes; the price grid updates live and the proposal moves to the audit trail.
  - **Resolution:** Queue count drops by one; the manager moves to the next proposal.
  - **Edge case:** A proposal breaches a configured guardrail bound entirely — the system doesn't offer an Approve action for that raw price, only "approve at guardrail limit" or reject.

- **UJ-2. The category manager checks whether any of this is actually working.**
  - **Persona + context:** Same category manager, a week into the rollout (in-demo: after the historical replay window advances).
  - **Entry state:** Authenticated, navigates to the Outcome view.
  - **Path:** Sees realized revenue/margin for AI-priced SKUs vs. a held-out control group over the replayed period, plus forecast accuracy and how often proposals were auto-applied vs. overridden.
  - **Climax:** Sees a positive (or clearly explained negative) lift number backed by a real control comparison, not a vibe.
  - **Resolution:** Trusts the system a little more, or knows exactly which guardrail to tighten next.

## 3. Glossary

- **Location** — A real Rossmann store, from the source dataset.
- **SKU** — A synthetic product line generated per Location on top of real Rossmann demand data (see FR-2). Not an organically observed product code — its catalog, price, and cost are generated, while the demand it draws on is real.
- **Synthetic Layer** — Collectively: the generated SKU catalog, per-SKU price, per-SKU cost, and per-SKU demand split that sit on top of real store-level Rossmann signals (daily total Sales, Customers, Promo, holidays). Every field carries a `source` flag (real vs. synthetic) so the two are always distinguishable.
- **Pricing Cycle** — One run of the decision loop for a given SKU × Location: trigger → forecast → context → optimize → guardrail check → (auto-apply | queue for approval).
- **Elasticity** — Price elasticity of demand for a SKU × Location, estimated by regression on price and quantity variation. Reported with a confidence interval, not a point estimate.
- **Quantile Forecast** — A demand forecast expressed as a range (e.g. p10/p50/p90), not a single number. Drives how large a price move the Price Optimiser Agent is allowed to propose.
- **Proposal** — A candidate price change produced by the Price Optimiser Agent for one SKU × Location, carrying the proposed price, rationale, confidence, and guardrail status. Either Auto-applied or routed to the Approval Queue.
- **Guardrail** — A hard, structural bound on pricing decisions (floor, ceiling, max % change, min interval between changes). Enforced by the Guardrail & Policy Layer before any Proposal can Auto-apply or be Approved.
- **Auto-apply** — A Proposal published without human review because it is both low-impact and high-confidence, per Confidence-Based Routing.
- **Confidence-Based Routing** — The rule set that decides whether a Proposal Auto-applies or queues for approval, based on Elasticity confidence and expected revenue impact.
- **Control Group** — A held-out subset of SKU × Location pairs never re-priced by the system, used as the counterfactual baseline for Success Metrics.
- **Orchestrator** — The component owning the agent dependency graph, shared state, timeouts, and the audit trail for a Pricing Cycle.
- **Demand Analytics Agent** — Produces the Quantile Forecast and Elasticity estimate for a SKU × Location.
- **Context Agent** — Supplies signals not present in raw sales history alone (calendar/holiday, promotion) for the current Pricing Cycle.
- **Price Optimiser Agent** — Deterministically computes the profit-maximizing price from forecast, elasticity, cost, and guardrails. Not an LLM guess.
- **Explanation Layer** — Renders a Proposal into a short, human-readable rationale with supporting evidence for the Approval Queue. The only agent allowed to use an LLM.
- **MCP Server** — A typed tool interface (per the Model Context Protocol) exposing one data source or write capability to the agents (e.g. sales history, `publish_price`).
- **Replay Engine** — Reads the ingested/synthesized historical dataset and emits it on a timer as if it were arriving live, driving Pricing Cycle triggers.
- **Audit Trail** — The immutable log of every Proposal, decision, and price publication, independent of the agents that wrote to it.

## 4. Features

### 4.1 Historical Data Ingestion, Synthetic SKU/Pricing Layer, & Live Replay Engine

**Description:** Ingests the real Rossmann Store Sales dataset, generates the synthetic SKU/price/cost layer on top of it, then replays the combined dataset on a timer so the rest of the system experiences it as a live feed. This is the foundation that makes every downstream number traceable to either real data or a disclosed, deliberate synthesis method — never fabricated arbitrarily. `[ASSUMPTION]` "Real-time" for this build means historical (and synthesized) data replayed on a timer, not a live external data connection.

**Functional Requirements:**

#### FR-1: Rossmann dataset ingestion and normalization

The system can ingest the Rossmann Store Sales dataset (`train.csv` + `store.csv`) and normalize it into a canonical Location × time schema: daily Sales, Customers, Promo, StateHoliday, SchoolHoliday, plus store metadata (StoreType, Assortment, CompetitionDistance).

**Consequences (testable):**
- Every ingested row is queryable by Location and date.
- Closed-store days (`Open=0`) and rows with missing critical fields are excluded from demand training, with a count reported rather than silently dropped.

#### FR-2: Synthetic SKU catalog and price/cost layer generation

The system can generate, per Location, a synthetic SKU catalog (8–12 product lines, varied by that Location's Assortment/StoreType), assign each SKU a base price and cost, split the Location's real daily Sales/Customers across its SKUs by category weight plus noise, and inject small independent randomized price variation per SKU over time. Exact method documented in `addendum.md`.

**Consequences (testable):**
- Every Location has a generated SKU catalog whose per-SKU quantity split sums back to that Location's real daily Sales/Customers within a ±2% tolerance — real demand totals are preserved, not fabricated wholesale.
- Every field in the canonical schema carries a `source` flag (real vs. synthetic).
- Injected per-SKU price variation is statistically independent of that SKU's demand-shock term by construction — this is what lets FR-5's elasticity estimate rely on genuine (if scaled-down) randomized variation rather than pure observational regression.

#### FR-3: Timed replay of historical and synthesized events

The Replay Engine can emit ingested/synthesized rows in original time order at a configurable speed (e.g. one simulated day per N real seconds), triggering Pricing Cycles as if the data were arriving live.

**Consequences (testable):**
- Replay speed is configurable without code changes.
- Replay can be paused, resumed, and reset to the start of the dataset's date range for repeatable demos.

**Out of Scope:** A live external POS/ERP connection. See `[NON-GOAL]` in §6.

### 4.2 Demand Forecasting & Elasticity Estimation (Demand Analytics Agent)

**Description:** For each SKU × Location, produces a Quantile Forecast of demand and an Elasticity estimate with a confidence interval, using the price variation injected in FR-2. Realizes UJ-1 (the confidence shown on a proposal traces back here).

**Functional Requirements:**

#### FR-4: Quantile demand forecast

The Demand Analytics Agent can produce a p10/p50/p90 demand forecast per SKU × Location × horizon from historical sales, calendar, and promotion features.

**Consequences (testable):**
- Every forecast returned includes all three quantiles; p10 ≤ p50 ≤ p90 always holds.
- Forecast accuracy (WAPE) is computed against a held-out time slice and surfaced (feeds SM-3).

#### FR-5: Elasticity estimate with confidence interval

The Demand Analytics Agent can estimate price elasticity per SKU (or per category, when SKU-level history is too thin) from price and quantity variation, returning a point estimate and a confidence interval.

**Consequences (testable):**
- Every elasticity estimate carries a confidence interval, never a bare point number.
- A SKU with fewer than a configured minimum number of historical observations falls back to a category-level elasticity estimate (addresses the cold-start failure mode from the source spec).

**Notes:** `[NOTE FOR PM]` The source spec names the endogeneity problem — price isn't randomly assigned — as the hardest issue, and recommends instrumental variables or randomized experimentation as the only defensible remedies. Because SKU-level price here is synthesized with independently randomized variation (FR-2) rather than pulled from an organic historical series, this build gets a genuine, deliberate version of the randomized-experimentation remedy — not a disclosed weakness. The trade-off is that the SKU/price layer itself is synthetic, not that the causal identification is weak. See `addendum.md`.

### 4.3 Context Agent

**Description:** Supplies the Pricing Cycle with signals not visible in raw sales history alone — calendar effects, holidays, and promotions already present in the Rossmann data. `[ASSUMPTION]` Live external signals (weather, local events, competitor price feeds) are out of scope for MVP; the Context Agent draws only from dataset-native fields plus derived calendar features. This keeps the agent real rather than faking an external API call.

**Functional Requirements:**

#### FR-6: Context feature retrieval per Pricing Cycle

The Context Agent can return calendar, holiday, and promotion-status features for a given SKU × Location × date, on request from the Orchestrator.

**Consequences (testable):**
- Every Pricing Cycle includes a Context Agent response before the Price Optimiser Agent runs, or an explicit degraded-context flag if it times out (addresses the "context agent times out" failure mode from the source spec).

### 4.4 Price Optimiser Agent

**Description:** Deterministically computes the profit-maximizing price for a SKU × Location from the Demand Analytics Agent's forecast and elasticity, the synthesized cost, and current inventory position, using the Lerner condition (`P* = C · ε / (1 + ε)`), before Guardrails clip it. This is arithmetic, not a model guess — matching the source spec's explicit design principle.

**Functional Requirements:**

#### FR-7: Deterministic optimal price computation

The Price Optimiser Agent can compute a candidate optimal price per SKU × Location from elasticity, cost, and forecast confidence (wider confidence interval → smaller allowed move, per the source spec's confidence-linked sizing).

**Consequences (testable):**
- Given the same elasticity, cost, and forecast inputs, the computed price is identical on every run (deterministic, no randomness).
- Where elasticity is inelastic (ε > -1) — the mathematical optimum being "raise the price indefinitely" — the candidate price is still bounded by Guardrails before ever reaching a Proposal.

**Out of Scope:** Cross-price elasticity / substitution-aware optimization across pack sizes and product families. Each SKU is optimized independently in v1. See `[NON-GOAL]` in §6.

### 4.5 Guardrail & Policy Layer, and Confidence-Based Routing

**Description:** Applies hard commercial bounds to every candidate price before it can become a live Proposal, and decides — based on Elasticity confidence and expected revenue impact — whether a Proposal Auto-applies or queues for the category manager. This is the layer that makes the system deployable rather than a research toy, per the source spec, and it is enforced structurally, not left to a policy document.

**Functional Requirements:**

#### FR-8: Hard guardrail enforcement

The Guardrail & Policy Layer can reject or clip any candidate price that violates a configured floor, ceiling, max-percent-change-per-cycle, or minimum-interval-between-changes rule, and rounds every published price to a configured psychological price-point convention (e.g. nearest 0.99/0.95), before it reaches a Proposal.

**Consequences (testable):**
- No Proposal in the Audit Trail ever has a published price outside its configured floor/ceiling.
- A candidate price that would exceed max-percent-change is clipped to the boundary and flagged, not silently rejected without explanation.
- A SKU × Location that changed price within the configured minimum interval is held at its current price (Proposal suppressed or deferred) rather than re-priced again immediately.
- Every published price ends in the configured rounding convention; no raw unrounded optimizer output is ever published.

#### FR-9: Confidence-based routing to auto-apply or approval queue

The system can route a Proposal to Auto-apply (low impact, high confidence) or the Approval Queue (high impact or low confidence), per configurable thresholds.

**Consequences (testable):**
- Every Auto-applied Proposal is still written to the Audit Trail and included in a sampled-audit view (per the source spec — auto-apply is never silent).
- Routing thresholds (impact and confidence cutoffs) are configurable from the Guardrail Configuration surface (FR-20), not hardcoded.

#### FR-10: Structural fairness constraint

The system prices only on demand, supply, and market signals present in the dataset — never on any individual-customer or protected-characteristic field.

**Consequences (testable):**
- The canonical schema (FR-1/FR-2) and every feature used by FR-4/FR-5/FR-7 is auditable against a documented allow-list of fields; no customer-identifying field is ever ingested in the first place, making the constraint structural rather than policy-only.

### 4.6 Explanation Layer

**Description:** Renders each Proposal into a short, plain-language rationale with supporting evidence (forecast, elasticity, guardrail status), so a category manager can approve or reject in seconds. Realizes UJ-1.

**Functional Requirements:**

#### FR-11: Human-readable rationale per proposal

The Explanation Layer can generate a short rationale (current price, proposed price, key driver, confidence, guardrail status) for every Proposal shown in the Approval Queue, via an LLM call.

**Consequences (testable):**
- Every Proposal in the Approval Queue displays a rationale before it can be approved or rejected — no blank/pending rationale blocks a decision.
- If the LLM call fails or the budget/rate limit is hit, rationale generation degrades to a templated (non-LLM) fallback rather than blocking the Proposal — the price itself is never LLM-derived, only its explanation is (per the source spec's deterministic-optimizer principle).

### 4.7 Orchestration & MCP Integration Layer

**Description:** The Orchestrator owns the Pricing Cycle's dependency graph (forecast before optimization, context before final price, etc.), shared state so agents don't re-fetch identical data, timeouts with graceful degradation, and the Audit Trail. Each data source and write capability is exposed to the agents as a typed MCP Server tool, per the source spec's architecture — this is the layer that makes the "multi-agent" claim real rather than one big prompt.

**Functional Requirements:**

#### FR-12: Orchestrated dependency-correct Pricing Cycle execution

The Orchestrator can run a full Pricing Cycle (trigger → Demand Analytics Agent → Context Agent → Price Optimiser Agent → Guardrail check → Explanation Layer → Auto-apply/Queue) with correct step ordering and per-step timeout handling.

**Consequences (testable):**
- If the Context Agent times out, the cycle proceeds using the last cached context rather than blocking the price decision (per the source spec's explicit degradation path), and the Proposal is flagged as degraded-context.
- If an MCP source returns data older than a configured freshness threshold, or fails a basic sanity check (e.g. negative price, zero cost), the cycle fails closed to the last published price for that SKU × Location rather than acting on suspect data (mirrors the source spec's "silent data quality failure" mitigation).
- Every Pricing Cycle's inputs, intermediate agent outputs, and final decision are written to the Audit Trail.

#### FR-13: MCP tool servers for data access and price publication

Each data source (sales/inventory/cost, context/calendar, elasticity/features) and the pricing write-side (`propose_price_change`, `publish_price`, `rollback_price`) is exposed as a typed, discoverable MCP tool, callable by the agents.

**Consequences (testable):**
- Read-only agents (Demand Analytics, Context) hold credentials that cannot call `publish_price` or `rollback_price` — only the write-side server can move a live price (permission boundary from the source spec).
- The same MCP tool interface used by the live Pricing Cycle is callable by the Replay Engine / evaluation path, so historical days can be replayed against the pipeline without a separate code path.

### 4.8 FastAPI Backend

**Description:** Exposes the pricing pipeline's state and controls to the dashboard: current prices, pending proposals, forecast/elasticity detail, approval actions, and a live streaming channel so the UI updates as decisions land.

**Functional Requirements:**

#### FR-14: Read endpoints for prices, proposals, and forecast/elasticity detail

The backend exposes read endpoints for current prices, the pending-approval queue, and per-SKU forecast/elasticity detail.

**Consequences (testable):**
- Every field shown on the dashboard (§4.9) is backed by a documented endpoint; no dashboard value is hardcoded or mocked in the final build.

#### FR-15: Write endpoints for approve/reject/override

The backend exposes endpoints for a category manager to approve, reject, or override a Proposal, and to act on multiple Proposals at once.

**Consequences (testable):**
- An approve/reject/override action is reflected in the Audit Trail and, for approvals, triggers `publish_price` via the MCP write-side tool (FR-13).

#### FR-16: Live streaming channel

The backend streams Pricing Cycle events (new proposal, price published, replay tick) to connected dashboard clients over WebSocket or server-sent events.

**Consequences (testable):**
- A price published via approval (or Auto-apply) appears on a connected dashboard within the demo's target latency (see §5 Cross-Cutting NFRs) without a manual page refresh.

#### FR-17: Authentication and audit log

The backend requires authentication for write actions and maintains an immutable audit log of every Proposal and decision.

**Consequences (testable):**
- Write endpoints (FR-15, and Guardrail config in FR-20) reject unauthenticated requests.
- Audit log entries are append-only from the API's perspective (no update/delete endpoint exists for audit records).

**Out of Scope:** Multi-role RBAC (admin/manager/viewer tiers). Single authenticated operator role for v1. See `[NON-GOAL]` in §6.

### 4.9 React Dashboard

**Description:** The category manager's window into the whole pipeline — live prices, the decisions awaiting their judgment, and whether any of this is working. Realizes UJ-1 and UJ-2.

**Functional Requirements:**

#### FR-18: Live price grid

The dashboard shows a live-updating grid of current prices across SKU × Location, with a visible indicator when a price has just changed.

**Consequences (testable):**
- A price change published via FR-15/FR-16 appears in the grid without a manual refresh, within the demo's target latency.

#### FR-19: Pending-approval queue with rationale and confidence

The dashboard shows the Approval Queue with, per Proposal, the proposed price, the Explanation Layer's rationale, supporting evidence, and confidence — with Approve/Reject/Override actions. Realizes UJ-1.

**Consequences (testable):**
- Every queued Proposal displays a non-blank rationale (per FR-11) before an action can be taken.

#### FR-20: Per-SKU demand curve drill-down and guardrail configuration

The dashboard lets a category manager drill into a SKU's estimated demand curve and where the proposed price sits on it, and view/edit the active guardrail configuration (floors, caps, change velocity, routing thresholds from FR-9).

**Consequences (testable):**
- A guardrail value changed via this surface is honored by the next Pricing Cycle's Guardrail check (FR-8) without a backend redeploy.

#### FR-21: Outcome view vs. control group

The dashboard shows realized revenue/margin for AI-priced SKUs against the held-out Control Group over the replayed period, alongside forecast accuracy, auto-apply rate, and decision latency. Realizes UJ-2.

**Consequences (testable):**
- The Control Group comparison is computed from actual held-out SKU × Location pairs never touched by a Proposal (FR-22), not from a hand-entered baseline number.

### 4.10 Measurement & Backtest Evaluation

**Description:** Since this runs against replayed historical (and synthesized) data rather than a live business, "did it work" is answered by holding out a Control Group and projecting counterfactual outcomes with the same elasticity model used to price. `[ASSUMPTION]` True live A/B measurement isn't possible against historical replay; this is documented as a modeled backtest, not a live experiment result. See `addendum.md`.

**Functional Requirements:**

#### FR-22: Held-out control group

The system designates a configurable subset of SKU × Location pairs as Control Group, permanently excluded from Proposals and Auto-apply.

**Consequences (testable):**
- No Proposal, Auto-applied price, or `publish_price` call ever targets a Control Group SKU × Location pair.

#### FR-23: Backtested lift and accuracy metrics

The system computes and exposes revenue/margin lift (treatment vs. Control Group, projected via the elasticity model), forecast accuracy (WAPE, pinball loss), elasticity stability (drift in estimated elasticity across replay ticks), auto-apply rate, price-change frequency, and decision latency, over the replayed period.

**Consequences (testable):**
- Every metric on the Outcome view (FR-21) traces to a documented computation, listed in `addendum.md`.

## 5. Cross-Cutting NFRs

- **Deployment & availability:** The full system (React dashboard, FastAPI backend, database) must be reachable via a public deployed URL for demo day — not dependent on Hp's laptop being present and connected. A local (docker-compose or equivalent) version is kept as a fallback only, not the primary demo path. `[ASSUMPTION]` Exact hosting provider open — see §9 Open Questions and `addendum.md` for proposed options.
- **Latency:** A published price (via Approval or Auto-apply) should reach a connected dashboard client within 5 seconds, so the live-streaming story (FR-16/FR-18) is visibly true during a guided demo, not just claimed.
- **Cost:** LLM API usage (Explanation Layer only, FR-11) stays within a low-cost or free-tier budget — OpenAI if Hp has existing credits, otherwise a free/low-cost model via OpenRouter. Nothing else in the pipeline depends on a paid API.
- **Data transparency:** Every field in the canonical schema is tagged `source: real | synthetic` (per FR-2), so the real/synthetic boundary is auditable and explainable to evaluators on request, never blurred or presented as fully organic.

## 6. Non-Goals (Explicit)

- **Not a live external integration project.** No live POS/ERP, weather API, competitor-price-scraping, or local-events feed in v1 — see `[ASSUMPTION]`s in §4.1 and §4.3. `[NON-GOAL for MVP]`
- **Not claiming an organically real per-SKU price/cost history.** Rossmann has no product-level data; the SKU catalog, price, and cost are synthesized on top of real store-level demand (FR-2), and disclosed as such throughout, not passed off as raw historical fact. `[NON-GOAL for MVP]`
- **Not substitution-aware.** No cross-price elasticity or pack-size/family-level optimization; each SKU is priced independently. `[NON-GOAL for MVP]`
- **Not competitor-parity-aware.** No live competitor price feed exists in v1 (§4.3), so competitor-parity/price-ladder guardrails and the source spec's "competitor-response spiral" mitigation are not implemented — only intra-SKU velocity/interval guardrails (FR-8) guard against volatility. `[NON-GOAL for MVP]`
- **Not multi-tenant or multi-role.** Single dataset, single tenant, single authenticated operator role — no admin/manager/viewer tiers, no per-client isolation. `[NON-GOAL for MVP]`
- **Not production-hardened infrastructure.** No horizontal scaling, no enterprise data platform (warehouse/lakehouse), no formal compliance program (PCI/GDPR/etc.), no API rate limiting — this is an academic build on a single fresh environment, not a system going live with real commercial pricing power. `[NON-GOAL for MVP]`
- **Not a consumer-facing product.** No shopper-facing app or UI; the dashboard is a back-office tool for the category-manager persona only. `[NON-GOAL for MVP]`

## 7. MVP Scope

### 7.1 In Scope

- Real Rossmann demand data ingested, synthetic SKU/price/cost layer generated on top, both replayed live (§4.1)
- Full agent pipeline: Demand Analytics, Context, Price Optimiser, Guardrail & Policy, Explanation, Orchestrator (§4.2–§4.7)
- MCP tool servers for data access and price publication (§4.7)
- FastAPI backend: read/write endpoints, streaming, auth, audit log (§4.8)
- React dashboard: live price grid, approval queue, demand-curve drill-down, guardrail config, outcome view (§4.9)
- Backtested measurement against a held-out control group (§4.10)
- Public deployed URL for demo day, local fallback (§5)

### 7.2 Out of Scope for MVP

- Live external APIs (weather, events, competitor feeds, real POS/ERP) — reason: no reliable free live source can be integrated and demo-tested safely in four days; dataset-native signals only.
- Cross-price/substitution-aware optimization — reason: meaningfully more modeling work than single-SKU optimization; deferred to v2 if time permits. `[NOTE FOR PM]`
- Multi-role RBAC / multi-tenant support — reason: no second tenant or role exists to justify it in an academic single-operator demo.
- Mobile-responsive polish beyond basic usability — reason: the demo runs on a laptop/projector or a shared URL on a desktop, not optimized for phone use.

## 8. Success Metrics

**Primary**
- **SM-1**: A full live demo (replayed data → all six agent-pipeline layers → dashboard → an approval action → published price) runs end to end without failure in front of evaluators, on the deployed URL. Validates FR-1–FR-21.
- **SM-2**: Backtested revenue/margin lift vs. Control Group is computed and displayed, whatever its sign, with the computation method visible/explainable on request. Validates FR-21, FR-22, FR-23.

**Secondary**
- **SM-3**: Forecast quantile calibration (pinball loss) and WAPE are computed on a held-out time slice and shown on the dashboard or available on request. Validates FR-4.
- **SM-4**: Every Proposal reaching the Approval Queue during the demo displays a non-blank, specific rationale (not a generic placeholder). Validates FR-11.

**Counter-metrics (do not optimize)**
- **SM-C1**: Auto-apply rate should not be pushed toward 100% by loosening confidence/impact thresholds just to look autonomous — an empty Approval Queue during the demo is a red flag that guardrail routing is too permissive, not a win. Counterbalances SM-1.

## 9. Open Questions

1. **Exact hosting provider** — frontend (e.g. Vercel/Netlify) and backend+DB (e.g. Render/Railway/Fly.io) not yet finalized; `addendum.md` proposes options. Blocks nothing in the PRD, but affects §5's deployment NFR in practice. Owner: Hp, revisit: before build starts.

## 10. Assumptions Index

- §0/§4.1 — "Real-time" means historical/synthesized data replayed on a timer, not a live external feed.
- §4.3 — Context Agent uses only dataset-native calendar/promotion fields, no live weather/events API, for MVP.
- §4.10 — "Measurement" is a modeled backtest against a held-out control group, not a live A/B experiment — the only honest option against replayed data.
- §5 — Exact hosting provider open; deployment requirement itself (public URL, local fallback) is confirmed, not assumed.
