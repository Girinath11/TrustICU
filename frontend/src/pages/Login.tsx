import { useEffect, useState, type FormEvent } from "react";
import { api, login, loginMfa, supportLogin, type User } from "../api";
import Ecg from "../components/Ecg";

const DEMO_PASSWORD = "trusticu-demo";

export default function LoginPage({ onLogin, notice }: { onLogin: (u: User) => void; notice?: string | null }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [demo, setDemo] = useState<{ name: string; domain: string }[]>([]);
  const [demoDomain, setDemoDomain] = useState("");
  // password -> (mfa when the account has two-factor sign-in); or a support engineer's access code
  const [mode, setMode] = useState<"password" | "mfa" | "support">("password");
  const [mfaToken, setMfaToken] = useState("");
  const [code, setCode] = useState("");

  useEffect(() => {
    api<{ name: string; domain: string }[]>("/api/auth/demo-hospitals")
      .then((d) => {
        setDemo(d);
        if (d.length) setDemoDomain(d[0].domain);
      })
      .catch(() => {});
  }, []);
  const fill = (role: string) => {
    setEmail(`${role}@${demoDomain}`);
    setPassword(DEMO_PASSWORD);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (mode === "mfa") onLogin(await loginMfa(mfaToken, code));
      else if (mode === "support") onLogin(await supportLogin(code));
      else {
        const out = await login(email, password);
        if ("mfaToken" in out) {
          setMfaToken(out.mfaToken);
          setCode("");
          setMode("mfa");
        } else onLogin(out);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  const switchMode = (m: "password" | "support") => {
    setMode(m);
    setCode("");
    setError(null);
  };

  return (
    <div className="login-screen split">
      <section className="login-hero">
        <div className="login-logo">
          <i>
            <svg viewBox="0 0 24 24" width="22" height="22" aria-hidden>
              <path
                d="M3 13h4l2-5 3 10 2-5h7"
                stroke="white"
                strokeWidth="2.2"
                fill="none"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </i>
          TrustICU
        </div>
        <div>
          <h2>
            Every bed, every heartbeat, <em>one calm screen.</em>
          </h2>
          <p className="lead">
            Live bedside vitals and an AI early-warning score for each ICU
            patient, so the sickest patient is never the quietest one.
          </p>
          <ul className="login-features">
            <li>Live monitors streamed from every bed</li>
            <li>
              Mortality risk from an ensemble of deep learning and boosted trees
            </li>
            <li>Alerts, shift handover and model monitoring in one place</li>
            <li>Encrypted patient data, two-factor sign-in and a tamper-evident audit log</li>
          </ul>
        </div>
        <div className="float-stage" aria-hidden>
          <div className="float-card f1">
            <small>Heart rate</small>
            <strong>
              78<span>bpm</span>
            </strong>
            <Ecg />
          </div>
          <div className="float-card f2">
            <small>Mortality risk · ICU-04</small>
            <strong>
              12<span>% and falling</span>
            </strong>
            <div className="risk-mini">
              {[30, 26, 24, 21, 18, 15, 13, 12].map((h, i) => (
                <i key={i} style={{ height: `${h + 4}px` }} />
              ))}
            </div>
          </div>
          <div className="float-card f3">
            <small>SpO2</small>
            <strong>
              97<span>%</span>
            </strong>
          </div>
        </div>
      </section>
      <div className="login-side">
        <form className="login-card" onSubmit={submit}>
          <div className="login-brand">
            <svg viewBox="0 0 32 32" width="34" height="34" aria-hidden>
              <rect width="32" height="32" rx="8" fill="var(--accent)" />
              <path
                d="M5 17h6l3-7 4 13 3-6h6"
                stroke="white"
                strokeWidth="2.5"
                fill="none"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
            <div>
              <h1>TrustICU</h1>
              <p className="muted">
                {mode === "mfa" ? "Two-factor sign-in" : mode === "support" ? "Support access" : "Sign in to your hospital"}
              </p>
            </div>
          </div>
          {mode === "password" && (
            <>
          <label>
            Email
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label>
            Password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
            </>
          )}
          {mode === "mfa" && (
            <label>
              6-digit code from your authenticator app
              <input
                inputMode="numeric"
                autoComplete="one-time-code"
                pattern="[0-9 ]{6,7}"
                maxLength={7}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                autoFocus
                required
              />
            </label>
          )}
          {mode === "support" && (
            <>
              <p className="muted small">
                For TrustICU support engineers. A hospital administrator creates a one-time code on their Security page. It gives
                read-only access to that hospital only, until it expires or is revoked, and everything you open is in their audit
                log.
              </p>
              <label>
                Support access code
                <input type="text" value={code} onChange={(e) => setCode(e.target.value)} placeholder="SUP-XXXX-XXXX-XXXX" autoFocus required />
              </label>
            </>
          )}
          {notice && !error && <p className="info-box login-notice">{notice}</p>}
          {error && <p className="error">{error}</p>}
          <button type="submit" disabled={busy}>
            {busy ? "Signing in…" : mode === "mfa" ? "Verify and sign in" : "Sign in"}
          </button>
          {mode !== "password" ? (
            <button type="button" className="link login-switch" onClick={() => switchMode("password")}>
              Back to email and password
            </button>
          ) : (
            <button type="button" className="link login-switch" onClick={() => switchMode("support")}>
              Support engineer? Use an access code
            </button>
          )}
          {mode === "password" && demo.length > 0 && (
            <div className="demo-hint">
              <p>
                Try a demo hospital (password <code>{DEMO_PASSWORD}</code>):
              </p>
              <select
                value={demoDomain}
                onChange={(e) => setDemoDomain(e.target.value)}
                aria-label="Demo hospital"
              >
                {demo.map((h) => (
                  <option key={h.domain} value={h.domain}>
                    {h.name}
                  </option>
                ))}
              </select>
              <div className="demo-roles">
                {["admin", "doctor", "nurse"].map((r) => (
                  <button
                    key={r}
                    type="button"
                    className="ghost small"
                    onClick={() => fill(r)}
                  >
                    {r[0].toUpperCase() + r.slice(1)}
                  </button>
                ))}
              </div>
            </div>
          )}
        </form>
        <p className="login-foot muted">
          Research prototype. Not a medical device.
        </p>
      </div>
    </div>
  );
}
