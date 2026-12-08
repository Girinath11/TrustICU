import { useEffect, useState, type FormEvent } from "react";
import QRCode from "qrcode";
import { api, ApiError, jsonBody, ROLE_LABEL, type Role, type User } from "../api";
import Icon from "../components/Icon";
import PageTitle from "../components/PageTitle";
import { fmtTime } from "../format";

interface MySecurity {
  totp_enabled: boolean;
  two_factor_required: boolean;
  last_login_at: string | null;
  password_changed_at: string | null;
  password_rules: string[];
}
interface Grant {
  id: number;
  reason: string;
  granted_by: string | null;
  created_at: string;
  expires_at: string;
  used_at: string | null;
  revoked_at: string | null;
  state: "active" | "expired" | "revoked";
  code?: string;
}
interface StaffRow {
  id: number;
  name: string;
  email: string;
  role: Role;
  active: boolean;
  totp_enabled: boolean;
  locked_until: string | null;
  last_login_at: string | null;
}
interface Overview {
  deployment: "shared" | "on_premise";
  https: boolean;
  policy: {
    require_admin_2fa: boolean;
    idle_timeout_minutes: number;
    max_failed_logins: number;
    lockout_minutes: number;
    password_rules: string[];
  };
  encryption: {
    algorithm: string;
    master_key_id: string;
    master_key_source: string;
    hospital_key_created: string | null;
    hospital_key_wrapped_by: string | null;
    patients_total: number;
    patients_encrypted: number;
    fields: string[];
  };
  staff: StaffRow[];
  support_grants: Grant[];
}
interface Sample {
  stored: { mrn: string; display_name: string };
  decrypted: { mrn: string; display_name: string };
}

const errText = (e: unknown, fallback: string) => (e instanceof ApiError ? e.message : fallback);

