# PRD Quality Review — Dynamic Pricing Multi-Agent Engine — Supermarket Edition

## Overall verdict

This PRD holds up well against its own stakes: a solo, four-day academic build that stays honest about what's real (Rossmann demand data) versus synthesized (SKU/price/cost layer), and ties every feature back to proving a named source architecture works end to end. Decision-readiness, strategic coherence, scope honesty, and shape fit are all strong — trade-offs are named with what was given up, not smoothed over, and the FR/Consequence structure is unusually rigorous for the stakes. The only real soft spots are downstream: two "documented elsewhere" promises (FR-2's rounding tolerance, FR-23's metric computation methods) that the addendum doesn't actually keep, and a couple of adjective-grade bounds ("a few seconds," "small tolerance") standing in for numbers. None of this blocks a decision to build; it's cleanup, not a redesign.

## Decision-readiness — strong

The PRD states decisions rather than burying them as considerations, and the dataset choice (addendum's comparison table, `addendum.md` §"Dataset decision") is a genuine trade-off — Rossmann was picked over "Supermarket Sales" and "Store Item Demand Forecasting" with the losing options' actual strengths named (explicit price column, more items) rather than strawmanned. `[NOTE FOR PM]` at FR-5 (§4.2, lines 134) confronts the hardest issue in the source spec — price endogeneity — head-on and explains why the synthetic randomized-price layer earns a real identification strategy rather than just disclosing a weakness and moving on; this is the PRD's strongest single piece of decision-readiness. §9's single Open Question (hosting provider) is genuinely open, not rhetorical — it isn't answered in the next sentence, and the addendum explicitly defers the final pick pending free-tier verification.

No findings — this dimension does its job.

## Substance over theater — strong

Two personas only (category manager, and Hp as builder/presenter in a dual PM/evaluator-audience role, §2.1) — both drive actual FRs and UJs rather than padding out a personas section. The Vision (§1) is specific to this build (Rossmann, replay, guardrails, source-spec fidelity) and would not survive being copy-pasted into another pricing PRD. NFRs in §5 carry actual numbers or concrete constraints (cost: "OpenAI if Hp has existing credits, otherwise a free/low-cost model via OpenRouter"; data transparency: `source: real | synthetic` tagging) rather than "must be scalable/secure/reliable" boilerplate.

No findings — this dimension does its job.

## Strategic coherence — strong

The thesis is explicit in §1: prove the source spec's multi-agent architecture actually works end to end, not out-compete a real pricing team. Every feature section (§4.1–§4.10) traces back to a layer named in that architecture, and the MVP scope logic (§7.1/§7.2) follows the thesis rather than "what's easy" — the hardest pieces (guardrails, orchestration, elasticity with confidence intervals) are in scope, while substitution-aware optimization (genuinely harder, not just more work) is explicitly deferred with a reason (§7.2, `[NOTE FOR PM]`). SM-1 (full pipeline runs live) validates the architecture thesis directly rather than measuring incidental activity, and SM-C1 is a real counter-metric — it explicitly warns against gaming SM-1's "looks autonomous" incentive by loosening guardrail thresholds.

No findings — this dimension does its job.

## Done-ness clarity — adequate

Most of the 23 FRs are unusually well-specified for the stakes: FR-4's `p10 ≤ p50 ≤ p90 always holds`, FR-8's `No Proposal in the Audit Trail ever has a published price outside its configured floor/ceiling`, FR-22's `No Proposal, Auto-applied price, or publish_price call ever targets a Control Group SKU × Location pair` are all genuinely testable, bright-line conditions rather than adjectives. That rigor is real and should be credited. Two specific gaps keep this from "strong":

### Findings
- **medium** FR-23's promised documentation doesn't exist in the named location (§4.10, line 319) — FR-23's consequence states "Every metric on the Outcome view (FR-21) traces to a documented computation, listed in `addendum.md`," but `addendum.md` contains no section computing or listing revenue/margin lift, WAPE, pinball loss, auto-apply rate, or decision-latency formulas — only the dataset, synthetic-layer, LLM, deployment, and stack sections. Whoever builds FR-23/FR-21 (Hp, or a future architecture pass) will need to derive these from scratch despite the PRD's explicit promise. *Fix:* add a "Metric computation methods" subsection to `addendum.md` listing the formula/method for each of the six metrics named in FR-23, or soften the FR-23 consequence to say the methods are TBD-at-build-time.
- **low** Rounding tolerance is promised as "documented" but never quantified (FR-2 consequence, line 98, and `addendum.md` §"Synthetic SKU / price / cost layer" step 3, line 21) — both places use "a documented rounding tolerance" / "a small rounding tolerance" without a number. This is the exact adjective-for-bound substitution the rubric flags ("small" is not testable). *Fix:* pick a number (e.g., "≤1% of that Location's real daily Sales") even if it's a placeholder pending calibration.
- **low** Latency bound is soft ("a few seconds," §5, referenced by FR-16 line 255 and FR-18 line 278) — workable for a guided demo but not a hard number an engineer can build a timeout or a test assertion against. *Fix:* pick a number (e.g., "≤5s from publish to dashboard update") even as a soft internal target.

## Scope honesty — strong

§6 Non-Goals is substantive, not decorative — six bullets, each with a stated reason, three carrying explicit `[NON-GOAL for MVP]` tags that cross-reference back to the feature sections that raised them (§4.1, §4.4, §4.8). All four inline `[ASSUMPTION]` tags (§4.1/§0, §4.3, §4.10, §5) round-trip cleanly into §10's Assumptions Index — nothing indexed that isn't inline, nothing inline that isn't indexed. The two `[NOTE FOR PM]` callouts (§4.2 FR-5, §7.2 cross-price deferral) sit at genuine unresolved tensions, not safe checkpoints. Open-items density (1 Open Question + 4 assumptions + 2 PM notes) is proportionate to a solo four-day build — light without reading as swept-under-the-rug.

No findings — this dimension does its job.

## Downstream usability — strong

`addendum.md`'s header states it "Feeds `bmad-architecture` and `bmad-build`," so this PRD is chain-top and traceability matters. The Glossary (§3, 20 terms) is used consistently — "SKU × Location," "Proposal," "Pricing Cycle," "Guardrail," and "Auto-apply" all appear with stable meaning across every FR that touches them, with no found synonym drift. FR IDs (FR-1–FR-23) are contiguous, unique, and every internal cross-reference resolves (`[NON-GOAL] in §6` ×3, `(FR-20)`, `(feeds SM-3)`, `(FR-22)`). SM-to-FR validation mappings are precise, not blanket ("Validates FR-1–FR-21" for SM-1 correctly excludes the measurement-only FR-22/FR-23, which SM-2/SM-3 validate instead).

### Findings
- **low** UJ protagonists are named by role ("A category manager starting their day…", §2.3 UJ-1/UJ-2) rather than by an individual name. This carries context inline and is a reasonable fit for a single-operator internal-tool shape (see Shape fit below), so it's not a real information gap — noted only because the rubric's literal ask is a named protagonist.

## Shape fit — strong

This is exactly the calibration the rubric asks for: internal tool, single-operator role, solo/hobby stakes. Two UJs (not four-plus), both role-named rather than individually named, both driving concrete dashboard FRs (FR-19, FR-21) rather than sitting as decoration — appropriately light, not absent. No RBAC, multi-tenancy, or compliance sections, and §6 explicitly and correctly scopes them out as non-goals rather than silently omitting them. Success Metrics are operational (SM-1 demo completion, SM-3 forecast accuracy) rather than forced into engagement-metric shape. The FR/Consequence density is heavy for a "hobby" label, but that rigor tracks the product's actual technical ambition (a multi-agent pipeline with hard guardrails) rather than PRD-process padding — it is substance the build genuinely needs, not over-formalization for its own sake.

No findings — this dimension does its job.

## Mechanical notes

- **Non-Goals tagging is inconsistent**: of the six bullets in §6, only three carry an explicit `[NON-GOAL for MVP]` tag (live-integration, substitution-aware, and — via §7.2 — cross-price) even though the section is titled "Non-Goals (Explicit)." The other three (synthetic-data disclosure, multi-tenant/multi-role, production-hardening) read as equally explicit non-goals but aren't tagged. Cosmetic only — the section's prose already makes all six explicit.
- **Working title unconfirmed**: the H1 carries "*Working title — confirm.*" (line 9) and is never resolved elsewhere in the document or addendum. Trivial, but worth closing out before this PRD is treated as final.
- Glossary drift: none found. ID continuity: FR-1–23, UJ-1–2, SM-1–4 + SM-C1 all contiguous, no gaps or duplicates. Assumptions Index roundtrip: clean (4/4 inline tags indexed, no orphan index entries).
