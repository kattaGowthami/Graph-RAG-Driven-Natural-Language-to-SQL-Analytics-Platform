import type {
  AgentStats,
  Auth,
  Change,
  ChangeDetail,
  Dataset,
  Feedback,
  Health,
  OverviewStats,
  PastSearch,
  Person,
  Role,
  RunDetail,
  Session,
  SessionDetail,
  StreamEvent,
  User,
  UserStats,
} from "./types";

const AUTH_KEY = "nl2sql.auth";
localStorage.removeItem("nl2sql.user"); // login format used before passwords existed

export function getStoredAuth(): Auth | null {
  try {
    const auth = JSON.parse(localStorage.getItem(AUTH_KEY) ?? "null") as Auth | null;
    return auth && new Date(auth.expires_at) > new Date() ? auth : null;
  } catch {
    return null;
  }
}

export function storeAuth(auth: Auth | null) {
  if (auth) localStorage.setItem(AUTH_KEY, JSON.stringify(auth));
  else localStorage.removeItem(AUTH_KEY);
}

/** Called when the server no longer accepts the login token. */
let onExpired: () => void = () => undefined;
export function onSessionExpired(handler: () => void) {
  onExpired = handler;
}

async function fail(res: Response): Promise<never> {
  let detail = res.statusText || `Error ${res.status}`;
  try {
    const data = await res.json();
    if (typeof data.detail === "string") detail = data.detail;
    else if (Array.isArray(data.detail)) detail = data.detail.map((d: { msg: string }) => d.msg).join(". ");
  } catch {
    /* not json */
  }
  if (res.status === 401 && getStoredAuth()) onExpired();
  throw new Error(detail);
}

// Where the backend lives. Empty = same origin (Vite dev proxy or the nginx container forward /api).
// Set VITE_API_BASE=https://your-backend.example.com at build time when the UI is hosted separately.
const API_BASE = (import.meta.env.VITE_API_BASE ?? "").replace(/\/$/, "");

function headers(): HeadersInit {
  const auth = getStoredAuth();
  return {
    "Content-Type": "application/json",
    ...(auth ? { Authorization: `Bearer ${auth.token}` } : {}),
  };
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}/api${path}`, {
    method,
    headers: headers(),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) return fail(res);
  return res.status === 204 || res.headers.get("content-length") === "0" ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  login: (username: string, password: string) => request<Auth>("POST", "/auth/login", { username, password }),
  signup: (username: string, password: string) => request<Auth>("POST", "/auth/signup", { username, password }),
  changePassword: (current_password: string, new_password: string) =>
    request<Auth>("POST", "/auth/password", { current_password, new_password }),
  whoami: () => request<User>("GET", "/users/me"),
  listPeople: () => request<Person[]>("GET", "/people"),
  addEmployee: (name: string, username: string, role: Role) =>
    request<void>("POST", "/employees", { name, username, role }),
  setEmployeeRole: (id: string, role: Role) => request<void>("PATCH", `/employees/${id}/role`, { role }),
  removeEmployee: (id: string) => request<void>("DELETE", `/employees/${id}`),
  setRole: (id: string, role: Role) => request<User>("PATCH", `/users/${id}/role`, { role }),
  listChanges: (state: "pending" | "all") => request<Change[]>("GET", `/changes?state=${state}`),
  getChange: (id: string) => request<ChangeDetail>("GET", `/changes/${id}`),
  editChange: (id: string, sql: string, revision: number) =>
    request<ChangeDetail>("PUT", `/changes/${id}/sql`, { sql, revision }),
  approveChange: (id: string, revision: number, note: string | null) =>
    request<ChangeDetail>("POST", `/changes/${id}/approve`, { revision, note }),
  rejectChange: (id: string, note: string | null) => request<ChangeDetail>("POST", `/changes/${id}/reject`, { note }),
  cancelChange: (id: string) => request<ChangeDetail>("POST", `/changes/${id}/cancel`),
  listSessions: () => request<Session[]>("GET", "/sessions"),
  getSession: (id: string) => request<SessionDetail>("GET", `/sessions/${id}`),
  renameSession: (id: string, title: string) => request<Session>("PATCH", `/sessions/${id}`, { title }),
  deleteSession: (id: string) => request<void>("DELETE", `/sessions/${id}`),
  searchPast: (q: string) => request<PastSearch>("GET", `/memory/search?q=${encodeURIComponent(q)}`),
  getRun: (id: string) => request<RunDetail>("GET", `/runs/${id}`),
  putFeedback: (runId: string, rating: 1 | -1, category: string | null, comment: string | null) =>
    request<Feedback>("PUT", `/runs/${runId}/feedback`, { rating, category, comment }),
  deleteFeedback: (runId: string) => request<void>("DELETE", `/runs/${runId}/feedback`),
  overview: () => request<OverviewStats>("GET", "/analytics/overview"),
  agents: () => request<AgentStats[]>("GET", "/analytics/agents"),
  me: () => request<UserStats>("GET", "/analytics/me"),
  dataset: () => request<Dataset>("GET", "/dataset"),
  health: () => request<Health>("GET", "/health"),
};

/** POST /api/chat/stream and call onEvent for every Server-Sent Event. */
export async function streamChat(
  question: string,
  sessionId: string | null,
  onEvent: (e: StreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(`${API_BASE}/api/chat/stream`, {
    method: "POST",
    headers: headers(),
    body: JSON.stringify({ question, session_id: sessionId }),
    signal,
  });
  if (!res.ok || !res.body) return fail(res);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      const line = chunk.split("\n").find((l) => l.startsWith("data: "));
      if (line) onEvent(JSON.parse(line.slice(6)) as StreamEvent);
    }
  }
}