export default function SecurityPage({ me }: { me: User }) {
  const isAdmin = me.role === "admin";
  const [mine, setMine] = useState<MySecurity | null>(null);
  const [ov, setOv] = useState<Overview | null>(null);

  const loadMine = () => api<MySecurity>("/api/security/me").then(setMine);
  const loadOv = () => (isAdmin ? api<Overview>("/api/security/overview").then(setOv) : Promise.resolve());
  useEffect(() => {
    loadMine();
    loadOv();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="page">
      <PageTitle title="Security" />
      {isAdmin && ov && <Summary ov={ov} />}
      <div className="sec-grid">
        <TwoFactor me={me} mine={mine} onChange={() => (loadMine(), loadOv())} />
        <ChangePassword rules={mine?.password_rules ?? []} onDone={loadMine} />
      </div>
      {isAdmin && ov && (
        <>
          <div className="sec-grid">
            <Policy ov={ov} myTotp={!!mine?.totp_enabled} onSaved={loadOv} />
            <Encryption ov={ov} />
          </div>
          <StaffSignIn ov={ov} me={me} onChange={loadOv} />
          <SupportAccess ov={ov} onChange={loadOv} />
        </>
      )}
    </div>
  );
}

// --------------------------------------------------------------------------- summary tiles
function Summary({ ov }: { ov: Overview }) {
  const admins = ov.staff.filter((s) => s.role === "admin" && s.active);
  const admins2fa = admins.filter((s) => s.totp_enabled).length;
  const locked = ov.staff.filter((s) => s.locked_until).length;
  const activeGrants = ov.support_grants.filter((g) => g.state === "active").length;
  const enc = ov.encryption;
  return (
    <>
      <p className="info-box sec-mode">
        <Icon name="shield" size={16} />{" "}
        {ov.deployment === "on_premise" ? (
          <>
            <strong>On-premise install.</strong> This server runs inside your hospital's network, and your hospital holds the master
            key. Nobody outside, including the vendor, can read the data without it.
          </>
        ) : (
          <>
            <strong>Shared server for several clinics.</strong> Each clinic is kept apart on every request and has its own
            encryption key, so one clinic's key can never open another clinic's records.
          </>
        )}
      </p>
      <div className="sec-tiles">
        <Tile
          icon="lock"
          title="Encryption at rest"
          value={`${enc.patients_encrypted}/${enc.patients_total}`}
          sub={`patient records, ${enc.algorithm}`}
          ok={enc.patients_encrypted === enc.patients_total}
        />
        <Tile
          icon="phone"
          title="Two-factor sign-in"
          value={`${admins2fa}/${admins.length}`}
          sub={ov.policy.require_admin_2fa ? "admins, required by policy" : "admins have it on"}
          ok={admins2fa === admins.length}
        />
        <Tile
          icon="key"
          title="Sign-in protection"
          value={locked ? `${locked} locked` : "On"}
          sub={`${ov.policy.max_failed_logins} wrong tries lock for ${ov.policy.lockout_minutes} min`}
          ok={locked === 0}
        />
        <Tile
          icon="users"
          title="Support access"
          value={activeGrants ? `${activeGrants} open` : "Closed"}
          sub="vendor sees nothing unless you grant it"
          ok={activeGrants === 0}
        />
      </div>
    </>
  );
}

function Tile({ icon, title, value, sub, ok }: { icon: string; title: string; value: string; sub: string; ok: boolean }) {
  return (
    <section className="card sec-tile">
      <span className={`sec-ico ${ok ? "ok" : "warn"}`}>
        <Icon name={icon} size={20} />
      </span>
      <div>
        <h3>{title}</h3>
        <strong>{value}</strong>
        <small className="muted">{sub}</small>
      </div>
    </section>
  );
}

// --------------------------------------------------------------------------- my two-factor sign-in
function TwoFactor({ me, mine, onChange }: { me: User; mine: MySecurity | null; onChange: () => void }) {
  const [setup, setSetup] = useState<{ secret: string; uri: string; qr: string } | null>(null);
  const [code, setCode] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  const start = async () => {
    setMsg(null);
    try {
      const s = await api<{ secret: string; uri: string }>("/api/security/2fa/setup", { method: "POST" });
      const qr = await QRCode.toDataURL(s.uri, { margin: 1, width: 184, color: { dark: "#1d2b25", light: "#ffffff" } });
      setSetup({ ...s, qr });
      setCode("");
    } catch (e) {
      setMsg(errText(e, "Could not start set-up"));
    }
  };
  const confirm = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await api("/api/security/2fa/enable", { method: "POST", ...jsonBody({ code }) });
      setSetup(null);
      setMsg("Two-factor sign-in is on. Next time you sign in, enter the code from your app after your password.");
      onChange();
    } catch (err) {
      setMsg(errText(err, "That code did not work"));
    }
  };
  const turnOff = async () => {
    const password = window.prompt("Enter your password to turn off two-factor sign-in");
    if (!password) return;
    try {
      await api("/api/security/2fa/disable", { method: "POST", ...jsonBody({ password }) });
      setMsg("Two-factor sign-in is off.");
      onChange();
    } catch (err) {
      setMsg(errText(err, "Could not turn it off"));
    }
  };

  return (
    <section className="card">
      <div className="card-head">
        <h2>Two-factor sign-in</h2>
        {mine && <span className={`pill ${mine.totp_enabled ? "ok" : "off"}`}>{mine.totp_enabled ? "On" : "Off"}</span>}
      </div>
      <p className="muted">
        After your password, sign-in also asks for a 6-digit code from an authenticator app on your phone (Google Authenticator,
        Microsoft Authenticator and others). A stolen password alone is then not enough.
      </p>
      {mine?.two_factor_required && !mine.totp_enabled && (
        <p className="sec-result bad">
          <Icon name="alert" size={16} /> Your hospital requires this for administrators.
        </p>
      )}
      {setup ? (
        <form className="sec-setup" onSubmit={confirm}>
          <img src={setup.qr} alt="QR code to add TrustICU to your authenticator app" width={184} height={184} />
          <div className="stack-form">
            <ol className="plain small">
              <li>Open your authenticator app and scan this code.</li>
              <li>
                No camera? Enter this key instead: <code className="sec-key">{setup.secret.match(/.{1,4}/g)?.join(" ")}</code>
              </li>
              <li>Type the 6-digit code it shows for {me.email}.</li>
            </ol>
            <label>
              Code from the app
              <input inputMode="numeric" autoComplete="one-time-code" maxLength={7} value={code} onChange={(e) => setCode(e.target.value)} required />
            </label>
            <div className="row-actions start">
              <button type="submit">Turn on</button>
              <button type="button" className="ghost" onClick={() => setSetup(null)}>
                Cancel
              </button>
            </div>
          </div>
        </form>
      ) : mine?.totp_enabled ? (
        <button className="ghost" onClick={turnOff}>
          Turn off
        </button>
      ) : (
        <button onClick={start}>Set up two-factor sign-in</button>
      )}
      {msg && <p className="muted small sec-msg">{msg}</p>}
      {mine?.last_login_at && <p className="muted small">Your last sign-in: {fmtTime(mine.last_login_at)}</p>}
    </section>
  );
}

