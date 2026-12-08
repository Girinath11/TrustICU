import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { api, ROLE_LABEL, type Alert, type User } from "../api";
import { fmtClock } from "../format";
import { useLive, useLiveStatus } from "../live";
import Icon from "./Icon";
import Ecg from "./Ecg";

interface SearchRow {
  stay_id: number;
  bed: string | null;
  name: string;
  mrn: string;
}

const NAV: { to: string; label: string; icon: string; end?: boolean; badge?: boolean; adminOnly?: boolean; staffOnly?: boolean }[] = [
  { to: "/", label: "Dashboard", icon: "dashboard", end: true },
  { to: "/beds", label: "ICU Beds", icon: "bed" },
  { to: "/patients", label: "Patients", icon: "patients" },
  { to: "/alerts", label: "Alerts", icon: "bell", badge: true },
  { to: "/handover", label: "Handover", icon: "clipboard" },
  { to: "/model", label: "Risk Model", icon: "chart" },
  { to: "/monitoring", label: "Monitoring", icon: "pulse" },
  { to: "/staff", label: "Staff", icon: "users", adminOnly: true },
  { to: "/audit", label: "Audit Log", icon: "clipboard-check", adminOnly: true },
  { to: "/security", label: "Security", icon: "shield", staffOnly: true },
  { to: "/settings", label: "Settings", icon: "settings" },
];

function initials(name: string) {
  return name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0].toUpperCase())
    .join("");
}

