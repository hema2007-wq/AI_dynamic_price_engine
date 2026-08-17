import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, ReplayStatus } from "../api";
import { useApp } from "../AppContext";

const SPEEDS: { label: string; seconds: number }[] = [
  { label: "1x", seconds: 1.0 },
  { label: "5x", seconds: 0.2 },
  { label: "10x", seconds: 0.1 },
];

// Spec section 9's replay controls, as a dedicated page: Play/Pause plus
// speed presets, driving the real ReplayEngine (backend/app/replay.py) --
// each simulated day it emits triggers real Pricing Cycles, streamed back
// over the WebSocket the whole app already shares (AppContext).
// How often the feed actually re-renders, regardless of how fast events
// arrive. `subscribeRaw` delivers every single event (this page wants
// per-SKU granularity, unlike the rest of the app -- see AppContext.tsx),
// but rendering a new list on every one of those during a fast replay
// burst would still make this page janky on its own; batching writes and
// flushing to state on a fixed interval keeps it smooth either way.
const FEED_FLUSH_MS = 300;

export function Replay() {
  const { token, subscribeRaw } = useApp();
  const [status, setStatus] = useState<ReplayStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [feed, setFeed] = useState<string[]>([]);
  const feedRef = useRef<string[]>([]);
  const dirtyRef = useRef(false);

  async function refresh() {
    try {
      setStatus(await api.getReplayStatus());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "replay status unavailable");
    }
  }

  useEffect(() => {
    refresh();
    const interval = setInterval(refresh, 4000);
    return () => clearInterval(interval);
  }, []);

  useEffect(() => {
    const unsubscribe = subscribeRaw((event) => {
      let line: string | null = null;
      if (event.type === "replay_tick") {
        line = `${event.date} — day complete, ${event.sku_count} SKUs processed`;
      } else if (event.type === "cycle_result") {
        line = `${event.date} — SKU ${event.sku_id}: ${event.status}${event.final_price ? ` @ ₹${event.final_price.toFixed(2)}` : ""}`;
      }
      if (line) {
        feedRef.current = [line, ...feedRef.current].slice(0, 40);
        dirtyRef.current = true;
      }
    });
    const flush = setInterval(() => {
      if (dirtyRef.current) {
        dirtyRef.current = false;
        setFeed(feedRef.current);
      }
    }, FEED_FLUSH_MS);
    return () => {
      unsubscribe();
      clearInterval(flush);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function run(fn: () => Promise<ReplayStatus>) {
    try {
      setStatus(await fn());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "action requires an operator token");
    }
  }

  const activeSpeedLabel = SPEEDS.find((s) => Math.abs(s.seconds - (status?.speed ?? 1)) < 0.01)?.label;
  const progressPct = status && status.total_ticks ? (status.current_index / status.total_ticks) * 100 : 0;

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Replay</h1>
          <p>Simulates historical days one at a time. Each simulated day triggers real Pricing Cycles across the catalog.</p>
        </div>
      </div>
      {error && <div className="error-banner">{error}</div>}
      {!token && <div className="error-banner">Set an operator token in the top bar to control replay.</div>}

      <div className="card">
        <div className="replay-bar">
          <button className="btn primary" disabled={!token} onClick={() => run(api.replayStart)}>
            ▶ Play
          </button>
          <button className="btn" disabled={!token} onClick={() => run(api.replayPause)}>
            ⏸ Pause
          </button>
          <button className="btn" disabled={!token} onClick={() => run(api.replayReset)}>
            Reset
          </button>
          <div className="speed-group">
            {SPEEDS.map((s) => (
              <button
                key={s.label}
                className={`speed-btn ${activeSpeedLabel === s.label ? "active" : ""}`}
                disabled={!token}
                onClick={() => run(() => api.setReplaySpeed(s.seconds))}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>
        {status && (
          <>
            <div style={{ marginTop: 16, height: 8, background: "var(--surface-2)", borderRadius: 999 }}>
              <div style={{ width: `${progressPct}%`, height: "100%", background: "var(--accent)", borderRadius: 999, transition: "width 0.3s" }} />
            </div>
            <div className="meta-row" style={{ marginTop: 10, marginBottom: 0 }}>
              <span>{status.is_running ? "running" : status.is_finished ? "finished" : "paused"}</span>
              <span>
                simulated day {status.current_index} / {status.total_ticks}
              </span>
              <span>{status.speed}s of real time per simulated day</span>
            </div>
          </>
        )}
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <h2>Live feed</h2>
        <p className="section-desc">Streaming as each Pricing Cycle completes. Full-catalog scale — the first pass through each SKU is the slow part; later days speed up once models are cached.</p>
        {feed.length === 0 ? (
          <div className="empty-state">Nothing yet — press Play.</div>
        ) : (
          <div style={{ fontFamily: "ui-monospace, monospace", fontSize: "0.78rem", lineHeight: 1.7, maxHeight: 360, overflowY: "auto" }}>
            {feed.map((line, i) => (
              <div key={i}>{line}</div>
            ))}
          </div>
        )}
      </div>

      <p className="footer-note">
        See the results as they land in <Link to="/pricing-cycles">Pricing Cycles</Link> and{" "}
        <Link to="/analytics">Analytics</Link>.
      </p>
    </>
  );
}
