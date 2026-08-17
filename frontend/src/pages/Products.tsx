import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, PriceGridItem } from "../api";
import { ProductLabel } from "../components/ui/ProductLabel";

const PAGE_SIZE = 50;

// Product catalog view. There's no separate "product" concept in the
// data model beyond a SKU (each SKU belongs to exactly one store's
// catalog -- backend/app/models.py's SKU.location_id), so this reuses
// GET /prices (the same endpoint the old price grid used) with a
// category filter and the honest ProductLabel everywhere.
export function Products() {
  const navigate = useNavigate();
  const [rows, setRows] = useState<PriceGridItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [page, setPage] = useState(0);

  useEffect(() => {
    api
      .listPrices()
      .then(setRows)
      .catch((e) => setError(e instanceof Error ? e.message : "failed to load products"));
  }, []);

  const categories = Array.from(new Set(rows.map((r) => r.category))).sort();
  const filtered = rows.filter(
    (r) =>
      (search === "" || r.sku_code.toLowerCase().includes(search.toLowerCase())) &&
      (category === "" || r.category === category),
  );

  useEffect(() => setPage(0), [search, category]);
  const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
  const clampedPage = Math.min(page, pageCount - 1);
  const pageRows = filtered.slice(clampedPage * PAGE_SIZE, (clampedPage + 1) * PAGE_SIZE);

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Products</h1>
          <p>Every SKU across every store's catalog.</p>
        </div>
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="toolbar">
        <input type="text" placeholder="Search SKU code…" value={search} onChange={(e) => setSearch(e.target.value)} />
        <select value={category} onChange={(e) => setCategory(e.target.value)}>
          <option value="">All categories</option>
          {categories.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
        <span style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>{filtered.length} products</span>
      </div>

      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Product</th>
              <th>Store</th>
              <th>Base price</th>
              <th>Current price</th>
              <th>Last changed</th>
            </tr>
          </thead>
          <tbody>
            {pageRows.map((row) => (
              <tr key={row.sku_id} className="clickable" onClick={() => navigate(`/products/${row.sku_id}`)}>
                <td>
                  <ProductLabel skuCode={row.sku_code} category={row.category} locationId={row.location_id} isControlGroup={row.is_control_group} compact />
                </td>
                <td>#{row.location_id}</td>
                <td>₹{row.base_price.toFixed(2)}</td>
                <td className="price-move">₹{row.current_price.toFixed(2)}</td>
                <td>{row.last_price_change_date ?? "—"}</td>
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
      </div>
    </>
  );
}
