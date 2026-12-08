"""Replays MIMIC-IV demo ICU stays as if they were live bedside monitors.

A stay is placed on the monitor clock with a time shift:
    monitor_time = mimic_time + shift
Between charted values (MIMIC charts roughly hourly) the replay interpolates
and adds small measurement noise, so the feed looks like a real monitor.
"""
from __future__ import annotations

import zlib

from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app import mimic
from app.features import VITALS

# How long a value is held when the next charted value is far away or missing.
MAX_HOLD = {v: timedelta(hours=4) for v in VITALS} | {
    "temperature_c": timedelta(hours=12),
    "fio2": timedelta(hours=12),
}
NOISE_SD = {"heart_rate": 1.5, "spo2": 0.4, "resp_rate": 0.8, "sys_bp": 2.0, "dia_bp": 1.5, "temperature_c": 0.05, "fio2": 0.0}
ROUND = {"heart_rate": 0, "spo2": 0, "resp_rate": 0, "sys_bp": 0, "dia_bp": 0, "temperature_c": 1, "fio2": 0}
MIN_VITAL_ROWS = 24


def eligible_stays() -> pd.DataFrame:
    st = mimic.stays()
    counts = mimic.vitals_wide().groupby("stay_id").size()
    return st[st["stay_id"].map(counts).fillna(0) >= MIN_VITAL_ROWS].reset_index(drop=True)


def simulated_demographics(subject_id: int) -> tuple[int, str]:
    """Age and sex from the dataset when it has them; otherwise generated per patient."""
    rng = np.random.default_rng(int(subject_id))
    age, sex = mimic.patients().get(int(subject_id), (None, None))
    return (age if age is not None else int(rng.integers(30, 90))), (sex or str(rng.choice(["F", "M"])))


def died_in_hospital(row) -> bool:
    return bool(row.hospital_expire_flag == 1)


def outcome(row) -> tuple[pd.Timestamp, str]:
    """When the stay ends and how, in MIMIC time."""
    if pd.notna(row.deathtime) and row.deathtime <= row.outtime + timedelta(hours=1):
        return row.deathtime, "deceased"
    return row.outtime, "discharged"


def initial_playback_point(row) -> pd.Timestamp:
    """Where in the stay the live feed starts when the demo is first seeded."""
    end, kind = outcome(row)
    dur = end - row.intime
    if kind == "deceased":
        p = max(row.intime + timedelta(hours=6), end - timedelta(hours=30))
    else:
        p = row.intime + min(max(dur * 0.3, timedelta(hours=6)), timedelta(hours=36))
        p = min(p, end - timedelta(hours=6))
    if p <= row.intime or p >= end:
        p = row.intime + dur / 2
    return p


def admission_payload(row, bed: str, admit_ts: datetime, shift_s: float, hospital: str = "") -> dict:
    """Admission message for a replayed stay. The demo reuses the same MIMIC patients in several
    hospitals, so the MRN and display number are derived per hospital to keep them distinct."""
    age, sex = simulated_demographics(row.subject_id)
    code = zlib.crc32(f"{hospital}:{row.subject_id}".encode()) % 900000 + 100000 if hospital else row.subject_id
    return {
        "bed": bed,
        "ts": admit_ts.isoformat(),
        "mrn": f"TI-{code}",
        "display_name": f"Patient {code % 10000:04d}",
        "age": age,
        "sex": sex,
        "care_unit": row.first_careunit,
        "admission_type": str(row.admission_type),
        "admission_location": str(row.admission_location),
        "diagnoses": mimic.diagnoses().get(int(row.hadm_id), []),
        "mimic_stay_id": int(row.stay_id),
        "time_shift_s": shift_s,
    }


@dataclass
class StayReplay:
    row: object  # a row of mimic.stays()
    shift: timedelta

    def __post_init__(self):
        v = mimic.vitals_wide()
        self.vitals = v[v["stay_id"] == self.row.stay_id].reset_index(drop=True)
        lab = mimic.labs_long()
        self.labs = lab[lab["hadm_id"] == self.row.hadm_id].sort_values("ts").reset_index(drop=True)
        self.end, self.end_kind = outcome(self.row)
        self._series = {}
        for col in VITALS:
            s = self.vitals[["ts", col]].dropna()
            secs = (s["ts"] - pd.Timestamp(0)).dt.total_seconds().to_numpy()
            self._series[col] = (secs, s[col].to_numpy(dtype=float))

    def to_monitor(self, t: pd.Timestamp) -> datetime:
        return (t + self.shift).to_pydatetime()

    def to_mimic(self, monitor_t: datetime) -> pd.Timestamp:
        return pd.Timestamp(monitor_t) - self.shift

    def vitals_at(self, mimic_t: pd.Timestamp, rng: np.random.Generator | None) -> dict[str, float | None]:
        t = (mimic_t - pd.Timestamp(0)).total_seconds()
        out: dict[str, float | None] = {}
        for col in VITALS:
            xs, ys = self._series[col]
            hold = MAX_HOLD[col].total_seconds()
            i = np.searchsorted(xs, t, side="right")
            if i == 0 or t - xs[i - 1] > hold and (i == len(xs) or xs[i] - t > hold):
                out[col] = None
                continue
            if i < len(xs) and xs[i] - xs[i - 1] <= hold:
                val = float(np.interp(t, xs[i - 1 : i + 1], ys[i - 1 : i + 1]))
            elif t - xs[i - 1] <= hold:
                val = float(ys[i - 1])
            else:
                out[col] = None
                continue
            if rng is not None and NOISE_SD[col]:
                val += float(rng.normal(0, NOISE_SD[col]))
            if col == "spo2":
                val = min(val, 100.0)
            out[col] = round(val, ROUND[col]) if ROUND[col] else float(round(val))
        return out

    def charted_vitals_between(self, t0: pd.Timestamp, t1: pd.Timestamp) -> pd.DataFrame:
        """Raw charted rows in (t0, t1], used to backfill history at seed time."""
        return self.vitals[(self.vitals["ts"] > t0) & (self.vitals["ts"] <= t1)]

    def labs_between(self, t0: pd.Timestamp, t1: pd.Timestamp) -> list[dict]:
        rows = self.labs[(self.labs["ts"] > t0) & (self.labs["ts"] <= t1)]
        return [{"name": r.name, "value": float(r.value), "mimic_ts": r.ts} for r in rows.itertuples()]
