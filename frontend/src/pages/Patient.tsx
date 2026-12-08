import { useEffect, useMemo, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api, jsonBody, ROLE_LABEL, type Alert, type Note, type StayDetail, type VitalName, type Vitals } from "../api";
import {
  fmtClock,
  fmtRisk,
  fmtTime,
  fmtVital,
  hoursBetween,
  isAbnormal,
  LAB_LABELS,
  riskBand,
  toMs,
  VITAL_META,
} from "../format";
import { useLive } from "../live";
import { useRiskTarget } from "../target";

type Detail = StayDetail;

const WINDOW_MS = 24 * 3.6e6;

export default function PatientPage() {
  const target = useRiskTarget();
  const { stayId } = useParams();
  const id = Number(stayId);
  const [d, setD] = useState<Detail | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setD(null);
    api<Detail>(`/api/stays/${id}`)
      .then(setD)
      .catch((e) => setError(e.message));
  }, [id]);

  useLive((events) => {
    const mine = events.filter((e) => "stay_id" in e && e.stay_id === id);
    if (!mine.length) return;
    setD((cur) => {
      if (!cur) return cur;
      let next = { ...cur };
      for (const e of mine) {
        if (e.type === "vitals") {
          const { type: _t, stay_id: _s, bed: _b, ...v } = e;
          const merged = { ...(next.vitals ?? {}), ts: v.ts } as Vitals;
          for (const k of Object.keys(VITAL_META) as VitalName[]) if (v[k] != null) merged[k] = v[k];
          const cutoff = toMs(v.ts) - WINDOW_MS;
          next.vitals = merged;
          next.vital_series = [...next.vital_series.filter((r) => toMs(r.ts) > cutoff), v as Vitals];
        } else if (e.type === "prediction") {
          const { type: _t, stay_id: _s, bed: _b, ...p } = e;
          next.prediction = p;
          next.predictions = [...next.predictions, p];
        } else if (e.type === "lab") {
          next.labs = [...next.labs, { ts: e.ts, name: e.name, value: e.value }];
        } else if (e.type === "alert") {
          const { type: _t, ...a } = e;
          next.alerts = [a as Alert, ...next.alerts];
        } else if (e.type === "adt") {
          next = { ...next, status: e.action, end_time: e.ts };
        }
      }
      return next;
    });
  });

  if (error) return <p className="error page">{error}</p>;
  if (!d) return <p className="muted page">Loading patient…</p>;

  const now = d.end_time ?? d.vitals?.ts ?? d.admit_time;
  const band = riskBand(d.prediction?.risk, d.risk_alert_threshold);

  return (
    <div className="page">
      <Link to="/patients" className="back">
        ← Patients
      </Link>
      <div className="patient-head">
        <div>
          <h1>
            {d.patient.name} <span className="muted">· {d.bed ?? "no bed"}</span>
          </h1>
          <p className="muted">
            MRN {d.patient.mrn} · {d.patient.age} y, {d.patient.sex === "F" ? "female" : "male"} · {d.care_unit}
          </p>
          <p className="muted">
            Admitted {fmtTime(d.admit_time)} · {d.admission_type.toLowerCase()} · source: {d.admission_location.toLowerCase()} ·{" "}
            {hoursBetween(d.admit_time, now)} in ICU
          </p>
        </div>
        <div className="patient-actions">
          {d.status !== "active" && <span className={`status-badge ${d.status}`}>{d.status}</span>}
          <Link to={`/handover/${d.id}`} className="btn ghost">
            Handover report
          </Link>
        </div>
      </div>

      <section className="panel-row">
        <div className={`panel risk-panel risk-${band}`}>
          <h2>{target.long}</h2>
          <div className="risk-big">{fmtRisk(d.prediction?.risk)}</div>
          {d.prediction?.risk_low != null && d.prediction.risk_high != null && (
            <p className="risk-range">
              likely range {fmtRisk(d.prediction.risk_low)} to {fmtRisk(d.prediction.risk_high)}
            </p>
          )}
          <p className="muted small">
            Alert threshold {fmtRisk(d.risk_alert_threshold)} · updated {fmtClock(d.prediction?.ts)} · NEWS2{" "}
            <strong>{d.prediction?.news2 ?? "--"}</strong>
          </p>
          <h3>What is pushing risk up</h3>
          {d.prediction?.drivers.length ? (
            <ol className="drivers">
              {d.prediction.drivers.map((x) => (
                <li key={x.feature}>
                  <span>{x.label}</span>
                  <span className="muted">{x.value ?? "missing"}</span>
                </li>
              ))}
            </ol>
          ) : (
            <p className="muted small">No feature is raising the risk above baseline.</p>
          )}
          {d.prediction?.model_risks && <ModelVotes risks={d.prediction.model_risks} />}
        </div>
        <div className="panel grow">
          <h2>Risk and NEWS2 over the stay</h2>
          <RiskChart d={d} />
          {d.prediction?.attention && <AttentionStrip weights={d.prediction.attention} at={d.prediction.ts} />}
        </div>
      </section>

      <section className="panel">
        <div className="panel-title">
          <h2>Live vitals, last 24 h</h2>
          <span className="muted small">latest {fmtClock(d.vitals?.ts)}</span>
        </div>
        <div className="now-strip">
          {(["heart_rate", "spo2", "sys_bp", "dia_bp", "resp_rate", "temperature_c", "fio2"] as VitalName[]).map((k) => (
            <div key={k} className={`vital ${isAbnormal(k, d.vitals?.[k]) ? "abn" : ""}`}>
              <span className="v-label">{VITAL_META[k].label}</span>
              <span className={`v-value c-${k}`}>
                {fmtVital(k, d.vitals?.[k])} <small>{VITAL_META[k].unit}</small>
              </span>
            </div>
          ))}
        </div>
        <div className="vital-charts">
          <VitalChart rows={d.vital_series} keys={["heart_rate"]} title="Heart rate (bpm)" />
          <VitalChart rows={d.vital_series} keys={["spo2"]} title="SpO2 (%)" domain={[80, 100]} />
          <VitalChart rows={d.vital_series} keys={["sys_bp", "dia_bp"]} title="Blood pressure (mmHg)" />
          <VitalChart rows={d.vital_series} keys={["resp_rate"]} title="Respiratory rate (/min)" />
        </div>
      </section>

      <section className="panel-row">
        <div className="panel grow">
          <h2>Labs</h2>
          <LabTable labs={d.labs} />
        </div>
        <div className="panel grow">
          <h2>Diagnoses</h2>
          {d.diagnoses.length ? (
            <ul className="plain">
              {d.diagnoses.map((x) => (
                <li key={x}>{x}</li>
              ))}
            </ul>
          ) : (
            <p className="muted">None recorded.</p>
          )}
          <h2 style={{ marginTop: 20 }}>Recent alerts</h2>
          {d.alerts.length ? (
            <ul className="alert-list compact">
              {d.alerts.slice(0, 8).map((a) => (
                <li key={a.id} className={a.severity}>
                  <span>{a.message}</span>
                  <span className="muted small">{fmtTime(a.ts)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No alerts.</p>
          )}
        </div>
      </section>

      <NotesPanel stayId={d.id} notes={d.notes} onAdd={(n) => setD({ ...d, notes: [n, ...d.notes] })} />
    </div>
  );
}

function NotesPanel({ stayId, notes, onAdd }: { stayId: number; notes: Note[]; onAdd: (n: Note) => void }) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    setBusy(true);
    try {
      onAdd(await api<Note>(`/api/stays/${stayId}/notes`, { method: "POST", ...jsonBody({ text }) }));
      setText("");
    } finally {
      setBusy(false);
    }
  };
  return (
    <section className="panel">
      <h2>Care team notes</h2>
      <form className="note-form" onSubmit={submit}>
        <textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder="Add a note for the team, e.g. plan, escalation, family update"
          maxLength={2000}
          rows={2}
          aria-label="New note"
        />
        <button type="submit" disabled={busy || !text.trim()}>
          Add note
        </button>
      </form>
      {notes.length ? (
        <ul className="notes">
          {notes.map((n) => (
            <li key={n.id}>
              <div className="note-meta">
                <strong>{n.author}</strong> <span className="muted small">{ROLE_LABEL[n.role]} · {fmtTime(n.ts)}</span>
              </div>
              <p>{n.text}</p>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted small">No notes yet.</p>
      )}
    </section>
  );
}

function RiskChart({ d }: { d: Detail }) {
  const data = useMemo(
    () => d.predictions.map((p) => ({ t: toMs(p.ts), risk: p.risk == null ? null : +(p.risk * 100).toFixed(2), news2: p.news2 })),
    [d.predictions],
  );
  if (!data.length) return <p className="muted">No predictions yet.</p>;
  return (
    <ResponsiveContainer width="100%" height={230}>
      <LineChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: -12 }}>
        <CartesianGrid stroke="var(--grid)" vertical={false} />
        <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(t) => fmtTime(new Date(t).toISOString())} stroke="var(--axis)" fontSize={11} minTickGap={40} />
        <YAxis yAxisId="r" stroke="var(--axis)" fontSize={11} unit="%" />
        <YAxis yAxisId="n" orientation="right" stroke="var(--axis)" fontSize={11} domain={[0, 20]} />
        <ReferenceLine yAxisId="r" y={d.risk_alert_threshold * 100} stroke="var(--critical)" strokeDasharray="4 4" />
        <Tooltip
          contentStyle={{ background: "var(--surface-2)", border: "1px solid var(--border)", fontSize: 12 }}
          labelFormatter={(t) => fmtTime(new Date(Number(t)).toISOString())}
          formatter={(v, name) => (name === "risk" ? [`${v}%`, "Risk"] : [v, "NEWS2"])}
        />
        <Line yAxisId="r" dataKey="risk" stroke="var(--accent)" strokeWidth={2} dot={false} isAnimationActive={false} />
        <Line yAxisId="n" dataKey="news2" stroke="var(--muted)" strokeWidth={1.25} dot={false} type="stepAfter" isAnimationActive={false} />
      </LineChart>
    </ResponsiveContainer>
  );
}

function VitalChart({ rows, keys, title, domain }: { rows: Vitals[]; keys: VitalName[]; title: string; domain?: [number, number] }) {
  const data = useMemo(() => rows.map((r) => ({ t: toMs(r.ts), ...Object.fromEntries(keys.map((k) => [k, r[k]])) })), [rows, keys]);
  return (
    <div className="vital-chart">
      <h3>{title}</h3>
      <ResponsiveContainer width="100%" height={150}>
        <LineChart data={data} margin={{ top: 4, right: 8, bottom: 0, left: -18 }}>
          <CartesianGrid stroke="var(--grid)" vertical={false} />
          <XAxis dataKey="t" type="number" domain={["dataMin", "dataMax"]} tickFormatter={(t) => fmtClock(new Date(t).toISOString())} stroke="var(--axis)" fontSize={11} minTickGap={50} />
          <YAxis stroke="var(--axis)" fontSize={11} domain={domain ?? ["auto", "auto"]} />
          <Tooltip
            contentStyle={{ background: "var(--surface-2)", border: "1px solid var(--border)", fontSize: 12 }}
            labelFormatter={(t) => fmtTime(new Date(Number(t)).toISOString())}
            formatter={(v, name) => [v, VITAL_META[name as VitalName]?.label ?? name]}
          />
          {keys.map((k) => (
            <Line key={k} dataKey={k} stroke={`var(--c-${k})`} strokeWidth={1.5} dot={false} connectNulls isAnimationActive={false} />
          ))}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

function LabTable({ labs }: { labs: StayDetail["labs"] }) {
  const rows = useMemo(() => {
    const by = new Map<string, StayDetail["labs"]>();
    for (const l of labs) by.set(l.name, [...(by.get(l.name) ?? []), l]);
    return [...by.entries()].map(([name, list]) => ({ name, last: list[list.length - 1], prev: list[list.length - 2] }));
  }, [labs]);
  if (!rows.length) return <p className="muted">No lab results yet.</p>;
  return (
    <table className="table">
      <thead>
        <tr>
          <th>Test</th>
          <th>Latest</th>
          <th>Previous</th>
          <th>Taken</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.name}>
            <td>{LAB_LABELS[r.name]?.label ?? r.name}</td>
            <td>
              <strong>{+r.last.value.toFixed(2)}</strong> <span className="muted small">{LAB_LABELS[r.name]?.unit}</span>
            </td>
            <td className="muted">{r.prev ? +r.prev.value.toFixed(2) : "--"}</td>
            <td className="muted">{fmtTime(r.last.ts)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const MODEL_NAMES: Record<string, string> = { lgbm: "LightGBM", gru: "GRU", attn: "Attention", logreg: "Log. regression" };

function ModelVotes({ risks }: { risks: Record<string, number> }) {
  const max = Math.max(...Object.values(risks), 0.01);
  return (
    <>
      <h3>Each model's estimate</h3>
      <div className="votes">
        {Object.entries(risks).map(([k, v]) => (
          <div key={k}>
            <span>{MODEL_NAMES[k] ?? k}</span>
            <div className="vote-track">
              <div style={{ width: `${(v / max) * 100}%` }} />
            </div>
            <strong>{fmtRisk(v)}</strong>
          </div>
        ))}
      </div>
    </>
  );
}

function AttentionStrip({ weights, at }: { weights: number[]; at: string }) {
  const max = Math.max(...weights);
  const end = toMs(at);
  const top = weights
    .map((w, i) => ({ w, i }))
    .sort((a, b) => b.w - a.w)
    .slice(0, 3)
    .map((x) => 24 - x.i);
  return (
    <div className="attention">
      <h3>Hours the attention model focused on</h3>
      <div className="attn-cells">
        {weights.map((w, i) => (
          <div
            key={i}
            title={`${fmtClock(new Date(end - (23 - i) * 3.6e6).toISOString())}: weight ${(w * 100).toFixed(1)}%`}
            style={{ opacity: 0.12 + 0.88 * (w / max) }}
          />
        ))}
      </div>
      <div className="attn-axis muted small">
        <span>24 h ago</span>
        <span>most weight {top.map((h) => (h === 1 ? "last hour" : `${h} h ago`)).join(", ")}</span>
        <span>now</span>
      </div>
    </div>
  );
}
