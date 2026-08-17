import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, PricingCycleDetail as PricingCycleDetailType } from "../api";

export function PricingCycleDetail() {
  const { date } = useParams<{ date: string }>();
  const [cycle, setCycle] = useState<PricingCycleDetailType | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!date) return;
    setLoading(true);
    api
      .getPricingCycle(date)
      .then(setCycle)
      .catch((e) => setError(e instanceof Error ? e.message : "failed to load this cycle"))
      .finally(() => setLoading(false));
  }, [date]);

  return (
    <>
      <Link className="back-link" to="/pricing-cycles">
        ← Pricing Cycles
      </Link>
      {loading && <div className="empty-state">Loading…</div>}
      {error && <div className="error-banner">{error}</div>}
      {cycle && (
        <>
          <div className="page-header">
            <div>
              <h1>Pricing Cycle · {cycle.cycle_date}</h1>
              <p>Full decision-pipeline breakdown for this simulated day.</p>
            </div>
            <span className="badge auto_applied">✓ completed</span>
          </div>

          <div className="cycle-card">
            <div className="cycle-stage">
              <span className="stage-name">SKUs analyzed</span>
              <span className="stage-count">{cycle.skus_analyzed}</span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">Held out (control group)</span>
              <span className="stage-count">{cycle.control_group_skipped}</span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">Failed closed (no price change)</span>
              <span className="stage-count">{cycle.failed_closed}</span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Demand Forecast + Elasticity Estimation</span>
              <span className="stage-count">
                {cycle.proposals_created} completed ({cycle.elasticity_reliable} reliable, {cycle.elasticity_fallback} fallback)
              </span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Price Optimization (Lerner)</span>
              <span className="stage-count">{cycle.proposals_created} candidate prices</span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Guardrail Validation</span>
              <span className="stage-count">
                {cycle.guardrail_adjusted} adjusted · {cycle.guardrail_unchanged} unchanged · {cycle.suppressed_min_interval} suppressed
              </span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">✓ Explanation Generation</span>
              <span className="stage-count">
                {cycle.explanations_llm} AI-written · {cycle.explanations_template} rule-based
              </span>
            </div>
            <div className="cycle-stage">
              <span className="stage-name">Auto-applied (no approval needed)</span>
              <span className="stage-count">{cycle.auto_applied}</span>
            </div>
          </div>

          <div className="card" style={{ marginTop: 16, textAlign: "center" }}>
            <h2 style={{ marginBottom: 4 }}>{cycle.recommendations_ready} Recommendations Ready</h2>
            <p className="section-desc" style={{ margin: "0 auto 14px" }}>
              These are queued for your review — everything else this cycle was either auto-applied (low impact,
              high confidence) or held back by a guardrail.
            </p>
            <Link className="btn primary" to={`/recommendations?cycle_date=${cycle.cycle_date}`}>
              Review Recommendations
            </Link>
          </div>
        </>
      )}
    </>
  );
}
