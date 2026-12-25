import { useState } from "react";
import type { Health, Session, User } from "../types";

export type View = "chat" | "analytics" | "changes" | "account";

interface Props {
  user: User;
  sessions: Session[];
  activeId: string | null;
  view: View;
  pendingChanges: number;
  health: Health | null;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
  onShow: (view: View) => void;
  onLogout: () => void;
}

function groupLabel(iso: string): string {
  const d = new Date(iso);
  const days = Math.floor((Date.now() - d.getTime()) / 86_400_000);
  if (days < 1) return "Today";
  if (days < 2) return "Yesterday";
  if (days < 7) return "Previous 7 days";
  return "Older";
}

export default function Sidebar(p: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");

  const groups: [string, Session[]][] = [];
  for (const s of p.sessions) {
    const label = groupLabel(s.updated_at);
    const g = groups.find(([l]) => l === label);
    if (g) g[1].push(s);
    else groups.push([label, [s]]);
  }

  return (
    <aside className="sidebar">
      <div className="brand">
        <span className="brand-mark">◆</span> NL→SQL Analytics
      </div>
      <button className="new-chat" onClick={p.onNew}>
        + New chat
      </button>

      <nav className="session-list" aria-label="Chat history">
        {p.sessions.length === 0 && <p className="muted small pad">No chats yet.</p>}
        {groups.map(([label, items]) => (
          <div key={label}>
            <div className="group-label">{label}</div>
            {items.map((s) => (
              <div
                key={s.id}
                className={`session-item ${p.view === "chat" && s.id === p.activeId ? "active" : ""}`}
                onClick={() => p.onSelect(s.id)}
              >
                {editing === s.id ? (
                  <input
                    autoFocus
                    value={draft}
                    onClick={(e) => e.stopPropagation()}
                    onChange={(e) => setDraft(e.target.value)}
                    onBlur={() => setEditing(null)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && draft.trim()) {
                        p.onRename(s.id, draft.trim());
                        setEditing(null);
                      }
                      if (e.key === "Escape") setEditing(null);
                    }}
                  />
                ) : (
                  <>
                    <span className="session-title" title={s.title}>
                      {s.title}
                    </span>
                    <span className="session-actions">
                      <button
                        title="Rename"
                        onClick={(e) => {
                          e.stopPropagation();
                          setDraft(s.title);
                          setEditing(s.id);
                        }}
                      >
                        ✎
                      </button>
                      <button
                        title="Delete"
                        onClick={(e) => {
                          e.stopPropagation();
                          if (confirm(`Delete "${s.title}"?`)) p.onDelete(s.id);
                        }}
                      >
                        🗑
                      </button>
                    </span>
                  </>
                )}
              </div>
            ))}
          </div>
        ))}
      </nav>

      <div className="sidebar-footer">
        <button className={`link ${p.view === "analytics" ? "active" : ""}`} onClick={() => p.onShow("analytics")}>
          📊 Usage & agent analytics
        </button>
        {p.user.role !== "viewer" && (
          <button className={`link ${p.view === "changes" ? "active" : ""}`} onClick={() => p.onShow("changes")}>
            ✅ Data changes{p.pendingChanges > 0 && <span className="count">{p.pendingChanges}</span>}
          </button>
        )}
        {p.health && (
          <div className="health small">
            <span title={`${p.health.domain_dialect} · app DB ${p.health.app_db ? "ok" : "down"}`}>
              <span className={`dot ${p.health.app_db && p.health.domain_db ? "ok" : "bad"}`} /> Database
            </span>
            <span
              title={p.health.agents
                .map((a) => `${a.agent}: ${a.provider}:${a.model}${a.ok ? "" : ` (${a.problem})`}`)
                .join("\n")}
            >
              <span className={`dot ${p.health.llm ? "ok" : "bad"}`} /> LLM
            </span>
            <span className="muted"> · schema: {p.health.schema_context_mode}</span>
          </div>
        )}
        <div className="user-row">
          <span className="avatar">{(p.user.display_name ?? p.user.username).slice(0, 1).toUpperCase()}</span>
          <button className={`link grow ${p.view === "account" ? "active" : ""}`} onClick={() => p.onShow("account")}
            title="Account settings">
            {p.user.display_name ?? p.user.username} <span className="role">{p.user.role}</span>
          </button>
          <button className="link" onClick={p.onLogout}>
            Log out
          </button>
        </div>
      </div>
    </aside>
  );
}
