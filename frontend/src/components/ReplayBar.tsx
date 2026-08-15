import { useEffect, useState } from "react";
import { api, ReplayStatus } from "../api";

interface Props {
  onTick?: () => void;
}

export function ReplayBar({ onTick }: Props) {
  const [status, setStatus] = useState<ReplayStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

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
    const interval = setInterval(refresh, 5000);
    return () => clearInterval(interval);
  }, []);

  async function run(fn: () => Promise<ReplayStatus>) {
    try {
      setStatus(await fn());
      setError(null);
      onTick?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : "action requires an operator token");
    }
  }

  return (
    <div className="card">
      <h2>Replay engine</h2>
      {error && <div className="error-banner">{error}</div>}
      <div className="replay-bar">
        <button className="btn primary" onClick={() => run(api.replayStart)}>
          Start
        </button>
        <button className="btn" onClick={() => run(api.replayPause)}>
          Pause
        </button>
        <button className="btn" onClick={() => run(api.replayResume)}>
          Resume
        </button>
        <button className="btn" onClick={() => run(api.replayReset)}>
          Reset
        </button>
        {status && (
          <span style={{ fontSize: "0.82rem", color: "var(--text-muted)" }}>
            {status.is_running ? "running" : status.is_finished ? "finished" : "paused"} · day{" "}
            {status.current_index}/{status.total_ticks} · {status.speed}s/day
          </span>
        )}
      </div>
    </div>
  );
}
