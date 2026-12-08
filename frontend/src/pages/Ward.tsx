import { useCallback, useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, type StaySummary, type VitalName, type Ward } from "../api";
import { fmtRisk, fmtVital, hoursBetween, isAbnormal, riskBand, shortUnit, VITAL_META } from "../format";
import { useLive } from "../live";
import { useRiskTarget } from "../target";

const CARD_VITALS: VitalName[] = ["heart_rate", "spo2", "resp_rate", "temperature_c"];

export default function WardPage() {
  const [ward, setWard] = useState<Ward | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sort, setSort] = useState<"bed" | "risk">("bed");

  const load = useCallback(() => {
    api<Ward>("/api/ward")
      .then(setWard)
      .catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  useLive((events) => {
    if (events.some((e) => e.type === "adt")) {
      load();
      return;
    }
    setWard((w) => {
      if (!w) return w;
      let monitor = w.monitor_time;
      const beds = w.beds.map((b) => {
        if (!b.stay) return b;
        let stay: StaySummary = b.stay;
        for (const e of events) {
          if (!("stay_id" in e) || e.stay_id !== stay.id) continue;
          if (e.type === "vitals") {
            const prev = stay.vitals;
            const merged = { ...(prev ?? {}), ts: e.ts } as StaySummary["vitals"] & object;
            for (const k of Object.keys(VITAL_META) as VitalName[]) if (e[k] != null) merged[k] = e[k];
            stay = { ...stay, vitals: merged };
            if (!monitor || e.ts > monitor) monitor = e.ts;
          } else if (e.type === "prediction") {
            stay = { ...stay, prediction: e };
          } else if (e.type === "alert") {
            stay = { ...stay, open_alerts: stay.open_alerts + 1 };
          }
        }
        return stay === b.stay ? b : { ...b, stay };
      });
      return { ...w, beds, monitor_time: monitor };
    });
  });

  const beds = useMemo(() => {
    if (!ward) return [];
    if (sort === "bed") return ward.beds;
    return [...ward.beds].sort((a, b) => (b.stay?.prediction?.risk ?? -1) - (a.stay?.prediction?.risk ?? -1));
  }, [ward, sort]);

  if (error) return <p className="error page">{error}</p>;
  if (!ward) return <p className="muted page">Loading ward…</p>;

  const occupied = ward.beds.filter((b) => b.stay).length;
  const threshold = ward.hospital.risk_alert_threshold;
  const high = ward.beds.filter((b) => riskBand(b.stay?.prediction?.risk, threshold) === "high").length;

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <h1>ICU Beds</h1>
          <p className="muted">
            {occupied} of {ward.beds.length} beds occupied · {high} at high risk (≥ {fmtRisk(threshold)})
          </p>
        </div>
        <div className="segmented" role="group" aria-label="Sort beds">
          <button className={sort === "bed" ? "on" : ""} onClick={() => setSort("bed")}>
            By bed
          </button>
          <button className={sort === "risk" ? "on" : ""} onClick={() => setSort("risk")}>
            By risk
          </button>
        </div>
      </div>
      <div className="bed-grid">
        {beds.map(({ bed, stay }) =>
          stay ? <BedCard key={bed} bed={bed} stay={stay} threshold={threshold} now={ward.monitor_time} /> : <EmptyBed key={bed} bed={bed} />,
        )}
      </div>
    </div>
  );
}

function BedCard({ bed, stay, threshold, now }: { bed: string; stay: StaySummary; threshold: number; now: string | null }) {
  const target = useRiskTarget();
  const v = stay.vitals;
  const p = stay.prediction;
  const band = riskBand(p?.risk, threshold);
  return (
    <Link to={`/patients/${stay.id}`} className={`bed-card risk-${band}`}>
      <div className="bed-top">
        <span className="bed-label">{bed}</span>
        {stay.open_alerts > 0 && <span className="alert-pill">{stay.open_alerts} alert{stay.open_alerts > 1 ? "s" : ""}</span>}
      </div>
      <div className="bed-patient">
        <strong>{stay.patient.name}</strong>
        <span className="muted">
          {stay.patient.age} {stay.patient.sex} · {shortUnit(stay.care_unit)} · {hoursBetween(stay.admit_time, now)} in ICU
        </span>
      </div>
      <div className="bed-vitals">
        <div className={`vital big ${isAbnormal("heart_rate", v?.heart_rate) ? "abn" : ""}`}>
          <span className="v-label">HR</span>
          <span className="v-value hr">{fmtVital("heart_rate", v?.heart_rate)}</span>
        </div>
        <div className={`vital big ${isAbnormal("spo2", v?.spo2) ? "abn" : ""}`}>
          <span className="v-label">SpO2</span>
          <span className="v-value spo2">{fmtVital("spo2", v?.spo2)}</span>
        </div>
        <div className={`vital big ${isAbnormal("sys_bp", v?.sys_bp) ? "abn" : ""}`}>
          <span className="v-label">BP</span>
          <span className="v-value bp">
            {fmtVital("sys_bp", v?.sys_bp)}/{fmtVital("dia_bp", v?.dia_bp)}
          </span>
        </div>
        {CARD_VITALS.slice(2).map((k) => (
          <div key={k} className={`vital ${isAbnormal(k, v?.[k]) ? "abn" : ""}`}>
            <span className="v-label">{VITAL_META[k].short}</span>
            <span className="v-value">{fmtVital(k, v?.[k])}</span>
          </div>
        ))}
      </div>
      <div className="bed-risk">
        <div>
          <span className="v-label">{target.long.replace("in-hospital ", "")}</span>
          <span className={`risk-value ${band}`}>{fmtRisk(p?.risk)}</span>
        </div>
        <div className="news">
          <span className="v-label">NEWS2</span>
          <span className={`news-value n${p?.news2 != null && p.news2 >= 7 ? "high" : p?.news2 != null && p.news2 >= 5 ? "med" : "low"}`}>
            {p?.news2 ?? "--"}
          </span>
        </div>
      </div>
    </Link>
  );
}

function EmptyBed({ bed }: { bed: string }) {
  return (
    <div className="bed-card empty">
      <div className="bed-top">
        <span className="bed-label">{bed}</span>
      </div>
      <p className="muted">Available</p>
    </div>
  );
}
