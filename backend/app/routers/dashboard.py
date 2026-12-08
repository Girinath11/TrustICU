"""Hospital overview for the dashboard home page: KPIs, 24 h trends and the admitted patient list."""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Alert, Bed, Prediction, Stay, User, VitalReading
from ..security import current_user

router = APIRouter(prefix="/api", tags=["dashboard"])

HOURS = 24


def _hour_index(now: datetime) -> pd.DatetimeIndex:
    end = pd.Timestamp(now).floor("1h")
    return pd.date_range(end - pd.Timedelta(hours=HOURS - 1), end, freq="1h")


@router.get("/dashboard")
def dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    hid = user.hospital_id
    hospital = user.hospital
    threshold = hospital.risk_alert_threshold
    now = (
        db.query(func.max(VitalReading.ts)).join(Stay, VitalReading.stay_id == Stay.id).filter(Stay.hospital_id == hid).scalar()
        or datetime.utcnow()
    )
    since = now - timedelta(hours=HOURS)
    hours = _hour_index(now)

    n_beds = db.query(func.count(Bed.id)).filter(Bed.hospital_id == hid).scalar()
    stays = db.query(Stay).filter(Stay.hospital_id == hid).all()
    active = [s for s in stays if s.status == "active"]

    # Occupancy per hour: stays admitted before the hour end and not yet ended.
    occupancy = []
    for h in hours:
        h_end = (h + pd.Timedelta(hours=1)).to_pydatetime()
        occupancy.append(sum(1 for s in stays if s.admit_time < h_end and (s.end_time is None or s.end_time >= h_end)))

    preds = pd.DataFrame(
        [
            (p.stay_id, p.ts, p.risk, p.news2)
            for p in db.query(Prediction)
            .join(Stay, Prediction.stay_id == Stay.id)
            .filter(Stay.hospital_id == hid, Prediction.ts > since - timedelta(hours=2))
        ],
        columns=["stay_id", "ts", "risk", "news2"],
    )
    risk_trend = []
    if len(preds):
        preds["hour"] = pd.to_datetime(preds["ts"]).dt.floor("1h")
        # Latest score per patient within each hour.
        last = preds.sort_values("ts").groupby(["hour", "stay_id"]).last().reset_index()
        g = last.groupby("hour")
        agg = pd.DataFrame(
            {
                "mean": g["risk"].mean(),
                "max": g["risk"].max(),
                "high": g["risk"].apply(lambda r: int((r >= threshold).sum())),
                "news2": g["news2"].mean(),
            }
        ).reindex(hours).ffill()  # the current hour may not have a score yet
        for h, r in agg.iterrows():
            risk_trend.append(
                {
                    "ts": h.to_pydatetime(),
                    "mean_risk": None if pd.isna(r["mean"]) else round(float(r["mean"]), 4),
                    "max_risk": None if pd.isna(r["max"]) else round(float(r["max"]), 4),
                    "high_risk": None if pd.isna(r["high"]) else int(r["high"]),
                    "mean_news2": None if pd.isna(r["news2"]) else round(float(r["news2"]), 1),
                }
            )

    alerts = db.query(Alert).filter(Alert.hospital_id == hid, Alert.ts > since, Alert.ts <= now).all()
    alert_hours = pd.DataFrame([(a.ts, a.severity, a.kind) for a in alerts], columns=["ts", "severity", "kind"])
    alerts_by_block = []
    for start in pd.date_range(hours[0], hours[-1], freq="4h"):
        end = start + pd.Timedelta(hours=4)
        block = alert_hours[(alert_hours["ts"] >= start) & (alert_hours["ts"] < end)] if len(alert_hours) else alert_hours
        alerts_by_block.append(
            {
                "ts": start.to_pydatetime(),
                "critical": int((block["severity"] == "critical").sum()) if len(block) else 0,
                "warning": int((block["severity"] == "warning").sum()) if len(block) else 0,
            }
        )
    alerts_per_hour = (
        alert_hours.assign(hour=pd.to_datetime(alert_hours["ts"]).dt.floor("1h")).groupby("hour").size().reindex(hours, fill_value=0)
        if len(alert_hours)
        else pd.Series(0, index=hours)
    )
    open_alerts = (
        db.query(func.count(Alert.id))
        .join(Stay, Alert.stay_id == Stay.id)
        .filter(Alert.hospital_id == hid, Alert.acknowledged.is_(False), Stay.status == "active")
        .scalar()
    )

    # Hourly ward-average vitals.
    vit = pd.DataFrame(
        [
            (r.ts, r.heart_rate, r.spo2, r.resp_rate, r.sys_bp)
            for r in db.query(VitalReading)
            .join(Stay, VitalReading.stay_id == Stay.id)
            .filter(Stay.hospital_id == hid, VitalReading.ts > since)
        ],
        columns=["ts", "heart_rate", "spo2", "resp_rate", "sys_bp"],
    )
    vitals_trend = []
    if len(vit):
        vit["ts"] = pd.to_datetime(vit["ts"])
        hv = vit.set_index("ts").astype(float).resample("1h").mean().reindex(hours)
        for h, r in hv.iterrows():
            vitals_trend.append({"ts": h.to_pydatetime(), **{k: None if pd.isna(v) else round(float(v), 1) for k, v in r.items()}})

    # Current state per active patient.
    latest = {}
    for s in active:
        p = db.query(Prediction).filter_by(stay_id=s.id).order_by(Prediction.ts.desc()).first()
        n_open = db.query(func.count(Alert.id)).filter(Alert.stay_id == s.id, Alert.acknowledged.is_(False)).scalar()
        latest[s.id] = (p, n_open)
    news_bands = {"low": 0, "medium": 0, "high": 0}
    for p, _ in latest.values():
        if p and p.news2 is not None:
            news_bands["high" if p.news2 >= 7 else "medium" if p.news2 >= 5 else "low"] += 1
    risks = [p.risk for p, _ in latest.values() if p and p.risk is not None]

    def count_since(attr: str, status: str | None = None) -> int:
        return sum(
            1
            for s in stays
            if getattr(s, attr) is not None and since < getattr(s, attr) <= now and (status is None or s.status == status)
        )

    patients = []
    for s in sorted(active, key=lambda s: s.bed.label if s.bed else ""):
        p, n_open = latest[s.id]
        patients.append(
            {
                "stay_id": s.id,
                "bed": s.bed.label if s.bed else None,
                "name": s.patient.display_name,
                "mrn": s.patient.mrn,
                "age": s.patient.age,
                "sex": s.patient.sex,
                "care_unit": s.care_unit,
                "admit_time": s.admit_time,
                "diagnosis": s.diagnoses[0] if s.diagnoses else None,
                "risk": p.risk if p else None,
                "news2": p.news2 if p else None,
                "open_alerts": n_open,
            }
        )

    return {
        "hospital": {"name": hospital.name, "risk_alert_threshold": threshold},
        "monitor_time": now,
        "kpis": {
            "beds": n_beds,
            "occupied": len(active),
            "high_risk": sum(1 for r in risks if r >= threshold),
            "mean_risk": sum(risks) / len(risks) if risks else None,
            "open_alerts": open_alerts,
            "alerts_24h": len(alerts),
            "admissions_24h": count_since("admit_time"),
            "discharges_24h": count_since("end_time", "discharged"),
            "deaths_24h": count_since("end_time", "deceased"),
            "mean_news2": (
                sum(p.news2 for p, _ in latest.values() if p and p.news2 is not None)
                / max(1, sum(1 for p, _ in latest.values() if p and p.news2 is not None))
            ),
        },
        "occupancy_trend": [{"ts": h.to_pydatetime(), "occupied": o} for h, o in zip(hours, occupancy)],
        "alerts_trend": [{"ts": h.to_pydatetime(), "alerts": int(n)} for h, n in alerts_per_hour.items()],
        "risk_trend": risk_trend,
        "alerts_by_block": alerts_by_block,
        "vitals_trend": vitals_trend,
        "news2_bands": news_bands,
        "patients": patients,
    }
