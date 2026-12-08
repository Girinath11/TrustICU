import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import PageTitle from "../components/PageTitle";
import { fmtClock, fmtTime } from "../format";
import { useRiskTarget } from "../target";

type Status = "stable" | "watch" | "shift" | "no data" | "few patients";
interface Drift {
  feature: string;
  label: string;
  psi: number | null;
  status: Status;
  n: number;
  train_median: number | null;
  live_median: number | null;
  train_missing: number;
  live_missing: number | null;
}
interface Perf {
  n_predictions: number;
  n_stays: number;
  n_deaths: number;
  n_positive?: number;
  auroc?: number | null;
  brier?: number;
  mean_predicted?: number;
  observed_rate?: number;
  calibration?: { band: string; n: number; predicted: number; observed: number }[];
}
interface Monitoring {
  available: boolean;
  model_version?: string;
  window_hours?: number;
  monitor_time?: string | null;
  n_recent?: number;
  n_stays?: number;
  min_stays?: number;
  overall?: Status;
  thresholds?: { watch: number; shift: number };
  risk?: { psi: number | null; status: Status; bins: string[]; train: number[]; live: number[] | null; train_median: number | null; live_median: number | null };
  drift?: Drift[];
  risk_trend?: { ts: string; mean: number; n: number }[];
  training_prevalence?: number;
  live_performance?: Perf;
  overlap_warning?: boolean;
}

const STATUS_TEXT: Record<Status, string> = {
  stable: "Stable",
  watch: "Worth watching",
  shift: "Shifted",
  "no data": "No data yet",
  "few patients": "Too few patients",
};
const HEADLINE: Record<Status, string> = {
  stable: "Inputs look like the training data",
  watch: "Some inputs are drifting",
  shift: "Inputs have shifted from training",
  "no data": "Not enough live data yet",
  "few patients": "Too few patients to judge drift",
};
const pct = (x: number | null | undefined, d = 1) => (x == null ? "--" : `${(x * 100).toFixed(d)}%`);
const num = (x: number | null | undefined) => (x == null ? "--" : Math.abs(x) >= 100 ? x.toFixed(0) : x.toFixed(1));
const tick = { fontSize: 11, fill: "#6b7280" };

