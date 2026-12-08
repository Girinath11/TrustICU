import { useEffect, useRef, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { api, getToken, setToken, type User } from "./api";
import Layout from "./components/Layout";
import { LiveProvider } from "./live";
import AlertsPage from "./pages/Alerts";
import AuditPage from "./pages/Audit";
import DashboardPage from "./pages/Dashboard";
import HandoverPage from "./pages/Handover";
import LoginPage from "./pages/Login";
import ModelPage from "./pages/Model";
import MonitoringPage from "./pages/Monitoring";
import PatientPage from "./pages/Patient";
import PatientsPage from "./pages/Patients";
import SecurityPage from "./pages/Security";
import SettingsPage from "./pages/Settings";
import StaffPage from "./pages/Staff";
import WardPage from "./pages/Ward";

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [checking, setChecking] = useState(() => getToken() != null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (getToken()) {
      api<User>("/api/auth/me")
        .then(setUser)
        .catch(() => setToken(null))
        .finally(() => setChecking(false));
    }
    const onUnauthorized = () => {
      setToken(null);
      setUser(null);
    };
    window.addEventListener("trusticu:unauthorized", onUnauthorized);
    return () => window.removeEventListener("trusticu:unauthorized", onUnauthorized);
  }, []);

  const logout = (why: string | null = null) => {
    setToken(null);
    setUser(null);
    setNotice(why);
  };
  useIdleSignOut(user ? (user.idle_timeout_minutes ?? 15) : null, logout);

  const signedIn = (u: User) => {
    setNotice(null);
    // /me carries the hospital's idle sign-out time and, for support, when access ends
    api<User>("/api/auth/me").then(setUser).catch(() => setUser(u));
  };

  if (checking) return <div className="center-screen muted">Loading…</div>;
  if (!user) return <LoginPage onLogin={signedIn} notice={notice} />;

  return (
    <LiveProvider>
      <Layout user={user} onLogout={() => logout()}>
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/beds" element={<WardPage />} />
          <Route path="/patients" element={<PatientsPage />} />
          <Route path="/patients/:stayId" element={<PatientPage />} />
          <Route path="/alerts" element={<AlertsPage />} />
          <Route path="/model" element={<ModelPage />} />
          <Route path="/monitoring" element={<MonitoringPage />} />
          <Route path="/handover" element={<HandoverPage />} />
          <Route path="/handover/:stayId" element={<HandoverPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          {user.role !== "support" && <Route path="/security" element={<SecurityPage me={user} />} />}
          {user.role === "admin" && <Route path="/staff" element={<StaffPage me={user} />} />}
          {user.role === "admin" && <Route path="/audit" element={<AuditPage />} />}
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Layout>
    </LiveProvider>
  );
}

/** Signs out after the hospital's idle time with no mouse, keyboard or touch activity. */
function useIdleSignOut(minutes: number | null, logout: (why: string) => void) {
  const last = useRef(Date.now());
  const out = useRef(logout);
  out.current = logout;
  useEffect(() => {
    if (minutes == null) return;
    last.current = Date.now();
    const bump = () => {
      last.current = Date.now();
    };
    const events = ["mousemove", "mousedown", "keydown", "touchstart", "scroll"];
    events.forEach((e) => window.addEventListener(e, bump, { passive: true }));
    const timer = window.setInterval(() => {
      if (Date.now() - last.current > minutes * 60_000) {
        out.current(`You were signed out after ${minutes} minutes without activity, to protect patient data on shared screens.`);
      }
    }, 15_000);
    return () => {
      events.forEach((e) => window.removeEventListener(e, bump));
      window.clearInterval(timer);
    };
  }, [minutes]);
}
