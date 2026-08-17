import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, PricingCycleSummary } from "../api";

// Spec section 9: one card per simulated day the Replay Engine has
// processed so far, each showing the five-stage pipeline with real counts
// (there's no separate PricingCycle table -- backend/app/pricing_cycles.py
// derives this by grouping the audit log + Proposal rows by cycle_date).
export function PricingCycles() {
  const [cycles, setCycles] = useState<PricingCycleSummary[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    try {
      setCycles(await api.listPricingCycles());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load pricing cycles");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    const interval = setInterval(load, 15000);
    return () => clearInterval(interval);
  }, []);

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Pricing Cycles</h1>
          <p>Every simulated day the Replay Engine has processed, and how far each one got through the pipeline.</p>
        </div>
      </div>
      {error && <div className="error-banner">{error}</div>}
      {loading ? (
        <div className="empty-state">Loading…</div>
      ) : cycles.length === 0 ? (
        <div className="empty-state">
          No cycles yet — start the <Link to="/replay">Replay Engine</Link> to simulate the first historical day.
        </div>
      ) : (
        cycles.map((c) => (
          <div className="cycle-card" key={c.cycle_date}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 8 }}>
              <h2 style={{ margin: 0, fontSize: "1rem" }}>Pricing Cycle · {c.cycle_date}</h2>
              <span className="badge auto_applied">✓ completed</span>
            </div>
            <p className="section-desc" style={{ margin: "6px 0 12px" }}>
              {c.skus_analyzed} SKUs analyzed
              {c.control_group_skipped > 0 && ` · ${c.control_group_skipped} held out (control group)`}
              {c.failed_closed > 0 && ` · ${c.failed_closed} failed closed`}
            </p>

            <div className="cycle-stage">
              <span className="stage-name">✓ Demand Forecast</span>
              <span className="stage-count">{c.proposals_created} / {c.skus_analyzed - c.control_group_skipped - c.failed_closed} completed</span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Elasticity Estimation</span>
              <span className="stage-count">{c.elasticity_reliable} reliable · {c.elasticity_fallback} fallback</span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Price Optimization</span>
              <span className="stage-count">{c.proposals_created} candidate prices</span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Guardrail Validation</span>
              <span className="stage-count">
                {c.guardrail_adjusted} adjusted · {c.guardrail_unchanged} unchanged
                {c.suppressed_min_interval > 0 && ` · ${c.suppressed_min_interval} suppressed`}
              </span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Explanation Generation</span>
              <span className="stage-count">
                {c.explanations_llm + c.explanations_template} generated
                {c.explanations_llm > 0 ? ` (${c.explanations_llm} AI-written)` : " (rule-based template)"}
              </span>
            </div>

            <div className="toolbar" style={{ marginTop: 14, marginBottom: 0 }}>
              <strong style={{ fontSize: "0.9rem" }}>{c.recommendations_ready} recommendations ready</strong>
              <Link className="btn primary" to={`/pricing-cycles/${c.cycle_date}`} style={{ marginLeft: "auto" }}>
                Review Recommendations
              </Link>
            </div>
          </div>
        ))
      )}
    </>
  );
}
