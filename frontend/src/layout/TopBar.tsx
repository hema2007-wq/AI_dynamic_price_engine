import { useApp } from "../AppContext";

export function TopBar() {
  const { connected, token, setToken } = useApp();
  return (
    <div className="topbar">
      <span className="conn-pill">
        <span className={`conn-dot ${connected ? "live" : ""}`} />
        {connected ? "live stream connected" : "reconnecting…"}
      </span>
      <div className="token-input">
        <span
          className={`badge ${token ? "auto_applied" : "pending_approval"}`}
          title="Approve, reject, override, edit guardrails, and control replay all require this operator token. Everything else is view-only."
        >
          {token ? "Unlocked" : "Locked"}
        </span>
        <input
          type="password"
          placeholder="operator token"
          value={token}
          onChange={(e) => setToken(e.target.value)}
        />
      </div>
    </div>
  );
}
