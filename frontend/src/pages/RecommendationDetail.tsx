import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { CartesianGrid, Line, LineChart, ReferenceDot, Tooltip, XAxis, YAxis } from "recharts";
import { api, DemandCurveOut, Proposal } from "../api";
import { useApp } from "../AppContext";
import { ProductLabel } from "../components/ui/ProductLabel";
import { PriceHero } from "../components/ui/PriceHero";

function confidenceLabel(width: number): string {
  if (width < 0.5) return "High";
  if (width < 1.0) return "Moderate";
  return "Low";
}

interface GuardrailRow {
  label: string;
  status: "pass" | "fail" | "suppressed" | "applied";
  detail: string;
}

// Parses the semicolon-joined `guardrail_breach_reasons` string (each
// entry prefixed "floor:"/"ceiling:"/"max_change_pct:"/"min_interval:" --
// see backend/app/guardrails.py) into a per-rule pass/fail row. When
// `suppressed_min_interval` is true, guardrails.py returns *before*
// evaluating floor/ceiling/max-change at all -- shown honestly as
// "not evaluated" rather than a false "passed". "Minimum margin" from the
// spec mockup isn't a separately-computed rule in this system (margin is
// protected implicitly by the price floor); it isn't listed here rather
// than fabricated.
function parseGuardrails(p: Proposal): GuardrailRow[] {
  const reasons = p.guardrail_breach_reasons
    ? p.guardrail_breach_reasons.split(";").map((s) => s.trim()).filter(Boolean)
    : [];
  const find = (prefix: string) => reasons.find((r) => r.startsWith(prefix));
  const suppressed = p.suppressed_min_interval;
  const floorReason = find("floor:");
  const ceilingReason = find("ceiling:");
  const maxChangeReason = find("max_change_pct:");
  const minIntervalReason = find("min_interval:");
  const notEvaluated = "not evaluated — suppressed by the minimum-interval rule below";

  return [
    {
      label: "Price floor",
      status: suppressed ? "suppressed" : floorReason ? "fail" : "pass",
      detail: suppressed ? notEvaluated : floorReason ?? `stayed ≥ ₹${p.floor_price.toFixed(2)}`,
    },
    {
      label: "Price ceiling",
      status: suppressed ? "suppressed" : ceilingReason ? "fail" : "pass",
      detail: suppressed ? notEvaluated : ceilingReason ?? `stayed ≤ ₹${p.ceiling_price.toFixed(2)}`,
    },
    {
      label: "Maximum change per cycle",
      status: suppressed ? "suppressed" : maxChangeReason ? "fail" : "pass",
      detail: suppressed ? notEvaluated : maxChangeReason ?? "within the configured limit",
    },
    {
      label: "Minimum interval between changes",
      status: suppressed ? "fail" : "pass",
      detail: suppressed ? minIntervalReason ?? "repriced too recently" : "enough time has passed since the last change",
    },
    {
      label: "Psychological rounding",
      status: "applied",
      detail: "final price rounded to a configured ending (e.g. .99 / .95)",
    },
  ];
}

function statusIcon(status: GuardrailRow["status"]): string {
  if (status === "fail") return "⚠";
  if (status === "suppressed") return "—";
  return "✓";
}

function RangeBar({ p10, p50, p90 }: { p10: number; p50: number; p90: number }) {
  const max = Math.max(p90, 1) * 1.1;
  const pct = (v: number) => `${Math.min(100, (v / max) * 100).toFixed(1)}%`;
  return (
    <div style={{ margin: "14px 0 6px" }}>
      <div style={{ position: "relative", height: 10, background: "var(--surface-2)", borderRadius: 999 }}>
        <div
          style={{
            position: "absolute",
            left: pct(p10),
            width: `calc(${pct(p90)} - ${pct(p10)})`,
            top: 0,
            bottom: 0,
            background: "var(--accent-weak)",
            borderRadius: 999,
          }}
        />
        <div
          style={{
            position: "absolute",
            left: pct(p50),
            top: -3,
            bottom: -3,
            width: 3,
            background: "var(--accent)",
            borderRadius: 2,
          }}
        />
      </div>
      <div style={{ display: "flex", justifyContent: "space-between", fontSize: "0.72rem", color: "var(--text-muted)", marginTop: 4 }}>
        <span>P10: {p10.toFixed(0)}</span>
        <span style={{ color: "var(--accent)", fontWeight: 600 }}>Expected: {p50.toFixed(0)}</span>
        <span>P90: {p90.toFixed(0)}</span>
      </div>
    </div>
  );
}

