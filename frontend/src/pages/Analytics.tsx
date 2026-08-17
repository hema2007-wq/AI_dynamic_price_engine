import { useEffect, useState } from "react";
import { CartesianGrid, Line, LineChart, Tooltip, XAxis, YAxis } from "recharts";
import { api, ElasticityWeekPoint, OutcomeMetrics, Proposal } from "../api";

function pct(v: number | null, digits = 1): string {
  return v === null ? "n/a" : `${(v * 100).toFixed(digits)}%`;
}

function num(v: number | null, digits = 2): string {
  return v === null ? "n/a" : v.toFixed(digits);
}

// Spec section 12: whether the pricing strategy worked, against replayed/
// backtested data -- never presented as a live A/B result. Everything
// here is a real number from backend/app/metrics.py; where the spec's
// mockup wants a figure this system doesn't actually compute (e.g. a
// margin-lift projection), it's left out rather than fabricated -- see
// the note under "AI Pricing vs Control" below.
export function Analytics() {
  const [metrics, setMetrics] = useState<OutcomeMetrics | null>(null);
  const [weeks, setWeeks] = useState<ElasticityWeekPoint[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [error, setError] = useState<string | null>(null);

  async function load() {
    try {
      const [m, w, p] = await Promise.all([
        api.getOutcomeMetrics(),
        api.getElasticityTimeseries(),
        api.listProposals({ limit: 2000 }),
      ]);
      setMetrics(m);
      setWeeks(w);
      setProposals(p);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load analytics");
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
  const latency = metrics.decision_latency;

  const avgTreatmentPerSku = lift.n_treatment_skus ? lift.treatment_realized_revenue / lift.n_treatment_skus : null;
  const avgControlPerSku = lift.n_control_skus ? lift.control_realized_revenue / lift.n_control_skus : null;

  const total = proposals.length || 1;
  const autoApplied = proposals.filter((p) => p.status === "auto_applied").length;
  const approved = proposals.filter((p) => p.status === "approved").length;
  const overridden = proposals.filter((p) => p.status === "overridden").length;
  const rejected = proposals.filter((p) => p.status === "rejected").length;

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Analytics</h1>
          <p>Replay / experimental results — a modeled backtest against replayed historical + synthetic data, not a live A/B result.</p>
        </div>
      </div>

      <div className="card">
        <h2>AI Pricing vs Control</h2>
        <p className="section-desc">
          Revenue lift is the treatment group's actual realized revenue against a counterfactual projected at each
          SKU's base price, using its own elasticity estimate — not a live control-vs-treatment split of equal
          size, so avg-revenue-per-SKU is shown alongside as an apples-to-apples reference.
        </p>
        <div className="stat-grid">
          <div className="stat-tile">
            <div className="label hint-text" title="Actual revenue vs. a projection of what treatment SKUs would have earned had they never been repriced.">
              Revenue lift
            </div>
            <div className="value">{pct(lift.lift_pct)}</div>
            <div className="sub">{lift.n_treatment_skus} priced SKUs</div>
          </div>
          <div className="stat-tile">
            <div className="label">Avg revenue / SKU — priced</div>
            <div className="value">₹{avgTreatmentPerSku !== null ? avgTreatmentPerSku.toFixed(0) : "n/a"}</div>
          </div>
          <div className="stat-tile">
            <div className="label">Avg revenue / SKU — control</div>
            <div className="value">₹{avgControlPerSku !== null ? avgControlPerSku.toFixed(0) : "n/a"}</div>
            <div className="sub">{lift.n_control_skus} held-out SKUs, never repriced</div>
          </div>
        </div>
        {(lift.sampled || forecast.sampled) && (
          <p className="footer-note">Large catalog — computed from a fixed random sample, not every SKU.</p>
        )}
      </div>

      <div className="card-grid" style={{ marginTop: 16 }}>
        <div className="card">
          <h2>Forecast Performance</h2>
          <div className="stat-grid">
            <div className="stat-tile">
              <div className="label hint-text" title="Weighted Absolute Percentage Error on a held-out slice. Lower is better, 0 is perfect.">
                WAPE
              </div>
              <div className="value">{num(forecast.mean_wape, 3)}</div>
            </div>
            <div className="stat-tile">
              <div className="label hint-text" title="Calibration of the p10/p90 range, not just the point forecast. Lower is better.">
                Pinball Loss
              </div>
              <div className="value">{num(forecast.mean_pinball_loss, 3)}</div>
            </div>
          </div>
        </div>

        <div className="card">
          <h2>Decision Latency</h2>
          <div className="stat-grid">
            <div className="stat-tile">
              <div className="label">Typical (p50)</div>
              <div className="value">{num(latency.p50_seconds, 1)}s</div>
            </div>
            <div className="stat-tile">
              <div className="label">Slow (p90)</div>
              <div className="value">{num(latency.p90_seconds, 1)}s</div>
            </div>
          </div>
          <p className="footer-note">{latency.n_decided} decided proposals</p>
        </div>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Elasticity Stability</h2>
        <p className="section-desc">Catalog-wide average elasticity, week over week — how much the estimate wobbles as more data arrives.</p>
        {weeks.length === 0 ? (
          <div className="empty-state">Not enough cycles yet to plot a trend.</div>
        ) : (
          <LineChart width={640} height={200} data={weeks} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
            <XAxis dataKey="week_label" fontSize={12} />
            <YAxis fontSize={12} width={50} />
            <Tooltip formatter={(v: number) => v.toFixed(3)} />
            <Line type="monotone" dataKey="mean_elasticity" stroke="#3457d5" strokeWidth={2} dot />
          </LineChart>
        )}
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Human Oversight</h2>
        <p className="section-desc">Not optimized toward 100% automation — human review and overrides are a governance feature, shown here, not hidden.</p>
        <div className="stat-grid">
          <div className="stat-tile">
            <div className="label">Auto Applied</div>
            <div className="value">{((autoApplied / total) * 100).toFixed(0)}%</div>
          </div>
          <div className="stat-tile">
            <div className="label">Human Approved</div>
            <div className="value">{((approved / total) * 100).toFixed(0)}%</div>
          </div>
          <div className="stat-tile">
            <div className="label">Overridden</div>
            <div className="value">{((overridden / total) * 100).toFixed(0)}%</div>
          </div>
          <div className="stat-tile">
            <div className="label">Rejected</div>
            <div className="value">{((rejected / total) * 100).toFixed(0)}%</div>
          </div>
        </div>
        <p className="footer-note">{proposals.length} proposals considered</p>
      </div>
    </>
  );
}
