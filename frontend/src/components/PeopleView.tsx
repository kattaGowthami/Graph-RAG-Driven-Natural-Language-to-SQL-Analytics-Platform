import { useCallback, useEffect, useState } from "react";
import { api } from "../api";
import type { Person, Role, User } from "../types";

export const ROLE_HELP: Record<Role, string> = {
  viewer: "can ask questions",
  editor: "can ask questions and request data changes",
  admin: "can also approve changes and manage people",
};
const ROLES = Object.keys(ROLE_HELP) as Role[];

function RoleSelect({ label, value, disabled, onChange }: {
  label: string;
  value: Role;
  disabled?: boolean;
  onChange: (r: Role) => void;
}) {
  return (
    <select aria-label={label} value={value} disabled={disabled} onChange={(e) => onChange(e.target.value as Role)}>
      {ROLES.map((r) => (
        <option key={r}>{r}</option>
      ))}
    </select>
  );
}

export default function PeopleView({ user }: { user: User }) {
  const [people, setPeople] = useState<Person[] | null>(null);
  const [name, setName] = useState("");
  const [username, setUsername] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => setPeople(await api.listPeople()), []);
  useEffect(() => {
    load().catch((e) => setError((e as Error).message));
  }, [load]);

  /** Returns whether it worked. The list is read again either way, so it always shows what is saved. */
  async function run(action: () => Promise<unknown>) {
    let ok = true;
    setError(null);
    try {
      await action();
    } catch (e) {
      ok = false;
      setError((e as Error).message);
    }
    await load().catch(() => undefined);
    return ok;
  }

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (await run(() => api.addEmployee(name.trim(), username.trim(), role))) {
      setName("");
      setUsername("");
      setRole("viewer");
    }
  }

  function remove(p: Person) {
    const effect = p.user_id ? " Their account stays, as a viewer." : "";
    if (confirm(`Remove ${p.name ?? p.username} from the employee list?${effect}`)) run(() => api.removeEmployee(p.employee_id!));
  }

  return (
    <div className="analytics">
      <h2>People</h2>
      <p className="muted">
        Add an employee and choose their role. They get it when they create an account with that username. Anyone who is not
        on the list starts as a viewer.
      </p>
      <form className="inline-form add-person" onSubmit={add}>
        <input aria-label="Name" placeholder="Name" required maxLength={128} value={name}
          onChange={(e) => setName(e.target.value)} />
        <input aria-label="Username" placeholder="Username" required autoCapitalize="none"
          pattern="[A-Za-z0-9_.\-]{2,64}" title="2-64 letters, digits, _ . or -, without spaces" value={username}
          onChange={(e) => setUsername(e.target.value)} />
        <RoleSelect label="Role" value={role} onChange={setRole} />
        <button className="primary">Add employee</button>
      </form>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {people && (
        <div className="table-scroll people">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Username</th>
                <th>Role</th>
                <th>Account</th>
                <th>
                  <span className="sr-only">Remove</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {people.map((p) => {
                const who = p.username;
                return (
                  <tr key={p.user_id ?? p.employee_id}>
                    <td>{p.name ?? who}</td>
                    <td>{who}</td>
                    <td>
                      <RoleSelect label={`Role of ${who}`} value={p.role} disabled={p.user_id === user.id}
                        onChange={(r) =>
                          run(() => (p.user_id ? api.setRole(p.user_id, r) : api.setEmployeeRole(p.employee_id!, r)))
                        } />
                    </td>
                    <td className={p.user_id ? "" : "muted"}>
                      {!p.user_id
                        ? "Not signed up yet"
                        : p.last_seen_at
                          ? `Last seen ${new Date(p.last_seen_at).toLocaleDateString()}`
                          : "Never logged in"}
                    </td>
                    <td>
                      {p.employee_id && p.user_id !== user.id && (
                        <button className="link" aria-label={`Remove ${who}`} onClick={() => remove(p)}>
                          Remove
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      <ul className="role-help muted small">
        {ROLES.map((r) => (
          <li key={r}>
            <strong>{r}</strong> {ROLE_HELP[r]}
          </li>
        ))}
      </ul>
    </div>
  );
}
