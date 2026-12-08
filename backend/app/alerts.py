"""Alert rules for live vitals, NEWS2 and model risk."""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .config import ALERT_COOLDOWN_MINUTES
from .models import Alert, Hospital, Prediction, Stay

# Default limits; each hospital can change them on the Settings page.
DEFAULT_RULES = {
    "spo2_low": 88,
    "heart_rate_high": 140,
    "heart_rate_low": 40,
    "sys_bp_low": 85,
    "resp_rate_high": 30,
    "resp_rate_low": 8,
    "temperature_high": 39.5,
    "news2_high": 7,
}
RULE_LABELS = {
    "spo2_low": "SpO2 below (%)",
    "heart_rate_high": "Heart rate above (bpm)",
    "heart_rate_low": "Heart rate below (bpm)",
    "sys_bp_low": "Systolic BP below (mmHg)",
    "resp_rate_high": "Respiratory rate above (/min)",
    "resp_rate_low": "Respiratory rate below (/min)",
    "temperature_high": "Temperature above (°C)",
    "news2_high": "NEWS2 at or above",
}

# (vital, rule key, direction, kind, severity, message template)
VITAL_RULES = [
    ("spo2", "spo2_low", "below", "low_spo2", "critical", "SpO2 {v:.0f}%"),
    ("heart_rate", "heart_rate_high", "above", "high_hr", "critical", "Heart rate {v:.0f} bpm"),
    ("heart_rate", "heart_rate_low", "below", "low_hr", "critical", "Heart rate {v:.0f} bpm"),
    ("sys_bp", "sys_bp_low", "below", "low_sbp", "critical", "Systolic BP {v:.0f} mmHg"),
    ("resp_rate", "resp_rate_high", "above", "high_rr", "warning", "Respiratory rate {v:.0f}/min"),
    ("resp_rate", "resp_rate_low", "below", "low_rr", "warning", "Respiratory rate {v:.0f}/min"),
    ("temperature_c", "temperature_high", "above", "fever", "warning", "Temperature {v:.1f} °C"),
]


def rules_for(hospital: Hospital) -> dict:
    return {**DEFAULT_RULES, **(hospital.alert_rules or {})}


def _recent(db: Session, stay_id: int, kind: str, ts: datetime) -> bool:
    since = ts - timedelta(minutes=ALERT_COOLDOWN_MINUTES)
    return (
        db.query(Alert.id)
        .filter(Alert.stay_id == stay_id, Alert.kind == kind, Alert.ts > since, Alert.ts <= ts)
        .first()
        is not None
    )


def _raise(db: Session, stay: Stay, ts: datetime, kind: str, severity: str, message: str) -> Alert | None:
    if _recent(db, stay.id, kind, ts):
        return None
    alert = Alert(hospital_id=stay.hospital_id, stay_id=stay.id, ts=ts, kind=kind, severity=severity, message=message)
    db.add(alert)
    db.flush()
    return alert


def check_vitals(db: Session, stay: Stay, hospital: Hospital, ts: datetime, vitals: dict) -> list[Alert]:
    rules = rules_for(hospital)
    out = []
    for vital, key, direction, kind, severity, msg in VITAL_RULES:
        v = vitals.get(vital)
        if v is None:
            continue
        limit = rules[key]
        if (direction == "below" and v < limit) or (direction == "above" and v > limit):
            a = _raise(db, stay, ts, kind, severity, msg.format(v=v))
            if a:
                out.append(a)
    return out


def check_prediction(
    db: Session, stay: Stay, hospital: Hospital, pred: Prediction, previous: Prediction | None
) -> list[Alert]:
    """Alert when risk or NEWS2 crosses its threshold, not on every hour it stays above."""
    out = []
    threshold = hospital.risk_alert_threshold
    was_high = previous is not None and previous.risk is not None and previous.risk >= threshold
    if pred.risk is not None and pred.risk >= threshold and not was_high:
        a = _raise(db, stay, pred.ts, "high_risk", "critical", f"24 h mortality risk rose to {pred.risk:.0%}")
        if a:
            out.append(a)
    news_limit = rules_for(hospital)["news2_high"]
    was_news_high = previous is not None and previous.news2 is not None and previous.news2 >= news_limit
    if pred.news2 is not None and pred.news2 >= news_limit and not was_news_high:
        a = _raise(db, stay, pred.ts, "news2_high", "warning", f"NEWS2 rose to {pred.news2}")
        if a:
            out.append(a)
    return out
