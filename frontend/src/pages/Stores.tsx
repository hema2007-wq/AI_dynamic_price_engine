import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, LocationOut } from "../api";

export function Stores() {
  const navigate = useNavigate();
  const [locations, setLocations] = useState<LocationOut[]>([]);
  const [search, setSearch] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .listLocations()
      .then(setLocations)
      .catch((e) => setError(e instanceof Error ? e.message : "failed to load stores"));
  }, []);

  const filtered = locations.filter((l) => search === "" || String(l.id).includes(search));

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Stores</h1>
          <p>Every Rossmann store (real location data) in the catalog, and how many SKUs each carries.</p>
        </div>
      </div>
      {error && <div className="error-banner">{error}</div>}
      <div className="toolbar">
        <input type="text" placeholder="Search store #…" value={search} onChange={(e) => setSearch(e.target.value)} style={{ width: 160 }} />
        <span className="badge real">real data</span>
        <span style={{ fontSize: "0.78rem", color: "var(--text-muted)" }}>{filtered.length} stores</span>
      </div>
      <div className="card">
        <table>
          <thead>
            <tr>
              <th>Store</th>
              <th>Type</th>
              <th>Assortment</th>
              <th>SKUs</th>
              <th>Control group</th>
              <th>Competitor distance</th>
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, 300).map((l) => (
              <tr key={l.id} className="clickable" onClick={() => navigate(`/stores/${l.id}`)}>
                <td>Store #{l.id}</td>
                <td>{l.store_type}</td>
                <td>{l.assortment}</td>
                <td>{l.sku_count}</td>
                <td>{l.control_group_sku_count}</td>
                <td>{l.competition_distance !== null ? `${l.competition_distance.toFixed(0)}m` : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {filtered.length > 300 && <p className="footer-note">showing first 300 of {filtered.length} — search by store #</p>}
      </div>
    </>
  );
}
