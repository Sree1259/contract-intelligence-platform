import { useEffect, useState } from "react";
import { api, type Role, type UserRow } from "../api/client";
import { Card, ErrorBox } from "../components/ui";

const ROLES: Role[] = ["admin", "analyst", "viewer"];

export default function Admin() {
  const [users, setUsers] = useState<UserRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = () => api.users().then(setUsers).catch(e => setError(e.message));
  useEffect(() => { load(); }, []);

  const update = async (u: UserRow, role: Role, active = u.is_active) => {
    setError(null);
    try { await api.updateUser(u.id, role, active); load(); } catch (e) { setError((e as Error).message); }
  };

  return (
    <>
      <h1>Users &amp; roles</h1>
      <ErrorBox error={error} />
      <Card title="Role-based access control">
        <p className="muted">admin: everything · analyst: read, upload, run agents, search · viewer: read and search</p>
        <table>
          <thead><tr><th>Email</th><th>Name</th><th>Role</th><th>Active</th></tr></thead>
          <tbody>{users.map(u => (
            <tr key={u.id}>
              <td>{u.email}</td><td>{u.full_name}</td>
              <td><select value={u.role} onChange={e => update(u, e.target.value as Role)}>
                {ROLES.map(r => <option key={r}>{r}</option>)}</select></td>
              <td><input type="checkbox" checked={u.is_active} onChange={e => update(u, u.role, e.target.checked)} /></td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
    </>
  );
}
