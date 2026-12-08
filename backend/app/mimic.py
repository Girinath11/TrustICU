"""Loading and cleaning the ICU data extracts (MIMIC-IV demo or converted PhysioNet 2012) in DATA_DIR."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from .config import DATA_DIR
from .features import LABS, VITALS

ICU_UNITS_EXCLUDED = {"Neuro Stepdown", "Neuro Intermediate"}

# Physiologically plausible ranges; values outside are treated as charting errors.
VALID_RANGES = {
    "heart_rate": (20, 250),
    "spo2": (50, 100),
    "resp_rate": (3, 70),
    "sys_bp": (40, 260),
    "dia_bp": (15, 180),
    "temperature_c": (30, 43),
    "fio2": (21, 100),
}


@lru_cache(maxsize=1)
def stays(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    st = pd.read_csv(data_dir / "icustays.csv", parse_dates=["intime", "outtime"])
    adm = pd.read_csv(data_dir / "admissions.csv", parse_dates=["admittime", "dischtime", "deathtime"])
    st = st[~st["first_careunit"].isin(ICU_UNITS_EXCLUDED)]
    df = st.merge(
        adm[["hadm_id", "deathtime", "dischtime", "hospital_expire_flag", "admission_type", "admission_location"]],
        on="hadm_id",
        how="left",
    )
    # A few deaths have no deathtime; the discharge time is the time of death then.
    died = df["hospital_expire_flag"] == 1
    df.loc[died & df["deathtime"].isna(), "deathtime"] = df.loc[died & df["deathtime"].isna(), "dischtime"]
    return df.reset_index(drop=True)


@lru_cache(maxsize=1)
def vitals_wide(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """One row per (stay_id, ts) with a column per vital."""
    v = pd.read_csv(data_dir / "vitals.csv", parse_dates=["charttime"])
    v = v[v["vital_name"].isin(VITALS)].copy()
    # Fahrenheit values charted as Celsius.
    temp_f = (v["vital_name"] == "temperature_c") & v["value"].between(90, 110)
    v.loc[temp_f, "value"] = (v.loc[temp_f, "value"] - 32) * 5 / 9
    lo = v["vital_name"].map({k: r[0] for k, r in VALID_RANGES.items()})
    hi = v["vital_name"].map({k: r[1] for k, r in VALID_RANGES.items()})
    v = v[(v["value"] >= lo) & (v["value"] <= hi)]
    wide = v.pivot_table(index=["stay_id", "charttime"], columns="vital_name", values="value", aggfunc="mean")
    wide = wide.reindex(columns=VITALS).reset_index().rename(columns={"charttime": "ts"})
    return wide.sort_values(["stay_id", "ts"]).reset_index(drop=True)


@lru_cache(maxsize=1)
def labs_long(data_dir: Path = DATA_DIR) -> pd.DataFrame:
    """Labs keyed by hadm_id (labs belong to the hospital admission)."""
    lab = pd.read_csv(data_dir / "labs.csv", parse_dates=["charttime"])
    lab = lab[lab["lab_name"].isin(LABS)].dropna(subset=["hadm_id", "value"])
    lab["hadm_id"] = lab["hadm_id"].astype(np.int64)
    return lab.rename(columns={"charttime": "ts", "lab_name": "name"})[["hadm_id", "ts", "name", "value"]]


@lru_cache(maxsize=1)
def diagnoses(data_dir: Path = DATA_DIR) -> dict[int, list[str]]:
    """Top 5 diagnosis titles per hadm_id, in MIMIC's priority order."""
    dx = pd.read_csv(data_dir / "diagnoses_icd.csv", dtype={"icd_code": str})
    names = pd.read_csv(data_dir / "d_icd_diagnoses.csv", dtype={"icd_code": str})
    dx = dx.merge(names, on=["icd_code", "icd_version"], how="left").sort_values(["hadm_id", "seq_num"])
    return {int(h): g["long_title"].dropna().head(5).tolist() for h, g in dx.groupby("hadm_id")}


@lru_cache(maxsize=1)
def dataset_info(data_dir: Path = DATA_DIR) -> dict:
    """name, target ("24h" or "in_hospital") and url of the dataset in data_dir."""
    path = data_dir / "dataset.json"
    info = json.loads(path.read_text()) if path.exists() else {}
    return {"name": data_dir.name, "target": "24h", **info}


@lru_cache(maxsize=1)
def patients(data_dir: Path = DATA_DIR) -> dict[int, tuple[int | None, str | None]]:
    """Real age and sex per subject when the dataset has them (PhysioNet 2012 does)."""
    path = data_dir / "patients.csv"
    if not path.exists():
        return {}
    df = pd.read_csv(path)
    return {
        int(r.subject_id): (None if pd.isna(r.age) else int(r.age), None if pd.isna(r.sex) else str(r.sex))
        for r in df.itertuples()
    }
