import { useEffect, useState } from "react";
import "./styles.css";
import { api, getOperatorToken, PriceGridItem, setOperatorToken } from "./api";
import { StreamEvent, useEvents } from "./useEvents";
import { PriceGrid } from "./components/PriceGrid";
import { ApprovalQueue } from "./components/ApprovalQueue";
import { SkuDrilldown } from "./components/SkuDrilldown";
import { GuardrailConfigPanel } from "./components/GuardrailConfigPanel";
import { OutcomeView } from "./components/OutcomeView";
import { ReplayBar } from "./components/ReplayBar";

type Tab = "prices" | "queue" | "drilldown" | "outcome";

const TABS: { id: Tab; label: string }[] = [
  { id: "prices", label: "Price grid" },
  { id: "queue", label: "Approval queue" },
  { id: "drilldown", label: "SKU & guardrails" },
  { id: "outcome", label: "Outcome" },
];

export default function App() {
  const [tab, setTab] = useState<Tab>("prices");
  const [lastEvent, setLastEvent] = useState<StreamEvent | null>(null);
  const [token, setToken] = useState(getOperatorToken());
  const [skus, setSkus] = useState<PriceGridItem[]>([]);
  const [selectedSku, setSelectedSku] = useState<number | null>(null);

  const { connected } = useEvents((event) => setLastEvent(event));

  useEffect(() => {
    api
      .listPrices()
      .then(setSkus)
      .catch(() => undefined);
  }, [tab]);

  useEffect(() => {
    if (lastEvent?.type !== "replay_tick") return;
    api
      .listPrices()
      .then(setSkus)
      .catch(() => undefined);
  }, [lastEvent]);

  function saveToken(value: string) {
    setToken(value);
    setOperatorToken(value);
  }

  return (
    <div className="app-shell">
      <div className="top-bar">
        <div className="brand">
          <h1>CDC Dynamic Pricing Console</h1>
          <span>Category-manager operator view · replayed Rossmann + synthetic SKU layer</span>
        </div>
        <div style={{ display: "flex", gap: 12, alignItems: "center" }}>
          <span className="conn-pill">
            <span className={`conn-dot ${connected ? "live" : ""}`} />
            {connected ? "live stream connected" : "reconnecting…"}
          </span>
          <div className="token-input">
            <input
              type="password"
              placeholder="operator token"
              value={token}
              onChange={(e) => saveToken(e.target.value)}
            />
          </div>
        </div>
      </div>

      <ReplayBar onTick={() => api.listPrices().then(setSkus)} />

      <nav className="tabs" style={{ marginTop: 16 }}>
        {TABS.map((t) => (
          <button key={t.id} className={tab === t.id ? "active" : ""} onClick={() => setTab(t.id)}>
            {t.label}
          </button>
        ))}
      </nav>

      {tab === "prices" && <PriceGrid lastEvent={lastEvent} onSelectSku={(id) => { setSelectedSku(id); setTab("drilldown"); }} />}
      {tab === "queue" && <ApprovalQueue lastEvent={lastEvent} />}
      {tab === "drilldown" && (
        <>
          <SkuDrilldown skus={skus} selectedSkuId={selectedSku} onSelect={setSelectedSku} />
          <GuardrailConfigPanel />
        </>
      )}
      {tab === "outcome" && <OutcomeView />}

      <p className="footer-note">
        Backend: {import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000"}. All figures are backed by live
        endpoints — nothing on this page is hardcoded.
      </p>
    </div>
  );
}
