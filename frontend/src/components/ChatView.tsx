import { useEffect, useRef, useState } from "react";
import { api, streamChat } from "../api";
import type { Dataset, Health, Message, PastAnswer, RunResult, User } from "../types";
import AssistantAnswer from "./AssistantAnswer";
import { LiveRoute, type Step } from "./RouteLine";

interface Props {
  user: User;
  health: Health | null;
  sessionId: string | null;
  page: number | null; // null = the newest question
  onPage: (page: number | null) => void;
  onQuestions: (questions: string[]) => void; // shown in the sidebar
  focusRun: string | null; // open the page of this answer once the analysis is loaded
  onOpenPast: (a: PastAnswer) => void;
  onSessionCreated: (id: string) => void;
  onTurnFinished: () => void;
}

interface Turn {
  question: Message;
  answer: Message | null;
}

/** One question and its answer make one page. */
function toTurns(messages: Message[]): Turn[] {
  const turns: Turn[] = [];
  for (const m of messages) {
    if (m.role === "user") turns.push({ question: m, answer: null });
    else if (turns.length) turns[turns.length - 1].answer = m;
  }
  return turns;
}

export default function ChatView({
  user, health, sessionId, page, onPage, onQuestions, focusRun, onOpenPast, onSessionCreated, onTurnFinished,
}: Props) {
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<Step[]>([]);
  const [live, setLive] = useState<RunResult | null>(null); // partial answer while streaming
  const [intent, setIntent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const currentSession = useRef<string | null>(sessionId);
  const mounted = useRef(true);
  const scroller = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!sessionId) api.dataset().then(setDataset).catch(() => undefined);
  }, [sessionId]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  useEffect(() => {
    if (!sessionId) return;
    setLoading(true);
    api
      .getSession(sessionId)
      .then((s) => {
        setMessages(s.messages);
        const at = focusRun ? toTurns(s.messages).findIndex((t) => t.answer?.result?.run_id === focusRun) : -1;
        if (at >= 0) onPage(at);
      })
      .catch((e) => setError((e as Error).message))
      .finally(() => setLoading(false));
  }, [sessionId]);

  const turns = toTurns(messages);
  const shown = Math.min(page ?? turns.length - 1, turns.length - 1);
  const turn = turns[shown];
  const working = busy && shown === turns.length - 1 && !turn?.answer;

  const questions = JSON.stringify(turns.map((t) => t.question.content));
  useEffect(() => onQuestions(JSON.parse(questions)), [questions]);

  useEffect(() => {
    scroller.current?.scrollTo({ top: 0 });
  }, [shown]);

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    setBusy(true);
    setError(null);
    setInput("");
    setProgress([]);
    setLive(null);
    setIntent(null);
    onPage(null);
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
          if (e.node === "router") setIntent(d.intent ?? null);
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
            e.node === "execute_sql" && d.row_count !== undefined
                ? `${d.row_count} rows`
                : d.error
                  ? String(d.error).slice(0, 140)
                  : undefined;
          setProgress((p) => [...p, { node: e.node!, detail, error: Boolean(d.error) }]);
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
      // The user may have opened another analysis meanwhile: do not pull them back.
      if (createdSession && mounted.current) onSessionCreated(createdSession);
      else onTurnFinished();
    }
  }

  const empty = messages.length === 0 && !loading && !sessionId;

  return (
    <div className={`desk ${empty ? "start" : ""}`} ref={scroller}>
      <form
        className="askbar"
        onSubmit={(e) => {
          e.preventDefault();
          ask(input);
        }}
      >
        {empty && <h1>What do you need to know?</h1>}
        <div className="ask-row">
          <textarea
            autoFocus
            aria-label="Your question"
            value={input}
            rows={1}
            maxLength={2000}
            placeholder={
              turns.length
                ? `Ask something new, or follow up on question ${turns.length}: “now split it by region”`
                : "Ask in your own words"
            }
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
            {busy ? "Working…" : "Ask"}
          </button>
        </div>
      </form>

      {empty && dataset && dataset.starter_questions.length > 0 && (
        <section className="starters">
          <h2>Or start with one of these</h2>
          <ul>
            {dataset.starter_questions.map((q) => (
              <li key={q}>
                <button disabled={busy} onClick={() => ask(q)}>
                  {q}
                </button>
              </li>
            ))}
          </ul>
          {dataset.change_example && health?.changes_enabled && user.role !== "viewer" && (
            <p className="muted small">
              You can also ask for a data change, like “{dataset.change_example}”. An admin approves it first.
            </p>
          )}
        </section>
      )}
      {loading && <p className="muted">Opening the analysis…</p>}

      {turns.length > 1 && (
        <nav className="pages" aria-label="Questions in this analysis">
          {turns.map((t, i) => (
            <button key={t.question.id} className={i === shown ? "active" : ""} title={t.question.content}
              aria-current={i === shown ? "page" : undefined} onClick={() => onPage(i)}>
              <b>{i + 1}</b> <span>{t.question.content}</span>
            </button>
          ))}
        </nav>
      )}

      {turn && (
        <article className="page">
          <h1>{turn.question.content}</h1>
          {working && <LiveRoute steps={progress} intent={intent} />}
          {working && live && live.columns.length > 0 && (
            <AssistantAnswer
              live
              user={user}
              message={{ id: "live", role: "assistant", content: "", created_at: "", result: live }}
              onAsk={ask}
              onOpenPast={onOpenPast}
            />
          )}
          {turn.answer && <AssistantAnswer key={turn.answer.id} message={turn.answer} user={user} onAsk={ask}
            onOpenPast={onOpenPast} />}
          {!turn.answer && !working && !error && <p className="muted">This question was not finished. Ask it again.</p>}
        </article>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