export default function Layout({ user, onLogout, children }: { user: User; onLogout: () => void; children: ReactNode }) {
  const connected = useLiveStatus();
  const navigate = useNavigate();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(false);
  const [clock, setClock] = useState<string | null>(null);
  const [openAlerts, setOpenAlerts] = useState(0);
  const [toasts, setToasts] = useState<Alert[]>([]);
  const [needs2fa, setNeeds2fa] = useState(false);
  useEffect(() => {
    if (user.role !== "admin") return;
    api<{ totp_enabled: boolean; two_factor_required: boolean }>("/api/security/me")
      .then((s) => setNeeds2fa(s.two_factor_required && !s.totp_enabled))
      .catch(() => {});
  }, [user, location.pathname]);

  const refreshCount = useRef(0);
  const loadCount = () => {
    window.clearTimeout(refreshCount.current);
    refreshCount.current = window.setTimeout(() => {
      api<Alert[]>("/api/alerts").then((a) => setOpenAlerts(a.length)).catch(() => {});
    }, 500);
  };
  useEffect(loadCount, [location.pathname]);
  useEffect(() => {
    window.addEventListener("trusticu:alerts-changed", loadCount);
    return () => window.removeEventListener("trusticu:alerts-changed", loadCount);
  }, []);

  useEffect(() => {
    // close the drawer on phones after navigating
    if (window.innerWidth < 900) setCollapsed(true);
  }, [location.pathname]);

  useLive((events) => {
    for (const e of events) {
      if (e.type === "vitals") setClock((c) => (c == null || e.ts > c ? e.ts : c));
      if (e.type === "adt") loadCount();
      if (e.type === "alert") {
        loadCount();
        if (e.severity === "critical") {
          setToasts((t) => [e, ...t].slice(0, 3));
          window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== e.id)), 8000);
        }
      }
    }
  });

  return (
    <div className={`shell ${collapsed ? "collapsed" : ""}`}>
      <aside className="sidebar">
        <Link to="/" className="sidebar-brand">
          <Icon name="pulse" size={26} />
          <span>TrustICU</span>
        </Link>
        <Ecg />
        <div className="profile">
          <div className="avatar large">{initials(user.name)}</div>
          <strong>{user.name}</strong>
          <span>{ROLE_LABEL[user.role]}</span>
          <span className="profile-hospital">{user.hospital.name}</span>
        </div>
        <nav className="side-nav">
          {NAV.filter((n) => (!n.adminOnly || user.role === "admin") && (!n.staffOnly || user.role !== "support")).map((n) => (
            <NavLink key={n.to} to={n.to} end={n.end}>
              <Icon name={n.icon} />
              <span className="grow">{n.label}</span>
              {n.badge && openAlerts > 0 ? <span className="badge red">{openAlerts}</span> : <Icon name="chevron" size={14} />}
            </NavLink>
          ))}
        </nav>
        <p className="side-note">Research prototype. Not a medical device.</p>
      </aside>
      <div className="scrim" onClick={() => setCollapsed(true)} />

      <div className="content">
        <header className="topbar">
          <button className="icon-btn" onClick={() => setCollapsed((c) => !c)} aria-label="Toggle menu">
            <Icon name="menu" size={22} />
          </button>
          <PatientSearch />
          <div className="topbar-right">
            <span className="live" title={connected ? "Receiving live monitor data" : "Reconnecting"}>
              <span className={`live-dot ${connected ? "on" : ""}`} />
              <span className="clock">{fmtClock(clock)}</span>
            </span>
            <button className="icon-btn bell" onClick={() => navigate("/alerts")} aria-label="Open alerts">
              <Icon name="bell" size={21} />
              {openAlerts > 0 && <span className="dot-count">{openAlerts > 99 ? "99+" : openAlerts}</span>}
            </button>
            <span className="user-chip">
              <span className="avatar">{initials(user.name)}</span>
              <span className="user-name">{user.name}</span>
            </span>
            <button className="icon-btn" onClick={onLogout} title="Sign out" aria-label="Sign out">
              <Icon name="logout" size={20} />
            </button>
          </div>
        </header>
        {user.role === "support" && (
          <div className="sec-banner support">
            <Icon name="shield" size={18} />
            <span>
              <strong>Support session, read-only.</strong> {user.hospital.name} granted this access
              {user.support_until ? ` until ${new Date(user.support_until + "Z").toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}
              . Every page you open is recorded in their audit log.
            </span>
          </div>
        )}
        {needs2fa && location.pathname !== "/security" && (
          <div className="sec-banner">
            <Icon name="shield" size={18} />
            <span>
              Your hospital requires two-factor sign-in for administrators. <Link to="/security">Turn it on now</Link> to use Staff
              and Audit Log.
            </span>
          </div>
        )}
        <main>{children}</main>
        <footer className="disclaimer">
          Research prototype, not a medical device. Patients are replayed from open research ICU datasets, and the hospitals and
          staff are fictional. Risk scores must not guide care.
        </footer>
      </div>

      <div className="toasts">
        {toasts.map((t) => (
          <button key={t.id} className="toast" onClick={() => navigate(`/patients/${t.stay_id}`)}>
            <strong>{t.bed}</strong> {t.message}
          </button>
        ))}
      </div>
    </div>
  );
}

function PatientSearch() {
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [rows, setRows] = useState<SearchRow[] | null>(null);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  const load = () => {
    if (rows == null) api<{ patients: SearchRow[] }>("/api/dashboard").then((d) => setRows(d.patients)).catch(() => setRows([]));
  };

  useEffect(() => {
    const close = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const hits = useMemo(() => {
    const s = q.trim().toLowerCase();
    if (!s || !rows) return [];
    return rows.filter((r) => `${r.name} ${r.mrn} ${r.bed}`.toLowerCase().includes(s)).slice(0, 6);
  }, [q, rows]);

  const go = (r: SearchRow) => {
    setQ("");
    setOpen(false);
    setRows(null);
    navigate(`/patients/${r.stay_id}`);
  };

  return (
    <div className="search" ref={box}>
      <Icon name="search" size={16} />
      <input
        placeholder="Search patient, MRN or bed…"
        value={q}
        onFocus={() => {
          load();
          setOpen(true);
        }}
        onChange={(e) => {
          setQ(e.target.value);
          setOpen(true);
        }}
        onKeyDown={(e) => e.key === "Enter" && hits[0] && go(hits[0])}
      />
      {open && q.trim() && (
        <div className="search-results">
          {hits.length ? (
            hits.map((r) => (
              <button key={r.stay_id} onClick={() => go(r)}>
                <strong>{r.name}</strong>
                <span className="muted">
                  {r.bed} · {r.mrn}
                </span>
              </button>
            ))
          ) : (
            <p className="muted">No admitted patient matches.</p>
          )}
        </div>
      )}
    </div>
  );
}
