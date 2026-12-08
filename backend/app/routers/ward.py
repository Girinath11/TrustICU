"""Dashboard read endpoints. Every query is limited to the signed-in admin's hospital."""
from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import clinical
from ..db import get_db
from ..features import VITALS
from ..models import Alert, Bed, LabResult, Note, Prediction, Stay, User, VitalReading
from ..risk import load_model
from ..security import audit, current_user

router = APIRouter(prefix="/api", tags=["dashboard"])
LATEST_WINDOW = timedelta(hours=4)


def _latest_vitals(db: Session, stay_id: int) -> dict | None:
    """Most recent value of each vital, looking back up to LATEST_WINDOW."""
    last = db.query(func.max(VitalReading.ts)).filter(VitalReading.stay_id == stay_id).scalar()
    if last is None:
        return None
    df = clinical.load_vitals_frame(db, stay_id, last - LATEST_WINDOW, last).ffill()
    row = df.iloc[-1]
    return {"ts": last, **{v: (None if pd.isna(row[v]) else float(row[v])) for v in VITALS}}


def _latest_prediction(db: Session, stay_id: int) -> dict | None:
    p = db.query(Prediction).filter_by(stay_id=stay_id).order_by(Prediction.ts.desc()).first()
    return clinical.prediction_dict(p) if p else None


def _patient(stay: Stay) -> dict:
    p = stay.patient
    return {"mrn": p.mrn, "name": p.display_name, "age": p.age, "sex": p.sex}


def _stay_summary(db: Session, stay: Stay) -> dict:
    open_alerts = db.query(func.count(Alert.id)).filter(Alert.stay_id == stay.id, Alert.acknowledged.is_(False)).scalar()
    return {
        "id": stay.id,
        "patient": _patient(stay),
        "care_unit": stay.care_unit,
        "admit_time": stay.admit_time,
        "status": stay.status,
        "vitals": _latest_vitals(db, stay.id),
        "prediction": _latest_prediction(db, stay.id),
        "open_alerts": open_alerts,
    }


def _own_stay(db: Session, user: User, stay_id: int) -> Stay:
    stay = db.get(Stay, stay_id)
    if stay is None or stay.hospital_id != user.hospital_id:
        raise HTTPException(404, "Stay not found")
    return stay


@router.get("/ward")
def ward(user: User = Depends(current_user), db: Session = Depends(get_db)):
    beds = []
    for bed in db.query(Bed).filter_by(hospital_id=user.hospital_id).order_by(Bed.id):
        stay = clinical.active_stay_in_bed(db, user.hospital_id, bed.label)
        beds.append({"bed": bed.label, "stay": _stay_summary(db, stay) if stay else None})
    clock = (
        db.query(func.max(VitalReading.ts))
        .join(Stay, VitalReading.stay_id == Stay.id)
        .filter(Stay.hospital_id == user.hospital_id)
        .scalar()
    )
    h = user.hospital
    return {
        "hospital": {"id": h.id, "name": h.name, "risk_alert_threshold": h.risk_alert_threshold},
        "monitor_time": clock,
        "beds": beds,
    }


@router.get("/stays/{stay_id}")
def stay_detail(stay_id: int, hours: int = 24, user: User = Depends(current_user), db: Session = Depends(get_db)):
    stay = _own_stay(db, user, stay_id)
    audit(db, user, user.hospital_id, "view_patient", stay.patient.mrn)
    db.commit()
    end = (
        stay.end_time
        or db.query(func.max(VitalReading.ts)).filter(VitalReading.stay_id == stay.id).scalar()
        or stay.admit_time
    )
    start = end - timedelta(hours=min(max(hours, 1), 168))
    vit = clinical.load_vitals_frame(db, stay.id, start, end)
    # 5-minute averages keep the chart light while still looking live.
    if len(vit):
        vit = vit.set_index("ts").resample("5min").mean().dropna(how="all").reset_index()
    series = [
        {"ts": r.ts, **{v: (None if pd.isna(getattr(r, v)) else round(float(getattr(r, v)), 1)) for v in VITALS}}
        for r in vit.itertuples()
    ]
    preds = db.query(Prediction).filter_by(stay_id=stay.id).order_by(Prediction.ts).all()
    labs = db.query(LabResult).filter_by(stay_id=stay.id).order_by(LabResult.ts).all()
    alerts = db.query(Alert).filter_by(stay_id=stay.id).order_by(Alert.ts.desc()).limit(50).all()
    bed = stay.bed.label if stay.bed else None
    return {
        **_stay_summary(db, stay),
        "bed": bed,
        "risk_alert_threshold": user.hospital.risk_alert_threshold,
        "admission_type": stay.admission_type,
        "admission_location": stay.admission_location,
        "diagnoses": stay.diagnoses,
        "end_time": stay.end_time,
        "vital_series": series,
        "predictions": [clinical.prediction_dict(p) for p in preds],
        "labs": [{"ts": l.ts, "name": l.name, "value": l.value} for l in labs],
        "alerts": [clinical.alert_dict(a, bed) for a in alerts],
        "notes": [note_dict(n) for n in db.query(Note).filter_by(stay_id=stay.id).order_by(Note.ts.desc())],
    }


def note_dict(n: Note) -> dict:
    return {"id": n.id, "ts": n.ts, "text": n.text, "author": n.author.name, "role": n.author.role}


@router.get("/alerts")
def list_alerts(open_only: bool = True, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = (
        db.query(Alert, Bed.label, User.name)
        .join(Stay, Alert.stay_id == Stay.id)
        .outerjoin(Bed, Stay.bed_id == Bed.id)
        .outerjoin(User, Alert.acknowledged_by == User.id)
    )
    q = q.filter(Alert.hospital_id == user.hospital_id)
    if open_only:
        q = q.filter(Alert.acknowledged.is_(False), Stay.status == "active")
    else:
        q = q.filter(Alert.acknowledged.is_(True))
    order = [Alert.ts.desc()] if open_only else [Alert.acknowledged_at.desc(), Alert.ts.desc()]
    return [{**clinical.alert_dict(a, bed), "acknowledged_by": who} for a, bed, who in q.order_by(*order).limit(100)]


@router.post("/alerts/{alert_id}/ack")
def ack_alert(alert_id: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    a = db.get(Alert, alert_id)
    if a is None or a.hospital_id != user.hospital_id:
        raise HTTPException(404, "Alert not found")
    a.acknowledged = True
    a.acknowledged_by = user.id
    a.acknowledged_at = datetime.utcnow()
    audit(db, user, user.hospital_id, "ack_alert", f"alert {a.id}", a.message)
    db.commit()
    return {"ok": True}


@router.get("/model")
def model_info(user: User = Depends(current_user)):
    m = load_model()
    if m is None:
        return {"available": False}
    hidden = {"feature_names", "static_names", "norm", "calibration", "reference"}
    return {"available": True, **{k: v for k, v in m.meta.items() if k not in hidden}}
