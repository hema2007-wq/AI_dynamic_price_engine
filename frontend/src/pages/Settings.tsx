import { useEffect, useState } from "react";
import { api, GuardrailConfig } from "../api";
import { useApp } from "../AppContext";

const DATA_SOURCES: { name: string; badge: "real" | "synthetic" | "derived"; desc: string }[] = [
  { name: "Rossmann Store Sales", badge: "real", desc: "Real historical store-level sales, from the public Rossmann Kaggle dataset." },
  { name: "SKU Catalog", badge: "synthetic", desc: "Synthetic product catalog generated per store (backend/app/synthesize.py) — no real product identities exist." },
  { name: "SKU Prices", badge: "synthetic", desc: "Synthetic base prices, category-typical, generated at catalog creation." },
  { name: "SKU Costs", badge: "synthetic", desc: "Synthetic costs, drawn to give a realistic category-typical gross margin." },
  { name: "SKU Demand Allocation", badge: "synthetic", desc: "Each store's real daily Sales, split across its synthetic SKU catalog by category demand-share + noise." },
  { name: "Price Variation", badge: "synthetic", desc: "Independently-drawn per-SKU price movements over time — what lets elasticity be estimated at all." },
  { name: "Forecasts, Elasticity, Recommendations", badge: "derived", desc: "Computed from the above by the pricing pipeline (LightGBM, OLS, the Lerner optimizer) — not stored inputs." },
  { name: "Outcome Metrics", badge: "derived", desc: "A modeled backtest against replayed data, not a live A/B result — see the Analytics page." },
];

function GuardrailPanel() {
  const [config, setConfig] = useState<GuardrailConfig | null>(null);
  const [draft, setDraft] = useState<GuardrailConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [saving, setSaving] = useState(false);

  async function load() {
    try {
      const data = await api.getGuardrailConfig();
      setConfig(data);
      setDraft(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load guardrail config");
    }
  }

  useEffect(() => {
    load();
  }, []);

  function field(key: keyof GuardrailConfig, value: string) {
    if (!draft) return;
    setSaved(false);
    if (key === "rounding_endings") setDraft({ ...draft, rounding_endings: value });
    else if (key === "min_interval_days") setDraft({ ...draft, min_interval_days: parseInt(value, 10) || 0 });
    else setDraft({ ...draft, [key]: parseFloat(value) || 0 });
  }

  async function save() {
    if (!draft) return;
    setSaving(true);
    setError(null);
    try {
      const updated = await api.updateGuardrailConfig(draft);
      setConfig(updated);
      setDraft(updated);
      setSaved(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : "save failed (is the operator token set?)");
    } finally {
      setSaving(false);
    }
  }

  if (!config || !draft) {
    return (
      <div className="card">
        <h2>Guardrails</h2>
        {error ? <div className="error-banner">{error}</div> : <div className="empty-state">Loading…</div>}
      </div>
    );
  }

  return (
    <div className="card">
      <h2>Pricing policy (guardrails)</h2>
      <p className="section-desc">
        Hard limits every proposed price must obey. A saved change is honored by the very next Pricing Cycle — no
        redeploy needed.
      </p>
      {error && <div className="error-banner">{error}</div>}
      <div className="config-form">
        <label>
          Floor (× base price)
          <input type="number" step="0.01" value={draft.floor_pct} onChange={(e) => field("floor_pct", e.target.value)} />
          <small>Lowest allowed price, e.g. 0.7 = can't drop below 70% of base price.</small>
        </label>
        <label>
          Ceiling (× base price)
          <input type="number" step="0.01" value={draft.ceiling_pct} onChange={(e) => field("ceiling_pct", e.target.value)} />
          <small>Highest allowed price, e.g. 1.3 = up to 130% of base price.</small>
        </label>
        <label>
          Max change per cycle
          <input type="number" step="0.01" value={draft.max_change_pct} onChange={(e) => field("max_change_pct", e.target.value)} />
          <small>Biggest single price move allowed at once, e.g. 0.1 = 10%.</small>
        </label>
        <label>
          Min interval (days)
          <input type="number" step="1" value={draft.min_interval_days} onChange={(e) => field("min_interval_days", e.target.value)} />
          <small>Minimum days before the same product can be repriced again.</small>
        </label>
        <label>
          Rounding endings
          <input type="text" value={draft.rounding_endings} onChange={(e) => field("rounding_endings", e.target.value)} />
          <small>Every published price ends in one of these, e.g. .99, .95.</small>
        </label>
        <label>
          Auto-apply max impact
          <input type="number" step="0.001" value={draft.auto_apply_max_impact_pct} onChange={(e) => field("auto_apply_max_impact_pct", e.target.value)} />
          <small>Below this revenue-impact size, a confident proposal publishes automatically.</small>
        </label>
        <label>
          Auto-apply max confidence width
          <input
            type="number"
            step="0.01"
            value={draft.auto_apply_max_confidence_width}
            onChange={(e) => field("auto_apply_max_confidence_width", e.target.value)}
          />
          <small>Elasticity's confidence range must be narrower than this for auto-apply.</small>
        </label>
      </div>
      <div className="toolbar" style={{ marginTop: 14, marginBottom: 0 }}>
        <button className="btn primary" onClick={save} disabled={saving}>
          {saving ? "Saving…" : "Save"}
        </button>
        {saved && <span style={{ color: "var(--green)", fontSize: "0.82rem" }}>Saved — active on the next cycle.</span>}
      </div>
    </div>
  );
}

function DataSourcesPanel() {
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h2>Data Sources</h2>
      <p className="section-desc">
        This system is built on real Rossmann store-day data plus a disclosed synthetic SKU/pricing layer on top.
        Synthetic data is never presented as real.
      </p>
      {DATA_SOURCES.map((d) => (
        <div className="datasource-row" key={d.name}>
          <div>
            <div className="name">{d.name}</div>
            <div className="desc">{d.desc}</div>
          </div>
          <span className={`badge ${d.badge}`}>{d.badge}</span>
        </div>
      ))}
    </div>
  );
}

function AdminPanel() {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { token } = useApp();

  async function reassign() {
    setBusy(true);
    setError(null);
    try {
      const res = await api.assignControlGroup();
      setResult(`Reassigned ${res.count} SKUs to the control group.`);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed — is the operator token set?");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h2>Admin</h2>
      <p className="section-desc">
        Reassigns which SKUs are held out as the control group (never repriced). Existing proposal history is
        unaffected.
      </p>
      {error && <div className="error-banner">{error}</div>}
      {result && <p className="footer-note">{result}</p>}
      <button className="btn" disabled={busy || !token} onClick={reassign}>
        Reassign control group
      </button>
    </div>
  );
}

export function Settings() {
  return (
    <>
      <div className="page-header">
        <div>
          <h1>Settings</h1>
          <p>Pricing policy, data source transparency, and admin actions.</p>
        </div>
      </div>
      <GuardrailPanel />
      <DataSourcesPanel />
      <AdminPanel />
    </>
  );
}
