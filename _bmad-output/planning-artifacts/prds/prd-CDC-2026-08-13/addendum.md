# Addendum: Dynamic Pricing Multi-Agent Engine — Supermarket Edition

Technical-how, options-considered, and rationale that don't belong in the PRD's capability narrative but matter for the downstream architecture/build. Feeds `bmad-architecture` and `bmad-build`, not a PRD reader.

## Dataset decision: Rossmann Store Sales (locked)

| Dataset | Fit | Trade-off |
|---|---|---|
| **Rossmann Store Sales (Kaggle) — CHOSEN** | 1,000+ stores, daily sales, Promo flag, competition distance, state/school holidays — strong scale and real demand-driver signals | No product/SKU dimension at all, no price column — requires a synthetic SKU/price/cost layer (below) |
| Supermarket Sales (Kaggle) — rejected | Explicit Unit price + Quantity + Date + Product line + Branch | Small (~1,000 rows, 3 branches, ~3 months), little price variation over time — thin signal for elasticity regression |
| Store Item Demand Forecasting (Kaggle) — not used | 5 years, 10 stores, 50 items | Quantity only, no price field at all |

**Files:** `train.csv` (Store, DayOfWeek, Date, Sales, Customers, Open, Promo, StateHoliday, SchoolHoliday) + `store.csv` (Store, StoreType, Assortment, CompetitionDistance, CompetitionOpenSince*, Promo2, Promo2Since*, PromoInterval).

## Synthetic SKU / price / cost layer — generation method

Rossmann gives real Location-level daily demand (Sales, Customers) and real demand drivers (Promo, holidays, day-of-week, Assortment/StoreType). It has no SKU dimension. The generation method preserves the real part and discloses the synthetic part:

1. **SKU catalog per Location.** For each Store, generate 8–12 product-line SKUs from a fixed category list (e.g. Dairy, Bakery, Produce, Beverages, Household, Snacks, Frozen, Meat/Deli, Personal Care, Baby, Pet, Seasonal). Catalog size and mix vary by that store's `Assortment` (a/b/c → basic/extra/extended) and `StoreType`, so the synthetic catalog isn't uniform noise — it tracks a real field.
2. **Base price and cost per SKU.** Assign each SKU a plausible category-typical unit price and a cost giving a realistic gross margin (e.g. 20–40%, varying by category — produce/dairy thinner, household/personal-care fatter). Static base value per SKU, not per transaction.
3. **Quantity split.** Each Location's real daily `Sales` (revenue) and `Customers` are distributed across that Location's SKUs using category demand-share weights (e.g. dairy and produce carry more daily transaction share than seasonal) plus per-day noise, then converted to a per-SKU quantity via that SKU's current price. The split is constructed to sum back to the real daily `Sales` figure within a ±2% tolerance — the real total is never exceeded or invented by more than that, only apportioned.
4. **Independent randomized price variation.** Per SKU, inject small price movements over time (e.g. ±2–8%, occasionally larger around synthetic "guardrail test" days) drawn independently of that day's demand-share noise term — i.e., the price shock and the demand shock are constructed to be statistically uncorrelated. This is what licenses treating the resulting price/quantity series as having genuine (if synthetic) randomized identification for elasticity estimation in FR-5, rather than pure observational regression on an organically-set price.
5. **Source tagging.** Every row/field carries `source: real` (Sales, Customers, Promo, holidays, StoreType, Assortment, CompetitionDistance) or `source: synthetic` (SKU id, category, price, cost, per-SKU quantity), per FR-2's consequence.

This keeps the demo's causal story honest: the *timing and shape* of demand (promo effects, holiday spikes, day-of-week patterns) is real Rossmann behavior; the *SKU/price/cost resolution* on top of it is a disclosed synthetic layer, deliberately randomized rather than hand-tuned to produce a nice elasticity number.

## Metric computation methods (FR-23)

The six metrics on the Outcome view (PRD FR-23) are computed as follows:

1. **Revenue/margin lift** — for each treatment SKU × Location, project counterfactual quantity at the *actual historical price* using the same elasticity model used to set the AI price, then compare realized (AI-priced) revenue/margin to that counterfactual over the replayed period. Aggregate treatment lift is compared against the Control Group's own realized (never-repriced) revenue/margin over the same window as a sanity cross-check.
2. **Forecast accuracy (WAPE)** — `sum(|actual - p50_forecast|) / sum(actual)` over a held-out time slice, per SKU × Location, aggregated.
3. **Forecast accuracy (pinball loss)** — standard quantile/pinball loss computed at p10 and p90 against actuals over the same held-out slice; reported alongside WAPE since it's the metric that actually judges calibration (per PRD §4.2/FR-4).
4. **Elasticity stability** — for each SKU (or category, on fallback), track the elasticity point estimate re-computed at each replay tick; report the rolling standard deviation / max delta between consecutive estimates. A sudden jump beyond a configured threshold is flagged on the dashboard as a possible data or regime issue, per the source spec's failure-mode table.
5. **Auto-apply rate** — `count(Auto-applied Proposals) / count(all Proposals)` over the replayed period, with the override rate on the remainder (queued Proposals that were rejected/overridden vs. approved as-is) reported alongside it as the trust-gap signal the source spec calls out.
6. **Decision latency** — wall-clock time from Pricing Cycle trigger (replay tick or event) to `publish_price` call (for Auto-applied) or Proposal-queued timestamp (for human-routed), per cycle, aggregated as a distribution (p50/p90) rather than a single average.

