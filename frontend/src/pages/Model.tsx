import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import Icon from "../components/Icon";

interface Result {
  auroc: number;
  auroc_ci95: [number, number];
  auprc: number;
  auprc_ci95: [number, number];
  roc: [number, number][];
  pr: [number, number][];
  brier?: number;
  calibration?: { band: string; predicted: number; observed: number; n: number }[];
  thresholds?: { threshold: number; flagged_share: number; sensitivity: number; ppv: number }[];
}
interface ModelInfo {
  available: boolean;
  version?: string;
  trained_at?: string;
  dataset?: string;
  target?: string;
  selected?: string;
  model_labels?: Record<string, string>;
  n_windows?: number;
  n_patients?: number;
  n_positive_windows?: number;
  n_positive_patients?: number;
  prevalence?: number;
  window_stride_hours?: number;
  n_seeds?: number;
  warning?: string;
  results?: Record<string, Result>;
  top_features?: { feature: string; label: string; gain: number }[];
}

const COLORS: Record<string, string> = {
  ensemble: "#2f6f57",
  attn: "#a855f7",
  gru: "#3b82f6",
  lgbm: "#43d14b",
  logreg: "#f5a623",
  news2: "#9aa3b2",
};
const f3 = (x: number) => x.toFixed(3);
const ci = (c: [number, number]) => `${f3(c[0])}–${f3(c[1])}`;
const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
const tick = { fontSize: 11, fill: "#6b7280" };

