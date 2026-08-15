import { useEffect, useState } from "react";
import { api, GuardrailConfig } from "../api";

// FR-20: view/edit the active guardrail configuration. A saved change is
// honored by the very next Pricing Cycle (guardrails.py reads this row
// live from the DB, no backend redeploy) -- there's nothing to "publish"
// beyond the Save call itself.
export function GuardrailConfigPanel() {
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
    if (key === "rounding_endings") {
      setDraft({ ...draft, rounding_endings: value });
    } else if (key === "min_interval_days") {
      setDraft({ ...draft, min_interval_days: parseInt(value, 10) || 0 });
    } else {
      setDraft({ ...draft, [key]: parseFloat(value) || 0 });
    }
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
        <h2>Guardrail configuration</h2>
        {error ? <div className="error-banner">{error}</div> : <div className="empty-state">Loading…</div>}
      </div>
    );
  }

  return (
    <div className="card">
      <h2>Guardrail configuration</h2>
      {error && <div className="error-banner">{error}</div>}
      <div className="config-form">
        <label>
          Floor (× base price)
          <input type="number" step="0.01" value={draft.floor_pct} onChange={(e) => field("floor_pct", e.target.value)} />
        </label>
        <label>
          Ceiling (× base price)
          <input type="number" step="0.01" value={draft.ceiling_pct} onChange={(e) => field("ceiling_pct", e.target.value)} />
        </label>
        <label>
          Max change per cycle
          <input type="number" step="0.01" value={draft.max_change_pct} onChange={(e) => field("max_change_pct", e.target.value)} />
        </label>
        <label>
          Min interval (days)
          <input type="number" step="1" value={draft.min_interval_days} onChange={(e) => field("min_interval_days", e.target.value)} />
        </label>
        <label>
          Rounding endings
          <input type="text" value={draft.rounding_endings} onChange={(e) => field("rounding_endings", e.target.value)} />
        </label>
        <label>
          Auto-apply max impact
          <input
            type="number"
            step="0.001"
            value={draft.auto_apply_max_impact_pct}
            onChange={(e) => field("auto_apply_max_impact_pct", e.target.value)}
          />
        </label>
        <label>
          Auto-apply max confidence width
          <input
            type="number"
            step="0.01"
            value={draft.auto_apply_max_confidence_width}
            onChange={(e) => field("auto_apply_max_confidence_width", e.target.value)}
          />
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
