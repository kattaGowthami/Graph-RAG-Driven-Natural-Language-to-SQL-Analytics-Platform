import type { Health, User } from "../types";
import type { View } from "./Sidebar";

interface Props {
  user: User;
  view: View;
  health: Health | null;
  pendingChanges: number;
  onShow: (view: View) => void;
  onToggleList: () => void;
  onLogout: () => void;
}

/** A small heap with the one piece you need on top. */
export function Mark() {
  return (
    <svg className="mark" viewBox="0 0 32 26" aria-hidden="true">
      {[[4, 22], [12, 22], [20, 22], [28, 22], [8, 14], [16, 14], [24, 14]].map(([x, y]) => (
        <circle key={`${x}-${y}`} cx={x} cy={y} r="3.4" fill="currentColor" opacity="0.55" />
      ))}
      <circle cx="16" cy="5" r="4.4" fill="var(--signal)" />
    </svg>
  );
}

export default function TopBar(p: Props) {
  const tab = (view: View, label: string, count = 0) => (
    <button className={p.view === view ? "active" : ""} aria-current={p.view === view ? "page" : undefined}
      onClick={() => p.onShow(view)}>
      {label}
      {count > 0 && <span className="count">{count}</span>}
    </button>
  );
  const h = p.health;
  return (
    <header className="topbar">
      <button className="list-toggle" onClick={p.onToggleList} aria-label="Show or hide your analyses">
        ☰
      </button>
      <span className="brand">
        <Mark /> Sift
      </span>
      <nav aria-label="Main">
        {tab("chat", "Ask")}
        {p.user.role !== "viewer" && tab("changes", "Data changes", p.pendingChanges)}
        {p.user.role === "admin" && tab("people", "People")}
        {tab("analytics", "Usage")}
      </nav>
      <span className="grow" />
      {h && (
        <span className="health">
          <span title={`${h.domain_dialect} · app database ${h.app_db ? "ok" : "down"}`}>
            <i className={`dot ${h.app_db && h.domain_db ? "ok" : "bad"}`} /> Database
          </span>
          <span title={h.agents.map((a) => `${a.agent}: ${a.provider}:${a.model}${a.ok ? "" : ` (${a.problem})`}`).join("\n")}>
            <i className={`dot ${h.llm ? "ok" : "bad"}`} /> Model
          </span>
        </span>
      )}
      <button className={`account ${p.view === "account" ? "active" : ""}`} onClick={() => p.onShow("account")}
        title={p.user.username}>
        {p.user.display_name ?? p.user.username} <span className="role">{p.user.role}</span>
      </button>
      <button onClick={p.onLogout}>Log out</button>
    </header>
  );
}
