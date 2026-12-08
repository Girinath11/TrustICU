"""Feature builder shared by training and live scoring.

Both paths call `build_features` with the same inputs, so the model always sees
the same columns in the same order. Vitals are first averaged into hourly
buckets, which makes minute-level monitor data and hourly MIMIC charting
comparable.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

VITALS = ["heart_rate", "spo2", "resp_rate", "sys_bp", "dia_bp", "temperature_c", "fio2"]
LABS = ["creatinine", "glucose", "hemoglobin", "lactate", "platelet_count", "potassium", "sodium"]
VITAL_STATS = ["last", "mean", "min", "max", "std", "slope", "hours_observed"]

LOOKBACK = timedelta(hours=24)
LAB_LOOKBACK = timedelta(hours=72)

FEATURE_NAMES: list[str] = (
    [f"{v}__{s}" for v in VITALS for s in VITAL_STATS]
    + [f"lab_{lab}__last" for lab in LABS]
    + [f"lab_{lab}__hours_since" for lab in LABS]
    + ["shock_index", "hours_since_admit"]
)

# Readable names for the dashboard's "top drivers" list.
VITAL_LABELS = {
    "heart_rate": "Heart rate",
    "spo2": "SpO2",
    "resp_rate": "Respiratory rate",
    "sys_bp": "Systolic BP",
    "dia_bp": "Diastolic BP",
    "temperature_c": "Temperature",
    "fio2": "FiO2",
}
STAT_LABELS = {
    "last": "latest",
    "mean": "24 h average",
    "min": "24 h lowest",
    "max": "24 h highest",
    "std": "24 h variability",
    "slope": "24 h trend",
    "hours_observed": "hours measured",
}
LAB_LABELS = {
    "creatinine": "Creatinine",
    "glucose": "Glucose",
    "hemoglobin": "Hemoglobin",
    "lactate": "Lactate",
    "platelet_count": "Platelets",
    "potassium": "Potassium",
    "sodium": "Sodium",
}


def feature_label(name: str) -> str:
    if name == "shock_index":
        return "Shock index (HR / systolic BP)"
    if name == "hours_since_admit":
        return "Hours since ICU admission"
    if name.startswith("lab_"):
        lab, stat = name[4:].split("__")
        suffix = "latest" if stat == "last" else "hours since last test"
        return f"{LAB_LABELS[lab]}, {suffix}"
    vital, stat = name.split("__")
    return f"{VITAL_LABELS[vital]}, {STAT_LABELS[stat]}"


def _slope_per_hour(series: pd.Series) -> float:
    s = series.dropna()
    if len(s) < 3:
        return math.nan
    x = (s.index - s.index[0]).total_seconds() / 3600.0
    if x[-1] == 0:
        return math.nan
    return float(np.polyfit(np.asarray(x), s.to_numpy(dtype=float), 1)[0])


def build_features(
    vitals: pd.DataFrame,
    labs: pd.DataFrame,
    at: datetime,
    admit_time: datetime,
) -> dict[str, float]:
    """Features for one patient at time `at`.

    vitals: columns `ts` + any of VITALS (wide, one row per reading).
    labs:   columns `ts`, `name`, `value` (long).
    Only rows with ts <= at are used.
    """
    at = pd.Timestamp(at)
    out: dict[str, float] = {}

    win = vitals[(vitals["ts"] > at - LOOKBACK) & (vitals["ts"] <= at)]
    hourly = (
        win.set_index("ts").reindex(columns=VITALS).astype(float).resample("1h").mean()
        if len(win)
        else pd.DataFrame(columns=VITALS, dtype=float)
    )
    for v in VITALS:
        s = hourly[v].dropna() if v in hourly else pd.Series(dtype=float)
        if len(s):
            out[f"{v}__last"] = float(s.iloc[-1])
            out[f"{v}__mean"] = float(s.mean())
            out[f"{v}__min"] = float(s.min())
            out[f"{v}__max"] = float(s.max())
            out[f"{v}__std"] = float(s.std()) if len(s) > 1 else math.nan
            out[f"{v}__slope"] = _slope_per_hour(s)
        else:
            for stat in ("last", "mean", "min", "max", "std", "slope"):
                out[f"{v}__{stat}"] = math.nan
        out[f"{v}__hours_observed"] = float(len(s))

    lab_win = labs[(labs["ts"] > at - LAB_LOOKBACK) & (labs["ts"] <= at)]
    for lab in LABS:
        rows = lab_win[lab_win["name"] == lab]
        if len(rows):
            last = rows.sort_values("ts").iloc[-1]
            out[f"lab_{lab}__last"] = float(last["value"])
            out[f"lab_{lab}__hours_since"] = (at - pd.Timestamp(last["ts"])).total_seconds() / 3600.0
        else:
            out[f"lab_{lab}__last"] = math.nan
            out[f"lab_{lab}__hours_since"] = math.nan

    hr, sbp = out["heart_rate__last"], out["sys_bp__last"]
    out["shock_index"] = hr / sbp if sbp and not math.isnan(sbp) and not math.isnan(hr) else math.nan
    out["hours_since_admit"] = (at - pd.Timestamp(admit_time)).total_seconds() / 3600.0
    return {k: out[k] for k in FEATURE_NAMES}


# ---------------------------------------------------------------------------
# Sequence input for the deep models: 24 hourly buckets ending at `at`.
# ---------------------------------------------------------------------------
SEQ_HOURS = 24
STATIC_NAMES: list[str] = [f"lab_{lab}__last" for lab in LABS] + ["hours_since_admit"]


def build_sequence(vitals: pd.DataFrame, at: datetime) -> np.ndarray:
    """Hourly mean of each vital for the 24 h before `at`, shape (24, len(VITALS)), NaN = not measured.

    Bucket i covers (at - 24h + i h, at - 23h + i h], so the last row is the most recent hour.
    """
    at = pd.Timestamp(at)
    out = np.full((SEQ_HOURS, len(VITALS)), np.nan)
    win = vitals[(vitals["ts"] > at - LOOKBACK) & (vitals["ts"] <= at)]
    if not len(win):
        return out
    age_h = (at - pd.to_datetime(win["ts"])).dt.total_seconds().to_numpy() / 3600.0
    idx = SEQ_HOURS - 1 - np.floor(np.clip(age_h - 1e-9, 0, SEQ_HOURS - 1e-6)).astype(int)
    vals = win.reindex(columns=VITALS).to_numpy(dtype=float)
    for j in range(len(VITALS)):
        col = vals[:, j]
        ok = ~np.isnan(col)
        if ok.any():
            sums = np.bincount(idx[ok], weights=col[ok], minlength=SEQ_HOURS)
            counts = np.bincount(idx[ok], minlength=SEQ_HOURS)
            with np.errstate(invalid="ignore", divide="ignore"):
                out[:, j] = np.where(counts > 0, sums / counts, np.nan)
    return out


def static_vector(features: dict[str, float]) -> np.ndarray:
    return np.array([features[n] for n in STATIC_NAMES], dtype=float)
