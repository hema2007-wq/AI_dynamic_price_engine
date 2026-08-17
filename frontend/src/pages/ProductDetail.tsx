import { useEffect, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceDot, Tooltip, XAxis, YAxis } from "recharts";
import { Link, useParams } from "react-router-dom";
import { api, DemandCurveOut, ElasticityOut, ForecastOut, PriceGridItem, Proposal } from "../api";
import { ProductLabel } from "../components/ui/ProductLabel";

export function ProductDetail() {
  const { skuId } = useParams<{ skuId: string }>();
  const id = Number(skuId);
  const [item, setItem] = useState<PriceGridItem | null>(null);
  const [curve, setCurve] = useState<DemandCurveOut | null>(null);
  const [forecast, setForecast] = useState<ForecastOut | null>(null);
  const [elasticity, setElasticity] = useState<ElasticityOut | null>(null);
  const [history, setHistory] = useState<Proposal[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!id) return;
    setError(null);
    api
      .listPrices()
      .then((rows) => setItem(rows.find((r) => r.sku_id === id) ?? null));
    Promise.all([api.getDemandCurve(id), api.getForecast(id), api.getElasticity(id)])
      .then(([c, f, e]) => {
        setCurve(c);
        setForecast(f);
        setElasticity(e);
      })
      .catch((e) => setError(e instanceof Error ? e.message : "no pricing history yet for this SKU"));
    api.listProposals({ skuId: id, limit: 10 }).then(setHistory);
  }, [id]);

  const currentPoint = curve && forecast ? { price: curve.current_price, predicted_quantity: forecast.p50 } : null;

  return (
    <>
      <Link className="back-link" to="/products">
        ← Products
      </Link>
      {item && (
        <div className="page-header">
          <ProductLabel skuCode={item.sku_code} category={item.category} locationId={item.location_id} isControlGroup={item.is_control_group} />
        </div>
      )}

      <div className="card">
        <h2>Current price</h2>
        {item ? (
          <div className="stat-grid">
            <div className="stat-tile">
              <div className="label">Base price</div>
              <div className="value">₹{item.base_price.toFixed(2)}</div>
            </div>
            <div className="stat-tile">
              <div className="label">Current price</div>
              <div className="value">₹{item.current_price.toFixed(2)}</div>
            </div>
            <div className="stat-tile">
              <div className="label">Last changed</div>
              <div className="value" style={{ fontSize: "1rem" }}>
                {item.last_price_change_date ?? "never"}
              </div>
            </div>
          </div>
        ) : (
          <div className="empty-state">Loading…</div>
        )}
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Demand curve</h2>
        <p className="section-desc">
          How predicted demand changes across a range of prices, from the same forecast + elasticity model the
          pricing engine uses.
        </p>
        {error && <div className="error-banner">{error}</div>}
        {curve && forecast && elasticity && (
          <>
            <LineChart width={620} height={260} data={curve.points} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
              <XAxis dataKey="price" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(v: number) => v.toFixed(2)} fontSize={12} />
              <YAxis fontSize={12} width={54} />
              <Tooltip formatter={(v: number) => v.toFixed(1)} labelFormatter={(v: number) => `price ${v.toFixed(2)}`} />
              <Line type="monotone" dataKey="predicted_quantity" stroke="#3457d5" strokeWidth={2} dot={false} />
              {currentPoint && <ReferenceDot x={currentPoint.price} y={currentPoint.predicted_quantity} r={5} fill="#16794f" stroke="white" />}
            </LineChart>
            <div className="meta-row">
              <span>
                elasticity: {elasticity.point_estimate.toFixed(2)} [{elasticity.ci_low.toFixed(2)}, {elasticity.ci_high.toFixed(2)}]
                {elasticity.is_fallback ? ` (fallback: ${elasticity.fallback_level})` : ""}
              </span>
              <span>
                forecast p50 (horizon {forecast.horizon_days}d): {forecast.p50.toFixed(1)}
              </span>
              <span>WAPE: {forecast.wape !== null ? forecast.wape.toFixed(3) : "n/a"}</span>
            </div>
          </>
        )}
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Recent recommendations</h2>
        {history.length === 0 ? (
          <div className="empty-state">No pricing cycles have touched this SKU yet.</div>
        ) : (
          <table>
            <thead>
              <tr>
                <th>Cycle</th>
                <th>Current → Final</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {history.map((p) => (
                <tr key={p.id}>
                  <td>{p.cycle_date}</td>
                  <td>
                    ₹{p.current_price.toFixed(2)} → ₹{p.final_price.toFixed(2)}
                  </td>
                  <td>
                    <span className={`badge ${p.status}`}>{p.status.replace("_", " ")}</span>
                  </td>
                  <td>
                    <Link className="btn" to={`/recommendations/${p.id}`}>
                      Open
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
