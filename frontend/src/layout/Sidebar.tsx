import { NavLink } from "react-router-dom";

const NAV: { to: string; label: string; icon: string; end?: boolean }[] = [
  { to: "/", label: "Home", icon: "⌂", end: true },
  { to: "/pricing-cycles", label: "Pricing Cycles", icon: "⟳" },
  { to: "/recommendations", label: "Recommendations", icon: "◎" },
  { to: "/products", label: "Products", icon: "▤" },
  { to: "/stores", label: "Stores", icon: "⌘" },
  { to: "/analytics", label: "Analytics", icon: "▲" },
  { to: "/replay", label: "Replay", icon: "▶" },
  { to: "/audit-log", label: "Audit Log", icon: "≡" },
  { to: "/settings", label: "Settings", icon: "⚙" },
];

export function Sidebar() {
  return (
    <aside className="sidebar">
      <div className="sidebar-brand">
        <svg className="mark" width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M4 3H20L17 21H7L4 3Z" fill="var(--accent)" />
          <path d="M8.2 3H15.8L14.2 12.5H9.8L8.2 3Z" fill="white" fillOpacity="0.32" />
        </svg>
        <span>Keystone</span>
      </div>
      <nav className="sidebar-nav">
        {NAV.map((item) => (
          <NavLink key={item.to} to={item.to} end={item.end} className={({ isActive }) => (isActive ? "active" : "")}>
            <span className="icon">{item.icon}</span>
            {item.label}
          </NavLink>
        ))}
      </nav>
      <div className="sidebar-foot">
        Single-tenant demo for one category manager. Real store-day
        history (Rossmann) + a disclosed synthetic SKU/pricing layer on
        top -- see Settings → Data Sources.
      </div>
    </aside>
  );
}