// --------------------------------------------------------------------------- change my password
function ChangePassword({ rules, onDone }: { rules: string[]; onDone: () => void }) {
  const [cur, setCur] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (next !== again) {
      setMsg({ ok: false, text: "The two new passwords do not match." });
      return;
    }
    try {
      await api("/api/auth/password", { method: "POST", ...jsonBody({ current_password: cur, new_password: next }) });
      setCur("");
      setNext("");
      setAgain("");
      setMsg({ ok: true, text: "Password changed." });
      onDone();
    } catch (err) {
      setMsg({ ok: false, text: errText(err, "Could not change the password") });
    }
  };
  const checks = [
    next.length >= 10,
    /[A-Za-z]/.test(next) && /[^A-Za-z]/.test(next),
  ];

  return (
    <section className="card">
      <div className="card-head">
        <h2>Change my password</h2>
      </div>
      <form className="stack-form" onSubmit={submit}>
        <label>
          Current password
          <input type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} required />
        </label>
        <label>
          New password
          <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required />
        </label>
        <label>
          New password again
          <input type="password" autoComplete="new-password" value={again} onChange={(e) => setAgain(e.target.value)} required />
        </label>
        <ul className="sec-rules small">
          {rules.map((r, i) => (
            <li key={r} className={i < checks.length && next ? (checks[i] ? "ok" : "bad") : ""}>
              <Icon name="check" size={13} /> {r}
            </li>
          ))}
        </ul>
        {msg && <p className={msg.ok ? "sec-result ok" : "error"}>{msg.text}</p>}
        <button type="submit">Change password</button>
      </form>
    </section>
  );
}

// --------------------------------------------------------------------------- hospital policy
function Policy({ ov, myTotp, onSaved }: { ov: Overview; myTotp: boolean; onSaved: () => void }) {
  const [req, setReq] = useState(ov.policy.require_admin_2fa);
  const [idle, setIdle] = useState(ov.policy.idle_timeout_minutes);
  const [msg, setMsg] = useState<string | null>(null);
  const save = async () => {
    try {
      await api("/api/security/policy", { method: "PUT", ...jsonBody({ require_admin_2fa: req, idle_timeout_minutes: idle }) });
      setMsg("Saved.");
      onSaved();
    } catch (e) {
      setMsg(errText(e, "Could not save"));
    }
    window.setTimeout(() => setMsg(null), 4000);
  };
  return (
    <section className="card">
      <div className="card-head">
        <h2>Hospital security policy</h2>
      </div>
      <label className="sec-toggle">
        <input type="checkbox" checked={req} onChange={(e) => setReq(e.target.checked)} />
        <span>
          <strong>Require two-factor sign-in for administrators</strong>
          <small className="muted">Admins without it can still see patients, but not Staff or the Audit Log.{!myTotp && " Turn yours on first."}</small>
        </span>
      </label>
      <label className="sec-field">
        <span>
          <strong>Sign out idle screens after</strong>
          <small className="muted">Protects shared ward computers left signed in.</small>
        </span>
        <select value={idle} onChange={(e) => setIdle(Number(e.target.value))}>
          {[5, 10, 15, 30, 60, 120].map((m) => (
            <option key={m} value={m}>
              {m} minutes
            </option>
          ))}
        </select>
      </label>
      <div className="sec-fixed small muted">
        <p>
          <strong>Always on:</strong> {ov.policy.max_failed_logins} wrong passwords lock the account for {ov.policy.lockout_minutes}{" "}
          minutes. New passwords must follow the password rules. Every sign-in, failed sign-in, record opened and setting changed
          goes to the sealed audit log.
        </p>
      </div>
      <div className="form-actions">
        <button onClick={save}>Save policy</button>
        {msg && <span className="muted">{msg}</span>}
      </div>
    </section>
  );
}

