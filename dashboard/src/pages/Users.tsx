import { FormEvent, useState } from "react";
import { api, type Role, type User } from "../api/client";
import { Empty, ErrorNote, Modal, PageHeader } from "../components/ui";
import { useAction, useAsync } from "../hooks/useAsync";
import { useAuth } from "../stores/auth";

const ROLE_HELP: Record<Role, string> = {
  admin: "Everything: people, cameras, users, settings",
  teacher: "Sees and marks attendance for their own classes",
  viewer: "Read-only: attendance and reports",
  kiosk: "Only runs a kiosk check-in screen",
};

export function Users() {
  const me = useAuth((s) => s.user);
  const users = useAsync(() => api.users(), []);
  const groups = useAsync(() => api.groups(), []);
  const [editing, setEditing] = useState<User | "new" | null>(null);
  const [pw, setPw] = useState(false);
  const act = useAction();
  const gname = (id: number) => groups.data?.find((g) => g.id === id)?.name ?? `#${id}`;

  return (
    <>
      <PageHeader title="Users">
        <button onClick={() => setPw(true)}>Change my password</button>
        <button onClick={() => confirm("Sign out on every device, including this one?") &&
          act.run(async () => { await api.logoutEverywhere(); useAuth.getState().clear(); })}>Sign out everywhere</button>
        <button className="primary" onClick={() => setEditing("new")}>Add user</button>
      </PageHeader>
      <ErrorNote error={users.error ?? act.error} />
      <section className="card flush">
        {!users.data?.length ? <Empty>{users.loading ? "Loading…" : "No users."}</Empty> : (
          <table>
            <thead><tr><th>User</th><th>Role</th><th>Classes</th><th>Status</th><th /></tr></thead>
            <tbody>
              {users.data.map((u) => (
                <tr key={u.id}>
                  <td><strong>{u.username}</strong><div className="muted small">{u.email ?? ""}</div></td>
                  <td>{u.role}</td>
                  <td>{u.role === "teacher" ? (u.group_ids.map(gname).join(", ") || <span className="badge late">None</span>) : "All"}</td>
                  <td>{u.active ? "Active" : <span className="muted">Disabled</span>}</td>
                  <td className="right">
                    <button className="link" onClick={() => setEditing(u)}>Edit</button>{" "}
                    {u.id !== me?.id && (
                      <button className="link danger" onClick={() => confirm(`Delete user ${u.username}?`) &&
                        act.run(async () => { await api.deleteUser(u.id); users.reload(); })}>Delete</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
      {editing && (
        <UserForm user={editing === "new" ? null : editing} groups={groups.data ?? []} onClose={() => setEditing(null)}
          onSaved={() => { setEditing(null); users.reload(); }} />
      )}
      {pw && <PasswordForm onClose={() => setPw(false)} />}
    </>
  );
}

function UserForm({ user, groups, onClose, onSaved }: {
  user: User | null; groups: { id: number; name: string }[]; onClose: () => void; onSaved: () => void;
}) {
  const [username, setUsername] = useState(user?.username ?? "");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<Role>(user?.role ?? "teacher");
  const [email, setEmail] = useState(user?.email ?? "");
  const [active, setActive] = useState(user?.active ?? true);
  const [gids, setGids] = useState<number[]>(user?.group_ids ?? []);
  const act = useAction();

  async function submit(e: FormEvent) {
    e.preventDefault();
    const ok = await act.run(() => user
      ? api.updateUser(user.id, { role, email: email || null, active, group_ids: gids, ...(password ? { password } : {}) })
      : api.createUser({ username, password, role, email: email || null, group_ids: gids }));
    if (ok) onSaved();
  }

  return (
    <Modal title={user ? `Edit ${user.username}` : "Add user"} onClose={onClose}>
      <form className="form" onSubmit={submit}>
        {!user && <label>Username<input required value={username} onChange={(e) => setUsername(e.target.value)} /></label>}
        <label>{user ? "New password (leave blank to keep)" : "Password"}
          <input type="password" required={!user} value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
        </label>
        <p className="muted small">At least 10 characters.</p>
        <label>Role
          <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {(Object.keys(ROLE_HELP) as Role[]).map((r) => <option key={r} value={r}>{r}: {ROLE_HELP[r]}</option>)}
          </select>
        </label>
        <label>Email (for absence notifications)<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
        {role === "teacher" && (
          <fieldset className="consent">
            <legend>Classes this teacher can see</legend>
            <div className="days">
              {groups.map((g) => (
                <label key={g.id} className="check">
                  <input type="checkbox" checked={gids.includes(g.id)}
                    onChange={(e) => setGids((x) => (e.target.checked ? [...x, g.id] : x.filter((i) => i !== g.id)))} />
                  {g.name}
                </label>
              ))}
              {!groups.length && <span className="muted small">Create classes first.</span>}
            </div>
          </fieldset>
        )}
        {user && <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />Active</label>}
        <ErrorNote error={act.error} />
        <div className="row end">
          <button type="button" onClick={onClose}>Cancel</button>
          <button className="primary" disabled={act.busy}>Save</button>
        </div>
      </form>
    </Modal>
  );
}

function PasswordForm({ onClose }: { onClose: () => void }) {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [done, setDone] = useState(false);
  const act = useAction();
  return (
    <Modal title="Change my password" onClose={onClose}>
      <form className="form" onSubmit={async (e) => { e.preventDefault(); if (await act.attempt(() => api.changePassword(cur, next))) setDone(true); }}>
        <label>Current password<input type="password" required value={cur} onChange={(e) => setCur(e.target.value)} autoComplete="current-password" /></label>
        <label>New password<input type="password" required minLength={10} value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" /></label>
        <ErrorNote error={act.error} />
        {done && <div className="ok">Password changed. Other devices have been signed out.</div>}
        <div className="row end"><button className="primary" disabled={act.busy}>Change</button></div>
      </form>
    </Modal>
  );
}
