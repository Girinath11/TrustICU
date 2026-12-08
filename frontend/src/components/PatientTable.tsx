import { useNavigate } from "react-router-dom";
import { fmtRisk, fmtTime, riskBand, shortUnit } from "../format";
import { useRiskTarget } from "../target";

export interface PatientRow {
  stay_id: number;
  bed: string | null;
  name: string;
  mrn: string;
  age: number;
  sex: string;
  care_unit: string;
  admit_time: string;
  diagnosis: string | null;
  risk: number | null;
  news2: number | null;
  open_alerts: number;
}

export default function PatientTable({ rows, threshold }: { rows: PatientRow[]; threshold: number }) {
  const target = useRiskTarget();
  const navigate = useNavigate();
  if (!rows.length) return <p className="muted">No patients admitted.</p>;
  return (
    <div className="table-wrap">
      <table className="table patient-table">
        <thead>
          <tr>
            <th>No</th>
            <th>Patient</th>
            <th>Bed</th>
            <th>Unit</th>
            <th>Date of admit</th>
            <th>Main diagnosis</th>
            <th>{target.short}</th>
            <th>NEWS2</th>
            <th>Alerts</th>
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => {
            const band = riskBand(r.risk, threshold);
            return (
              <tr key={r.stay_id} onClick={() => navigate(`/patients/${r.stay_id}`)}>
                <td className="muted">{i + 1}</td>
                <td>
                  <strong>{r.name}</strong>
                  <span className="sub">
                    {r.mrn} · {r.age} {r.sex}
                  </span>
                </td>
                <td>{r.bed}</td>
                <td>{shortUnit(r.care_unit)}</td>
                <td>{fmtTime(r.admit_time)}</td>
                <td className="diag" title={r.diagnosis ?? ""}>
                  {r.diagnosis ?? "--"}
                </td>
                <td>
                  <span className={`pill ${band}`}>{fmtRisk(r.risk)}</span>
                </td>
                <td>
                  <span className={`pill news ${r.news2 != null && r.news2 >= 7 ? "high" : r.news2 != null && r.news2 >= 5 ? "elevated" : "low"}`}>
                    {r.news2 ?? "--"}
                  </span>
                </td>
                <td>{r.open_alerts > 0 ? <span className="badge red">{r.open_alerts}</span> : <span className="muted">0</span>}</td>
                <td>
                  <button className="small-btn">View</button>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
