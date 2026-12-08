import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Link } from "react-router-dom";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  LabelList,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api";
import Ecg from "../components/Ecg";
import Icon from "../components/Icon";
import PatientTable, { type PatientRow } from "../components/PatientTable";
import { fmtClock, fmtRisk, toMs } from "../format";
import { useLive } from "../live";

interface Dash {
  hospital: { name: string; risk_alert_threshold: number };
  monitor_time: string;
  kpis: {
    beds: number;
    occupied: number;
    high_risk: number;
    mean_risk: number | null;
    open_alerts: number;
    alerts_24h: number;
    admissions_24h: number;
    discharges_24h: number;
    deaths_24h: number;
    mean_news2: number;
  };
  occupancy_trend: { ts: string; occupied: number }[];
  alerts_trend: { ts: string; alerts: number }[];
  risk_trend: {
    ts: string;
    mean_risk: number | null;
    max_risk: number | null;
    high_risk: number | null;
    mean_news2: number | null;
  }[];
  alerts_by_block: { ts: string; critical: number; warning: number }[];
  vitals_trend: {
    ts: string;
    heart_rate: number | null;
    spo2: number | null;
    resp_rate: number | null;
    sys_bp: number | null;
  }[];
  news2_bands: { low: number; medium: number; high: number };
  patients: PatientRow[];
}

const C = {
  purple: "#2f6f57",
  violet: "#43d14b",
  teal: "#43d14b",
  green: "#4caf50",
  orange: "#f5a623",
  blue: "#3b82f6",
  red: "#ef5b6b",
  gray: "#9aa3b2",
};

const tick = { fontSize: 11, fill: "#6b7280" };
const tooltipStyle = {
  borderRadius: 8,
  border: "1px solid #e5e7eb",
  fontSize: 12,
};
const hourLabel = (t: number) => fmtClock(new Date(t).toISOString());

