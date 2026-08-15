import { useEffect, useState } from "react";
import { api, Proposal } from "../api";
import { StreamEvent } from "../useEvents";

interface Props {
  lastEvent: StreamEvent | null;
}

function confidenceLabel(width: number): string {
  if (width < 0.5) return "high";
  if (width < 1.0) return "moderate";
  return "low";
}

// FR-19: pending-approval queue with rationale, confidence, and
// Approve/Reject/Override actions. Every queued Proposal already carries a
// non-blank rationale (FR-11's consequence, enforced server-side) -- this
// view never has to synthesize placeholder text.
export function ApprovalQueue({ lastEvent }: Props) {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<number | null>(null);
  const [overrideDrafts, setOverrideDrafts] = useState<Record<number, string>>({});
  const [selected, setSelected] = useState<Set<number>>(new Set());

  async function load() {
    try {
      const data = await api.listProposals("pending_approval");
      setProposals(data);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load the approval queue");
    }
  }

  useEffect(() => {
    load();
    const interval = setInterval(load, 10000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    if (lastEvent?.type === "cycle_result" || lastEvent?.type === "proposal_decided") load();
  }, [lastEvent]);

  async function act(id: number, fn: () => Promise<Proposal>) {
    setBusyId(id);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "action failed");
    } finally {
      setBusyId(null);
    }
  }

  async function bulk(action: "approve" | "reject") {
    if (selected.size === 0) return;
    setBusyId(-1);
    try {
      await api.bulkAction(Array.from(selected), action);
      setSelected(new Set());
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "bulk action failed");
    } finally {
      setBusyId(null);
    }
  }

  function toggleSelect(id: number) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  return (
    <div className="card">
      <h2>Approval queue</h2>
      {error && <div className="error-banner">{error}</div>}
      <div className="toolbar">
        <button className="btn" disabled={selected.size === 0 || busyId !== null} onClick={() => bulk("approve")}>
          Approve selected ({selected.size})
        </button>
        <button className="btn" disabled={selected.size === 0 || busyId !== null} onClick={() => bulk("reject")}>
          Reject selected
        </button>
      </div>
      {proposals.length === 0 ? (
        <div className="empty-state">Queue is empty — nothing waiting on a decision right now.</div>
      ) : (
        proposals.map((p) => {
          const width = p.elasticity_ci_high - p.elasticity_ci_low;
          const pct = p.current_price ? ((p.final_price - p.current_price) / p.current_price) * 100 : 0;
          return (
            <div key={p.id} className="proposal-card">
              <div className="proposal-head">
                <label style={{ display: "flex", gap: 8, alignItems: "center" }}>
                  <input type="checkbox" checked={selected.has(p.id)} onChange={() => toggleSelect(p.id)} />
                  <span className="sku">
                    {p.sku_code} · cycle {p.cycle_date}
                  </span>
                </label>
                <span className="price-move">
                  {p.current_price.toFixed(2)}
                  <span className="arrow">→</span>
                  {p.final_price.toFixed(2)} ({pct >= 0 ? "+" : ""}
                  {pct.toFixed(1)}%)
                </span>
              </div>
              <p className="rationale">{p.rationale_text}</p>
              <div className="meta-row">
                <span>elasticity {p.elasticity_point.toFixed(2)} [{p.elasticity_ci_low.toFixed(2)}, {p.elasticity_ci_high.toFixed(2)}]</span>
                <span>confidence: {confidenceLabel(width)}</span>
                <span>forecast p50: {p.forecast_p50.toFixed(1)}</span>
                <span>guardrail: {p.guardrail_breach_reasons || "within bounds"}</span>
                {p.context_degraded && <span>⚠ degraded context</span>}
                <span>rationale source: {p.rationale_source}</span>
              </div>
              <div className="actions">
                <button className="btn primary" disabled={busyId === p.id} onClick={() => act(p.id, () => api.approveProposal(p.id))}>
                  Approve
                </button>
                <button className="btn" disabled={busyId === p.id} onClick={() => act(p.id, () => api.rejectProposal(p.id))}>
                  Reject
                </button>
                <input
                  className="override-input"
                  type="number"
                  step="0.01"
                  placeholder="override"
                  value={overrideDrafts[p.id] ?? ""}
                  onChange={(e) => setOverrideDrafts((prev) => ({ ...prev, [p.id]: e.target.value }))}
                />
                <button
                  className="btn"
                  disabled={busyId === p.id || !overrideDrafts[p.id]}
                  onClick={() =>
                    act(p.id, () => api.overrideProposal(p.id, parseFloat(overrideDrafts[p.id])))
                  }
                >
                  Override
                </button>
              </div>
            </div>
          );
        })
      )}
    </div>
  );
}
