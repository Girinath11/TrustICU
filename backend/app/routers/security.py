"""The Security page: two-factor sign-in, the hospital's security policy, encryption status,
audit-log seal checks, account lockouts and time-limited support access."""
from __future__ import annotations

import csv
import io
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import crypto
from ..config import DEPLOYMENT, HTTPS
from ..db import get_db
from ..models import AuditLog, HospitalKey, Patient, SupportGrant, User, UserSecurity
from ..security import (
    LOCKOUT_MINUTES,
    MAX_FAILED_LOGINS,
    PASSWORD_RULES,
    audit,
    current_user,
    hospital_sec,
    require_role,
    user_sec,
    utcnow,
    verify_password,
)

router = APIRouter(prefix="/api/security", tags=["security"])
admin_only = require_role("admin")  # needs 2FA when the hospital requires it


def any_admin(user: User = Depends(current_user)) -> User:
    """Admins reach the Security page even before they turn on 2FA, so they can turn it on."""
    if user.role != "admin":
        raise HTTPException(403, "Your role cannot do this")
    return user


def _own_user(db: Session, admin: User, user_id: int) -> User:
    u = db.get(User, user_id)
    if u is None or u.hospital_id != admin.hospital_id or u.role == "support":
        raise HTTPException(404, "User not found")
    return u


# --------------------------------------------------------------------------- my sign-in
@router.get("/me")
def my_security(user: User = Depends(current_user), db: Session = Depends(get_db)):
    sec = user_sec(db, user)
    hs = hospital_sec(db, user.hospital_id)
    db.commit()
    return {
        "totp_enabled": sec.totp_enabled,
        "two_factor_required": user.role == "admin" and hs.require_admin_2fa,
        "last_login_at": sec.last_login_at,
        "password_changed_at": sec.password_changed_at,
        "password_rules": PASSWORD_RULES,
    }


@router.post("/2fa/setup")
def start_2fa(user: User = Depends(current_user), db: Session = Depends(get_db)):
    """Make a new secret for the authenticator app. It only takes effect once a code is confirmed."""
    sec = user_sec(db, user)
    if sec.totp_enabled:
        raise HTTPException(409, "Two-factor sign-in is already on.")
    secret = crypto.new_totp_secret()
    sec.totp_secret_enc = crypto.encrypt(secret, user.hospital_id, "user_security.totp")
    db.commit()
    return {"secret": secret, "uri": crypto.totp_uri(secret, user.email)}


class Code(BaseModel):
    code: str = Field(min_length=6, max_length=8)


@router.post("/2fa/enable")
def enable_2fa(body: Code, user: User = Depends(current_user), db: Session = Depends(get_db)):
    sec = user_sec(db, user)
    secret = crypto.decrypt(sec.totp_secret_enc, user.hospital_id, "user_security.totp")
    step = crypto.totp_match(secret, body.code) if secret else None
    if step is None:
        raise HTTPException(400, "That code does not match. Check the time on your phone and try the newest code.")
    sec.totp_enabled = True
    sec.totp_last_step = step
    audit(db, user, user.hospital_id, "enable_2fa", user.email)
    db.commit()
    return {"totp_enabled": True}


class Password(BaseModel):
    password: str


@router.post("/2fa/disable")
def disable_2fa(body: Password, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.password, user.password_hash):
        raise HTTPException(400, "Your password is not right.")
    if user.role == "admin" and hospital_sec(db, user.hospital_id).require_admin_2fa:
        raise HTTPException(409, "Your hospital requires two-factor sign-in for administrators.")
    sec = user_sec(db, user)
    sec.totp_enabled = False
    sec.totp_secret_enc = None
    audit(db, user, user.hospital_id, "disable_2fa", user.email)
    db.commit()
    return {"totp_enabled": False}


# --------------------------------------------------------------------------- hospital overview (admins)
def _grant_dict(g: SupportGrant) -> dict:
    now = utcnow()
    state = "revoked" if g.revoked_at else "expired" if g.expires_at <= now else "active"
    return {
        "id": g.id,
        "reason": g.reason,
        "granted_by": g.granter.name if g.granter else None,
        "created_at": g.created_at,
        "expires_at": g.expires_at,
        "used_at": g.used_at,
        "revoked_at": g.revoked_at,
        "state": state,
    }