export default function DashboardPage() {
  const [d, setD] = useState<Dash | null>(null);
  const [error, setError] = useState<string | null>(null);
  const dirty = useRef(false);

  const load = useCallback(() => {
    api<Dash>("/api/dashboard")
      .then(setD)
      .catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  // Summary numbers refresh every 10 s while live events keep arriving.
  useLive((events) => {
    if (events.some((e) => e.type !== "vitals")) dirty.current = true;
  });
  useEffect(() => {
    const t = window.setInterval(() => {
      if (dirty.current) {
        dirty.current = false;
        load();
      }
    }, 10000);
    return () => window.clearInterval(t);
  }, [load]);

  if (error) return <p className="error page">{error}</p>;
  if (!d) return <p className="muted page">Loading dashboard…</p>;

  const k = d.kpis;
  const thr = d.hospital.risk_alert_threshold;
  const risk = d.risk_trend.map((r) => ({
    t: toMs(r.ts),
    mean: r.mean_risk == null ? null : +(r.mean_risk * 100).toFixed(2),
    max: r.max_risk == null ? null : +(r.max_risk * 100).toFixed(2),
    high: r.high_risk,
    news2: r.mean_news2,
  }));
  const occ = d.occupancy_trend.map((r) => ({ t: toMs(r.ts), v: r.occupied }));
  const alertsHourly = d.alerts_trend.map((r) => ({
    t: toMs(r.ts),
    v: r.alerts,
  }));
  const blocks = d.alerts_by_block.map((r) => ({ t: toMs(r.ts), ...r }));
  const vitals = d.vitals_trend.map((r) => ({ t: toMs(r.ts), ...r }));
  const lastVit = [...d.vitals_trend]
    .reverse()
    .find((v) => v.heart_rate != null);
  const critical24 = d.alerts_by_block.reduce((s, b) => s + b.critical, 0);
  const warning24 = d.alerts_by_block.reduce((s, b) => s + b.warning, 0);
  const free = k.beds - k.occupied;

  return (
    <div className="page">
      <Hero
        hospital={d.hospital.name}
        monitorTime={d.monitor_time}
        occupied={k.occupied}
        beds={k.beds}
        highRisk={k.high_risk}
        openAlerts={k.open_alerts}
        meanRisk={k.mean_risk}
      />
      <div className="people">
        {[...d.patients]
          .sort((a, b) => (b.risk ?? -1) - (a.risk ?? -1))
          .slice(0, 4)
          .map((p) => (
            <Link key={p.stay_id} to={`/patients/${p.stay_id}`} className="person">
              <span className="avatar">{p.bed?.slice(-2) ?? "–"}</span>
              <div>
                <strong>{p.name}</strong>
                <span>
                  {p.bed} · {p.age} {p.sex}
                </span>
              </div>
              <span className={`risk-tag ${p.risk != null && p.risk >= thr ? "high" : ""}`}>{fmtRisk(p.risk)}</span>
            </Link>
          ))}
      </div>

      <div className="dash-top">
        <div className="stat-grid">
          <StatCard
            title="ICU Patients"
            icon="patients"
            value={`${k.occupied}`}
            suffix={`/ ${k.beds} beds`}
            progress={k.occupied / Math.max(1, k.beds)}
            gradient="purple"
            chart={<MiniBars data={occ} color={C.purple} />}
          />
          <StatCard
            title="High-Risk Patients"
            icon="pulse"
            value={`${k.high_risk}`}
            suffix={`risk ≥ ${fmtRisk(thr)}`}
            progress={k.high_risk / Math.max(1, k.occupied)}
            gradient="pink"
            valueClass={k.high_risk > 0 ? "red" : "green"}
            chart={
              <MiniLine
                data={risk.map((r) => ({ t: r.t, v: r.high }))}
                color={C.red}
              />
            }
          />
          <StatCard
            title="Open Alerts"
            icon="bell"
            value={`${k.open_alerts}`}
            suffix={`${k.alerts_24h} in 24 h`}
            progress={k.open_alerts / Math.max(1, k.alerts_24h)}
            gradient="orange"
            chart={<MiniBars data={alertsHourly} color={C.orange} />}
          />
          <StatCard
            title="Average NEWS2"
            icon="chart"
            value={k.mean_news2.toFixed(1)}
            suffix="of 20"
            progress={k.mean_news2 / 20}
            gradient="green"
            chart={
              <MiniArea
                data={risk.map((r) => ({ t: r.t, v: r.news2 }))}
                color={C.purple}
              />
            }
          />
        </div>

        <Card title="WARD MORTALITY RISK, LAST 24 H" className="survey" upper>
          <div className="legend">
            <span>
              <i style={{ background: C.purple }} /> Average patient
            </span>
            <span>
              <i className="dashed" style={{ borderColor: C.gray }} /> Highest
              patient
            </span>
            <span>
              <i className="dashed" style={{ borderColor: C.red }} /> Alert
              threshold
            </span>
          </div>
          <ResponsiveContainer width="100%" height={260}>
            <LineChart
              data={risk}
              margin={{ top: 8, right: 12, bottom: 0, left: -14 }}
            >
              <CartesianGrid stroke="#eef0f4" vertical={false} />
              <XAxis
                dataKey="t"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={hourLabel}
                tick={tick}
                axisLine={false}
                tickLine={false}
                minTickGap={30}
              />
              <YAxis tick={tick} axisLine={false} tickLine={false} unit="%" />
              <Tooltip
                contentStyle={tooltipStyle}
                labelFormatter={(t) => hourLabel(Number(t))}
                formatter={(v, n) => [
                  `${v}%`,
                  n === "mean" ? "Average" : "Highest",
                ]}
              />
              <ReferenceLine
                y={thr * 100}
                stroke={C.red}
                strokeDasharray="4 4"
              />
              <Line
                dataKey="max"
                stroke={C.gray}
                strokeDasharray="5 5"
                strokeWidth={2}
                dot={false}
                type="monotone"
                isAnimationActive={false}
                connectNulls
              />
              <Line
                dataKey="mean"
                stroke={C.purple}
                strokeWidth={2.5}
                dot={false}
                type="monotone"
                isAnimationActive={false}
                connectNulls
              />
            </LineChart>
          </ResponsiveContainer>
        </Card>
      </div>

      <div className="trio">
        <Card
          title="Bed Occupancy"
          note={
            free > 0 ? (
              <span className="up">
                {free} bed{free > 1 ? "s" : ""} free
              </span>
            ) : (
              <span className="down">Ward full</span>
            )
          }
        >
          <Stats
            items={[
              ["Admitted 24 h", k.admissions_24h],
              ["Discharged", k.discharges_24h],
              ["Died", k.deaths_24h],
            ]}
          />
          <ResponsiveContainer width="100%" height={210}>
            <AreaChart
              data={occ}
              margin={{ top: 10, right: 8, bottom: 0, left: -24 }}
            >
              <defs>
                <linearGradient id="occ" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor={C.teal} stopOpacity={0.45} />
                  <stop offset="100%" stopColor={C.teal} stopOpacity={0.03} />
                </linearGradient>
              </defs>
              <CartesianGrid stroke="#eef0f4" vertical={false} />
              <XAxis
                dataKey="t"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={hourLabel}
                tick={tick}
                axisLine={false}
                tickLine={false}
                minTickGap={40}
              />
              <YAxis
                tick={tick}
                axisLine={false}
                tickLine={false}
                domain={[0, k.beds]}
                allowDecimals={false}
              />
              <Tooltip
                contentStyle={tooltipStyle}
                labelFormatter={(t) => hourLabel(Number(t))}
                formatter={(v) => [v, "Patients"]}
              />
              <Area
                dataKey="v"
                stroke={C.teal}
                strokeWidth={2.5}
                fill="url(#occ)"
                type="stepAfter"
                isAnimationActive={false}
              />
            </AreaChart>
          </ResponsiveContainer>
        </Card>

        <Card
          title="Alerts"
          note={
            k.open_alerts > 0 ? (
              <span className="down">{k.open_alerts} waiting</span>
            ) : (
              <span className="up">All acknowledged</span>
            )
          }
        >
          <Stats
            items={[
              ["Critical 24 h", critical24],
              ["Warning 24 h", warning24],
              ["Open now", k.open_alerts],
            ]}
          />
          <ResponsiveContainer width="100%" height={210}>
            <BarChart
              data={blocks}
              margin={{ top: 10, right: 8, bottom: 0, left: -24 }}
            >
              <CartesianGrid stroke="#eef0f4" vertical={false} />
              <XAxis
                dataKey="t"
                tickFormatter={hourLabel}
                tick={tick}
                axisLine={false}
                tickLine={false}
              />
              <YAxis
                tick={tick}
                axisLine={false}
                tickLine={false}
                allowDecimals={false}
              />
              <Tooltip
                contentStyle={tooltipStyle}
                labelFormatter={(t) => `From ${hourLabel(Number(t))}`}
              />
              <Bar
                dataKey="critical"
                name="Critical"
                stackId="a"
                fill={C.red}
                isAnimationActive={false}
              >
                <LabelList
                  dataKey="critical"
                  position="center"
                  fill="#fff"
                  fontSize={11}
                  fontWeight={700}
                  formatter={(v) => (Number(v) ? v : "")}
                />
              </Bar>
              <Bar
                dataKey="warning"
                name="Warning"
                stackId="a"
                fill={C.orange}
                radius={[4, 4, 0, 0]}
                isAnimationActive={false}
              >
                <LabelList
                  dataKey="warning"
                  position="center"
                  fill="#fff"
                  fontSize={11}
                  fontWeight={700}
                  formatter={(v) => (Number(v) ? v : "")}
                />
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </Card>

        <Card
          title="Ward Vitals"
          note={<span className="muted">hourly average</span>}
        >
          <Stats
            items={[
              [
                "Heart rate",
                lastVit?.heart_rate != null
                  ? `${Math.round(lastVit.heart_rate)} bpm`
                  : "--",
              ],
              [
                "SpO2",
                lastVit?.spo2 != null ? `${Math.round(lastVit.spo2)}%` : "--",
              ],
              [
                "Resp. rate",
                lastVit?.resp_rate != null
                  ? `${Math.round(lastVit.resp_rate)}/min`
                  : "--",
              ],
            ]}
          />
          <ResponsiveContainer width="100%" height={210}>
            <LineChart
              data={vitals}
              margin={{ top: 10, right: 8, bottom: 0, left: -24 }}
            >
              <CartesianGrid stroke="#eef0f4" vertical={false} />
              <XAxis
                dataKey="t"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={hourLabel}
                tick={tick}
                axisLine={false}
                tickLine={false}
                minTickGap={40}
              />
              <YAxis
                tick={tick}
                axisLine={false}
                tickLine={false}
                domain={[0, 120]}
              />
              <Tooltip
                contentStyle={tooltipStyle}
                labelFormatter={(t) => hourLabel(Number(t))}
              />
              <Line
                dataKey="heart_rate"
                name="Heart rate"
                stroke={C.blue}
                strokeWidth={3}
                dot={false}
                type="monotone"
                isAnimationActive={false}
                connectNulls
              />
              <Line
                dataKey="spo2"
                name="SpO2"
                stroke={C.teal}
                strokeWidth={3}
                strokeDasharray="6 6"
                dot={false}
                type="monotone"
                isAnimationActive={false}
                connectNulls
              />
              <Line
                dataKey="resp_rate"
                name="Resp. rate"
                stroke={C.orange}
                strokeWidth={3}
                strokeDasharray="2 6"
                strokeLinecap="round"
                dot={false}
                type="monotone"
                isAnimationActive={false}
                connectNulls
              />
            </LineChart>
          </ResponsiveContainer>
        </Card>
      </div>

      <Card
        title="ADMITTED PATIENT LIST"
        upper
        action={
          <Link to="/beds" className="link-btn">
            Open live beds
          </Link>
        }
      >
        <PatientTable rows={d.patients} threshold={thr} />
      </Card>
    </div>
  );
}

function Card({
  title,
  note,
  action,
  upper,
  className,
  children,
}: {
  title: string;
  note?: ReactNode;
  action?: ReactNode;
  upper?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <section className={`card ${className ?? ""}`}>
      <div className={`card-head ${upper ? "upper" : ""}`}>
        <h2>{title}</h2>
        {note && <span className="card-note">{note}</span>}
        {action}
      </div>
      {children}
    </section>
  );
}

function Stats({ items }: { items: [string, ReactNode][] }) {
  return (
    <div className="stats">
      {items.map(([label, value]) => (
        <div key={label}>
          <span>{label}</span>
          <strong>{value}</strong>
        </div>
      ))}
    </div>
  );
}

function StatCard({
  title,
  value,
  suffix,
  progress,
  gradient,
  chart,
  icon,
  valueClass = "green",
}: {
  title: string;
  value: string;
  suffix: string;
  progress: number;
  gradient: string;
  chart: ReactNode;
  icon: Parameters<typeof Icon>[0]["name"];
  valueClass?: string;
}) {
  return (
    <div className={`card stat-card ${gradient}`}>
      <h3>
        <span className="stat-icon">
          <Icon name={icon} size={19} />
        </span>
        {title}
      </h3>
      <div className="stat-body">
        <div>
          <span className={`stat-value ${valueClass}`}>{value}</span>
          <span className="stat-suffix">{suffix}</span>
        </div>
        <div className="stat-chart">{chart}</div>
      </div>
      <div className="bar-track">
        <div
          className={`bar-fill ${gradient}`}
          style={{ width: `${Math.min(100, Math.max(3, progress * 100))}%` }}
        />
      </div>
    </div>
  );
}

type Pt = { t: number; v: number | null };

function MiniBars({ data, color }: { data: Pt[]; color: string }) {
  return (
    <ResponsiveContainer width="100%" height={52}>
      <BarChart data={data} margin={{ top: 2, right: 0, bottom: 0, left: 0 }}>
        <Bar
          dataKey="v"
          fill={color}
          radius={[2, 2, 0, 0]}
          isAnimationActive={false}
        />
      </BarChart>
    </ResponsiveContainer>
  );
}

function MiniLine({ data, color }: { data: Pt[]; color: string }) {
  return (
    <ResponsiveContainer width="100%" height={52}>
      <LineChart data={data} margin={{ top: 4, right: 2, bottom: 4, left: 2 }}>
        <YAxis hide domain={[0, "dataMax + 1"]} />
        <Line
          dataKey="v"
          stroke={color}
          strokeWidth={2}
          dot={false}
          type="stepAfter"
          isAnimationActive={false}
          connectNulls
        />
      </LineChart>
    </ResponsiveContainer>
  );
}

function MiniArea({ data, color }: { data: Pt[]; color: string }) {
  return (
    <ResponsiveContainer width="100%" height={52}>
      <AreaChart data={data} margin={{ top: 4, right: 0, bottom: 0, left: 0 }}>
        <YAxis hide domain={["dataMin - 1", "dataMax + 1"]} />
        <Area
          dataKey="v"
          stroke={color}
          fill={color}
          fillOpacity={0.35}
          strokeWidth={1.5}
          type="monotone"
          isAnimationActive={false}
          connectNulls
        />
      </AreaChart>
    </ResponsiveContainer>
  );
}

function greeting(iso: string) {
  const h = new Date(iso).getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function Hero({
  hospital,
  monitorTime,
  occupied,
  beds,
  highRisk,
  openAlerts,
  meanRisk,
}: {
  hospital: string;
  monitorTime: string;
  occupied: number;
  beds: number;
  highRisk: number;
  openAlerts: number;
  meanRisk: number | null;
}) {
  const r = 56;
  const circ = 2 * Math.PI * r;
  const share = occupied / Math.max(1, beds);
  return (
    <section className="hero">
      <div className="hero-dots" />
      <div>
        <span className="eyebrow-light">{hospital} · ICU command view</span>
        <h1>{greeting(monitorTime)}</h1>
        <p>
          {highRisk > 0
            ? `${highRisk} ${highRisk === 1 ? "patient needs" : "patients need"} a closer look right now. Everything else is streaming normally.`
            : "No patient is above the risk threshold right now. Monitors are streaming normally."}
        </p>
        <div className="hero-chips">
          <span className="hero-chip">
            <span className="dot" /> Live monitors
          </span>
          <span className="hero-chip">
            <b>{highRisk}</b> high risk
          </span>
          <span className="hero-chip">
            <b>{openAlerts}</b> open alerts
          </span>
          <span className="hero-chip">
            <b>{fmtRisk(meanRisk)}</b> average risk
          </span>
        </div>
      </div>
      <div className="hero-ring" title="Bed occupancy">
        <svg viewBox="0 0 132 132">
          <circle className="ring-bg" cx="66" cy="66" r={r} />
          <circle
            className="ring-fg"
            cx="66"
            cy="66"
            r={r}
            strokeDasharray={circ}
            strokeDashoffset={circ * (1 - share)}
          />
        </svg>
        <div>
          <strong>
            {occupied}/{beds}
          </strong>
          <span>beds in use</span>
        </div>
      </div>
      <Ecg />
    </section>
  );
}