export function RecommendationDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const { token } = useApp();
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [curve, setCurve] = useState<DemandCurveOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [modal, setModal] = useState<"reject" | "override" | null>(null);
  const [reason, setReason] = useState("");
  const [overridePrice, setOverridePrice] = useState("");

  async function load() {
    if (!id) return;
    try {
      const p = await api.getProposal(Number(id));
      setProposal(p);
      const c = await api.getDemandCurve(p.sku_id);
      setCurve(c);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load this recommendation");
    }
  }

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id]);

  async function act(fn: () => Promise<Proposal>) {
    setBusy(true);
    try {
      const updated = await fn();
      setProposal(updated);
      setModal(null);
      setReason("");
      setOverridePrice("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "action failed — is the operator token set?");
    } finally {
      setBusy(false);
    }
  }

  if (error && !proposal) return <div className="error-banner">{error}</div>;
  if (!proposal) return <div className="empty-state">Loading…</div>;

  const p = proposal;
  const guardrails = parseGuardrails(p);
  const ciWidth = p.elasticity_ci_high - p.elasticity_ci_low;
  const currentPoint = curve ? { price: curve.current_price, predicted_quantity: p.forecast_p50 } : null;
  const lernerDelta = p.candidate_price - p.unclipped_lerner_price;
  const guardrailDelta = p.final_price - p.candidate_price;
  const pending = p.status === "pending_approval";

  return (
    <>
      <Link className="back-link" to="/recommendations">
        ← Pricing Recommendations
      </Link>

      <div className="page-header">
        <ProductLabel skuCode={p.sku_code} category={p.category} locationId={p.location_id} />
        <span className={`badge ${p.status}`}>{p.status.replace("_", " ")}</span>
      </div>

      {error && <div className="error-banner">{error}</div>}

      <div className="card">
        <PriceHero current={p.current_price} proposed={p.final_price} />
        <h3 style={{ marginTop: 18 }}>Expected Impact</h3>
        <div className="stat-grid">
          <div className="stat-tile">
            <div className="label">Expected revenue impact</div>
            <div className="value">
              {p.expected_revenue_impact_per_day >= 0 ? "+" : ""}₹{p.expected_revenue_impact_per_day.toFixed(0)}/day
            </div>
          </div>
          <div className="stat-tile">
            <div className="label">Expected margin impact</div>
            <div className="value">
              {p.expected_margin_impact_per_day >= 0 ? "+" : ""}₹{p.expected_margin_impact_per_day.toFixed(0)}/day
            </div>
          </div>
          <div className="stat-tile">
            <div className="label">Expected demand</div>
            <div className="value">{p.expected_demand_units.toFixed(0)} units</div>
          </div>
          <div className="stat-tile">
            <div className="label">Confidence</div>
            <div className="value">{(p.confidence * 100).toFixed(0)}%</div>
          </div>
        </div>
      </div>

      <div className="card-grid" style={{ marginTop: 16 }}>
        <div className="card">
          <h2>Demand Forecast</h2>
          <p className="section-desc">LightGBM quantile forecast — the range demand is expected to fall in.</p>
          <RangeBar p10={p.forecast_p10} p50={p.forecast_p50} p90={p.forecast_p90} />
        </div>

        <div className="card">
          <h2>Price Elasticity</h2>
          <p className="section-desc">How much demand shifts when price changes — recovered by OLS regression.</p>
          <div style={{ fontSize: "2rem", fontWeight: 700 }}>{p.elasticity_point.toFixed(2)}</div>
          <div className="meta-row" style={{ marginTop: 4 }}>
            <span>CI [{p.elasticity_ci_low.toFixed(2)}, {p.elasticity_ci_high.toFixed(2)}]</span>
            <span>Sensitivity: {confidenceLabel(ciWidth).toUpperCase()}</span>
            {p.elasticity_is_fallback && (
              <span title="Not enough SKU-level history — a category-level pooled estimate was used instead.">
                ⚠ fallback estimate
              </span>
            )}
          </div>
          {curve && (
            <LineChart width={340} height={200} data={curve.points} margin={{ top: 8, right: 10, left: 0, bottom: 4 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey="price" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(v: number) => v.toFixed(1)} fontSize={11} />
              <YAxis fontSize={11} width={44} />
              <Tooltip formatter={(v: number) => v.toFixed(1)} labelFormatter={(v: number) => `price ${v.toFixed(2)}`} />
              <Line type="monotone" dataKey="predicted_quantity" stroke="#3457d5" strokeWidth={2} dot={false} />
              {currentPoint && <ReferenceDot x={currentPoint.price} y={currentPoint.predicted_quantity} r={5} fill="#16794f" stroke="white" />}
            </LineChart>
          )}
        </div>
      </div>

      <div className="card-grid" style={{ marginTop: 16 }}>
        <div className="card">
          <h2>Optimization</h2>
          <p className="section-desc">The optimizer calculates the price first — guardrails constrain it afterward.</p>
          <div className="chain">
            <div className="chain-step">
              <span className="chain-label">Cost</span>
              <span className="chain-value">₹{p.cost.toFixed(2)}</span>
            </div>
            <div className="chain-arrow">↓ Lerner condition: P* = Cost × ε / (1 + ε)</div>
            <div className="chain-step">
              <span className="chain-label">Lerner optimal price</span>
              <span className="chain-value">₹{p.unclipped_lerner_price.toFixed(2)}</span>
            </div>
            <div className="chain-arrow">
              ↓ confidence-sized move ({lernerDelta >= 0 ? "+" : ""}₹{lernerDelta.toFixed(2)})
            </div>
            <div className="chain-step">
              <span className="chain-label">Candidate price</span>
              <span className="chain-value">₹{p.candidate_price.toFixed(2)}</span>
            </div>
            <div className="chain-arrow">
              ↓ guardrail adjustment ({guardrailDelta >= 0 ? "+" : ""}₹{guardrailDelta.toFixed(2)})
            </div>
            <div className="chain-step final">
              <span className="chain-label">Final recommended price</span>
              <span className="chain-value">₹{p.final_price.toFixed(2)}</span>
            </div>
          </div>
        </div>

        <div className="card">
          <h2>Pricing Policy</h2>
          <p className="section-desc">Every proposed price must obey these bounds — never hidden or skipped silently.</p>
          <div className="guardrail-list">
            {guardrails.map((g) => (
              <div key={g.label} className={`guardrail-item ${g.status}`}>
                <span className="status-icon">{statusIcon(g.status)}</span>
                <span className="name">{g.label}</span>
                <span className="detail">{g.detail}</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="explanation-card" style={{ marginTop: 16 }}>
        <h3 style={{ margin: 0, color: "var(--text-muted)" }}>AI EXPLANATION</h3>
        <p style={{ margin: "2px 0 10px", fontWeight: 600 }}>Why this recommendation?</p>
        <p className="rationale">{p.rationale_text}</p>
        <div className="meta-row" style={{ marginBottom: 0 }}>
          <span
            className={`badge ${p.rationale_source === "llm" ? "auto_applied" : "control"}`}
            title={p.rationale_source === "llm" ? "Written by the configured LLM." : "No LLM was configured for this cycle — a rule-based template was used instead. Never claimed as AI-written when it wasn't."}
          >
            {p.rationale_source === "llm" ? "AI-generated" : "Rule-based"}
          </span>
          <span>Confidence: {(p.confidence * 100).toFixed(0)}%</span>
          {p.context_degraded && <span title="Calendar/promo context was stale for this cycle.">⚠ degraded context</span>}
        </div>
        <div className="chip-row">
          <span className="chip">Demand forecast</span>
          <span className="chip">Price elasticity</span>
          <span className="chip">Historical sales</span>
          <span className="chip">Pricing policy</span>
        </div>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="actions">
          <button className="btn danger" disabled={!pending || busy} onClick={() => setModal("reject")}>
            Reject
          </button>
          <button className="btn" disabled={!pending || busy} onClick={() => setModal("override")}>
            Override
          </button>
          <button
            className="btn primary"
            disabled={!pending || busy}
            style={{ marginLeft: "auto" }}
            onClick={() => act(() => api.approveProposal(p.id))}
          >
            Approve ₹{p.final_price.toFixed(2)}
          </button>
        </div>
        {!pending && (
          <p className="footer-note">
            Decided {p.decided_at ? new Date(p.decided_at).toLocaleString() : ""} by {p.decided_by ?? "—"}
            {p.decision_reason ? ` — "${p.decision_reason}"` : ""}
          </p>
        )}
        {!token && pending && <p className="footer-note">Set an operator token in the top bar to act on this recommendation.</p>}
      </div>

      {modal === "reject" && (
        <div className="modal-backdrop" onClick={() => setModal(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Reject recommendation</h3>
            <label className="modal-field">
              Reason (optional)
              <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why are you rejecting this?" />
            </label>
            <div className="modal-actions">
              <button className="btn" onClick={() => setModal(null)}>
                Cancel
              </button>
              <button className="btn danger" disabled={busy} onClick={() => act(() => api.rejectProposal(p.id, reason || undefined))}>
                Submit Reject
              </button>
            </div>
          </div>
        </div>
      )}

      {modal === "override" && (
        <div className="modal-backdrop" onClick={() => setModal(null)}>
          <div className="modal" onClick={(e) => e.stopPropagation()}>
            <h3>Override Price</h3>
            <label className="modal-field">
              ₹ price
              <input type="number" step="0.01" value={overridePrice} onChange={(e) => setOverridePrice(e.target.value)} />
            </label>
            <label className="modal-field">
              Reason
              <textarea rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why override the recommended price?" />
            </label>
            <div className="modal-actions">
              <button className="btn" onClick={() => setModal(null)}>
                Cancel
              </button>
              <button
                className="btn primary"
                disabled={busy || !overridePrice}
                onClick={() => act(() => api.overrideProposal(p.id, parseFloat(overridePrice), reason || undefined))}
              >
                Submit Override
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
