import { useEffect, useState } from "react";
import { api } from "../api";
import type { AgentStats, OverviewStats, UserStats } from "../types";

const pct = (v: number | null | undefined) => (v == null ? "—" : `${(v * 100).toFixed(0)}%`);
const ms = (v: number | null | undefined) => (v == null ? "—" : v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${Math.round(v)} ms`);

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="tile">
      <div className="tile-value">{value}</div>
      <div className="tile-label">{label}</div>
      {hint && <div className="muted small">{hint}</div>}
    </div>
  );
}

export default function AnalyticsView() {
  const [overview, setOverview] = useState<OverviewStats | null>(null);
  const [agents, setAgents] = useState<AgentStats[]>([]);
  const [me, setMe] = useState<UserStats | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.overview(), api.agents(), api.me()])
      .then(([o, a, m]) => {
        setOverview(o);
        setAgents(a);
        setMe(m);
      })
      .catch((e) => setError(String(e)));
  }, []);

  return (
    <div className="analytics">
      <h2>Usage & agent analytics</h2>
      {error && <p className="error">{error}</p>}

      {me && (
        <section>
          <h3>You (user level)</h3>
          <div className="tiles">
            <Tile label="Chats" value={me.sessions.toLocaleString()} />
            <Tile label="Questions" value={me.questions.toLocaleString()} />
            <Tile label="Answered" value={me.successful.toLocaleString()} hint={`${me.failed} failed`} />
            <Tile label="Feedback" value={`👍 ${me.thumbs_up} · 👎 ${me.thumbs_down}`} />
            <Tile label="Tokens used" value={me.total_tokens.toLocaleString()} />
          </div>
        </section>
      )}

      {overview && (
        <section>
          <h3>All runs (process level)</h3>
          <div className="tiles">
            <Tile label="Runs" value={overview.runs.toLocaleString()} hint={`${overview.users} users · ${overview.sessions} chats`} />
            <Tile label="Success rate" value={pct(overview.success_rate)} />
            <Tile label="First-try SQL success" value={pct(overview.first_try_sql_success_rate)} hint={`avg ${overview.avg_sql_attempts?.toFixed(2) ?? "—"} attempts`} />
            <Tile label="Avg latency" value={ms(overview.avg_latency_ms)} />
            <Tile label="Thumbs up" value={pct(overview.thumbs_up_rate)} hint={`${overview.feedback_count} ratings`} />
            <Tile label="Tokens" value={(overview.total_prompt_tokens + overview.total_completion_tokens).toLocaleString()} hint={`${overview.total_prompt_tokens.toLocaleString()} prompt`} />
          </div>
        </section>
      )}

      <section>
        <h3>Agents & models (model level)</h3>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Agent</th>
                <th>Node</th>
                <th>Model</th>
                <th className="num">Calls</th>
                <th className="num">Error rate</th>
                <th className="num">Avg latency</th>
                <th className="num">p95 latency</th>
                <th className="num">Avg prompt tok</th>
                <th className="num">Avg output tok</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((a) => (
                <tr key={`${a.node}-${a.model}`}>
                  <td>{a.agent}</td>
                  <td>{a.node}</td>
                  <td>{a.model ?? "—"}</td>
                  <td className="num">{a.calls}</td>
                  <td className="num">{pct(a.error_rate)}</td>
                  <td className="num">{ms(a.avg_latency_ms)}</td>
                  <td className="num">{ms(a.p95_latency_ms)}</td>
                  <td className="num">{a.avg_prompt_tokens?.toFixed(0) ?? "—"}</td>
                  <td className="num">{a.avg_completion_tokens?.toFixed(0) ?? "—"}</td>
                </tr>
              ))}
              {agents.length === 0 && (
                <tr>
                  <td colSpan={9} className="muted">
                    No runs yet.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