@router.get("/overview")
def overview(user: User = Depends(any_admin), db: Session = Depends(get_db)):
    hid = user.hospital_id
    hs = hospital_sec(db, hid)
    key = db.get(HospitalKey, hid)
    patients = db.query(Patient).filter_by(hospital_id=hid).all()
    encrypted = sum(1 for p in patients if crypto.is_encrypted(p.mrn_enc) and crypto.is_encrypted(p.display_name_enc))
    staff = []
    for u in db.query(User).filter(User.hospital_id == hid, User.role != "support").order_by(User.role, User.name):
        s = db.get(UserSecurity, u.id)
        locked = bool(s and s.locked_until and s.locked_until > utcnow())
        staff.append(
            {
                "id": u.id,
                "name": u.name,
                "email": u.email,
                "role": u.role,
                "active": u.active,
                "totp_enabled": bool(s and s.totp_enabled),
                "locked_until": s.locked_until if locked else None,
                "last_login_at": s.last_login_at if s else None,
            }
        )
    grants = db.query(SupportGrant).filter_by(hospital_id=hid).order_by(SupportGrant.created_at.desc()).limit(10).all()
    db.commit()
    return {
        "deployment": DEPLOYMENT,
        "https": HTTPS,
        "policy": {
            "require_admin_2fa": hs.require_admin_2fa,
            "idle_timeout_minutes": hs.idle_timeout_minutes,
            "max_failed_logins": MAX_FAILED_LOGINS,
            "lockout_minutes": LOCKOUT_MINUTES,
            "password_rules": PASSWORD_RULES,
        },
        "encryption": {
            "algorithm": crypto.ALGORITHM,
            "master_key_id": crypto.master_key_id(),
            "master_key_source": crypto.master_key_source(),
            "hospital_key_created": key.created_at if key else None,
            "hospital_key_wrapped_by": key.master_key_id if key else None,
            "patients_total": len(patients),
            "patients_encrypted": encrypted,
            "fields": ["Patient MRN", "Patient name", "Authenticator secrets"],
        },
        "staff": staff,
        "support_grants": [_grant_dict(g) for g in grants],
    }


@router.get("/encryption/sample")
def encryption_sample(user: User = Depends(any_admin), db: Session = Depends(get_db)):
    """One patient row as the database stores it, next to what staff see after decryption."""
    p = db.query(Patient).filter_by(hospital_id=user.hospital_id).order_by(Patient.id.desc()).first()
    if p is None:
        return None
    return {
        "stored": {"mrn": p.mrn_enc, "display_name": p.display_name_enc},
        "decrypted": {"mrn": p.mrn, "display_name": p.display_name},
    }


class Policy(BaseModel):
    require_admin_2fa: bool
    idle_timeout_minutes: int = Field(ge=5, le=240)


@router.put("/policy")
def update_policy(body: Policy, user: User = Depends(any_admin), db: Session = Depends(get_db)):
    hs = hospital_sec(db, user.hospital_id)
    if body.require_admin_2fa and not user_sec(db, user).totp_enabled:
        raise HTTPException(409, "Turn on two-factor sign-in for your own account first, so you do not lock yourself out.")
    changes = []
    if hs.require_admin_2fa != body.require_admin_2fa:
        changes.append(f"admin 2FA {'required' if body.require_admin_2fa else 'optional'}")
    if hs.idle_timeout_minutes != body.idle_timeout_minutes:
        changes.append(f"idle sign-out {hs.idle_timeout_minutes} -> {body.idle_timeout_minutes} min")
    hs.require_admin_2fa = body.require_admin_2fa
    hs.idle_timeout_minutes = body.idle_timeout_minutes
    audit(db, user, user.hospital_id, "update_security", None, "; ".join(changes) or "no change")
    db.commit()
    return {"require_admin_2fa": hs.require_admin_2fa, "idle_timeout_minutes": hs.idle_timeout_minutes}


