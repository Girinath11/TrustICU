import { useEffect, useState } from "react";
import { api } from "../api";
import Icon from "../components/Icon";
import PatientTable, { type PatientRow } from "../components/PatientTable";

export default function PatientsPage() {
  const [d, setD] = useState<{ patients: PatientRow[]; hospital: { risk_alert_threshold: number } } | null>(null);
  const [sort, setSort] = useState<"bed" | "risk">("bed");

  useEffect(() => {
    api<typeof d & object>("/api/dashboard").then(setD);
  }, []);

  if (!d) return <p className="muted page">Loading patients…</p>;
  const rows = sort === "bed" ? d.patients : [...d.patients].sort((a, b) => (b.risk ?? -1) - (a.risk ?? -1));
  return (
    <div className="page">
      <div className="page-title">
        <h1>Patients</h1>
        <div className="breadcrumb">
          <Icon name="home" size={15} />
          <span>Home</span>
          <Icon name="chevron" size={13} />
          <strong>Patients</strong>
        </div>
      </div>
      <section className="card">
        <div className="card-head upper">
          <h2>ADMITTED PATIENTS ({rows.length})</h2>
          <div className="segmented" role="group" aria-label="Sort patients">
            <button className={sort === "bed" ? "on" : ""} onClick={() => setSort("bed")}>
              By bed
            </button>
            <button className={sort === "risk" ? "on" : ""} onClick={() => setSort("risk")}>
              By risk
            </button>
          </div>
        </div>
        <PatientTable rows={rows} threshold={d.hospital.risk_alert_threshold} />
      </section>
    </div>
  );
}
