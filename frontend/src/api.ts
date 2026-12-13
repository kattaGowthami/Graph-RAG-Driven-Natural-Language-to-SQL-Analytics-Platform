import type {
  AgentStats,
  Feedback,
  Health,
  OverviewStats,
  RunDetail,
  Session,
  SessionDetail,
  StreamEvent,
  User,
  UserStats,
} from "./types";

const USER_KEY = "nl2sql.user";

export function getStoredUser(): User | null {
  const raw = localStorage.getItem(USER_KEY);
  return raw ? (JSON.parse(raw) as User) : null;
}

export function storeUser(user: User | null) {
  if (user) localStorage.setItem(USER_KEY, JSON.stringify(user));
  else localStorage.removeItem(USER_KEY);
}

// Where the backend lives. Empty = same origin (Vite dev proxy or the nginx container forward /api).
// Set VITE_API_BASE=https://your-backend.example.com at build time when the UI is hosted separately.
const API_BASE = (import.meta.env.VITE_API_BASE ?? "").replace(/\/$/, "");

function headers(): HeadersInit {
  const user = getStoredUser();
  return {
    "Content-Type": "application/json",
    ...(user ? { "X-User-Id": user.id } : {}),
  };
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}/api${path}`, {
    method,
    headers: headers(),
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const data = await res.json();
      detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    } catch {
      /* not json */
    }
    throw new Error(`${res.status}: ${detail}`);
  }
  return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
}

export const api = {
  login: (username: string) => request<User>("POST", "/users/login", { username }),
  listSessions: () => request<Session[]>("GET", "/sessions"),
  getSession: (id: string) => request<SessionDetail>("GET", `/sessions/${id}`),
  renameSession: (id: string, title: string) => request<Session>("PATCH", `/sessions/${id}`, { title }),
  deleteSession: (id: string) => request<void>("DELETE", `/sessions/${id}`),
  getRun: (id: string) => request<RunDetail>("GET", `/runs/${id}`),
  putFeedback: (runId: string, rating: 1 | -1, category: string | null, comment: string | null) =>
    request<Feedback>("PUT", `/runs/${runId}/feedback`, { rating, category, comment }),
  deleteFeedback: (runId: string) => request<void>("DELETE", `/runs/${runId}/feedback`),
  overview: () => request<OverviewStats>("GET", "/analytics/overview"),
  agents: () => request<AgentStats[]>("GET", "/analytics/agents"),
  me: () => request<UserStats>("GET", "/analytics/me"),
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
  if (!res.ok || !res.body) {
    const text = await res.text();
    throw new Error(`${res.status}: ${text || res.statusText}`);
  }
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
