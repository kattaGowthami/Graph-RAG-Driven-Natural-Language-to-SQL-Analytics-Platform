import { useEffect, useRef, useState } from "react";
import { api, streamChat } from "../api";
import type { Health, Message, RunResult, User } from "../types";
import AssistantAnswer from "./AssistantAnswer";

interface Props {
  user: User;
  health: Health | null;
  sessionId: string | null;
  onSessionCreated: (id: string) => void;
  onTurnFinished: () => void;
}

interface Progress {
  node: string;
  label: string;
  detail?: string;
  error?: boolean;
}

const EXAMPLES = [
  "What was our monthly revenue trend in 2026?",
  "Which carriers have the worst on-time delivery rate?",
  "Top 10 customers by total invoice amount in 2025",
  "How many out-of-stock items (quantity on hand = 0) does each warehouse have?",
  "How much money is overdue, by customer segment?",
  "Gross margin by product category",
];

export default function ChatView({ user, health, sessionId, onSessionCreated, onTurnFinished }: Props) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<Progress[]>([]);
  const [live, setLive] = useState<RunResult | null>(null); // partial answer while streaming
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const currentSession = useRef<string | null>(sessionId);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!sessionId) return;
    setLoading(true);
    api
      .getSession(sessionId)
      .then((s) => setMessages(s.messages))
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, [sessionId]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, progress]);

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    setBusy(true);
    setError(null);
    setInput("");
    setProgress([]);
    setLive(null);
    const tempId = `pending-${Date.now()}`;
    setMessages((m) => [...m, { id: tempId, role: "user", content: q, created_at: new Date().toISOString(), result: null }]);

    let createdSession: string | null = null;
    try {
      await streamChat(q, currentSession.current, (e) => {
        if (e.type === "session" && e.data) {
          if (!currentSession.current) createdSession = e.data.session_id;
          currentSession.current = e.data.session_id;
          setLive({
            run_id: e.data.run_id, status: "running", intent: null, sql: null, columns: [], rows: [],
            row_count: null, chart: null, insights: null, error: null, latency_ms: null, sql_attempts: 0,
            feedback: null,
          });
        } else if (e.type === "progress" && e.node) {
          const d = e.data ?? {};
          // stream partial results into the live answer as soon as each agent finishes
          if (e.node === "execute_sql" && d.columns) {
            setLive((l) => l && { ...l, sql: d.sql, columns: d.columns, rows: d.rows, row_count: d.row_count,
              sql_attempts: d.sql_attempts ?? l.sql_attempts });
          } else if (e.node === "chart_agent" && d.chart) {
            setLive((l) => l && { ...l, chart: d.chart });
          } else if (e.node === "insight_agent" && d.insights) {
            setLive((l) => l && { ...l, insights: d.insights });
          }
          const detail =
            e.node === "sql_agent" && d.attempt > 1
              ? `attempt ${d.attempt}`
              : e.node === "execute_sql" && d.row_count !== undefined
                ? `${d.row_count} rows`
                : d.error
                  ? String(d.error).slice(0, 140)
                  : undefined;
          setProgress((p) => [...p, { node: e.node!, label: e.label ?? e.node!, detail, error: Boolean(d.error) }]);
        } else if (e.type === "final" && e.data) {
          const msg = e.data.assistant_message as Message;
          setMessages((m) => [...m, msg]);
        } else if (e.type === "error") {
          setError(e.data?.detail ?? "Unknown error");
        }
      });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
      setProgress([]);
      setLive(null);
      if (createdSession) onSessionCreated(createdSession);
      else onTurnFinished();
    }
  }

  const empty = messages.length === 0 && !loading;

  return (
    <div className="chat">
      <div className="chat-scroll">
        {empty && (
          <div className="welcome">
            <h2>Ask your supply chain data anything</h2>
            <p className="muted">
              Suppliers, products, warehouses, customers, inventory, invoices and shipments · Jan 2024 – Nov 2026
            </p>
            {health?.data_as_of && (
              <p className="muted small">
                “This month” and other relative dates count from {health.data_as_of}, the latest day in the data.
              </p>
            )}
            {health?.changes_enabled && user.role !== "viewer" && (
              <p className="muted small">
                You can also ask for a data change, such as “Set the credit limit of customer 5 to 60000”. An admin
                approves it first.
              </p>
            )}
            <div className="examples">
              {EXAMPLES.map((ex) => (
                <button key={ex} onClick={() => ask(ex)}>
                  {ex}
                </button>
              ))}
            </div>
          </div>
        )}
        {loading && <p className="muted pad">Loading chat…</p>}

        {messages.map((m) =>
          m.role === "user" ? (
            <div key={m.id} className="msg user">
              <div className="bubble">{m.content}</div>
            </div>
          ) : (
            <div key={m.id} className="msg assistant">
              <AssistantAnswer message={m} user={user} onAsk={ask} />
            </div>
          ),
        )}

        {busy && (
          <div className="msg assistant live">
            {live && live.columns.length > 0 && (
              <AssistantAnswer
                live
                user={user}
                message={{ id: "live", role: "assistant", content: "", created_at: "", result: live }}
                onAsk={ask}
              />
            )}
            <div className="progress card">
              {progress.length === 0 && <div className="step running">Starting…</div>}
              {progress.map((p, i) => (
                <div key={i} className={`step ${p.error ? "err" : "done"}`}>
                  {p.error ? "⚠" : "✓"} {p.label}
                  {p.detail && <span className="muted"> · {p.detail}</span>}
                </div>
              ))}
              <div className="step running">
                <span className="spinner" /> working…
              </div>
            </div>
          </div>
        )}
        {error && <p className="error pad">{error}</p>}
        <div ref={bottom} />
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          ask(input);
        }}
      >
        <textarea
          value={input}
          rows={1}
          placeholder={messages.length ? "Ask a follow-up… (e.g. 'now split by region')" : "Ask a question…"}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              ask(input);
            }
          }}
          disabled={busy}
        />
        <button className="primary" disabled={busy || !input.trim()}>
          {busy ? "…" : "Ask"}
        </button>
      </form>
    </div>
  );
}