@router.post("/users/{user_id}/unlock")
def unlock(user_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    u = _own_user(db, user, user_id)
    s = user_sec(db, u)
    s.locked_until = None
    s.failed_logins = 0
    audit(db, user, user.hospital_id, "unlock_user", u.email)
    db.commit()
    return {"ok": True}


@router.post("/users/{user_id}/reset-2fa")
def reset_2fa(user_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """For a lost phone: the person sets two-factor sign-in up again at their next sign-in."""
    u = _own_user(db, user, user_id)
    if u.id == user.id:
        raise HTTPException(400, "Use 'Turn off' on your own account instead.")
    s = user_sec(db, u)
    s.totp_enabled = False
    s.totp_secret_enc = None
    audit(db, user, user.hospital_id, "reset_2fa", u.email)
    db.commit()
    return {"ok": True}


# --------------------------------------------------------------------------- support access
class NewGrant(BaseModel):
    minutes: int = Field(ge=15, le=480)
    reason: str = Field(min_length=3, max_length=300)


def _support_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    raw = "".join(secrets.choice(alphabet) for _ in range(12))
    return f"SUP-{raw[:4]}-{raw[4:8]}-{raw[8:]}"


@router.post("/support-grants")
def grant_support(body: NewGrant, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """Let the vendor's support engineer look (read-only) at this hospital for a limited time.
    The code is shown once; only its hash is stored."""
    code = _support_code()
    now = utcnow()
    g = SupportGrant(
        hospital_id=user.hospital_id,
        granted_by=user.id,
        reason=body.reason.strip(),
        code_hash=crypto.token_hash(code),
        created_at=now,
        expires_at=now + timedelta(minutes=body.minutes),
    )
    db.add(g)
    db.flush()
    audit(db, user, user.hospital_id, "grant_support", f"grant #{g.id}", f"{body.minutes} min: {g.reason}")
    db.commit()
    return {**_grant_dict(g), "code": code}


@router.post("/support-grants/{grant_id}/revoke")
def revoke_support(grant_id: int, user: User = Depends(admin_only), db: Session = Depends(get_db)):
    g = db.get(SupportGrant, grant_id)
    if g is None or g.hospital_id != user.hospital_id:
        raise HTTPException(404, "Not found")
    if g.revoked_at is None:
        g.revoked_at = utcnow()
        audit(db, user, user.hospital_id, "revoke_support", f"grant #{g.id}")
        db.commit()
    return _grant_dict(g)


# --------------------------------------------------------------------------- audit log integrity and export
def _check_rows(rows: list[AuditLog]) -> list[int]:
    return [r.id for r in rows if not crypto.seal_ok(r.seal, *r.seal_parts())]


@router.get("/audit/verify")
def verify_audit(user: User = Depends(any_admin), db: Session = Depends(get_db)):
    rows = db.query(AuditLog).filter_by(hospital_id=user.hospital_id).order_by(AuditLog.id).all()
    broken = _check_rows(rows)
    audit(db, user, user.hospital_id, "verify_audit", None, f"{len(rows)} entries, {len(broken)} altered")
    db.commit()
    return {"checked": len(rows), "altered": len(broken), "altered_ids": broken[:50], "checked_at": utcnow()}


@router.get("/audit/export")
def export_audit(user: User = Depends(admin_only), db: Session = Depends(get_db)):
    """The hospital's whole audit log as CSV, with each row's seal and whether it still checks out."""
    rows = db.query(AuditLog).filter_by(hospital_id=user.hospital_id).order_by(AuditLog.id).all()
    audit(db, user, user.hospital_id, "export_audit", None, f"{len(rows)} entries")
    db.commit()
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["id", "time_utc", "user", "role", "action", "target", "detail", "seal", "seal_ok"])
    for r in rows:
        w.writerow(
            [
                r.id,
                r.ts.isoformat(),
                r.user.name if r.user else "system",
                r.user.role if r.user else "",
                r.action,
                r.target or "",
                r.detail or "",
                r.seal or "",
                "yes" if crypto.seal_ok(r.seal, *r.seal_parts()) else "NO",
            ]
        )
    name = f"trusticu-audit-{user.hospital.slug}-{utcnow():%Y%m%d-%H%M}.csv"
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )
