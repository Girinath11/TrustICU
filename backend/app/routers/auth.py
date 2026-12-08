from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from .. import crypto
from ..config import DEMO_LOGINS
from ..db import get_db
from ..models import Hospital, SupportGrant, User
from ..security import (
    LOCKOUT_MINUTES,
    MAX_FAILED_LOGINS,
    active_grant,
    audit,
    burn_password_check,
    check_password_policy,
    create_mfa_token,
    create_token,
    current_user,
    decode_token,
    hash_password,
    hospital_sec,
    user_sec,
    utcnow,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def user_dict(u: User) -> dict:
    return {
        "id": u.id,
        "email": u.email,
        "name": u.name,
        "role": u.role,
        "hospital": {"id": u.hospital.id, "name": u.hospital.name},
    }


def _locked_message(until) -> str:
    minutes = max(1, int((until - utcnow()).total_seconds() // 60) + 1)
    return f"Too many failed sign-ins. This account is locked for {minutes} more minute{'s' if minutes != 1 else ''}."


def _failed(db: Session, user: User, what: str) -> None:
    sec = user_sec(db, user)
    sec.failed_logins = (sec.failed_logins or 0) + 1
    if sec.failed_logins >= MAX_FAILED_LOGINS:
        sec.locked_until = utcnow() + timedelta(minutes=LOCKOUT_MINUTES)
        sec.failed_logins = 0
        audit(db, user, user.hospital_id, "account_locked", user.email, f"locked for {LOCKOUT_MINUTES} min after {MAX_FAILED_LOGINS} failed sign-ins")
    else:
        audit(db, user, user.hospital_id, "login_failed", user.email, f"{what} ({sec.failed_logins} in a row)")
    db.commit()


def _success(db: Session, user: User, how: str = "password") -> dict:
    sec = user_sec(db, user)
    sec.failed_logins = 0
    sec.locked_until = None
    sec.last_login_at = utcnow()
    audit(db, user, user.hospital_id, "login", None, how)
    db.commit()
    return {"access_token": create_token(user), "token_type": "bearer", "user": user_dict(user)}


@router.post("/login")
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter_by(email=form.username.strip().lower()).one_or_none()
    if user is None or user.role == "support":
        burn_password_check(form.password)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    sec = user_sec(db, user)
    if sec.locked_until and sec.locked_until > utcnow():
        db.commit()
        raise HTTPException(423, _locked_message(sec.locked_until))
    if not verify_password(form.password, user.password_hash):
        _failed(db, user, "wrong password")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    if not user.active:
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
    if sec.totp_enabled:
        db.commit()
        return {"mfa_required": True, "mfa_token": create_mfa_token(user)}
    return _success(db, user)


class MfaLogin(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=8)


@router.post("/login/mfa")
def login_mfa(body: MfaLogin, db: Session = Depends(get_db)):
    """Second step of sign-in for accounts with two-factor sign-in: the 6-digit code from the app."""
    payload = decode_token(body.mfa_token, "mfa")
    user = db.get(User, int(payload["sub"])) if payload else None
    if user is None or not user.active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign-in expired. Enter your password again.")
    sec = user_sec(db, user)
    if sec.locked_until and sec.locked_until > utcnow():
        db.commit()
        raise HTTPException(423, _locked_message(sec.locked_until))
    secret = crypto.decrypt(sec.totp_secret_enc, user.hospital_id, "user_security.totp")
    step = crypto.totp_match(secret, body.code, sec.totp_last_step) if sec.totp_enabled and secret else None
    if step is None:
        _failed(db, user, "wrong two-factor code")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "That code is not right. Use the current code from your authenticator app.")
    sec.totp_last_step = step
    return _success(db, user, "password + authenticator code")


class SupportLogin(BaseModel):
    code: str = Field(min_length=8, max_length=60)


def support_user(db: Session, hospital: Hospital) -> User:
    """The vendor's support account for one hospital. It has no usable password: it signs in only
    with a code that the hospital's admin grants, and only while the grant lasts."""
    email = f"support@{hospital.slug}.trusticu-support"
    u = db.query(User).filter_by(email=email).one_or_none()
    if u is None:
        u = User(
            email=email,
            name="TrustICU Support",
            role="support",
            password_hash=hash_password(secrets.token_urlsafe(32)),
            hospital_id=hospital.id,
            active=True,
        )
        db.add(u)
        db.flush()
    return u


@router.post("/support-login")
def support_login(body: SupportLogin, db: Session = Depends(get_db)):
    code = body.code.strip().upper()
    g = db.query(SupportGrant).filter_by(code_hash=crypto.token_hash(code)).one_or_none()
    if g is None or active_grant(db, g.id, g.hospital_id) is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "This support code is not valid, has expired or was revoked.")
    hospital = db.get(Hospital, g.hospital_id)
    u = support_user(db, hospital)
    g.used_at = g.used_at or utcnow()
    audit(db, u, hospital.id, "support_login", None, f"grant #{g.id}: {g.reason}")
    db.commit()
    return {"access_token": create_token(u, g), "token_type": "bearer", "user": user_dict(u)}


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(max_length=200)


@router.post("/password")
def change_password(body: PasswordChange, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, user.password_hash):
        _failed(db, user, "wrong current password while changing password")
        raise HTTPException(400, "Your current password is not right.")
    if body.new_password == body.current_password:
        raise HTTPException(422, "Choose a password you have not just used.")
    check_password_policy(body.new_password, user.email)
    user.password_hash = hash_password(body.new_password)
    user_sec(db, user).password_changed_at = utcnow()
    audit(db, user, user.hospital_id, "change_password", user.email)
    db.commit()
    return {"ok": True}


@router.get("/demo-hospitals")
def demo_hospitals(db: Session = Depends(get_db)):
    """Lists the demo sign-ins on the login page. Off unless TRUSTICU_DEMO_LOGINS is on."""
    if not DEMO_LOGINS:
        return []
    out = []
    for h in db.query(Hospital).order_by(Hospital.id):
        admin = db.query(User).filter_by(hospital_id=h.id, role="admin", active=True).order_by(User.id).first()
        if admin and admin.email.endswith(".demo"):
            out.append({"name": h.name, "domain": admin.email.split("@")[1]})
    return out


@router.get("/me")
def me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    hs = hospital_sec(db, user.hospital_id)
    out = {**user_dict(user), "idle_timeout_minutes": hs.idle_timeout_minutes}
    if user.role == "support":
        g = (
            db.query(SupportGrant)
            .filter(SupportGrant.hospital_id == user.hospital_id, SupportGrant.revoked_at.is_(None), SupportGrant.expires_at > utcnow())
            .order_by(SupportGrant.expires_at.desc())
            .first()
        )
        out["support_until"] = g.expires_at if g else None
    db.commit()
    return out
