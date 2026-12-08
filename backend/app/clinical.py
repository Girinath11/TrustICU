"""Core clinical services: admissions, monitor ingest and risk scoring.

Every function returns the events to push to that hospital's dashboards.
"""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
from sqlalchemy.orm import Session

from . import alerts, monitoring
from .config import SCORE_EVERY_MINUTES
from .features import LAB_LOOKBACK, LOOKBACK, VITALS, build_features, build_sequence, static_vector
from .models import Alert, Bed, Hospital, LabResult, Patient, Prediction, Stay, VitalReading
from .news2 import news2
from .risk import load_model

# NEWS2 uses the latest value of each vital seen within this window.
NEWS2_CARRY = timedelta(hours=6)


def vitals_dict(r: VitalReading) -> dict:
    return {"ts": r.ts, **{v: getattr(r, v) for v in VITALS}}


def prediction_dict(p: Prediction) -> dict:
    return {
        "ts": p.ts,
        "risk": p.risk,
        "risk_low": p.risk_low,
        "risk_high": p.risk_high,
        "news2": p.news2,
        "drivers": p.drivers,
        "attention": p.attention,
        "model_risks": p.model_risks,
        "model_version": p.model_version,
    }


def alert_dict(a: Alert, bed: str | None = None) -> dict:
    return {
        "id": a.id,
        "stay_id": a.stay_id,
        "bed": bed,
        "ts": a.ts,
        "kind": a.kind,
        "severity": a.severity,
        "message": a.message,
        "acknowledged": a.acknowledged,
        "acknowledged_at": a.acknowledged_at,
    }


def active_stay_in_bed(db: Session, hospital_id: int, bed_label: str) -> Stay | None:
    return (
        db.query(Stay)
        .join(Bed, Stay.bed_id == Bed.id)
        .filter(Bed.hospital_id == hospital_id, Bed.label == bed_label, Stay.status == "active")
        .one_or_none()
    )


def admit(db: Session, hospital: Hospital, data: dict) -> list[dict]:
    bed = db.query(Bed).filter_by(hospital_id=hospital.id, label=data["bed"]).one_or_none()
    if bed is None:
        raise ValueError(f"Unknown bed {data['bed']}")
    if active_stay_in_bed(db, hospital.id, bed.label):
        raise ValueError(f"Bed {bed.label} is occupied")
    patient = Patient(
        hospital_id=hospital.id,
        mrn=data["mrn"],
        display_name=data["display_name"],
        age=data["age"],
        sex=data["sex"],
    )
    db.add(patient)
    db.flush()
    stay = Stay(
        hospital_id=hospital.id,
        patient_id=patient.id,
        bed_id=bed.id,
        mimic_stay_id=data.get("mimic_stay_id", 0),
        care_unit=data["care_unit"],
        admission_type=data["admission_type"],
        admission_location=data["admission_location"],
        diagnoses=data.get("diagnoses", []),
        admit_time=_naive(data["ts"]),
        time_shift_s=data.get("time_shift_s", 0.0),
    )
    db.add(stay)
    db.flush()
    return [{"type": "adt", "action": "admitted", "bed": bed.label, "stay_id": stay.id, "ts": stay.admit_time}]


def end_stay(
    db: Session, hospital: Hospital, bed_label: str, ts: datetime, status: str, died_in_hospital: bool | None = None
) -> list[dict]:
    stay = active_stay_in_bed(db, hospital.id, bed_label)
    if stay is None:
        return []
    stay.status = status
    stay.died_in_hospital = True if status == "deceased" else died_in_hospital
    stay.end_time = _naive(ts)
    return [{"type": "adt", "action": status, "bed": bed_label, "stay_id": stay.id, "ts": stay.end_time}]


