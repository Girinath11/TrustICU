"""Endpoints for bedside gateways (monitors and the ADT feed), authenticated by device key."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import clinical
from ..db import get_db
from ..hub import hub
from ..models import Bed, Hospital, Stay, VitalReading
from ..security import device_hospital

router = APIRouter(prefix="/api/device", tags=["device"])


class Lab(BaseModel):
    name: str
    value: float


class Reading(BaseModel):
    bed: str
    ts: datetime
    vitals: dict[str, float | None] = Field(default_factory=dict)
    labs: list[Lab] = Field(default_factory=list)


class ReadingBatch(BaseModel):
    readings: list[Reading]


class Admission(BaseModel):
    bed: str
    ts: datetime
    mrn: str
    display_name: str
    age: int
    sex: str
    care_unit: str
    admission_type: str
    admission_location: str
    diagnoses: list[str] = Field(default_factory=list)
    mimic_stay_id: int = 0
    time_shift_s: float = 0.0


class StayEnd(BaseModel):
    bed: str
    ts: datetime
    status: str = Field(pattern="^(discharged|deceased)$")
    # for a discharge: did the patient later die in hospital, if the feed knows
    died_in_hospital: bool | None = None


def _run(db: Session, fn, *args):
    try:
        events = fn(db, *args)
        db.commit()
        return events
    except ValueError as e:
        db.rollback()
        raise HTTPException(409, str(e))


@router.get("/beds")
def beds(hospital: Hospital = Depends(device_hospital), db: Session = Depends(get_db)):
    """Beds with their current stay, so a restarted gateway can resume."""
    out = []
    for bed in db.query(Bed).filter_by(hospital_id=hospital.id).order_by(Bed.id):
        stay = clinical.active_stay_in_bed(db, hospital.id, bed.label)
        item = {"bed": bed.label, "stay": None}
        if stay:
            last = db.query(func.max(VitalReading.ts)).filter(VitalReading.stay_id == stay.id).scalar()
            item["stay"] = {
                "id": stay.id,
                "mimic_stay_id": stay.mimic_stay_id,
                "time_shift_s": stay.time_shift_s,
                "admit_time": stay.admit_time,
                "last_ts": last,
            }
        out.append(item)
    return {"hospital": hospital.slug, "beds": out}


@router.post("/readings")
async def readings(batch: ReadingBatch, hospital: Hospital = Depends(device_hospital), db: Session = Depends(get_db)):
    data = [r.model_dump() for r in batch.readings]
    events = await run_in_threadpool(_run, db, clinical.ingest, hospital, data)
    await hub.broadcast(hospital.id, events)
    return {"accepted": len(data), "events": len(events)}


@router.post("/admit")
async def admit(body: Admission, hospital: Hospital = Depends(device_hospital), db: Session = Depends(get_db)):
    events = await run_in_threadpool(_run, db, clinical.admit, hospital, body.model_dump())
    await hub.broadcast(hospital.id, events)
    return {"stay_id": events[0]["stay_id"]}


@router.post("/end-stay")
async def end_stay(body: StayEnd, hospital: Hospital = Depends(device_hospital), db: Session = Depends(get_db)):
    events = await run_in_threadpool(_run, db, clinical.end_stay, hospital, body.bed, body.ts, body.status, body.died_in_hospital)
    await hub.broadcast(hospital.id, events)
    return {"ok": True}
