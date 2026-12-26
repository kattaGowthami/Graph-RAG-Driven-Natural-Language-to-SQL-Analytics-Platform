/** The agents' work drawn like a shipment's tracking line: one stop per step, in the order the backend runs them. */

export interface Step {
  node: string;
  detail?: string;
  error?: boolean;
}

type State = "done" | "active" | "todo" | "failed";

const QUESTION: [string, string][] = [
  ["router", "Understand"],
  ["load_schema_context", "Find tables"],
  ["sql_agent", "Write SQL"],
  ["validate_sql", "Check"],
  ["execute_sql", "Run"],
  ["chart_agent", "Chart"],
  ["insight_agent", "Explain"],
];
const CHANGE: [string, string][] = [
  ["router", "Understand"],
  ["load_schema_context", "Find tables"],
  ["change_agent", "Write change"],
  ["preview_change", "Preview"],
];
const PREVIOUS: [string, string][] = [
  ["router", "Understand"],
  ["explain_previous", "Explain"],
];
const RECALL: [string, string][] = [
  ["router", "Understand"],
  ["recall_past", "Search past questions"],
];
// A failed check sends the work back to the step that wrote the SQL.
const BACK_TO: Record<string, string> = {
  validate_sql: "sql_agent",
  execute_sql: "sql_agent",
  preview_change: "change_agent",
};

function Stops({ stops }: { stops: { label: string; state: State; note?: string }[] }) {
  return (
    <ol className="route">
      {stops.map((s) => (
        <li key={s.label} className={s.state} aria-current={s.state === "active" ? "step" : undefined}>
          <span className="stop" aria-hidden="true" />
          <span className="stop-label">{s.label}</span>
          {s.note && <span className="stop-note">{s.note}</span>}
        </li>
      ))}
    </ol>
  );
}

export function LiveRoute({ steps, intent }: { steps: Step[]; intent: string | null }) {
  const seen = (node: string) => steps.some((s) => s.node === node);
  const plan =
    intent === "recall_past"
      ? RECALL
      : intent === "data_change" || seen("change_agent")
        ? CHANGE
        : seen("explain_previous")
          ? PREVIOUS
          : QUESTION;
  const done = new Map<string, string | undefined>();
  const tries = new Map<string, number>();
  let problem: string | undefined;
  for (const s of steps) {
    const writer = BACK_TO[s.node];
    if (s.error && writer) {
      done.delete(writer);
      done.delete("validate_sql");
      tries.set(writer, (tries.get(writer) ?? 1) + 1);
      problem = s.detail;
    } else {
      done.set(s.node, s.detail);
      if (writer) problem = undefined;
    }
  }
  const next = plan.findIndex(([n]) => !done.has(n));
  const stops = plan.map(([node, label], i) => {
    const together = node === "insight_agent" && done.has("execute_sql"); // chart and explanation run side by side
    const state: State = done.has(node) ? "done" : i === next || together ? "active" : "todo";
    const n = tries.get(node);
    return { label, state, note: n ? `try ${n}` : done.get(node) };
  });
  return (
    <div role="status">
      <Stops stops={stops} />
      {problem && <p className="route-problem">Fixing the SQL: {problem}</p>}
    </div>
  );
}

/** The same line for a saved answer. */
export function FinishedRoute({ ok, attempts, rows }: { ok: boolean; attempts: number; rows: number | null }) {
  return (
    <Stops
      stops={QUESTION.map(([node, label], i) => ({
        label,
        state: ok ? "done" : i < 2 ? "done" : i === 2 ? "failed" : "todo",
        note:
          node === "sql_agent" && attempts > 1
            ? `${attempts} tries`
            : ok && node === "execute_sql" && rows != null
              ? `${rows.toLocaleString()} row${rows === 1 ? "" : "s"}`
              : undefined,
      }))}
    />
  );
}
