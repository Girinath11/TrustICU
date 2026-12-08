import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, type Alert, type Note, type Prediction, type VitalName, type Vitals } from "../api";
import PageTitle from "../components/PageTitle";
import { fmtRisk, fmtTime, fmtVital, hoursBetween, isAbnormal, riskBand, VITAL_META } from "../format";
import { useRiskTarget } from "../target";

interface Item {
  stay_id: number;
  bed: string | null;
  patient: { name: string; mrn: string; age: number; sex: string };
  care_unit: string;
  admit_time: string;
  diagnoses: string[];
  vitals: Vitals | null;
  prediction: Prediction | null;
  risk_change_6h: number | null;
  open_alerts: Alert[];
  notes: Note[];
}
interface Report {
  hospital: string;
  prepared_by: string;
  monitor_time: string | null;
  risk_alert_threshold: number;
  vitals: VitalName[];
  patients: Item[];
}

const SHOWN: VitalName[] = ["heart_rate", "spo2", "sys_bp", "resp_rate", "temperature_c"];

function trend(d: number | null) {
  if (d == null) return "";
  const pts = d * 100;
  if (Math.abs(pts) < 0.5) return "steady";
  return `${pts > 0 ? "up" : "down"} ${Math.abs(pts).toFixed(1)} pts in 6 h`;
}

export default function HandoverPage() {
  const target = useRiskTarget();
  const { stayId } = useParams();
  const [r, setR] = useState<Report | null>(null);

  useEffect(() => {
    setR(null);
    api<Report>(`/api/handover${stayId ? `?stay_id=${stayId}` : ""}`).then(setR);
  }, [stayId]);

  if (!r) return <p className="muted page">Preparing handover…</p>;
  const high = r.patients.filter((p) => riskBand(p.prediction?.risk, r.risk_alert_threshold) === "high").length;
  const alerts = r.patients.reduce((n, p) => n + p.open_alerts.length, 0);

  return (
    <div className="page handover">
      <div className="no-print">
        <PageTitle title={stayId ? "Patient Handover" : "Ward Handover"}>
          <button onClick={() => window.print()}>Print or save as PDF</button>
        </PageTitle>
      </div>

      <header className="handover-head">
        <div>
          <h2>{stayId ? `Handover: ${r.patients[0]?.patient.name ?? ""}` : `ICU shift handover · ${r.hospital}`}</h2>
          <p className="muted">
            Monitor time {fmtTime(r.monitor_time)} · prepared by {r.prepared_by}
          </p>
        </div>
        {!stayId && (
          <div className="handover-kpis">
            <span>
              <strong>{r.patients.length}</strong> patients
            </span>
            <span>
              <strong>{high}</strong> above risk threshold
            </span>
            <span>
              <strong>{alerts}</strong> open alerts
            </span>
          </div>
        )}
      </header>

      {r.patients.length === 0 && <p className="muted">No patients in the ICU.</p>}
      {r.patients.map((p) => {
        const band = riskBand(p.prediction?.risk, r.risk_alert_threshold);
        return (
          <article key={p.stay_id} className={`handover-item risk-${band}`}>
            <div className="hi-top">
              <div>
                <h3>
                  <Link to={`/patients/${p.stay_id}`}>{p.bed ?? "no bed"}</Link> · {p.patient.name}
                </h3>
                <p className="muted small">
                  MRN {p.patient.mrn} · {p.patient.age} y {p.patient.sex} · {p.care_unit} · {hoursBetween(p.admit_time, r.monitor_time)} in ICU
                </p>
              </div>
              <div className="hi-risk">
                <strong>{fmtRisk(p.prediction?.risk)}</strong>
                <span className="muted small">
                  {target.short.toLowerCase()} · NEWS2 {p.prediction?.news2 ?? "--"} {p.risk_change_6h != null && `· ${trend(p.risk_change_6h)}`}
                </span>
              </div>
            </div>
            <div className="hi-grid">
              <div>
                <h4>Latest vitals</h4>
                <p className="hi-vitals">
                  {SHOWN.map((k) => (
                    <span key={k} className={isAbnormal(k, p.vitals?.[k]) ? "abn" : ""}>
                      {VITAL_META[k].short} {fmtVital(k, p.vitals?.[k])}
                    </span>
                  ))}
                </p>
                <h4>Problems</h4>
                <p className="small">{p.diagnoses.join("; ") || "None recorded"}</p>
              </div>
              <div>
                <h4>Risk drivers</h4>
                <p className="small">{p.prediction?.drivers.map((d) => d.label).join(", ") || "None above baseline"}</p>
                <h4>Open alerts</h4>
                {p.open_alerts.length ? (
                  <ul className="plain small">
                    {p.open_alerts.map((a) => (
                      <li key={a.id}>
                        {fmtTime(a.ts)} {a.message}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="small muted">None</p>
                )}
              </div>
              <div>
                <h4>Recent notes</h4>
                {p.notes.length ? (
                  <ul className="plain small">
                    {p.notes.map((n) => (
                      <li key={n.id}>
                        <strong>{n.author}</strong> ({fmtTime(n.ts)}): {n.text}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="small muted">No notes</p>
                )}
              </div>
            </div>
          </article>
        );
      })}
      <p className="muted small handover-foot">
        Research prototype, not a medical device. Generated by TrustICU from replayed research data.
      </p>
    </div>
  );
}
