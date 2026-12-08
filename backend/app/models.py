"""Database tables. Every clinical row carries hospital_id (directly or via its stay)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text, event
from sqlalchemy.orm import Mapped, mapped_column, relationship

from . import crypto
from .db import Base


class Hospital(Base):
    __tablename__ = "hospitals"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(50), unique=True)
    device_key: Mapped[str] = mapped_column(String(100), unique=True)
    risk_alert_threshold: Mapped[float] = mapped_column(Float, default=0.03)
    # vital-sign alert limits; see alerts.DEFAULT_RULES for the keys
    alert_rules: Mapped[dict] = mapped_column(JSON, default=dict)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(20), default="admin")  # admin | doctor | nurse | support
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"))
    hospital: Mapped[Hospital] = relationship()


class Bed(Base):
    __tablename__ = "beds"
    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    label: Mapped[str] = mapped_column(String(20))


class Patient(Base):
    __tablename__ = "patients"
    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    # Identifiers are stored encrypted with the hospital's own key (see crypto.py); the
    # mrn and display_name properties below decrypt them.
    mrn_enc: Mapped[str] = mapped_column("mrn", String(300))
    display_name_enc: Mapped[str] = mapped_column("display_name", String(300))
    # The MIMIC demo export has no patients table, so age and sex are simulated.
    age: Mapped[int] = mapped_column(Integer)
    sex: Mapped[str] = mapped_column(String(1))

    def __init__(self, mrn: str | None = None, display_name: str | None = None, **kw):
        super().__init__(**kw)
        if mrn is not None:
            self.mrn = mrn
        if display_name is not None:
            self.display_name = display_name

    @property
    def mrn(self) -> str:
        return crypto.decrypt(self.mrn_enc, self.hospital_id, "patients.mrn")

    @mrn.setter
    def mrn(self, value: str) -> None:
        self.mrn_enc = crypto.encrypt(value, self.hospital_id, "patients.mrn")

    @property
    def display_name(self) -> str:
        return crypto.decrypt(self.display_name_enc, self.hospital_id, "patients.display_name")

    @display_name.setter
    def display_name(self, value: str) -> None:
        self.display_name_enc = crypto.encrypt(value, self.hospital_id, "patients.display_name")


class Stay(Base):
    __tablename__ = "stays"
    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"))
    bed_id: Mapped[int | None] = mapped_column(ForeignKey("beds.id"), nullable=True)
    mimic_stay_id: Mapped[int] = mapped_column(Integer)
    care_unit: Mapped[str] = mapped_column(String(100))
    admission_type: Mapped[str] = mapped_column(String(100))
    admission_location: Mapped[str] = mapped_column(String(100))
    diagnoses: Mapped[list] = mapped_column(JSON, default=list)
    admit_time: Mapped[datetime] = mapped_column(DateTime)
    end_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # seconds added to MIMIC timestamps to place the stay on the monitor clock
    time_shift_s: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(20), default="active")  # active | discharged | deceased
    # Hospital outcome when the feed knows it (a patient can leave the ICU and die later on a ward).
    died_in_hospital: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    last_scored_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    patient: Mapped[Patient] = relationship()
    bed: Mapped[Bed | None] = relationship()


class VitalReading(Base):
    __tablename__ = "vital_readings"
    id: Mapped[int] = mapped_column(primary_key=True)
    stay_id: Mapped[int] = mapped_column(ForeignKey("stays.id"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    heart_rate: Mapped[float | None] = mapped_column(Float)
    spo2: Mapped[float | None] = mapped_column(Float)
    resp_rate: Mapped[float | None] = mapped_column(Float)
    sys_bp: Mapped[float | None] = mapped_column(Float)
    dia_bp: Mapped[float | None] = mapped_column(Float)
    temperature_c: Mapped[float | None] = mapped_column(Float)
    fio2: Mapped[float | None] = mapped_column(Float)

    __table_args__ = (Index("ix_vitals_stay_ts", "stay_id", "ts"),)


class LabResult(Base):
    __tablename__ = "lab_results"
    id: Mapped[int] = mapped_column(primary_key=True)
    stay_id: Mapped[int] = mapped_column(ForeignKey("stays.id"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    name: Mapped[str] = mapped_column(String(50))
    value: Mapped[float] = mapped_column(Float)

    __table_args__ = (Index("ix_labs_stay_ts", "stay_id", "ts"),)


class Prediction(Base):
    __tablename__ = "predictions"
    id: Mapped[int] = mapped_column(primary_key=True)
    stay_id: Mapped[int] = mapped_column(ForeignKey("stays.id"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    risk: Mapped[float | None] = mapped_column(Float, nullable=True)
    news2: Mapped[int | None] = mapped_column(Integer, nullable=True)
    risk_low: Mapped[float | None] = mapped_column(Float, nullable=True)
    risk_high: Mapped[float | None] = mapped_column(Float, nullable=True)
    drivers: Mapped[list] = mapped_column(JSON, default=list)
    # attention weight per hour (oldest first) and each model type's risk
    attention: Mapped[list | None] = mapped_column(JSON, nullable=True)
    model_risks: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # the inputs watched for drift (monitoring.DRIFT_FEATURES)
    features: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    model_version: Mapped[str | None] = mapped_column(String(50), nullable=True)

    __table_args__ = (Index("ix_pred_stay_ts", "stay_id", "ts"),)


class Alert(Base):
    __tablename__ = "alerts"
    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    stay_id: Mapped[int] = mapped_column(ForeignKey("stays.id"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    kind: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(10))  # warning | critical
    message: Mapped[str] = mapped_column(String(300))
    acknowledged: Mapped[bool] = mapped_column(Boolean, default=False)
    acknowledged_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class Note(Base):
    """Clinical or handover note written by staff on a stay."""

    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    stay_id: Mapped[int] = mapped_column(ForeignKey("stays.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    ts: Mapped[datetime] = mapped_column(DateTime)
    text: Mapped[str] = mapped_column(String(2000))
    author: Mapped[User] = relationship()


class AuditLog(Base):
    """Who did what, in real (wall-clock) UTC time."""

    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    ts: Mapped[datetime] = mapped_column(DateTime, index=True)
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str | None] = mapped_column(String(100), nullable=True)
    detail: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # HMAC seal over the row (crypto.seal); editing the row afterwards breaks it.
    seal: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user: Mapped[User | None] = relationship()

    def seal_parts(self) -> tuple:
        ts = self.ts.isoformat() if self.ts else None
        return (self.hospital_id, self.user_id, ts, self.action, self.target, self.detail)


@event.listens_for(AuditLog, "before_insert")
def _seal_audit(mapper, connection, row: AuditLog) -> None:
    row.seal = crypto.seal(*row.seal_parts())


# --------------------------------------------------------------------------- security tables
class HospitalKey(Base):
    """A hospital's data key, wrapped (encrypted) by the master key. Never stored in the clear."""

    __tablename__ = "hospital_keys"
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), primary_key=True)
    wrapped_key: Mapped[str] = mapped_column(Text)
    master_key_id: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime)


