import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api, LocationOut, PriceGridItem } from "../api";
import { ProductLabel } from "../components/ui/ProductLabel";

export function StoreDetail() {
  const { locationId } = useParams<{ locationId: string }>();
  const id = Number(locationId);
  const navigate = useNavigate();
  const [location, setLocation] = useState<LocationOut | null>(null);
  const [skus, setSkus] = useState<PriceGridItem[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    api
      .listLocations()
      .then((rows) => setLocation(rows.find((l) => l.id === id) ?? null))
      .catch((e) => setError(e instanceof Error ? e.message : "failed to load store"));
    api.listPrices().then((rows) => setSkus(rows.filter((r) => r.location_id === id)));
  }, [id]);

  return (
    <>
      <Link className="back-link" to="/stores">
        ← Stores
      </Link>
      <div className="page-header">
        <div>
          <h1>Store #{id}</h1>
          {location && (
            <p>
              Type {location.store_type} · Assortment {location.assortment} · {location.sku_count} SKUs (
              {location.control_group_sku_count} in control group)
            </p>
          )}
        </div>
        <span className="badge real">real Rossmann store</span>
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="card">
        <h2>Catalog</h2>
        {skus.length === 0 ? (
          <div className="empty-state">Loading…</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Product</th>
                <th>Base price</th>
                <th>Current price</th>
                <th>Last changed</th>
              </tr>
            </thead>
            <tbody>
              {skus.map((s) => (
                <tr key={s.sku_id} className="clickable" onClick={() => navigate(`/products/${s.sku_id}`)}>
                  <td>
                    <ProductLabel skuCode={s.sku_code} category={s.category} locationId={s.location_id} isControlGroup={s.is_control_group} compact />
                  </td>
                  <td>₹{s.base_price.toFixed(2)}</td>
                  <td className="price-move">₹{s.current_price.toFixed(2)}</td>
                  <td>{s.last_price_change_date ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