export default function MonitoringPage() {
  const target = useRiskTarget();
  const [hours, setHours] = useState(72);
  const [m, setM] = useState<Monitoring | null>(null);

  useEffect(() => {
    setM(null);
    api<Monitoring>(`/api/monitoring?hours=${hours}`).then(setM);
  }, [hours]);

  const range = (
    <div className="segmented" role="group" aria-label="Time window">
      {[24, 72, 168].map((h) => (
        <button key={h} className={hours === h ? "on" : ""} onClick={() => setHours(h)}>
          {h === 168 ? "7 days" : `${h} h`}
        </button>
      ))}
    </div>
  );

  if (!m) return <p className="muted page">Loading…</p>;
  if (!m.available) return <p className="page">Retrain the model (python -m ml.train) to record the training reference data.</p>;
  const perf = m.live_performance!;
  const risk = m.risk!;
  const riskBars = risk.bins.map((b, i) => ({ bin: b, train: +(risk.train[i] * 100).toFixed(1), live: risk.live ? +(risk.live[i] * 100).toFixed(1) : 0 }));

  return (
    <div className="page">
      <PageTitle title="Model Monitoring">{range}</PageTitle>

      <section className={`card monitor-summary st-${m.overall?.replaceAll(" ", "-")}`}>
        <div>
          <span className="eyebrow">Overall</span>
          <h2>{HEADLINE[m.overall!]}</h2>
          <p className="muted">
            Compares the last {m.window_hours} h of monitor time ({m.n_recent} risk scores from {m.n_stays} patients, up to{" "}
            {fmtTime(m.monitor_time)}) with
            the data model {m.model_version} was trained on. Drift is measured with the population stability index (PSI): below{" "}
            {m.thresholds!.watch} is stable, above {m.thresholds!.shift} means the model is seeing patients unlike the ones it learned from. The status needs at least{" "}
            {m.min_stays} patients in the window; with fewer, PSI mostly reflects who happens to be in the beds.
          </p>
        </div>
        <div className="summary-stats">
          <div>
            <span>Risk PSI</span>
            <strong>{risk.psi == null ? "--" : risk.psi.toFixed(2)}</strong>
          </div>
          <div>
            <span>Median risk, training</span>
            <strong>{pct(risk.train_median)}</strong>
          </div>
          <div>
            <span>Median risk, live</span>
            <strong>{pct(risk.live_median)}</strong>
          </div>
        </div>
      </section>
      {m.overlap_warning && (
        <p className="warning-box">
          The demo replays the same patients the model was trained on, so live accuracy will look better than it would on
          new patients, and the small ward makes drift noisy. With a real hospital feed these numbers become a genuine check.
        </p>
      )}

      <div className="trio two">
        <section className="card">
          <div className="card-head">
            <h2>Risk scores: training vs live</h2>
          </div>
          <ResponsiveContainer width="100%" height={250}>
            <BarChart data={riskBars} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
              <CartesianGrid stroke="#eef0f4" vertical={false} />
              <XAxis dataKey="bin" tick={{ ...tick, fontSize: 10 }} axisLine={false} tickLine={false} interval={0} angle={-30} textAnchor="end" height={54} />
              <YAxis tick={tick} axisLine={false} tickLine={false} unit="%" />
              <Tooltip formatter={(v, n) => [`${v}% of scores`, n === "train" ? "Training" : "Live"]} />
              <Legend formatter={(v) => (v === "train" ? "Training" : "Live")} wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="train" fill="#cfd8d3" radius={[3, 3, 0, 0]} isAnimationActive={false} />
              <Bar dataKey="live" fill="#43d14b" radius={[3, 3, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
          <p className="muted small">Each training bar holds about 10% of scores. Live bars far from that mean the risk mix has changed.</p>
        </section>
        <section className="card">
          <div className="card-head">
            <h2>Average live risk, per 6 hours</h2>
          </div>
          <ResponsiveContainer width="100%" height={250}>
            <LineChart data={m.risk_trend!.map((r) => ({ ...r, mean: +(r.mean * 100).toFixed(2) }))} margin={{ top: 8, right: 12, bottom: 0, left: -12 }}>
              <CartesianGrid stroke="#eef0f4" vertical={false} />
              <XAxis dataKey="ts" tickFormatter={fmtClock} tick={tick} axisLine={false} tickLine={false} minTickGap={30} />
              <YAxis tick={tick} axisLine={false} tickLine={false} unit="%" />
              <Tooltip labelFormatter={(l) => fmtTime(String(l))} formatter={(v) => [`${v}%`, "Average risk"]} />
              <Line dataKey="mean" stroke="#2f6f57" strokeWidth={2} dot={false} isAnimationActive={false} />
            </LineChart>
          </ResponsiveContainer>
          <p className="muted small">In training, {pct(m.training_prevalence)} of scored hours belonged to patients who {target.sentence}.</p>
        </section>
      </div>

      <section className="card">
        <div className="card-head">
          <h2>Input drift</h2>
        </div>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Input</th>
                <th>Status</th>
                <th>PSI</th>
                <th>Median, training</th>
                <th>Median, live</th>
                <th>Missing, training</th>
                <th>Missing, live</th>
              </tr>
            </thead>
            <tbody>
              {m.drift!.map((d) => (
                <tr key={d.feature}>
                  <td>{d.label}</td>
                  <td>
                    <span className={`pill st-${d.status.replaceAll(" ", "-")}`}>{STATUS_TEXT[d.status]}</span>
                  </td>
                  <td>
                    <strong>{d.psi == null ? "--" : d.psi.toFixed(2)}</strong>
                  </td>
                  <td className="muted">{num(d.train_median)}</td>
                  <td>{num(d.live_median)}</td>
                  <td className="muted">{pct(d.train_missing, 0)}</td>
                  <td>{pct(d.live_missing, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card" style={{ marginTop: 22 }}>
        <div className="card-head">
          <h2>Live accuracy on finished stays</h2>
        </div>
        {perf.n_stays === 0 ? (
          <p className="muted">No stay has ended yet. Accuracy appears once patients are discharged or die.</p>
        ) : (
          <div className="perf-grid">
            <div className="summary-stats">
              <div>
                <span>Finished stays</span>
                <strong>{perf.n_stays}</strong>
              </div>
              <div>
                <span>Deaths</span>
                <strong>{perf.n_deaths}</strong>
              </div>
              <div>
                <span>AUROC</span>
                <strong>{perf.auroc == null ? "--" : perf.auroc.toFixed(2)}</strong>
              </div>
              <div>
                <span>Predicted vs observed</span>
                <strong>
                  {pct(perf.mean_predicted)} <small>vs</small> {pct(perf.observed_rate)}
                </strong>
              </div>
            </div>
            <table className="table">
              <thead>
                <tr>
                  <th>Predicted risk</th>
                  <th>Hours scored</th>
                  <th>Average predicted</th>
                  <th>Died within 24 h</th>
                </tr>
              </thead>
              <tbody>
                {perf.calibration!.map((b) => (
                  <tr key={b.band}>
                    <td>{b.band}</td>
                    <td>{b.n}</td>
                    <td>{pct(b.predicted)}</td>
                    <td>
                      <strong>{pct(b.observed)}</strong>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted small">
              Each scored hour of a finished stay counts as one case: positive if the patient {target.sentence}.
              {perf.auroc == null && " AUROC needs at least one death and one survivor."}
            </p>
          </div>
        )}
      </section>
    </div>
  );
}
