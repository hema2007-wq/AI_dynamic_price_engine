import { useEffect, useState } from "react";
import { api, PriceGridItem } from "../api";
import { StreamEvent } from "../useEvents";

interface Props {
  lastEvent: StreamEvent | null;
  onSelectSku?: (skuId: number) => void;
}

const PAGE_SIZE = 50;

// FR-18: live-updating price grid with a visible "just changed" indicator.
// Paginated client-side -- at full-catalog scale (thousands of SKUs
// across 1,000+ locations) an unpaginated table would render every row
// at once and make the tab sluggish.
export function PriceGrid({ lastEvent, onSelectSku }: Props) {
  const [rows, setRows] = useState<PriceGridItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [flashIds, setFlashIds] = useState<Set<number>>(new Set());
  const [filter, setFilter] = useState("");
  const [locationFilter, setLocationFilter] = useState("");
  const [page, setPage] = useState(0);

  async function load() {
    try {
      const data = await api.listPrices();
      setRows(data);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "failed to load prices");
    }
  }

  useEffect(() => {
    load();
    const interval = setInterval(load, 15000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    if (!lastEvent) return;
    if (lastEvent.type === "cycle_result" && lastEvent.status === "auto_applied" && lastEvent.sku_id != null) {
      load();
      const id = lastEvent.sku_id;
      setFlashIds((prev) => new Set(prev).add(id));
      setTimeout(() => {
        setFlashIds((prev) => {
          const next = new Set(prev);
          next.delete(id);
          return next;
        });
      }, 1800);
    }
    if (lastEvent.type === "proposal_decided") {
      load();
    }
  }, [lastEvent]);

  const visible = rows.filter(
    (r) =>
      (filter === "" ||
        r.sku_code.toLowerCase().includes(filter.toLowerCase()) ||
        r.category.toLowerCase().includes(filter.toLowerCase())) &&
      (locationFilter === "" || String(r.location_id) === locationFilter),
  );

  useEffect(() => {
    setPage(0);
  }, [filter, locationFilter]);

  const pageCount = Math.max(1, Math.ceil(visible.length / PAGE_SIZE));
  const clampedPage = Math.min(page, pageCount - 1);
  const pageRows = visible.slice(clampedPage * PAGE_SIZE, (clampedPage + 1) * PAGE_SIZE);

  return (
    <div className="card">
      <h2>Live price grid</h2>
      {error && <div className="error-banner">{error}</div>}
      <div className="toolbar">
        <input
          type="text"
          placeholder="Filter by SKU or category…"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
        <input
          type="text"
          placeholder="Location id…"
          value={locationFilter}
          onChange={(e) => setLocationFilter(e.target.value)}
          style={{ width: 110 }}
        />
        <span style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>
          {visible.length} SKUs{rows.length > PAGE_SIZE ? ` (of ${rows.length} total)` : ""}
        </span>
      </div>
      {visible.length === 0 ? (
        <div className="empty-state">No SKUs match — ingest/synthesize data, or clear filters.</div>
      ) : (
        <>
          <table>
            <thead>
              <tr>
                <th>SKU</th>
                <th>Location</th>
                <th>Category</th>
                <th>Base price</th>
                <th>Current price</th>
                <th>Last changed</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {pageRows.map((row) => (
                <tr key={row.sku_id} className={flashIds.has(row.sku_id) ? "flash" : ""}>
                  <td>{row.sku_code}</td>
                  <td>{row.location_id}</td>
                  <td>{row.category}</td>
                  <td>{row.base_price.toFixed(2)}</td>
                  <td className="price-move">{row.current_price.toFixed(2)}</td>
                  <td>
                    {row.is_control_group ? (
                      <span className="badge control">control group</span>
                    ) : (
                      row.last_price_change_date ?? "—"
                    )}
                  </td>
                  <td>
                    {onSelectSku && (
                      <button className="btn" onClick={() => onSelectSku(row.sku_id)}>
                        Drill in
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {pageCount > 1 && (
            <div className="toolbar" style={{ marginTop: 12, marginBottom: 0 }}>
              <button className="btn" disabled={clampedPage === 0} onClick={() => setPage(clampedPage - 1)}>
                ← Prev
              </button>
              <span style={{ fontSize: "0.8rem", color: "var(--text-muted)" }}>
                page {clampedPage + 1} / {pageCount}
              </span>
              <button className="btn" disabled={clampedPage >= pageCount - 1} onClick={() => setPage(clampedPage + 1)}>
                Next →
              </button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
