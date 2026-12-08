"""Staff accounts, settings and alert rules, the audit log, notes and the handover report."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import clinical
from ..alerts import DEFAULT_RULES, RULE_LABELS, rules_for
from ..db import get_db
from ..features import VITALS
from ..models import Alert, AuditLog, Note, Prediction, Stay, User, VitalReading
from ..security import audit, check_password_policy, current_user, hash_password, require_role, user_sec, utcnow
from .auth import user_dict
from .ward import _latest_vitals, _own_stay, note_dict

router = APIRouter(prefix="/api", tags=["admin"])
admin_only = require_role("admin")
ROLES = ("admin", "doctor", "nurse")


# --------------------------------------------------------------------------- settings
class Settings(BaseModel):
    risk_alert_threshold: float = Field(ge=0.01, le=0.99)
    alert_rules: dict[str, float] = Field(default_factory=dict)


@router.get("/settings")
def get_settings(user: User = Depends(current_user)):
    h = user.hospital
    return {
        "risk_alert_threshold": h.risk_alert_threshold,
        "alert_rules": rules_for(h),
        "rule_labels": RULE_LABELS,
        "defaults": DEFAULT_RULES,
        "can_edit": user.role == "admin",
    }


@router.put("/settings")
def update_settings(body: Settings, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    unknown = set(body.alert_rules) - set(DEFAULT_RULES)
    if unknown:
        raise HTTPException(422, f"Unknown alert rules: {', '.join(sorted(unknown))}")
    h = user.hospital
    before = (h.risk_alert_threshold, rules_for(h))
    h.risk_alert_threshold = body.risk_alert_threshold
    h.alert_rules = {**rules_for(h), **body.alert_rules}
    changes = [f"risk threshold {before[0]:.2f} -> {h.risk_alert_threshold:.2f}"] if before[0] != h.risk_alert_threshold else []
    changes += [f"{k} {before[1][k]} -> {v}" for k, v in h.alert_rules.items() if before[1][k] != v]
    audit(db, user, h.id, "update_settings", None, "; ".join(changes) or "no change")
    db.commit()
    return get_settings(user)


# --------------------------------------------------------------------------- staff
class NewStaff(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: str = Field(pattern="^(admin|doctor|nurse)$")
    password: str = Field(min_length=1, max_length=200)


class StaffUpdate(BaseModel):
    role: str | None = Field(default=None, pattern="^(admin|doctor|nurse)$")
    active: bool | None = None
    password: str | None = Field(default=None, min_length=1, max_length=200)


def staff_dict(u: User) -> dict:
    return {**user_dict(u), "active": u.active}


@router.get("/staff")
def list_staff(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    q = db.query(User).filter(User.hospital_id == user.hospital_id, User.role != "support")
    return [staff_dict(u) for u in q.order_by(User.role, User.name)]


@router.post("/staff")
def create_staff(body: NewStaff, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if db.query(User).filter_by(email=email).first():
        raise HTTPException(409, "That email already has an account")
    check_password_policy(body.password, email)
    u = User(email=email, name=body.name.strip(), role=body.role, password_hash=hash_password(body.password), hospital_id=user.hospital_id)
    db.add(u)
    db.flush()
    audit(db, user, user.hospital_id, "create_user", email, body.role)
    db.commit()
    return staff_dict(u)


@router.patch("/staff/{user_id}")
def update_staff(user_id: int, body: StaffUpdate, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if u is None or u.hospital_id != user.hospital_id or u.role == "support":
        raise HTTPException(404, "User not found")
    if body.password:
        check_password_policy(body.password, u.email)
    if u.id == user.id and (body.active is False or (body.role and body.role != "admin")):
        raise HTTPException(400, "You cannot remove your own admin access")
    changes = []
    if body.role and body.role != u.role:
        changes.append(f"role {u.role} -> {body.role}")
        u.role = body.role
    if body.active is not None and body.active != u.active:
        changes.append("activated" if body.active else "deactivated")
        u.active = body.active
    if body.password:
        u.password_hash = hash_password(body.password)
        user_sec(db, u).password_changed_at = utcnow()
        changes.append("password reset")
    audit(db, user, user.hospital_id, "update_user", u.email, "; ".join(changes) or "no change")
    db.commit()
    return staff_dict(u)


# --------------------------------------------------------------------------- audit log
@router.get("/audit")
def audit_log(limit: int = 200, action: str | None = None, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    q = db.query(AuditLog).filter_by(hospital_id=user.hospital_id)
    if action:
        q = q.filter(AuditLog.action == action)
    rows = q.order_by(AuditLog.ts.desc()).limit(min(max(limit, 1), 1000)).all()
    return [
        {
            "id": r.id,
            "ts": r.ts,
            "user": r.user.name if r.user else "system",
            "role": r.user.role if r.user else None,
            "action": r.action,
            "target": r.target,
            "detail": r.detail,
        }
        for r in rows
    ]


# --------------------------------------------------------------------------- notes
class NewNote(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.post("/stays/{stay_id}/notes")
def add_note(stay_id: int, body: NewNote, user: User = Depends(current_user), db: Session = Depends(get_db)):
    stay = _own_stay(db, user, stay_id)
    clock = db.query(func.max(VitalReading.ts)).filter(VitalReading.stay_id == stay.id).scalar() or datetime.utcnow()
    n = Note(stay_id=stay.id, user_id=user.id, ts=clock, text=body.text.strip())
    db.add(n)
    db.flush()
    audit(db, user, user.hospital_id, "add_note", stay.patient.mrn)
    db.commit()
    return note_dict(n)


# --------------------------------------------------------------------------- handover
def _risk_change(db: Session, stay_id: int, hours: int = 6) -> float | None:
    preds = db.query(Prediction).filter(Prediction.stay_id == stay_id, Prediction.risk.isnot(None)).order_by(Prediction.ts.desc())
    latest = preds.first()
    if latest is None:
        return None
    earlier = preds.filter(Prediction.ts <= latest.ts - timedelta(hours=hours)).first()
    return None if earlier is None else latest.risk - earlier.risk


def handover_item(db: Session, stay: Stay) -> dict:
    p = db.query(Prediction).filter_by(stay_id=stay.id).order_by(Prediction.ts.desc()).first()
    open_alerts = (
        db.query(Alert).filter(Alert.stay_id == stay.id, Alert.acknowledged.is_(False)).order_by(Alert.ts.desc()).limit(5).all()
    )
    notes = db.query(Note).filter_by(stay_id=stay.id).order_by(Note.ts.desc()).limit(3).all()
    return {
        "stay_id": stay.id,
        "bed": stay.bed.label if stay.bed else None,
        "patient": {"name": stay.patient.display_name, "mrn": stay.patient.mrn, "age": stay.patient.age, "sex": stay.patient.sex},
        "care_unit": stay.care_unit,
        "admit_time": stay.admit_time,
        "diagnoses": stay.diagnoses[:3],
        "vitals": _latest_vitals(db, stay.id),
        "prediction": clinical.prediction_dict(p) if p else None,
        "risk_change_6h": _risk_change(db, stay.id),
        "open_alerts": [clinical.alert_dict(a) for a in open_alerts],
        "notes": [note_dict(n) for n in notes],
    }


@router.get("/handover")
def handover(stay_id: int | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Printable shift-handover summary for one patient or the whole ward (sorted by risk)."""
    if stay_id is not None:
        stays = [_own_stay(db, user, stay_id)]
    else:
        stays = db.query(Stay).filter_by(hospital_id=user.hospital_id, status="active").all()
    items = [handover_item(db, s) for s in stays]
    items.sort(key=lambda i: -((i["prediction"] or {}).get("risk") or 0))
    clock = (
        db.query(func.max(VitalReading.ts)).join(Stay, VitalReading.stay_id == Stay.id).filter(Stay.hospital_id == user.hospital_id).scalar()
    )
    audit(db, user, user.hospital_id, "print_handover", items[0]["patient"]["mrn"] if stay_id and items else "ward")
    db.commit()
    return {
        "hospital": user.hospital.name,
        "prepared_by": f"{user.name} ({user.role})",
        "monitor_time": clock,
        "risk_alert_threshold": user.hospital.risk_alert_threshold,
        "vitals": VITALS,
        "patients": items,
    }
