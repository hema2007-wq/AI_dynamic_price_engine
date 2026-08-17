import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, PricingCycleSummary, Proposal } from "../api";
import { useApp } from "../AppContext";
import { ProductLabel } from "../components/ui/ProductLabel";

function timeAgo(iso: string): string {
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 1000));
  if (seconds < 60) return `${seconds}s ago`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ago`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ago`;
}

function greeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) return "Good morning";
  if (hour < 18) return "Good afternoon";
  return "Good evening";
}

// Spec section 10: the homepage answers "what is happening with pricing
// right now" -- the latest Pricing Cycle's stat strip plus the
// highest-impact recommendations still awaiting a decision. No generic
// charts here by design.
export function Home() {
  const { lastEvent } = useApp();
  const [cycles, setCycles] = useState<PricingCycleSummary[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const latestCycle = cycles[0] ?? null;

  async function load() {
    try {
      const cycleList = await api.listPricingCycles();
      setCycles(cycleList);
      if (cycleList[0]) {
        const props = await api.listProposals({ cycleDate: cycleList[0].cycle_date, limit: 2000 });
        setProposals(props);
      } else {
        setProposals([]);
      }
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load the command center");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    const interval = setInterval(load, 20000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    if (lastEvent?.type === "replay_tick" || lastEvent?.type === "proposal_decided") load();
  }, [lastEvent]);

  const { approvedCount, pendingCount, totalMarginImpact, avgConfidence } = useMemo(() => {
    const approved = proposals.filter((p) => p.status === "approved" || p.status === "overridden").length;
    const pending = proposals.filter((p) => p.status === "pending_approval").length;
    const margin = proposals.reduce((sum, p) => sum + p.expected_margin_impact_per_day, 0);
    const conf = proposals.length ? proposals.reduce((sum, p) => sum + p.confidence, 0) / proposals.length : 0;
    return { approvedCount: approved, pendingCount: pending, totalMarginImpact: margin, avgConfidence: conf };
  }, [proposals]);

  const priority = useMemo(
    () =>
      proposals
        .filter((p) => p.status === "pending_approval")
        .sort((a, b) => Math.abs(b.expected_margin_impact_per_day) - Math.abs(a.expected_margin_impact_per_day))
        .slice(0, 6),
    [proposals],
  );

  if (loading) return <div className="empty-state">Loading…</div>;

  return (
    <>
      <div className="page-header">
        <div>
          <h1>{greeting()}</h1>
          <p>What's happening with pricing right now, across the whole catalog.</p>
        </div>
      </div>
      {error && <div className="error-banner">{error}</div>}

      {!latestCycle ? (
        <div className="card">
          <h2>No pricing cycle has run yet</h2>
          <p className="section-desc">
            Nothing has been priced yet because the Replay Engine hasn't simulated any historical days. Head to{" "}
            <Link to="/replay">Replay</Link> and press Play to start the first Pricing Cycle.
          </p>
        </div>
      ) : (
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: 8 }}>
            <h2 style={{ margin: 0 }}>
              Pricing Cycle · {latestCycle.cycle_date}
            </h2>
            <span className="badge auto_applied">● most recent cycle</span>
          </div>
          <div className="stat-grid" style={{ marginTop: 16 }}>
            <div className="stat-tile">
              <div className="label">SKUs analyzed</div>
              <div className="value">{latestCycle.skus_analyzed}</div>
            </div>
            <div className="stat-tile">
              <div className="label">Recommendations</div>
              <div className="value">{latestCycle.proposals_created}</div>
            </div>
            <div className="stat-tile">
              <div className="label">Awaiting approval</div>
              <div className="value">{pendingCount}</div>
            </div>
            <div className="stat-tile">
              <div className="label">Approved</div>
              <div className="value">{approvedCount}</div>
            </div>
            <div className="stat-tile">
              <div className="label">Expected margin impact</div>
              <div className="value">₹{totalMarginImpact.toFixed(0)}/day</div>
            </div>
            <div className="stat-tile">
              <div className="label">Average confidence</div>
              <div className="value">{(avgConfidence * 100).toFixed(0)}%</div>
            </div>
          </div>
          <div className="toolbar" style={{ marginTop: 16, marginBottom: 0 }}>
            <Link className="btn primary" to={`/pricing-cycles/${latestCycle.cycle_date}`}>
              Open this cycle
            </Link>
            <Link className="btn" to="/recommendations">
              Review all recommendations
            </Link>
          </div>
        </div>
      )}

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Priority recommendations</h2>
        <p className="section-desc">Highest-impact price changes still waiting on your decision, from the most recent cycle.</p>
        {priority.length === 0 ? (
          <div className="empty-state">Nothing waiting on a decision right now.</div>
        ) : (
          priority.map((p) => {
            const pct = p.current_price ? ((p.final_price - p.current_price) / p.current_price) * 100 : 0;
            return (
              <div key={p.id} className="proposal-card">
                <div className="proposal-head">
                  <ProductLabel skuCode={p.sku_code} category={p.category} locationId={p.location_id} compact />
                  <span className="price-move">
                    ₹{p.current_price.toFixed(2)}
                    <span className="arrow">→</span>₹{p.final_price.toFixed(2)} ({pct >= 0 ? "+" : ""}
                    {pct.toFixed(1)}%)
                  </span>
                </div>
                <div className="meta-row" style={{ marginTop: 8, marginBottom: 0 }}>
                  <span>{(p.confidence * 100).toFixed(0)}% confidence</span>
                  <span>{p.expected_margin_impact_per_day >= 0 ? "+" : ""}₹{p.expected_margin_impact_per_day.toFixed(0)} margin/day</span>
                  <span>proposed {timeAgo(p.created_at)}</span>
                  <Link className="btn" to={`/recommendations/${p.id}`}>
                    Review
                  </Link>
                </div>
              </div>
            );
          })
        )}
      </div>
    </>
  );
}