## LLM provider (Explanation Layer only)

- **Primary:** OpenAI API, if Hp has existing credits/access — a cheap model (e.g. the smallest current GPT-tier model) is sufficient; the Explanation Layer only needs to turn structured proposal data into 2–4 sentences of rationale, not perform reasoning.
- **Fallback:** A free or low-cost model via OpenRouter if no OpenAI credits are available.
- **Hard boundary:** The LLM is called for FR-11 only. Price computation (FR-7) is deterministic arithmetic and never touches the LLM — this matches the source spec's explicit "not a model guess" principle and means an LLM outage degrades explanation quality, never pricing correctness (FR-11's templated fallback).
- **Cost containment:** cache/reuse rationale text when a Proposal's inputs haven't materially changed between replay ticks; cap max tokens per call; batch rationale generation for the Approval Queue rather than one call per dashboard render.

## Deployment (public URL required, local fallback)

Solo, fresh environment, 4 days — simplicity and reliability over configurability:

| Layer | Recommended option | Why |
|---|---|---|
| React frontend | Vercel (or Netlify) | Zero-config static/SSR hosting, generous free tier, fast to stand up |
| FastAPI backend + Postgres DB | Railway or Render | Both offer a free/low-cost tier with a managed Postgres instance and a deployable web service in one place — avoids juggling separate DB and compute providers under time pressure |
| WebSocket/SSE streaming | Same backend host as above | Confirm the chosen host supports persistent WebSocket connections on its free tier before committing (some free tiers idle/sleep — verify sleep behavior won't kill a live demo connection) |

**Local fallback:** a `docker-compose` setup (FastAPI + Postgres + a static build of the React app, or `npm run dev`) that Hp can run offline if the deployed URL fails during the live demo. Kept in sync with the deployed version, not a separate divergent build.

**Open item:** final provider pick (§9 Open Questions in `prd.md`) — verify free-tier limits (sleep/cold-start behavior, DB row limits, WebSocket support) before the last day, since a cold-start delay during a live demo is a worse failure than picking a slightly less polished host.

## Indicative technology stack (solo, fresh environment, 4-day build)

Adapted from the source spec's §9 indicative stack, simplified where the spec's version assumes existing enterprise infra:

| Layer | Source spec | This build |
|---|---|---|
| Agent orchestration | Graph-based framework, durable/resumable execution | A lightweight graph-based orchestrator (e.g. LangGraph) is a reasonable fit for the spec's language ("owns the dependency graph") without building a custom durable-execution engine from scratch |
| Reasoning / extraction | Strong reasoning model + smaller extraction model | One LLM API (see above) for the Explanation Layer's rationale text only; rule-based/templated fallback so nothing blocks on an API call (FR-11) |
| Forecasting & elasticity | Python, GBT, statistical estimation, quantile objectives | Python, LightGBM (or similar) with quantile objective for FR-4; `statsmodels`/`scikit-learn` OLS on logged variables for FR-5 |
| Optimisation | Deterministic constrained solver, in-house | Direct closed-form Lerner condition computation (`P* = C·ε/(1+ε)`) clipped against guardrail bounds — no external solver library needed at single-SKU scope (cross-price optimization, which would need one, is out of scope) |
| Integration | MCP servers over source systems and write-side actions | Official MCP Python SDK (FastMCP or equivalent) for each tool server named in PRD §4.7 |
| Serving | FastAPI, async workers, cache layer | FastAPI + async; in-process/in-memory cache for precomputed forecasts is sufficient at this scale — no external Redis cluster needed |
| Interface | React.js, WebSocket/SSE | React dashboard, native WebSocket (simplest path, avoids an extra dependency like Socket.IO) |
| Data platform | Warehouse/lakehouse + feature store | Single Postgres instance covering canonical store, feature store, and operational tables (proposals, audit log) — a separate warehouse/lakehouse is enterprise scope this build doesn't need |

## Rejected alternatives

- **Full RBAC / multi-role auth** — rejected; no second role exists to justify it (single category-manager operator, solo academic project). Revisit only if the college specifically evaluates access-control design.
- **Redis or a managed cache layer** — rejected in favor of in-process caching; the replayed dataset and demo scale don't need it, and it's one more piece of fresh infra to stand up and risk breaking before Monday.
- **Separate warehouse/lakehouse + feature store services** — rejected in favor of one Postgres instance with logically separated tables/schemas; the spec's separation is an enterprise-scale concern.
- **Live weather/events API for the Context Agent** — rejected for MVP; adds an external dependency and failure mode for a signal that's secondary to price/promotion/calendar, which the dataset already carries.
- **Instrumental-variable elasticity estimation** — rejected; no credible instrument (cost shock, freight index, etc.) exists in Rossmann. Superseded by the synthetic randomized-price approach above, which achieves the same identification goal by construction instead.
