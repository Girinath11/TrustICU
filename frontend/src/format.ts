import type { VitalName } from "./api";

export const VITAL_META: Record<VitalName, { label: string; short: string; unit: string; low?: number; high?: number }> = {
  heart_rate: { label: "Heart rate", short: "HR", unit: "bpm", low: 50, high: 120 },
  spo2: { label: "SpO2", short: "SpO2", unit: "%", low: 92 },
  resp_rate: { label: "Respiratory rate", short: "RR", unit: "/min", low: 10, high: 25 },
  sys_bp: { label: "Systolic BP", short: "SBP", unit: "mmHg", low: 90, high: 180 },
  dia_bp: { label: "Diastolic BP", short: "DBP", unit: "mmHg", low: 40, high: 110 },
  temperature_c: { label: "Temperature", short: "Temp", unit: "°C", low: 36, high: 38.3 },
  fio2: { label: "FiO2", short: "FiO2", unit: "%" },
};

export function isAbnormal(name: VitalName, v: number | null | undefined): boolean {
  if (v == null) return false;
  const m = VITAL_META[name];
  return (m.low != null && v < m.low) || (m.high != null && v > m.high);
}

export function fmtVital(name: VitalName, v: number | null | undefined): string {
  if (v == null) return "--";
  return name === "temperature_c" ? v.toFixed(1) : Math.round(v).toString();
}

export type RiskBand = "high" | "elevated" | "low" | "none";

/** High at or above the hospital's alert threshold, elevated from half of it. */
export function riskBand(risk: number | null | undefined, threshold: number): RiskBand {
  if (risk == null) return "none";
  if (risk >= threshold) return "high";
  if (risk >= threshold / 2) return "elevated";
  return "low";
}

export function fmtRisk(risk: number | null | undefined): string {
  if (risk == null) return "--";
  const pct = risk * 100;
  return pct < 1 ? "<1%" : `${pct.toFixed(pct < 10 ? 1 : 0)}%`;
}

export function fmtTime(ts: string | null | undefined): string {
  if (!ts) return "--";
  return new Date(ts + (ts.endsWith("Z") ? "" : "Z")).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtClock(ts: string | null | undefined): string {
  if (!ts) return "--:--";
  return new Date(ts + (ts.endsWith("Z") ? "" : "Z")).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

export function toMs(ts: string): number {
  return Date.parse(ts + (ts.endsWith("Z") ? "" : "Z"));
}

export function hoursBetween(a: string, b: string | null | undefined): string {
  if (!b) return "--";
  const h = (toMs(b) - toMs(a)) / 3.6e6;
  return h < 48 ? `${Math.max(0, Math.round(h))} h` : `${(h / 24).toFixed(1)} days`;
}

export const LAB_LABELS: Record<string, { label: string; unit: string }> = {
  creatinine: { label: "Creatinine", unit: "mg/dL" },
  glucose: { label: "Glucose", unit: "mg/dL" },
  hemoglobin: { label: "Hemoglobin", unit: "g/dL" },
  lactate: { label: "Lactate", unit: "mmol/L" },
  platelet_count: { label: "Platelets", unit: "K/µL" },
  potassium: { label: "Potassium", unit: "mEq/L" },
  sodium: { label: "Sodium", unit: "mEq/L" },
};

export function shortUnit(unit: string): string {
  const m = unit.match(/\(([^)]+)\)/);
  return m ? m[1] : unit;
}