// --------------------------------------------------------------------------- encryption
function Encryption({ ov }: { ov: Overview }) {
  const [sample, setSample] = useState<Sample | null>(null);
  const [show, setShow] = useState(false);
  const enc = ov.encryption;
  const reveal = () => {
    setShow((s) => !s);
    if (!sample) api<Sample | null>("/api/security/encryption/sample").then((s) => setSample(s));
  };
  return (
    <section className="card">
      <div className="card-head">
        <h2>Encryption at rest</h2>
        <span className="pill ok">{enc.algorithm}</span>
      </div>
      <dl className="sec-dl">
        <dt>Encrypted fields</dt>
        <dd>{enc.fields.join(", ")}</dd>
        <dt>Your hospital's key</dt>
        <dd>
          Own data key{enc.hospital_key_created ? `, created ${fmtTime(enc.hospital_key_created)}` : ""}. Stored only wrapped by the
          master key.
        </dd>
        <dt>Master key</dt>
        <dd>
          <code>{enc.master_key_id}</code> from the {enc.master_key_source}, never stored in the database
        </dd>
        <dt>In transit</dt>
        <dd>{ov.https ? "HTTPS with strict transport security" : "HTTPS through the hospital's reverse proxy in production (local demo runs on http)"}</dd>
      </dl>
      <button className="ghost small" onClick={reveal}>
        <Icon name="lock" size={14} /> {show ? "Hide" : "Show"} what a stolen database copy would contain
      </button>
      {show && sample && (
        <div className="sec-compare">
          <div>
            <small className="muted">Stored in the database</small>
            <code>{sample.stored.display_name}</code>
            <code>{sample.stored.mrn}</code>
          </div>
          <div>
            <small className="muted">What signed-in staff see</small>
            <strong>{sample.decrypted.display_name}</strong>
            <span>{sample.decrypted.mrn}</span>
          </div>
        </div>
      )}
    </section>
  );
}

