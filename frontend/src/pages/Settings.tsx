import { useEffect, useState } from "react";
import { api, ApiError, jsonBody } from "../api";
import PageTitle from "../components/PageTitle";
import { useRiskTarget } from "../target";

interface SettingsData {
  risk_alert_threshold: number;
  alert_rules: Record<string, number>;
  rule_labels: Record<string, string>;
  defaults: Record<string, number>;
  can_edit: boolean;
}

export default function SettingsPage() {
  const target = useRiskTarget();
  const [s, setS] = useState<SettingsData | null>(null);
  const [status, setStatus] = useState<string | null>(null);

  useEffect(() => {
    api<SettingsData>("/api/settings").then(setS);
  }, []);

  if (!s) return <p className="muted page">Loading…</p>;
  const ro = !s.can_edit;
  const setRule = (k: string, v: number) => setS({ ...s, alert_rules: { ...s.alert_rules, [k]: v } });

  const save = async () => {
    try {
      const out = await api<SettingsData>("/api/settings", {
        method: "PUT",
        ...jsonBody({ risk_alert_threshold: s.risk_alert_threshold, alert_rules: s.alert_rules }),
      });
      setS(out);
      setStatus("Saved. New readings use these limits.");
    } catch (e) {
      setStatus(e instanceof ApiError ? e.message : "Could not save");
    }
    window.setTimeout(() => setStatus(null), 3000);
  };

  return (
    <div className="page">
      <PageTitle title="Settings" />
      {ro && <p className="info-box">Only an administrator can change these settings. You can see the limits your ward uses.</p>}

      <section className="card">
        <div className="card-head">
          <h2>Risk alert threshold</h2>
        </div>
        <p className="muted">
          Raise a critical alert when a patient's predicted {target.long.toLowerCase()} rises to this level. The Risk Model page
          shows, for each level, how many hours would be flagged and how many deaths it would catch.
        </p>
        <div className="slider-row">
          <input
            type="range"
            min={0.01}
            max={0.5}
            step={0.01}
            value={s.risk_alert_threshold}
            disabled={ro}
            onChange={(e) => setS({ ...s, risk_alert_threshold: Number(e.target.value) })}
            aria-label="Risk alert threshold"
          />
          <strong>{Math.round(s.risk_alert_threshold * 100)}%</strong>
        </div>
      </section>

      <section className="card">
        <div className="card-head">
          <h2>Bedside alert limits</h2>
        </div>
        <p className="muted">An alert fires when a reading crosses a limit, then waits an hour before repeating for the same patient.</p>
        <div className="rules-grid">
          {Object.keys(s.defaults).map((k) => (
            <label key={k} className="rule">
              <span>{s.rule_labels[k] ?? k}</span>
              <input
                type="number"
                step="any"
                value={s.alert_rules[k]}
                disabled={ro}
                onChange={(e) => setRule(k, Number(e.target.value))}
              />
              {s.alert_rules[k] !== s.defaults[k] && <small className="muted">default {s.defaults[k]}</small>}
            </label>
          ))}
        </div>
      </section>

      {!ro && (
        <div className="form-actions">
          <button className="ghost" onClick={() => setS({ ...s, alert_rules: { ...s.defaults } })}>
            Reset limits to defaults
          </button>
          <button onClick={save}>Save settings</button>
          {status && <span className="muted">{status}</span>}
        </div>
      )}
    </div>
  );
}
