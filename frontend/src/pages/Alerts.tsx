import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, type Alert } from "../api";
import PageTitle from "../components/PageTitle";
import { fmtTime } from "../format";
import { useLive } from "../live";

export default function AlertsPage() {
  const [tab, setTab] = useState<"open" | "history">("open");
  const [alerts, setAlerts] = useState<Alert[] | null>(null);

  useEffect(() => {
    setAlerts(null);
    api<Alert[]>(`/api/alerts?open_only=${tab === "open"}`)
      .then(setAlerts)
      .catch(() => setAlerts([]));
  }, [tab]);

  useLive((events) => {
    if (tab !== "open") return;
    const fresh = events.filter((e) => e.type === "alert") as Alert[];
    if (fresh.length) setAlerts((a) => [...fresh.reverse(), ...(a ?? [])]);
  });

  const ack = async (id: number) => {
    await api(`/api/alerts/${id}/ack`, { method: "POST" });
    setAlerts((a) => (a ?? []).filter((x) => x.id !== id));
    window.dispatchEvent(new Event("trusticu:alerts-changed"));
  };

  return (
    <div className="page">
      <PageTitle title="Alerts">
        <div className="segmented" role="group" aria-label="Alert list">
          <button className={tab === "open" ? "on" : ""} onClick={() => setTab("open")}>
            Open
          </button>
          <button className={tab === "history" ? "on" : ""} onClick={() => setTab("history")}>
            Signed off
          </button>
        </div>
      </PageTitle>
      {!alerts ? (
        <p className="muted">Loading alerts…</p>
      ) : alerts.length === 0 ? (
        <p className="muted">{tab === "open" ? "No open alerts." : "No alerts signed off yet."}</p>
      ) : (
        <>
          <p className="muted" style={{ marginBottom: 12 }}>
            {tab === "open" ? `${alerts.length} waiting for sign-off` : `Latest ${alerts.length} signed-off alerts`}
          </p>
          <ul className="alert-list">
            {alerts.map((a) => (
              <li key={a.id} className={a.severity}>
                <span className={`sev ${a.severity}`}>{a.severity}</span>
                <Link to={`/patients/${a.stay_id}`} className="alert-bed">
                  {a.bed}
                </Link>
                <span className="grow">{a.message}</span>
                <span className="muted small">{fmtTime(a.ts)}</span>
                {tab === "open" ? (
                  <button className="ghost" onClick={() => ack(a.id)}>
                    Sign off
                  </button>
                ) : (
                  <span className="signed small">
                    {a.acknowledged_by ? `by ${a.acknowledged_by}` : "auto (seed history)"}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
