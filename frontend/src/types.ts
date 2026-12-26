// Mirrors the Pydantic models in backend/app/schemas.

export interface User {
  id: string;
  username: string;
  display_name: string | null;
  role: Role;
  created_at: string;
  last_seen_at: string | null;
}

export type Role = "viewer" | "editor" | "admin";

export interface Auth {
  token: string;
  expires_at: string;
  user: User;
}

export interface Change {
  id: string;
  request_text: string;
  explanation: string | null;
  operation: "insert" | "update" | "delete";
  target_table: string;
  columns: string[];
  sql: string;
  revision: number;
  edited: boolean;
  affected_rows: number;
  before_rows: Record<string, unknown>[];
  after_rows: Record<string, unknown>[];
  status: "pending" | "applying" | "applied" | "rejected" | "cancelled" | "failed";
  error: string | null;
  requested_by: string;
  requested_by_name: string;
  created_at: string;
  updated_at: string;
}

export interface ChangeDetail extends Change {
  original_sql: string;
  approval_blocked: string | null;
  events: { actor: string; action: string; note: string | null; sql: string | null; created_at: string }[];
}

export interface Session {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  questions: number;
}

/** An earlier answer of the same user, found by the memory search. */
export interface PastAnswer {
  run_id: string;
  session_id: string;
  session_title: string;
  question: string;
  answer: string;
  asked_at: string;
  ask_again: string | null; // null: a follow-up that makes no sense on its own
}

export interface PastSearch {
  message: string;
  answers: PastAnswer[];
}

export type ColumnKind = "number" | "string" | "date" | "boolean";
export interface ColumnInfo {
  name: string;
  kind: ColumnKind;
}

export type ChartType = "bar" | "horizontal_bar" | "line" | "area" | "pie" | "scatter" | "kpi" | "table";
export interface ChartSpec {
  chart_type: ChartType;
  title: string;
  x_field: string | null;
  y_fields: string[];
  series_field: string | null;
  reasoning: string;
}

export interface InsightReport {
  summary: string;
  key_findings: string[];
  recommendations: string[];
  follow_up_questions: string[];
  /** What the answer assumed, read from the SQL (filters, definitions, limits). */
  assumptions?: string[];
  /** Numbers computed in Python from the result, given to the insight agent. */
  facts?: string[];
  numbers_checked?: number;
  unverified_numbers?: string[];
}

export interface Feedback {
  rating: 1 | -1;
  category: string | null;
  comment: string | null;
  updated_at: string;
}

export interface RunResult {
  run_id: string;
  status: "success" | "failed" | "answered" | "running" | "clarification" | "pending_change";
  intent: string | null;
  sql: string | null;
  columns: ColumnInfo[];
  rows: Record<string, unknown>[];
  row_count: number | null;
  chart: ChartSpec | null;
  insights: InsightReport | null;
  error: string | null;
  latency_ms: number | null;
  sql_attempts: number;
  feedback: Feedback | null;
  change?: Change | null;
  past_answers?: PastAnswer[];
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  created_at: string;
  result: RunResult | null;
}

export interface SessionDetail extends Session {
  messages: Message[];
}

export interface StreamEvent {
  type: "session" | "progress" | "final" | "error";
  node: string | null;
  label: string | null;
  data: Record<string, any> | null;
}

export interface AgentStep {
  id: string;
  step_order: number;
  node: string;
  agent: string;
  model: string | null;
  status: string;
  attempt: number | null;
  input: Record<string, unknown> | null;
  output: Record<string, unknown> | null;
  error: string | null;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  latency_ms: number;
}

export interface RunDetail {
  id: string;
  question: string;
  status: string;
  schema_context_mode: string | null;
  schema_context_chars: number | null;
  final_sql: string | null;
  sql_attempts: number;
  prompt_tokens: number;
  completion_tokens: number;
  latency_ms: number | null;
  steps: AgentStep[];
}

export interface OverviewStats {
  users: number;
  sessions: number;
  runs: number;
  success_rate: number;
  avg_latency_ms: number | null;
  avg_sql_attempts: number | null;
  first_try_sql_success_rate: number | null;
  feedback_count: number;
  thumbs_up_rate: number | null;
  total_prompt_tokens: number;
  total_completion_tokens: number;
}

export interface AgentStats {
  agent: string;
  node: string;
  model: string | null;
  calls: number;
  error_rate: number;
  avg_latency_ms: number;
  p95_latency_ms: number | null;
  avg_prompt_tokens: number | null;
  avg_completion_tokens: number | null;
}

export interface UserStats {
  sessions: number;
  questions: number;
  successful: number;
  failed: number;
  thumbs_up: number;
  thumbs_down: number;
  total_tokens: number;
}

export interface AgentModel {
  agent: string;
  provider: string;
  model: string;
  ok: boolean;
  problem: string | null;
}

export interface Person {
  user_id: string | null; // null: has not signed up yet
  employee_id: string | null; // null: not on the employee list
  name: string | null;
  username: string;
  role: Role;
  last_seen_at: string | null;
}

export interface Dataset {
  starter_questions: string[];
  change_example: string | null;
}

export interface Health {
  status: "ok" | "degraded";
  app_db: boolean;
  domain_db: boolean;
  domain_dialect: string;
  llm: boolean;
  agents: AgentModel[];
  models_missing: string[];
  schema_context_mode: string;
  data_as_of: string | null;
  changes_enabled: boolean;
}
