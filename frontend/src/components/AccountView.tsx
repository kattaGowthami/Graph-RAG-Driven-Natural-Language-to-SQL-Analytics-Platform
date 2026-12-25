import { useEffect, useState } from "react";
import { api } from "../api";
import type { Auth, Role, User } from "../types";

const ROLE_HELP: Record<Role, string> = {
  viewer: "can ask questions",
  editor: "can ask questions and request data changes",
  admin: "can also approve changes and manage roles",
};

export default function AccountView({ user, onAuth }: { user: User; onAuth: (a: Auth) => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [message, setMessage] = useState<{ ok: boolean; text: string } | null>(null);
  const [users, setUsers] = useState<User[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (user.role === "admin") api.listUsers().then(setUsers).catch((e) => setError((e as Error).message));
  }, [user.role]);

  async function changePassword(e: React.FormEvent) {
    e.preventDefault();
    try {
      onAuth(await api.changePassword(current, next));
      setCurrent("");
      setNext("");
      setMessage({ ok: true, text: "Password changed. Your other devices were logged out." });
    } catch (err) {
      setMessage({ ok: false, text: (err as Error).message });
    }
  }

  async function setRole(id: string, role: Role) {
    try {
      const updated = await api.setRole(id, role);
      setUsers((list) => list.map((u) => (u.id === id ? updated : u)));
      setError(null);
    } catch (e) {
      setError((e as Error).message);
    }
  }

  return (
    <div className="analytics">
      <h2>Account</h2>
      <p>
        <strong>{user.username}</strong> · {user.role}: {ROLE_HELP[user.role]}
      </p>

      <section>
        <h3>Change password</h3>
        <form className="inline-form" onSubmit={changePassword}>
          <input type="password" aria-label="Current password" placeholder="Current password" required
            autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} />
          <input type="password" aria-label="New password" placeholder="New password (8+ characters)" required
            minLength={8} maxLength={128} autoComplete="new-password" value={next}
            onChange={(e) => setNext(e.target.value)} />
          <button className="primary">Change</button>
        </form>
        {message && <p className={message.ok ? "ok-text" : "error"}>{message.text}</p>}
      </section>

      {user.role === "admin" && (
        <section>
          <h3>People and roles</h3>
          {error && <p className="error">{error}</p>}
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>User</th>
                  <th>Role</th>
                  <th>Last seen</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => (
                  <tr key={u.id}>
                    <td>{u.username}</td>
                    <td>
                      <select aria-label={`Role of ${u.username}`} value={u.role} disabled={u.id === user.id}
                        onChange={(e) => setRole(u.id, e.target.value as Role)}>
                        {(Object.keys(ROLE_HELP) as Role[]).map((r) => (
                          <option key={r} value={r}>
                            {r}
                          </option>
                        ))}
                      </select>
                    </td>
                    <td>{u.last_seen_at ? new Date(u.last_seen_at).toLocaleString() : "never"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
