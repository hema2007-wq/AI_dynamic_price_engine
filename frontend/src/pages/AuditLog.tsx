import { useEffect, useState } from "react";
import { api, AuditLogEntryOut } from "../api";

const EVENT_TYPES = [
  "cycle_started",
  "control_group_skipped",
  "cycle_failed_closed_data_quality",
  "cycle_failed_closed_no_context",
  "cycle_failed_closed_insufficient_data",
  "context_agent_degraded",
  "proposal_created",
  "published",
  "rejected",
  "override_reason",
  "rollback",
  "guardrail_config_updated",
];

// Spec section 13: an immutable, append-only record of every pricing
// decision. Reads straight from GET /audit-log (backend/app/api.py),
// which is written to by every write path in the system (orchestrator,
// mcp_tools, and the approve/reject/override endpoints) -- nothing here
// is a client-side reconstruction.
export function AuditLog() {
  const [entries, setEntries] = useState<AuditLogEntryOut[]>([]);
  const [eventType, setEventType] = useState("");
  const [skuId, setSkuId] = useState("");
  const [cycleDate, setCycleDate] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    try {
      const data = await api.listAuditLog({
        eventType: eventType || undefined,
        skuId: skuId ? Number(skuId) : undefined,
        cycleDate: cycleDate || undefined,
        limit: 300,
      });
      setEntries(data);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load the audit log");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    load();
    const interval = setInterval(load, 15000);
    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [eventType, skuId, cycleDate]);

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Audit Log</h1>
          <p>Every pricing decision, immutable and append-only — no update or delete path exists for these records.</p>
        </div>
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="toolbar">
        <select value={eventType} onChange={(e) => setEventType(e.target.value)}>
          <option value="">All event types</option>
          {EVENT_TYPES.map((t) => (
            <option key={t} value={t}>
              {t}
            </option>
          ))}
        </select>
        <input type="text" placeholder="SKU id…" value={skuId} onChange={(e) => setSkuId(e.target.value)} style={{ width: 90 }} />
        <input type="date" value={cycleDate} onChange={(e) => setCycleDate(e.target.value)} />
      </div>

      <div className="card">
        {loading ? (
          <div className="empty-state">Loading…</div>
        ) : entries.length === 0 ? (
          <div className="empty-state">No matching entries.</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Cycle</th>
                <th>SKU</th>
                <th>Event</th>
                <th>Detail</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((e) => (
                <tr key={e.id}>
                  <td style={{ whiteSpace: "nowrap" }}>{new Date(e.created_at).toLocaleString()}</td>
                  <td>{e.cycle_date ?? "—"}</td>
                  <td>{e.sku_id ?? "—"}</td>
                  <td>
                    <span className="badge control">{e.event_type}</span>
                  </td>
                  <td style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>{e.detail}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
