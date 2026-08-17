import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api, Proposal } from "../api";
import { useApp } from "../AppContext";
import { ProductLabel } from "../components/ui/ProductLabel";

type FilterId =
  | "all"
  | "high_impact"
  | "high_confidence"
  | "low_confidence"
  | "increase"
  | "decrease"
  | "pending_approval"
  | "approved"
  | "rejected";

const FILTERS: { id: FilterId; label: string }[] = [
  { id: "all", label: "All" },
  { id: "high_impact", label: "High Impact" },
  { id: "high_confidence", label: "High Confidence" },
  { id: "low_confidence", label: "Low Confidence" },
  { id: "increase", label: "Price Increase" },
  { id: "decrease", label: "Price Decrease" },
  { id: "pending_approval", label: "Pending" },
  { id: "approved", label: "Approved" },
  { id: "rejected", label: "Rejected" },
];

function pctChange(p: Proposal): number {
  return p.current_price ? ((p.final_price - p.current_price) / p.current_price) * 100 : 0;
}

function reasonSummary(p: Proposal): string {
  if (p.guardrail_breach_reasons) return p.guardrail_breach_reasons.split(";")[0].trim();
  return p.routing_reason || "within policy";
}

// Spec section 11: the full Approval Queue, restyled as a filterable
// table. Optionally scoped to one Pricing Cycle via ?cycle_date=.
export function Recommendations() {
  const [params] = useSearchParams();
  const cycleDate = params.get("cycle_date") ?? undefined;
  const navigate = useNavigate();
  const { lastEvent } = useApp();
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [filter, setFilter] = useState<FilterId>("all");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    try {
      const data = await api.listProposals({ cycleDate, limit: 1000 });
      setProposals(data);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load recommendations");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
  }, [cycleDate]);

  // Refetch once per simulated day (replay_tick) or on a decision, not per
  // SKU -- a `cycle_result` fires once per SKU per day (hundreds+ during
  // an active replay), and refetching the whole list on every one of
  // those was hammering the API and re-rendering a 300-row table
  // constantly. See AppContext.tsx's throttling note for the other half
  // of this fix.
  useEffect(() => {
    if (lastEvent?.type === "replay_tick" || lastEvent?.type === "proposal_decided") load();
  }, [lastEvent]);

  const filtered = useMemo(() => {
    switch (filter) {
      case "high_impact":
        return proposals.filter((p) => Math.abs(pctChange(p)) >= 5);
      case "high_confidence":
        return proposals.filter((p) => p.confidence >= 0.7);
      case "low_confidence":
        return proposals.filter((p) => p.confidence < 0.4);
      case "increase":
        return proposals.filter((p) => p.final_price > p.current_price);
      case "decrease":
        return proposals.filter((p) => p.final_price < p.current_price);
      case "pending_approval":
      case "approved":
      case "rejected":
        return proposals.filter((p) => p.status === filter);
      default:
        return proposals;
    }
  }, [proposals, filter]);

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Recommendations</h1>
          <p>
            {cycleDate ? (
              <>Scoped to Pricing Cycle {cycleDate}. <Link to="/recommendations">Clear filter</Link></>
            ) : (
              "Every price recommendation the system has produced, across every Pricing Cycle so far."
            )}
          </p>
        </div>
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="filter-pills">
        {FILTERS.map((f) => (
          <button key={f.id} className={`filter-pill ${filter === f.id ? "active" : ""}`} onClick={() => setFilter(f.id)}>
            {f.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="empty-state">Loading…</div>
      ) : filtered.length === 0 ? (
        <div className="empty-state">No recommendations match this filter.</div>
      ) : (
        <div className="card">
          <table>
            <thead>
              <tr>
                <th>Product</th>
                <th>Store</th>
                <th>Current</th>
                <th>Recommended</th>
                <th>Change</th>
                <th>Expected Impact</th>
                <th>Confidence</th>
                <th>Reason</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {filtered.slice(0, 300).map((p) => {
                const pct = pctChange(p);
                return (
                  <tr key={p.id} className="clickable" onClick={() => navigate(`/recommendations/${p.id}`)}>
                    <td>
                      <ProductLabel skuCode={p.sku_code} category={p.category} locationId={p.location_id} compact />
                    </td>
                    <td>#{p.location_id}</td>
                    <td>₹{p.current_price.toFixed(2)}</td>
                    <td>₹{p.final_price.toFixed(2)}</td>
                    <td style={{ color: pct >= 0 ? "var(--green)" : "var(--red)" }}>
                      {pct >= 0 ? "+" : ""}
                      {pct.toFixed(1)}%
                    </td>
                    <td>
                      {p.expected_margin_impact_per_day >= 0 ? "+" : ""}
                      ₹{p.expected_margin_impact_per_day.toFixed(0)}/day
                    </td>
                    <td>{(p.confidence * 100).toFixed(0)}%</td>
                    <td style={{ maxWidth: 220, fontSize: "0.78rem", color: "var(--text-muted)" }}>{reasonSummary(p)}</td>
                    <td>
                      <span className={`badge ${p.status}`}>{p.status.replace("_", " ")}</span>
                    </td>
                    <td>
                      <Link className="btn" to={`/recommendations/${p.id}`} onClick={(e) => e.stopPropagation()}>
                        Open
                      </Link>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          {filtered.length > 300 && (
            <p className="footer-note">showing first 300 of {filtered.length} matches — narrow with a filter</p>
          )}
        </div>
      )}
    </>
  );
}
