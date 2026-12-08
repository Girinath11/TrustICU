"""Brings an existing database up to date at start-up, so old installs keep their data.

- adds the audit_log.seal column and seals rows written before sealing existed
- widens the patient identifier columns on PostgreSQL (SQLite does not enforce lengths)
- gives every hospital its own data key, then encrypts any patient identifiers still in plain text
"""
from __future__ import annotations

from sqlalchemy import inspect, text

from . import crypto
from .db import SessionLocal, engine
from .models import AuditLog, Hospital, HospitalKey, Patient


def run() -> None:
    insp = inspect(engine)
    tables = set(insp.get_table_names())
    if "audit_log" in tables and "seal" not in {c["name"] for c in insp.get_columns("audit_log")}:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE audit_log ADD COLUMN seal VARCHAR(64)"))
    if engine.dialect.name == "postgresql" and "patients" in tables:
        with engine.begin() as conn:
            conn.execute(text("ALTER TABLE patients ALTER COLUMN mrn TYPE VARCHAR(300)"))
            conn.execute(text("ALTER TABLE patients ALTER COLUMN display_name TYPE VARCHAR(300)"))

    with SessionLocal() as db:
        have = {k.hospital_id for k in db.query(HospitalKey.hospital_id)}
        for h in db.query(Hospital):
            if h.id not in have:
                crypto.hospital_key(h.id)  # creates and stores the wrapped key
        n_enc = 0
        for p in db.query(Patient).filter(~Patient.mrn_enc.startswith(crypto.PREFIX) | ~Patient.display_name_enc.startswith(crypto.PREFIX)):
            mrn, name = p.mrn, p.display_name
            p.mrn, p.display_name = mrn, name
            n_enc += 1
        n_seal = 0
        for r in db.query(AuditLog).filter(AuditLog.seal.is_(None)):
            r.seal = crypto.seal(*r.seal_parts())
            n_seal += 1
        db.commit()
    if n_enc or n_seal:
        print(f"Security upgrade: encrypted {n_enc} patient records, sealed {n_seal} audit entries.")
