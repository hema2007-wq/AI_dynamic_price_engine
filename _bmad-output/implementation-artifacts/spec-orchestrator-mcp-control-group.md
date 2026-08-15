---
title: 'Orchestrator, MCP Integration Layer & Control Group'
type: 'feature'
created: '2026-08-15'
status: 'done'
baseline_commit: 'eb5f8301d5555880e291246378c34ea76d85f971'
review_loop_iteration: 0
context: ['{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/prd.md', '{project-root}/_bmad-output/planning-artifacts/prds/prd-CDC-2026-08-13/addendum.md']
---

<frozen-after-approval reason="human-owned intent — do not modify unless human renegotiates">

## Intent

**Problem:** The four decision agents (Context, Price Optimiser, Guardrails/Routing, Explanation -- prior spec) exist as standalone functions, but nothing runs them together as one Pricing Cycle, persists the decision trail, or exposes the data/write boundary as typed MCP tools per FR-13. There's also no Control Group yet, so FR-21's outcome comparison (later) has nothing to compare against.

**Approach:** `mcp_tools.py` wraps every data source and the pricing write-side (`propose_price_change`, `publish_price`, `rollback_price`) as typed MCP tools on two `MCPServer` instances (real `mcp` SDK, addendum's named choice) -- one read-only, one write. `orchestrator.py` runs the full six-step Pricing Cycle per SKU, with FR-12's degradation rules, and persists every cycle's outcome to the new `Proposal`/`AuditLogEntry` tables. `control_group.py` assigns FR-22's held-out subset.

**Architecture note (Ask-First item, decided under time pressure):** each MCP tool has two layers -- a session-less, JSON-schema-safe public function (`@read_server.tool()` / `@write_server.tool()`, genuinely discoverable via `list_tools()`) and a `_impl(session, ...)` twin taking an explicit Session (this codebase's convention everywhere else). The Orchestrator calls the `_impl` twins directly, in one shared session per cycle, rather than round-tripping through session-less wrappers per step -- both entry points run identical logic, so there is exactly one implementation, satisfying FR-13's "same interface for live cycle and replay" without paying a DB-session-per-step cost on every replay tick. Documented here rather than silently decided, since it's a real (reasonable) deviation from spinning up the MCP servers as separate processes.

## Boundaries & Constraints

**Always:**
- A Control Group SKU (`SKU.is_control_group`) is skipped before any pricing computation runs -- no Proposal, no Auto-apply, no `publish_price` call ever targets it (FR-22). Enforced twice: Orchestrator skips it up front, and `mcp_tools._propose_price_change_impl`/`_publish_price_impl` independently raise `ControlGroupViolationError` if ever called against one.
- Every Pricing Cycle writes at least one `AuditLogEntry`, regardless of outcome (success, suppression, or fail-closed) -- FR-12's audit consequence.
- If the Context Agent's live lookup fails (no data, or stale beyond `settings.max_data_staleness_days`), the cycle reuses the Orchestrator's last-cached context for that SKU and flags `context_degraded=True`; if no cache exists either, the cycle fails closed (current price kept, no Proposal).
- If `get_sku_snapshot` fails its sanity check (non-positive cost/price) or the Demand Analytics call raises `InsufficientDataError`, the cycle fails closed to the last published price -- never acts on suspect/absent data.
- `publish_price` refuses a non-positive price and refuses a Control Group SKU, independent of what called it.

**Ask First:** Running the MCP servers as literal separate OS processes/stdio transports instead of in-process `_impl` calls (see Architecture note above) -- flagged to Hp, not silently assumed permanent.

**Never:** No write-side function is reachable from `context_agent.py` or `demand_analytics.py` (asserted by AST import-graph test, not just code review).

## Code Map

- `backend/app/models.py` — add `SKU.current_price`, `SKU.is_control_group`, `SKU.live_price` property; new `Proposal`, `AuditLogEntry` tables
- `backend/app/config.py` — `max_data_staleness_days`, `control_group_fraction`
- `backend/app/mcp_tools.py` — NEW: `read_server`/`write_server` (`mcp.server.mcpserver.MCPServer`), `_get_sku_snapshot_impl`, `_get_context_impl`, `_get_forecast_impl`, `_get_elasticity_impl`, `_propose_price_change_impl`, `_publish_price_impl`, `_rollback_price_impl`, plus their public tool wrappers
- `backend/app/orchestrator.py` — NEW: `Orchestrator.run_cycle(session, sku_id, cycle_date) -> CycleResult`
- `backend/app/control_group.py` — NEW: `assign_control_group(session, fraction, seed)`
- `backend/pyproject.toml` — add `mcp>=2.0`
- `backend/tests/test_mcp_tools.py`, `test_orchestrator.py`, `test_control_group.py` — NEW

## Tasks & Acceptance

**Execution:**
- [x] `models.py` — `current_price`/`live_price`/`is_control_group`, `Proposal`, `AuditLogEntry`
- [x] `config.py` — staleness + control-group-fraction settings
- [x] `mcp_tools.py` — read/write MCP servers + impl/wrapper pairs, permission boundary
- [x] `orchestrator.py` — full six-step cycle, degradation, audit trail
- [x] `control_group.py` — per-Location seeded assignment
- [x] tests covering the boundaries above

**Acceptance Criteria:**
- Given a normal SKU with ample history, `Orchestrator.run_cycle` returns `auto_applied`, `queued`, or `suppressed` with a non-blank Proposal rationale and at least one audit entry.
- Given a Control Group SKU, `run_cycle` returns `control_group_skipped` and the SKU's price is never touched.
- Given a SKU repriced today already, `run_cycle` returns `suppressed` and leaves the price unchanged.
- Given a SKU with no synthesized history at all, `run_cycle` returns `failed_closed` rather than raising.
- `context_agent.py`/`demand_analytics.py` contain no reference to `mcp_tools`, `publish_price`, or `rollback_price` (AST-checked).
- `publish_price`/`propose_price_change` against a Control Group SKU always raises `ControlGroupViolationError`.

## Verification

**Commands:**
- `cd backend && pytest tests/test_mcp_tools.py tests/test_orchestrator.py tests/test_control_group.py -v`

</frozen-after-approval>
