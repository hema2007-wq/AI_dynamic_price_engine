import { useEffect, useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceDot, Tooltip, XAxis, YAxis } from "recharts";
import { api, DemandCurveOut, ElasticityOut, ForecastOut, PriceGridItem } from "../api";

interface Props {
  skus: PriceGridItem[];
  selectedSkuId: number | null;
  onSelect: (skuId: number) => void;
}

// FR-20: per-SKU demand curve drill-down. The curve is fetched from the
// same forecast/elasticity inputs the Price Optimiser uses (see
// GET /skus/{id}/demand-curve's docstring in api.py) so it's guaranteed
// consistent with whatever Proposal is showing for this SKU elsewhere.
export function SkuDrilldown({ skus, selectedSkuId, onSelect }: Props) {
  const [curve, setCurve] = useState<DemandCurveOut | null>(null);
  const [forecast, setForecast] = useState<ForecastOut | null>(null);
  const [elasticity, setElasticity] = useState<ElasticityOut | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [skuFilter, setSkuFilter] = useState("");

  useEffect(() => {
    if (selectedSkuId === null) return;
    setLoading(true);
    setError(null);
    Promise.all([
      api.getDemandCurve(selectedSkuId),
      api.getForecast(selectedSkuId),
      api.getElasticity(selectedSkuId),
    ])
      .then(([c, f, e]) => {
        setCurve(c);
        setForecast(f);
        setElasticity(e);
      })
      .catch((err) => setError(err instanceof Error ? err.message : "failed to load SKU detail"))
      .finally(() => setLoading(false));
  }, [selectedSkuId]);

  const currentPoint =
    curve && forecast
      ? { price: curve.current_price, predicted_quantity: forecast.p50 }
      : null;

  // At full-catalog scale (thousands of SKUs) rendering every list item is
  // sluggish -- filter first, then cap what actually hits the DOM.
  const LIST_CAP = 200;
  const filteredSkus = skus.filter(
    (s) => skuFilter === "" || s.sku_code.toLowerCase().includes(skuFilter.toLowerCase()) || s.category.toLowerCase().includes(skuFilter.toLowerCase()),
  );
  const shownSkus = filteredSkus.slice(0, LIST_CAP);

  return (
    <div className="card">
      <h2>SKU demand curve</h2>
      <div className="two-col">
        <div>
          <input
            type="text"
            placeholder="Search SKU or category…"
            value={skuFilter}
            onChange={(e) => setSkuFilter(e.target.value)}
            style={{ width: "100%", marginBottom: 8 }}
          />
          {filteredSkus.length > LIST_CAP && (
            <div style={{ fontSize: "0.72rem", color: "var(--text-muted)", marginBottom: 6 }}>
              showing first {LIST_CAP} of {filteredSkus.length} matches — refine search
            </div>
          )}
          <div className="sku-list">
          {shownSkus.map((s) => (
            <button
              key={s.sku_id}
              className={s.sku_id === selectedSkuId ? "active" : ""}
              onClick={() => onSelect(s.sku_id)}
            >
              {s.sku_code} · {s.category}
              {s.is_control_group ? " (control)" : ""}
            </button>
          ))}
          </div>
        </div>
        <div>
          {error && <div className="error-banner">{error}</div>}
          {loading && <div className="empty-state">Loading…</div>}
          {!loading && selectedSkuId === null && (
            <div className="empty-state">Pick a SKU on the left to see its demand curve.</div>
          )}
          {!loading && curve && forecast && elasticity && (
            <>
              <LineChart width={640} height={280} data={curve.points} margin={{ top: 8, right: 16, left: 0, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="var(--border)" />
                <XAxis
                  dataKey="price"
                  type="number"
                  domain={["dataMin", "dataMax"]}
                  tickFormatter={(v: number) => v.toFixed(2)}
                  fontSize={12}
                />
                <YAxis fontSize={12} width={54} />
                <Tooltip formatter={(v: number) => v.toFixed(1)} labelFormatter={(v: number) => `price ${v.toFixed(2)}`} />
                <Line type="monotone" dataKey="predicted_quantity" stroke="#3457d5" strokeWidth={2} dot={false} />
                {currentPoint && (
                  <ReferenceDot
                    x={currentPoint.price}
                    y={currentPoint.predicted_quantity}
                    r={5}
                    fill="#16794f"
                    stroke="white"
                  />
                )}
              </LineChart>
              <div className="meta-row">
                <span>current price: {curve.current_price.toFixed(2)}</span>
                <span>
                  elasticity: {elasticity.point_estimate.toFixed(2)} [{elasticity.ci_low.toFixed(2)}, {elasticity.ci_high.toFixed(2)}]
                  {elasticity.is_fallback ? ` (fallback: ${elasticity.fallback_level})` : ""}
                </span>
                <span>forecast p50 (horizon {forecast.horizon_days}d): {forecast.p50.toFixed(1)}</span>
                <span>WAPE: {forecast.wape !== null ? forecast.wape.toFixed(3) : "n/a"}</span>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
