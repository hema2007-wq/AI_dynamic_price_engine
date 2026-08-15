import { useEffect, useState } from "react";
import { api, OutcomeMetrics } from "../api";

function pct(v: number | null, digits = 1): string {
  return v === null ? "n/a" : `${(v * 100).toFixed(digits)}%`;
}

function num(v: number | null, digits = 2): string {
  return v === null ? "n/a" : v.toFixed(digits);
}

// FR-21: realized revenue/margin for AI-priced SKUs vs. the held-out
// Control Group, plus forecast accuracy, auto-apply rate, and decision
// latency -- all computed server-side from actual Proposals/audit data
// (metrics.py), never a hand-entered baseline (FR-21's consequence).
export function OutcomeView() {
  const [metrics, setMetrics] = useState<OutcomeMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      setMetrics(await api.getOutcomeMetrics());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load outcome metrics");
    }
  }

  useEffect(() => {
    load();
    const interval = setInterval(load, 20000);
    return () => clearInterval(interval);
  }, []);

  if (error) return <div className="error-banner">{error}</div>;
  if (!metrics) return <div className="empty-state">Loading…</div>;

  const lift = metrics.revenue_lift;
  const forecast = metrics.forecast_accuracy;
  const stability = metrics.elasticity_stability;
  const routing = metrics.routing;
  const latency = metrics.decision_latency;

  return (
    <div className="card">
      <h2>Outcome vs. Control Group</h2>
      <p className="footer-note" style={{ marginTop: -6 }}>
        Modeled backtest: revenue lift is projected via the same elasticity model used to price, compared against
        realized history — not a live A/B result (see PRD §4.10).
        {(lift.sampled || forecast.sampled) && (
          <> Large catalog — revenue lift and forecast accuracy are computed from a fixed random sample, not every SKU.</>
        )}
      </p>
      <div className="stat-grid">
        <div className="stat-tile">
          <div className="label">Revenue lift (treatment vs. counterfactual)</div>
          <div className="value">{pct(lift.lift_pct)}</div>
          <div className="sub">
            {lift.n_treatment_skus} treatment SKUs · {lift.n_control_skus} control SKUs
          </div>
        </div>
        <div className="stat-tile">
          <div className="label">Control group realized revenue</div>
          <div className="value">{lift.control_realized_revenue.toFixed(0)}</div>
          <div className="sub">sanity cross-check, never repriced</div>
        </div>
        <div className="stat-tile">
          <div className="label">Forecast WAPE</div>
          <div className="value">{num(forecast.mean_wape, 3)}</div>
          <div className="sub">{forecast.n_skus} SKUs, held-out slice</div>
        </div>
        <div className="stat-tile">
          <div className="label">Pinball loss (p10/p90)</div>
          <div className="value">{num(forecast.mean_pinball_loss, 3)}</div>
          <div className="sub">calibration, not just point accuracy</div>
        </div>
        <div className="stat-tile">
          <div className="label">Elasticity stability (std)</div>
          <div className="value">{num(stability.mean_std, 3)}</div>
          <div className="sub">max Δ {num(stability.max_abs_delta, 3)} · {stability.n_skus_tracked} SKUs tracked</div>
        </div>
        <div className="stat-tile">
          <div className="label">Auto-apply rate</div>
          <div className="value">{pct(routing.auto_apply_rate)}</div>
          <div className="sub">{routing.n_proposals} proposals total</div>
        </div>
        <div className="stat-tile">
          <div className="label">Override rate</div>
          <div className="value">{pct(routing.override_rate)}</div>
          <div className="sub">of human-decided proposals</div>
        </div>
        <div className="stat-tile">
          <div className="label">Decision latency (p50 / p90)</div>
          <div className="value">
            {num(latency.p50_seconds, 1)}s / {num(latency.p90_seconds, 1)}s
          </div>
          <div className="sub">{latency.n_decided} decided proposals</div>
        </div>
      </div>
    </div>
  );
}
