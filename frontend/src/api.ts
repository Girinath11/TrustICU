export const VITALS = ["heart_rate", "spo2", "resp_rate", "sys_bp", "dia_bp", "temperature_c", "fio2"] as const;
export type VitalName = (typeof VITALS)[number];
export type Vitals = { ts: string } & Record<VitalName, number | null>;

export interface Driver {
  feature: string;
  label: string;
  value: number | null;
  impact: number;
}
export interface Prediction {
  ts: string;
  risk: number | null;
  risk_low?: number | null;
  risk_high?: number | null;
  news2: number | null;
  drivers: Driver[];
  attention?: number[] | null;
  model_risks?: Record<string, number> | null;
  model_version: string | null;
}
export interface Alert {
  id: number;
  stay_id: number;
  bed: string | null;
  ts: string;
  kind: string;
  severity: "warning" | "critical";
  message: string;
  acknowledged: boolean;
  acknowledged_at?: string | null;
  acknowledged_by?: string | null;
}
export interface Note {
  id: number;
  ts: string;
  text: string;
  author: string;
  role: Role;
}
export interface Patient {
  mrn: string;
  name: string;
  age: number;
  sex: string;
}
export interface StaySummary {
  id: number;
  patient: Patient;
  care_unit: string;
  admit_time: string;
  status: string;
  vitals: Vitals | null;
  prediction: Prediction | null;
  open_alerts: number;
}
export interface Ward {
  hospital: { id: number; name: string; risk_alert_threshold: number };
  monitor_time: string | null;
  beds: { bed: string; stay: StaySummary | null }[];
}
export interface StayDetail extends StaySummary {
  bed: string | null;
  admission_type: string;
  admission_location: string;
  diagnoses: string[];
  end_time: string | null;
  vital_series: Vitals[];
  predictions: Prediction[];
  labs: { ts: string; name: string; value: number }[];
  alerts: Alert[];
  notes: Note[];
  risk_alert_threshold: number;
}
export type Role = "admin" | "doctor" | "nurse" | "support";
export const ROLE_LABEL: Record<Role, string> = { admin: "Administrator", doctor: "Doctor", nurse: "Nurse", support: "Support (read-only)" };
/** Roles a hospital admin can give to staff. */
export const STAFF_ROLES: Partial<Record<Role, string>> = { admin: "Administrator", doctor: "Doctor", nurse: "Nurse" };
export interface User {
  id: number;
  email: string;
  name: string;
  role: Role;
  active?: boolean;
  hospital: { id: number; name: string };
  idle_timeout_minutes?: number;
  support_until?: string | null;
}

export type LiveEvent =
  | ({ type: "vitals"; stay_id: number; bed: string } & Vitals)
  | ({ type: "prediction"; stay_id: number; bed: string } & Prediction)
  | ({ type: "alert" } & Alert)
  | { type: "lab"; stay_id: number; bed: string; ts: string; name: string; value: number }
  | { type: "adt"; action: string; bed: string; stay_id: number; ts: string };

const TOKEN_KEY = "trusticu.token";

export function getToken(): string | null {
  try {
    return localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token);
    else localStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: session lasts until reload */
  }
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken();
  const res = await fetch(path, {
    ...init,
    headers: { ...(init.headers ?? {}), ...(token ? { Authorization: `Bearer ${token}` } : {}) },
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    if (res.status === 401) window.dispatchEvent(new Event("trusticu:unauthorized"));
    throw new ApiError(res.status, detail);
  }
  return res.json();
}

type LoginOut = { access_token: string; user: User } | { mfa_required: true; mfa_token: string };

/** Signs in with a password. Returns the user, or a challenge when the account has two-factor sign-in. */
export async function login(email: string, password: string): Promise<User | { mfaToken: string }> {
  const body = new URLSearchParams({ username: email, password });
  const out = await api<LoginOut>("/api/auth/login", { method: "POST", body });
  if ("mfa_required" in out) return { mfaToken: out.mfa_token };
  setToken(out.access_token);
  return out.user;
}

export async function loginMfa(mfaToken: string, code: string): Promise<User> {
  const out = await api<{ access_token: string; user: User }>("/api/auth/login/mfa", {
    method: "POST",
    ...jsonBody({ mfa_token: mfaToken, code }),
  });
  setToken(out.access_token);
  return out.user;
}

export async function supportLogin(code: string): Promise<User> {
  const out = await api<{ access_token: string; user: User }>("/api/auth/support-login", { method: "POST", ...jsonBody({ code }) });
  setToken(out.access_token);
  return out.user;
}

/** Downloads a file from the API (with the sign-in token), e.g. the audit log CSV. */
export async function download(path: string, fallbackName: string) {
  const token = getToken();
  const res = await fetch(path, { headers: token ? { Authorization: `Bearer ${token}` } : {} });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? fallbackName;
  const url = URL.createObjectURL(await res.blob());
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function jsonBody(data: unknown): RequestInit {
  return { body: JSON.stringify(data), headers: { "Content-Type": "application/json" } };
}