export default function ModelPage() {
  const [m, setM] = useState<ModelInfo | null>(null);
  useEffect(() => {
    api<ModelInfo>("/api/model").then(setM);
  }, []);
  if (!m) return <p className="muted page">Loading…</p>;
  if (!m.available || !m.results) return <p className="page">No model trained yet. Run <code>python -m ml.train</code>.</p>;

  const labels = m.model_labels ?? {};
  const order = Object.keys(m.results).sort((a, b) => m.results![b].auprc - m.results![a].auprc);
  const sel = m.results[m.selected!];

  return (
    <div className="page">
      <div className="page-title">
        <h1>Risk Model</h1>
        <div className="breadcrumb">
          <Icon name="home" size={15} />
          <span>Home</span>
          <Icon name="chevron" size={13} />
          <strong>Risk Model</strong>
        </div>
      </div>

      <section className="card model-summary">
        <div>
          <span className="eyebrow">Live model</span>
          <h2>{labels[m.selected!]}</h2>
          <p className="muted">
            {m.target}. Picked automatically: the best cross-validated AUPRC among the {order.length - 1} trained models whose
            AUROC is at least 0.6, so a model that only got lucky on a handful of deaths is not chosen. Each score averages{" "}
            {m.n_seeds} independently trained copies; their spread is the range shown for each patient.
          </p>
        </div>
        <div className="summary-stats">
          <div>
            <span>AUROC</span>
            <strong>{f3(sel.auroc)}</strong>
          </div>
          <div>
            <span>AUPRC</span>
            <strong>{f3(sel.auprc)}</strong>
          </div>
          <div>
            <span>Patients</span>
            <strong>{m.n_patients}</strong>
          </div>
          <div>
            <span>Patients who died</span>
            <strong>
              {m.n_positive_patients} <small>pts</small>
            </strong>
          </div>
        </div>
      </section>
      <p className="warning-box">
        {m.warning} {m.n_windows} windows (one every {m.window_stride_hours} h), {m.n_positive_windows} labelled positive, from{" "}
        {m.dataset}. Version {m.version}.
      </p>

      <section className="card">
        <div className="card-head upper">
          <h2>MODEL COMPARISON · 5-FOLD CROSS-VALIDATION BY PATIENT</h2>
        </div>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Model</th>
                <th>AUPRC</th>
                <th>95% CI</th>
                <th>AUROC</th>
                <th>95% CI</th>
                <th>Brier</th>
              </tr>
            </thead>
            <tbody>
              {order.map((k) => {
                const r = m.results![k];
                return (
                  <tr key={k} className={k === m.selected ? "selected-row" : ""}>
                    <td>
                      <i className="swatch" style={{ background: COLORS[k] }} />
                      {labels[k] ?? k}
                      {k === m.selected && <span className="badge">live</span>}
                    </td>
                    <td>
                      <strong>{f3(r.auprc)}</strong>
                    </td>
                    <td className="muted">{ci(r.auprc_ci95)}</td>
                    <td>{f3(r.auroc)}</td>
                    <td className="muted">{ci(r.auroc_ci95)}</td>
                    <td className="muted">{r.brier != null ? f3(r.brier) : "--"}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <p className="muted small" style={{ marginTop: 10 }}>
          AUPRC is the main measure because deaths are the minority ({pct(m.prevalence ?? 0)} of windows, which is what a random
          score would get). Where two intervals overlap, the difference between those models may be chance.
        </p>
      </section>

      <div className="trio two">
        <CurveCard title="ROC curve" xLabel="False positive rate" yLabel="Sensitivity" order={order} results={m.results} pick={(r) => r.roc} labels={labels} diagonal />
        <CurveCard title="Precision-recall curve" xLabel="Sensitivity (recall)" yLabel="Precision" order={order} results={m.results} pick={(r) => r.pr} labels={labels} />
      </div>

      <div className="trio two">
        <section className="card">
          <div className="card-head">
            <h2>Calibration of the live model</h2>
          </div>
          <ResponsiveContainer width="100%" height={240}>
            <BarChart data={sel.calibration?.map((c) => ({ ...c, predicted: +(c.predicted * 100).toFixed(1), observed: +(c.observed * 100).toFixed(1) }))} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
              <CartesianGrid stroke="#eef0f4" vertical={false} />
              <XAxis dataKey="band" tick={tick} axisLine={false} tickLine={false} />
              <YAxis tick={tick} axisLine={false} tickLine={false} unit="%" />
              <Tooltip formatter={(v, n) => [`${v}%`, n === "predicted" ? "Average predicted" : "Observed deaths"]} />
              <Legend formatter={(v) => (v === "predicted" ? "Average predicted" : "Observed deaths")} wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="predicted" fill="#2f6f57" radius={[4, 4, 0, 0]} isAnimationActive={false} />
              <Bar dataKey="observed" fill="#f59e0b" radius={[4, 4, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
          <p className="muted small">Bars of equal height mean a predicted 5% really comes true about 5 times in 100.</p>
        </section>
        <section className="card">
          <div className="card-head">
            <h2>Choosing an alert threshold</h2>
          </div>
          <table className="table">
            <thead>
              <tr>
                <th>Alert at risk ≥</th>
                <th>Hours flagged</th>
                <th>Deaths caught</th>
                <th>Alerts that were right</th>
              </tr>
            </thead>
            <tbody>
              {sel.thresholds?.map((t) => (
                <tr key={t.threshold}>
                  <td>
                    <strong>{pct(t.threshold)}</strong>
                  </td>
                  <td>{pct(t.flagged_share)}</td>
                  <td>{pct(t.sensitivity)}</td>
                  <td>{pct(t.ppv)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted small" style={{ marginTop: 10 }}>
            A lower threshold catches more deaths but raises more alerts. Set the ward's threshold on the Settings page.
          </p>
        </section>
      </div>

      <div className="trio two">
        <section className="card">
          <div className="card-head">
            <h2>Most used inputs (LightGBM)</h2>
          </div>
          <ol className="plain numbered">
            {m.top_features?.map((t) => (
              <li key={t.feature}>{t.label}</li>
            ))}
          </ol>
        </section>
        <section className="card">
          <div className="card-head">
            <h2>How the models work</h2>
          </div>
          <ul className="plain model-notes">
            <li><strong>Logistic regression</strong>: a weighted sum of the window features. A simple, transparent reference.</li>
            <li><strong>LightGBM</strong>: hundreds of decision trees on 24 h summaries of 7 vitals and 7 labs. Its SHAP values give the "what is pushing risk up" list.</li>
            <li><strong>GRU</strong>: a recurrent neural network that reads the last 24 hours one hour at a time, so it sees the order of changes.</li>
            <li><strong>GRU + attention</strong>: also learns which hours matter most; the patient page shows those hours.</li>
            <li><strong>Ensemble</strong>: the average of LightGBM, GRU and attention, which is usually steadier than any one of them.</li>
          </ul>
        </section>
      </div>
    </div>
  );
}

function CurveCard({
  title,
  xLabel,
  yLabel,
  order,
  results,
  pick,
  labels,
  diagonal,
}: {
  title: string;
  xLabel: string;
  yLabel: string;
  order: string[];
  results: Record<string, Result>;
  pick: (r: Result) => [number, number][];
  labels: Record<string, string>;
  diagonal?: boolean;
}) {
  return (
    <section className="card">
      <div className="card-head">
        <h2>{title}</h2>
      </div>
      <ResponsiveContainer width="100%" height={280}>
        <LineChart margin={{ top: 8, right: 12, bottom: 16, left: -8 }}>
          <CartesianGrid stroke="#eef0f4" />
          <XAxis type="number" dataKey="x" domain={[0, 1]} tick={tick} label={{ value: xLabel, position: "insideBottom", offset: -8, fontSize: 11, fill: "#6b7280" }} />
          <YAxis type="number" dataKey="y" domain={[0, 1]} tick={tick} label={{ value: yLabel, angle: -90, position: "insideLeft", offset: 18, fontSize: 11, fill: "#6b7280" }} />
          <Tooltip formatter={(v) => Number(v).toFixed(2)} labelFormatter={(x) => `${xLabel} ${Number(x).toFixed(2)}`} />
          {diagonal && <Line data={[{ x: 0, y: 0 }, { x: 1, y: 1 }]} dataKey="y" stroke="#d1d5db" strokeDasharray="4 4" dot={false} isAnimationActive={false} legendType="none" name="Chance" />}
          {order.map((k) => (
            <Line
              key={k}
              name={labels[k] ?? k}
              data={pick(results[k]).map(([x, y]) => ({ x, y }))}
              dataKey="y"
              stroke={COLORS[k]}
              strokeWidth={k === order[0] ? 2.5 : 1.5}
              strokeDasharray={k === "news2" ? "5 4" : undefined}
              dot={false}
              isAnimationActive={false}
            />
          ))}
          <Legend wrapperStyle={{ fontSize: 11, paddingTop: 10 }} />
        </LineChart>
      </ResponsiveContainer>
    </section>
  );
}
