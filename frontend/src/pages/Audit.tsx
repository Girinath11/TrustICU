import { useEffect, useState } from "react";
import { api, ApiError, download, ROLE_LABEL, type Role } from "../api";
import Icon from "../components/Icon";
import PageTitle from "../components/PageTitle";
import { fmtTime } from "../format";

interface Entry {
  id: number;
  ts: string;
  user: string;
  role: Role | null;
  action: string;
  target: string | null;
  detail: string | null;
}

const ACTIONS: Record<string, string> = {
  login: "Signed in",
  view_patient: "Opened patient record",
  ack_alert: "Signed off alert",
  add_note: "Wrote note",
  print_handover: "Opened handover report",
  update_settings: "Changed settings",
  create_user: "Created account",
  update_user: "Changed account",
  login_failed: "Failed sign-in",
  account_locked: "Account locked",
  unlock_user: "Unlocked account",
  change_password: "Changed own password",
  enable_2fa: "Turned on two-factor sign-in",
  disable_2fa: "Turned off two-factor sign-in",
  reset_2fa: "Reset someone's two-factor sign-in",
  update_security: "Changed security policy",
  grant_support: "Granted support access",
  revoke_support: "Revoked support access",
  support_login: "Support engineer signed in",
  verify_audit: "Checked audit log seals",
  export_audit: "Exported audit log",
};

export default function AuditPage() {
  const [rows, setRows] = useState<Entry[] | null>(null);
  const [action, setAction] = useState("");
  const [check, setCheck] = useState<{ checked: number; altered: number; altered_ids: number[] } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const verify = () => {
    setMsg(null);
    api<{ checked: number; altered: number; altered_ids: number[] }>("/api/security/audit/verify")
      .then(setCheck)
      .catch((e) => setMsg(e instanceof ApiError ? e.message : "Could not check the seals"));
  };
  const exportCsv = () => {
    setMsg(null);
    download("/api/security/audit/export", "trusticu-audit.csv").catch((e) => setMsg(e instanceof ApiError ? e.message : "Export failed"));
  };

  useEffect(() => {
    setRows(null);
    api<Entry[]>(`/api/audit?limit=300${action ? `&action=${action}` : ""}`).then(setRows);
  }, [action]);

  return (
    <div className="page">
      <PageTitle title="Audit Log" />
      <section className="card">
        <div className="card-head">
          <h2>Who did what</h2>
          <div className="row-actions">
            <button className="ghost small" onClick={verify}>
              <Icon name="shield" size={14} /> Check seals
            </button>
            <button className="ghost small" onClick={exportCsv}>
              <Icon name="download" size={14} /> Export CSV
            </button>
          <select value={action} onChange={(e) => setAction(e.target.value)} aria-label="Filter by action">
            <option value="">All actions</option>
            {Object.entries(ACTIONS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          </div>
        </div>
        {check && (
          <p className={check.altered ? "sec-result bad" : "sec-result ok"}>
            <Icon name={check.altered ? "alert" : "check"} size={16} />
            {check.altered
              ? `${check.altered} of ${check.checked} entries were changed after they were written (entries ${check.altered_ids.join(", ")}).`
              : `All ${check.checked} entries are intact: each one still matches the seal it was given when it was written.`}
          </p>
        )}
        {msg && <p className="error">{msg}</p>}
        {!rows ? (
          <p className="muted">Loading…</p>
        ) : rows.length === 0 ? (
          <p className="muted">Nothing recorded yet.</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Who</th>
                  <th>Action</th>
                  <th>On</th>
                  <th>Details</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td className="muted nowrap">{fmtTime(r.ts)}</td>
                    <td>
                      {r.user} {r.role && <span className="muted small">· {ROLE_LABEL[r.role]}</span>}
                    </td>
                    <td>{ACTIONS[r.action] ?? r.action}</td>
                    <td>{r.target ?? ""}</td>
                    <td className="muted small">{r.detail ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <p className="muted small" style={{ marginTop: 10 }}>
          Times are real clock times. Patient readings use the replayed monitor clock, so the two differ. Each entry is sealed with a
          keyed hash when it is written, so an edit made directly in the database shows up when you check the seals.
        </p>
      </section>
    </div>
  );
}
