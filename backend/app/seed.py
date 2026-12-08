"""Reset the database and load a demo: fictional hospitals, staff, beds and patients with history.

    python -m app.seed              # all 10 hospitals
    python -m app.seed --hospitals 2

History is backfilled from the MIMIC demo up to "now"; the simulator then
continues each stay live from that point.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd

from . import clinical
from .config import RUNTIME_DIR
from .db import Base, SessionLocal, engine
from .features import VITALS
from .models import Alert, Bed, Hospital, User
from .security import hash_password

DEMO_PASSWORD = "trusticu-demo"
# Fictional hospitals and staff for the demo; every account uses DEMO_PASSWORD.
# Each hospital gets admin@, doctor@ and nurse@ accounts at its own .demo domain.
HOSPITALS = [
    # name, slug, email domain, doctor, nurse
    ("City General Hospital", "city-general", "citygeneral.demo", "Dr. Asha Menon", "Nurse Ravi Kumar"),
    ("Riverside Medical Center", "riverside", "riverside.demo", "Dr. Daniel Okafor", "Nurse Mei Lin"),
    ("Lakeview Regional Hospital", "lakeview", "lakeview.demo", "Dr. Priya Nair", "Nurse Tom Becker"),
    ("Northgate University Hospital", "northgate", "northgate.demo", "Dr. Samuel Adeyemi", "Nurse Lucia Romero"),
    ("Sunrise Community Hospital", "sunrise", "sunrise.demo", "Dr. Hana Sato", "Nurse Arjun Rao"),
    ("Hillcrest Medical Center", "hillcrest", "hillcrest.demo", "Dr. Elena Petrova", "Nurse Kwame Mensah"),
    ("Harbor Point Hospital", "harbor-point", "harborpoint.demo", "Dr. Omar Haddad", "Nurse Sofia Rossi"),
    ("Meadowbrook General", "meadowbrook", "meadowbrook.demo", "Dr. Grace Kim", "Nurse Diego Alvarez"),
    ("Silver Valley Health", "silver-valley", "silvervalley.demo", "Dr. Nikhil Iyer", "Nurse Emma Novak"),
    ("Oakridge Memorial Hospital", "oakridge", "oakridge.demo", "Dr. Fatima Zahra", "Nurse Liam O'Brien"),
]
BEDS_PER_HOSPITAL = 10
OCCUPIED_AT_START = 8
MAX_DYING_AT_START = 10


def suggested_threshold() -> float | None:
    """The trained model's threshold that flags about 10% of scored hours, as a starting alert level."""
    from .risk import load_model

    m = load_model()
    if m is None:
        return None
    rows = m.meta["results"][m.meta["selected"]].get("thresholds") or []
    return min(rows, key=lambda r: abs(r["flagged_share"] - 0.1))["threshold"] if rows else None


def pick_initial_stays(stays: pd.DataFrame, n: int, rng: np.random.Generator) -> pd.DataFrame:
    from simulator.replay import outcome

    kinds = stays.apply(lambda r: outcome(r)[1], axis=1)
    dying = stays[kinds == "deceased"]
    dying = dying.sample(min(len(dying), MAX_DYING_AT_START), random_state=rng.integers(1e9))
    rest = stays.drop(dying.index)
    rest = rest.sample(n - len(dying), random_state=rng.integers(1e9))
    return pd.concat([dying, rest]).sample(frac=1, random_state=rng.integers(1e9))


def backfill(db, hospital: Hospital, bed: str, row, now: datetime) -> None:
    from simulator.replay import StayReplay, admission_payload, initial_playback_point

    p = initial_playback_point(row)
    shift = pd.Timestamp(now) - p
    rep = StayReplay(row, shift)
    clinical.admit(db, hospital, admission_payload(row, bed, rep.to_monitor(row.intime), shift.total_seconds(), hospital.slug))
    readings = []
    for v in rep.charted_vitals_between(row.intime - timedelta(seconds=1), p).itertuples():
        vit = {k: (None if pd.isna(getattr(v, k)) else float(getattr(v, k))) for k in VITALS}
        readings.append({"bed": bed, "ts": rep.to_monitor(v.ts), "vitals": vit, "labs": []})
    for lab in rep.labs_between(row.intime - timedelta(hours=24), p):
        readings.append({"bed": bed, "ts": rep.to_monitor(lab["mimic_ts"]), "vitals": {}, "labs": [{"name": lab["name"], "value": lab["value"]}]})
    readings.sort(key=lambda r: r["ts"])
    for r in readings:
        clinical.ingest(db, hospital, [r])


def main() -> None:
    import argparse

    from simulator.replay import eligible_stays

    ap = argparse.ArgumentParser()
    ap.add_argument("--hospitals", type=int, default=len(HOSPITALS), help="how many demo hospitals to create (1-10)")
    hospitals = HOSPITALS[: max(1, min(ap.parse_args().hospitals, len(HOSPITALS)))]

    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    rng = np.random.default_rng(7)
    now = datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
    stays = eligible_stays()
    per_hospital = min(OCCUPIED_AT_START, len(stays) // len(hospitals))
    picks = pick_initial_stays(stays, per_hospital * len(hospitals), rng)
    devices = {}
    pw = hash_password(DEMO_PASSWORD)
    threshold = suggested_threshold()
    with SessionLocal() as db:
        for h_i, (name, slug, domain, doctor, nurse) in enumerate(hospitals):
            h = Hospital(name=name, slug=slug, device_key=secrets.token_urlsafe(24))
            if threshold is not None:
                h.risk_alert_threshold = threshold
            db.add(h)
            db.flush()
            for role, staff_name in (("admin", f"{name.split()[0]} Admin"), ("doctor", doctor), ("nurse", nurse)):
                db.add(User(email=f"{role}@{domain}", name=staff_name, role=role, password_hash=pw, hospital_id=h.id))
            beds = [f"ICU-{i:02d}" for i in range(1, BEDS_PER_HOSPITAL + 1)]
            db.add_all([Bed(hospital_id=h.id, label=b) for b in beds])
            db.flush()
            mine = picks.iloc[h_i * per_hospital : (h_i + 1) * per_hospital]
            for bed, row in zip(beds, mine.itertuples()):
                backfill(db, h, bed, row, now)
            # History alerts older than 2 hours are treated as already handled.
            db.query(Alert).filter(Alert.hospital_id == h.id, Alert.ts < now - timedelta(hours=2)).update(
                {Alert.acknowledged: True}
            )
            db.commit()
            devices[slug] = h.device_key
            print(f"{name}: admin@{domain}, doctor@{domain}, nurse@{domain} / {DEMO_PASSWORD}, {len(mine)} patients")
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    (RUNTIME_DIR / "devices.json").write_text(json.dumps(devices, indent=2))
    print(f"Device keys written to {RUNTIME_DIR / 'devices.json'}")


if __name__ == "__main__":
    main()
