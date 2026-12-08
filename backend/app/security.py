from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

import bcrypt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from .config import JWT_HOURS, JWT_SECRET
from .db import get_db
from .models import AuditLog, Hospital, HospitalSecurity, SupportGrant, User, UserSecurity

ALGORITHM = "HS256"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")

# Sign-in protection
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15
MFA_TOKEN_MINUTES = 5

# Password policy for every new or changed password
PASSWORD_MIN_LENGTH = 10
COMMON_PASSWORDS = {
    "password", "password1", "password123", "123456789", "1234567890", "qwerty123", "letmein123", "welcome123",
    "admin12345", "iloveyou1", "hospital1", "hospital123", "trusticu1", "changeme1", "abc1234567",
}
PASSWORD_RULES = [
    f"At least {PASSWORD_MIN_LENGTH} characters",
    "Letters plus at least one number or symbol",
    "Not a common password, and not your email name",
]


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


_DUMMY_HASH = hash_password("timing-equaliser")


def burn_password_check(password: str) -> None:
    """Spend the same time as a real check, so unknown emails cannot be told apart by timing."""
    bcrypt.checkpw(password.encode(), _DUMMY_HASH.encode())


def password_problems(password: str, email: str = "") -> list[str]:
    out = []
    if len(password) < PASSWORD_MIN_LENGTH:
        out.append(f"use at least {PASSWORD_MIN_LENGTH} characters")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"[^A-Za-z]", password):
        out.append("mix letters with at least one number or symbol")
    low = password.lower()
    if low in COMMON_PASSWORDS:
        out.append("pick something less common")
    name = email.split("@")[0].lower()
    if len(name) >= 4 and name in low:
        out.append("do not include your email name")
    return out


def check_password_policy(password: str, email: str = "") -> None:
    problems = password_problems(password, email)
    if problems:
        raise HTTPException(422, "Password too weak: " + "; ".join(problems) + ".")


# --------------------------------------------------------------------------- per-user and per-hospital security rows
def user_sec(db: Session, user: User) -> UserSecurity:
    row = db.get(UserSecurity, user.id)
    if row is None:
        row = UserSecurity(user_id=user.id, failed_logins=0, totp_enabled=False)
        db.add(row)
        db.flush()
    return row


def hospital_sec(db: Session, hospital_id: int) -> HospitalSecurity:
    row = db.get(HospitalSecurity, hospital_id)
    if row is None:
        row = HospitalSecurity(hospital_id=hospital_id, require_admin_2fa=False, idle_timeout_minutes=15)
        db.add(row)
        db.flush()
    return row


# --------------------------------------------------------------------------- tokens
def create_token(user: User, grant: SupportGrant | None = None) -> str:
    exp = datetime.now(timezone.utc) + timedelta(hours=JWT_HOURS)
    payload = {"sub": str(user.id), "hid": user.hospital_id, "exp": exp, "typ": "access"}
    if grant is not None:
        payload["gid"] = grant.id
        payload["exp"] = min(exp, grant.expires_at.replace(tzinfo=timezone.utc))
    return jwt.encode(payload, JWT_SECRET, algorithm=ALGORITHM)


def create_mfa_token(user: User) -> str:
    """Proves the password was right; only good for entering the 6-digit code, for 5 minutes."""
    exp = datetime.now(timezone.utc) + timedelta(minutes=MFA_TOKEN_MINUTES)
    return jwt.encode({"sub": str(user.id), "hid": user.hospital_id, "exp": exp, "typ": "mfa"}, JWT_SECRET, algorithm=ALGORITHM)


def decode_token(token: str, typ: str) -> dict | None:
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[ALGORITHM])
    except JWTError:
        return None
    return payload if payload.get("typ", "access") == typ else None


def active_grant(db: Session, grant_id: int | None, hospital_id: int) -> SupportGrant | None:
    g = db.get(SupportGrant, grant_id) if grant_id else None
    if g is None or g.hospital_id != hospital_id or g.revoked_at is not None or g.expires_at <= utcnow():
        return None
    return g


def user_from_token(token: str, db: Session) -> User | None:
    payload = decode_token(token, "access")
    if payload is None:
        return None
    user = db.get(User, int(payload.get("sub", 0)))
    if user is None or not user.active or user.hospital_id != payload.get("hid"):
        return None
    if user.role == "support" and active_grant(db, payload.get("gid"), user.hospital_id) is None:
        return None  # the hospital revoked support access, or it ran out
    return user


READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def current_user(request: Request, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    user = user_from_token(token, db)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    if user.role == "support" and request.method not in READ_METHODS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Support access is read-only")
    return user


def device_hospital(x_device_key: str = Header(...), db: Session = Depends(get_db)) -> Hospital:
    """Bedside gateways authenticate with their hospital's device key."""
    hospital = db.query(Hospital).filter_by(device_key=x_device_key).one_or_none()
    if hospital is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Unknown device key")
    return hospital


def require_role(*roles: str):
    """Dependency that lets only the given roles through.

    When the hospital requires two-factor sign-in for administrators, admin-only actions also
    need the admin to have it switched on."""

    def check(user: User = Depends(current_user), db: Session = Depends(get_db)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role cannot do this")
        if roles == ("admin",) and hospital_sec(db, user.hospital_id).require_admin_2fa and not user_sec(db, user).totp_enabled:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                "Your hospital requires two-factor sign-in for administrators. Turn it on in Security first.",
            )
        return user

    return check


def audit(db: Session, user: User | None, hospital_id: int, action: str, target: str | None = None, detail: str | None = None) -> None:
    """Record an action. The row is sealed when it is written (see models._seal_audit)."""
    db.add(
        AuditLog(
            hospital_id=hospital_id,
            user_id=user.id if user else None,
            ts=utcnow(),
            action=action,
            target=target[:100] if target else target,
            detail=detail[:500] if detail else detail,
        )
    )