def ingest(db: Session, hospital: Hospital, readings: list[dict], score: bool = True) -> list[dict]:
    """Store monitor readings (and lab results) and score stays that are due."""
    events: list[dict] = []
    due: dict[int, tuple[Stay, datetime]] = {}
    stays_by_bed: dict[str, Stay | None] = {}
    for r in readings:
        bed = r["bed"]
        if bed not in stays_by_bed:
            stays_by_bed[bed] = active_stay_in_bed(db, hospital.id, bed)
        stay = stays_by_bed[bed]
        if stay is None:
            continue
        ts = _naive(r["ts"])
        vit = {v: r.get("vitals", {}).get(v) for v in VITALS}
        if any(x is not None for x in vit.values()):
            row = VitalReading(stay_id=stay.id, ts=ts, **vit)
            db.add(row)
            events.append({"type": "vitals", "stay_id": stay.id, "bed": bed, **vitals_dict(row)})
            for a in alerts.check_vitals(db, stay, hospital, ts, vit):
                events.append({"type": "alert", **alert_dict(a, bed)})
        for lab in r.get("labs", []):
            db.add(LabResult(stay_id=stay.id, ts=ts, name=lab["name"], value=lab["value"]))
            events.append({"type": "lab", "stay_id": stay.id, "bed": bed, "ts": ts, **lab})
        # Scoring is driven by monitor readings; a lab result alone does not trigger it.
        if score and any(x is not None for x in vit.values()) and (
            stay.last_scored_at is None or ts - stay.last_scored_at >= timedelta(minutes=SCORE_EVERY_MINUTES)
        ):
            due[stay.id] = (stay, ts)
    db.flush()
    for stay, ts in due.values():
        events.extend(score_stay(db, hospital, stay, ts))
    return events


def score_stay(db: Session, hospital: Hospital, stay: Stay, at: datetime) -> list[dict]:
    vitals = load_vitals_frame(db, stay.id, at - LOOKBACK, at)
    labs = pd.DataFrame(
        [
            (l.ts, l.name, l.value)
            for l in db.query(LabResult).filter(
                LabResult.stay_id == stay.id, LabResult.ts > at - LAB_LOOKBACK, LabResult.ts <= at
            )
        ],
        columns=["ts", "name", "value"],
    )
    recent = vitals[vitals["ts"] > at - NEWS2_CARRY].ffill()
    last = recent.iloc[-1] if len(recent) else None
    n2 = (
        news2(last["resp_rate"], last["spo2"], last["fio2"], last["sys_bp"], last["heart_rate"], last["temperature_c"])
        if last is not None
        else None
    )
    model = load_model()
    previous = db.query(Prediction).filter_by(stay_id=stay.id).order_by(Prediction.ts.desc()).first()
    pred = Prediction(stay_id=stay.id, ts=at, news2=n2, drivers=[])
    if model is not None and len(vitals):
        feats = build_features(vitals, labs, at, stay.admit_time)
        sc = model.score(feats, build_sequence(vitals, at), static_vector(feats))
        pred.risk, pred.risk_low, pred.risk_high = sc.risk, sc.low, sc.high
        pred.drivers, pred.attention, pred.model_risks = sc.drivers, sc.attention, sc.members
        pred.features = {f: monitoring.clean(float(feats[f])) for f in monitoring.DRIFT_FEATURES}
        pred.model_version = model.version
    db.add(pred)
    stay.last_scored_at = at
    db.flush()
    bed = stay.bed.label if stay.bed else None
    events = [{"type": "prediction", "stay_id": stay.id, "bed": bed, **prediction_dict(pred)}]
    for a in alerts.check_prediction(db, stay, hospital, pred, previous):
        events.append({"type": "alert", **alert_dict(a, bed)})
    return events


def load_vitals_frame(db: Session, stay_id: int, start: datetime, end: datetime) -> pd.DataFrame:
    rows = (
        db.query(VitalReading)
        .filter(VitalReading.stay_id == stay_id, VitalReading.ts > start, VitalReading.ts <= end)
        .order_by(VitalReading.ts)
        .all()
    )
    df = pd.DataFrame([vitals_dict(r) for r in rows], columns=["ts", *VITALS])
    df["ts"] = pd.to_datetime(df["ts"])
    return df.astype({v: float for v in VITALS})


def _naive(ts) -> datetime:
    """Store all times as naive UTC."""
    t = pd.Timestamp(ts)
    if t.tzinfo is not None:
        t = t.tz_convert("UTC").tz_localize(None)
    return t.to_pydatetime()