// --------------------------------------------------------------------------- staff sign-in status
function StaffSignIn({ ov, me, onChange }: { ov: Overview; me: User; onChange: () => void }) {
  const [msg, setMsg] = useState<string | null>(null);
  const act = async (path: string, done: string) => {
    try {
      await api(path, { method: "POST" });
      setMsg(done);
      onChange();
    } catch (e) {
      setMsg(errText(e, "That did not work"));
    }
  };
  return (
    <section className="card sec-wide">
      <div className="card-head">
        <h2>Staff sign-in status</h2>
        {msg && <span className="muted small">{msg}</span>}
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Role</th>
              <th>Two-factor</th>
              <th>Sign-in</th>
              <th>Last sign-in</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {ov.staff.map((s) => (
              <tr key={s.id} className={s.active ? "" : "inactive-row"}>
                <td>
                  <strong>{s.name}</strong>
                  {s.id === me.id && <span className="muted small"> (you)</span>}
                  <span className="muted small sec-sub">{s.email}</span>
                </td>
                <td>{ROLE_LABEL[s.role]}</td>
                <td>
                  <span className={`pill ${s.totp_enabled ? "ok" : s.role === "admin" && ov.policy.require_admin_2fa ? "high" : "off"}`}>
                    {s.totp_enabled ? "On" : "Off"}
                  </span>
                </td>
                <td>
                  {s.locked_until ? (
                    <span className="pill high">Locked until {fmtTime(s.locked_until)}</span>
                  ) : (
                    <span className={`pill ${s.active ? "ok" : "off"}`}>{s.active ? "Allowed" : "Deactivated"}</span>
                  )}
                </td>
                <td className="muted nowrap">{s.last_login_at ? fmtTime(s.last_login_at) : "never"}</td>
                <td className="row-actions">
                  {s.locked_until && (
                    <button className="ghost small" onClick={() => act(`/api/security/users/${s.id}/unlock`, `${s.name} unlocked.`)}>
                      Unlock
                    </button>
                  )}
                  {s.totp_enabled && s.id !== me.id && (
                    <button
                      className="ghost small"
                      onClick={() =>
                        window.confirm(`Reset two-factor sign-in for ${s.name}? Use this when they lost their phone.`) &&
                        act(`/api/security/users/${s.id}/reset-2fa`, `Two-factor sign-in reset for ${s.name}.`)
                      }
                    >
                      Reset 2FA
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

// --------------------------------------------------------------------------- vendor support access
function SupportAccess({ ov, onChange }: { ov: Overview; onChange: () => void }) {
  const [minutes, setMinutes] = useState(60);
  const [reason, setReason] = useState("");
  const [created, setCreated] = useState<Grant | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const grant = async (e: FormEvent) => {
    e.preventDefault();
    setMsg(null);
    try {
      const g = await api<Grant>("/api/security/support-grants", { method: "POST", ...jsonBody({ minutes, reason }) });
      setCreated(g);
      setReason("");
      onChange();
    } catch (err) {
      setMsg(errText(err, "Could not grant access"));
    }
  };
  const revoke = async (g: Grant) => {
    try {
      await api(`/api/security/support-grants/${g.id}/revoke`, { method: "POST" });
      if (created?.id === g.id) setCreated(null);
      onChange();
    } catch (err) {
      setMsg(errText(err, "Could not revoke"));
    }
  };

  return (
    <section className="card sec-wide">
      <div className="card-head">
        <h2>Vendor support access</h2>
      </div>
      <p className="muted">
        TrustICU's support team cannot see your hospital. When you need help, grant them a time-limited, read-only code here. They
        can open only your hospital, cannot change anything, appear in your audit log by name, and lose access when the time runs out
        or you revoke it.
      </p>
      <form className="sec-grant" onSubmit={grant}>
        <label>
          Reason
          <input type="text" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. Check why bed 4 alerts are late" minLength={3} required />
        </label>
        <label>
          For
          <select value={minutes} onChange={(e) => setMinutes(Number(e.target.value))}>
            {[15, 30, 60, 120, 240].map((m) => (
              <option key={m} value={m}>
                {m < 60 ? `${m} minutes` : `${m / 60} hour${m > 60 ? "s" : ""}`}
              </option>
            ))}
          </select>
        </label>
        <button type="submit">Grant access</button>
      </form>
      {msg && <p className="error">{msg}</p>}
      {created?.code && (
        <div className="sec-code">
          <span>Give this code to the support engineer. It is shown only once.</span>
          <code>{created.code}</code>
          <small className="muted">Valid until {fmtTime(created.expires_at)}. They enter it on the sign-in page under "Support engineer?".</small>
        </div>
      )}
      {ov.support_grants.length > 0 && (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Granted</th>
                <th>By</th>
                <th>Reason</th>
                <th>Until</th>
                <th>Used</th>
                <th>Status</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {ov.support_grants.map((g) => (
                <tr key={g.id}>
                  <td className="muted nowrap">{fmtTime(g.created_at)}</td>
                  <td>{g.granted_by}</td>
                  <td>{g.reason}</td>
                  <td className="nowrap">{fmtTime(g.expires_at)}</td>
                  <td className="muted">{g.used_at ? fmtTime(g.used_at) : "not yet"}</td>
                  <td>
                    <span className={`pill ${g.state === "active" ? "elevated" : "off"}`}>
                      {g.state === "active" ? "Open" : g.state === "revoked" ? "Revoked" : "Expired"}
                    </span>
                  </td>
                  <td className="row-actions">
                    {g.state === "active" && (
                      <button className="ghost small" onClick={() => revoke(g)}>
                        Revoke now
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
  );
}