@event.listens_for(Hospital, "after_insert")
def _new_hospital_key(mapper, connection, h: Hospital) -> None:
    """Give every new hospital its own data key, in the same transaction that creates it."""
    from datetime import timezone

    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    dek = AESGCM.generate_key(bit_length=256)
    connection.execute(
        HospitalKey.__table__.insert().values(
            hospital_id=h.id,
            wrapped_key=crypto._wrap(dek, h.id),
            master_key_id=crypto.master_key_id(),
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
    )
    crypto._deks[h.id] = dek


class HospitalSecurity(Base):
    """Each hospital's own security policy, set by its administrators."""

    __tablename__ = "hospital_security"
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), primary_key=True)
    require_admin_2fa: Mapped[bool] = mapped_column(Boolean, default=False)
    idle_timeout_minutes: Mapped[int] = mapped_column(Integer, default=15)


class UserSecurity(Base):
    """Sign-in state per account: failed attempts, lockout and two-factor sign-in."""

    __tablename__ = "user_security"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    totp_secret_enc: Mapped[str | None] = mapped_column(String(300), nullable=True)
    totp_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    totp_last_step: Mapped[int | None] = mapped_column(Integer, nullable=True)


class SupportGrant(Base):
    """Time-limited, read-only access for the vendor's support engineer, granted by a hospital admin."""

    __tablename__ = "support_grants"
    id: Mapped[int] = mapped_column(primary_key=True)
    hospital_id: Mapped[int] = mapped_column(ForeignKey("hospitals.id"), index=True)
    granted_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reason: Mapped[str] = mapped_column(String(300))
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    granter: Mapped[User] = relationship()
