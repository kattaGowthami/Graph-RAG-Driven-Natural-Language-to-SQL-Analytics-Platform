import { useEffect, useState } from "react";
import { api } from "../api";
import type { PastAnswer, PastSearch, Session } from "../types";
import { askedOn } from "./PastAnswers";

export type View = "chat" | "analytics" | "changes" | "people" | "account";

interface Props {
  sessions: Session[];
  activeId: string | null;
  open: boolean;
  questions: string[]; // of the open analysis
  page: number | null; // null = the newest question
  onPage: (page: number) => void;
  onOpenPast: (a: PastAnswer) => void;
  onSelect: (id: string) => void;
  onNew: () => void;
  onRename: (id: string, title: string) => void;
  onDelete: (id: string) => void;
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

  const [query, setQuery] = useState("");
  const [found, setFound] = useState<PastSearch | null>(null);
  const [failed, setFailed] = useState(false);

  // Search shortly after typing stops. Results of an older query are thrown away.
  const q = query.trim();
  useEffect(() => {
    setFound(null);
    setFailed(false);
    if (q.length < 2) return;
    let current = true;
    const timer = setTimeout(() => {
      api.searchPast(q).then((r) => current && setFound(r)).catch(() => current && setFailed(true));
    }, 400);
    return () => {
      current = false;
      clearTimeout(timer);
    };
  }, [q]);

  const shown = Math.min(p.page ?? p.questions.length - 1, p.questions.length - 1);

  const groups: [string, Session[]][] = [];
  for (const s of p.sessions) {
    const label = groupLabel(s.updated_at);
    const g = groups.find(([l]) => l === label);
    if (g) g[1].push(s);
    else groups.push([label, [s]]);
  }

  return (
    <aside className={`sidebar ${p.open ? "open" : ""}`}>
      <button className="new-chat" onClick={p.onNew}>
        New analysis
      </button>
      <input className="past-search" type="search" aria-label="Search past questions"
        placeholder="Search past questions" maxLength={300} value={query} onChange={(e) => setQuery(e.target.value)} />
      {q.length >= 2 ? (
        <div className="session-list" role="status">
          {!found && <p className="muted small past-note">{failed ? "The search did not work. Try again." : "Searching…"}</p>}
          {found && found.answers.length === 0 && <p className="muted small past-note">{found.message}</p>}
          {found?.answers.map((a) => (
            <button key={a.run_id} className="past-hit" title={a.answer}
              onClick={() => {
                setQuery("");
                p.onOpenPast(a);
              }}>
              <span>{a.question}</span>
              <small>{askedOn(a.asked_at)}</small>
            </button>
          ))}
        </div>
      ) : (
      <nav className="session-list" aria-label="Your analyses">
        {groups.map(([label, items]) => (
          <div key={label}>
            <div className="group-label">{label}</div>
            {items.map((s) => (
              <div key={s.id}>
              <div
                className={`session-item ${s.id === p.activeId ? "active" : ""}`}
              >
                {editing === s.id ? (
                  <input
                    autoFocus
                    aria-label="New name"
                    value={draft}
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
                    <button className="session-title" title={s.title} onClick={() => p.onSelect(s.id)}>
                      {s.title}
                    </button>
                    {s.id !== p.activeId && s.questions > 1 && (
                      <span className="session-count" title={`${s.questions} questions`}>{s.questions}</span>
                    )}
                    <span className="session-actions">
                      <button
                        title="Rename"
                        aria-label={`Rename ${s.title}`}
                        onClick={() => {
                          setDraft(s.title);
                          setEditing(s.id);
                        }}
                      >
                        ✎
                      </button>
                      <button
                        title="Delete"
                        aria-label={`Delete ${s.title}`}
                        onClick={() => {
                          if (confirm(`Delete "${s.title}"?`)) p.onDelete(s.id);
                        }}
                      >
                        ✕
                      </button>
                    </span>
                  </>
                )}
              </div>
              {s.id === p.activeId && p.questions.length > 1 && (
                <ol className="session-questions" aria-label="Questions in this analysis">
                  {p.questions.map((text, i) => (
                    <li key={i}>
                      <button className={i === shown ? "active" : ""} title={text}
                        aria-current={i === shown ? "page" : undefined} onClick={() => p.onPage(i)}>
                        <b>{i + 1}</b> <span>{text}</span>
                      </button>
                    </li>
                  ))}
                </ol>
              )}
              </div>
            ))}
          </div>
        ))}
      </nav>
      )}
    </aside>
  );
}
