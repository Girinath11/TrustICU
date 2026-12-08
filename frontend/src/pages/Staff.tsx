import { useEffect, useState, type FormEvent } from "react";
import { api, ApiError, jsonBody, STAFF_ROLES, type Role, type User } from "../api";
import PageTitle from "../components/PageTitle";

const EMPTY = { name: "", email: "", role: "nurse" as Role, password: "" };

export default function StaffPage({ me }: { me: User }) {
  const [staff, setStaff] = useState<User[] | null>(null);
  const [form, setForm] = useState(EMPTY);
  const [error, setError] = useState<string | null>(null);

  const load = () => api<User[]>("/api/staff").then(setStaff);
  useEffect(() => {
    load();
  }, []);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      await api("/api/staff", { method: "POST", ...jsonBody(form) });
      setForm(EMPTY);
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add the account");
    }
  };

  const patch = async (u: User, body: Partial<{ role: Role; active: boolean; password: string }>) => {
    try {
      await api(`/api/staff/${u.id}`, { method: "PATCH", ...jsonBody(body) });
      load();
    } catch (err) {
      window.alert(err instanceof ApiError ? err.message : "Could not update the account");
    }
  };

  const reset = (u: User) => {
    const pw = window.prompt(`New password for ${u.name} (at least 10 characters, with a number or symbol)`);
    if (pw) patch(u, { password: pw });
  };

  return (
    <div className="page">
      <PageTitle title="Staff" />
      <div className="trio staff-layout">
        <section className="card">
          <div className="card-head">
            <h2>Accounts at this hospital</h2>
          </div>
          {!staff ? (
            <p className="muted">Loading…</p>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Name</th>
                    <th>Email</th>
                    <th>Role</th>
                    <th>Status</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {staff.map((u) => (
                    <tr key={u.id} className={u.active ? "" : "inactive-row"}>
                      <td>
                        <strong>{u.name}</strong>
                        {u.id === me.id && <span className="muted small"> (you)</span>}
                      </td>
                      <td className="muted">{u.email}</td>
                      <td>
                        <select value={u.role} disabled={u.id === me.id} onChange={(e) => patch(u, { role: e.target.value as Role })} aria-label={`Role for ${u.name}`}>
                          {Object.entries(STAFF_ROLES).map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <span className={`pill ${u.active ? "ok" : "off"}`}>{u.active ? "Active" : "Deactivated"}</span>
                      </td>
                      <td className="row-actions">
                        <button className="ghost small" onClick={() => reset(u)}>
                          Reset password
                        </button>
                        {u.id !== me.id && (
                          <button className="ghost small" onClick={() => patch(u, { active: !u.active })}>
                            {u.active ? "Deactivate" : "Reactivate"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-head">
            <h2>Add a staff member</h2>
          </div>
          <form className="stack-form" onSubmit={add}>
            <label>
              Full name
              <input required minLength={2} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            </label>
            <label>
              Email
              <input required type="email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
            </label>
            <label>
              Role
              <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
                {Object.entries(STAFF_ROLES).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Temporary password <span className="muted small">(10+ characters, with a number or symbol)</span>
              <input required minLength={10} type="password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            </label>
            {error && <p className="error">{error}</p>}
            <button type="submit">Add account</button>
          </form>
          <ul className="plain role-notes muted small">
            <li><strong>Administrator</strong>: everything, plus staff, settings and the audit log.</li>
            <li><strong>Doctor</strong> and <strong>Nurse</strong>: see patients, sign off alerts, write notes and print handovers.</li>
          </ul>
        </section>
      </div>
    </div>
  );
}
