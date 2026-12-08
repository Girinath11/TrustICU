"""Convert the PhysioNet/CinC Challenge 2012 data into TrustICU's data format.

    python -m ml.convert_physionet2012 [--raw data/physionet2012/raw] [--out data/physionet2012]

Input (open access, https://physionet.org/content/challenge-2012/1.0.0/): set-a.tar.gz,
set-b.tar.gz, set-c.tar.gz and Outcomes-a/b/c.txt in --raw. Each record holds the first 48 hours
of one ICU stay as (Time, Parameter, Value) rows, with time relative to ICU admission.

Output: the same CSV files the MIMIC demo uses (icustays, admissions, vitals, labs, diagnoses)
plus patients.csv with the real age and sex, so training, serving and the simulator run unchanged.

Mapping notes:
- Records carry no calendar dates; each stay gets a made-up admission time.
- SpO2 is only available as arterial SaO2 (blood gas), so it is sparse.
- Hemoglobin is estimated from hematocrit (HCT / 3), a standard bedside approximation.
- Blood pressure uses the arterial line when present and the cuff otherwise.
- Survival is recorded in whole days. Deaths within 2 days are placed at the end of the 48 h
  record; later deaths at admission + Survival days. The training target is in-hospital death.
"""
from __future__ import annotations

import argparse
import io
import json
import tarfile
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from app.config import BACKEND_DIR

VITAL_MAP = {
    "HR": "heart_rate",
    "SaO2": "spo2",
    "RespRate": "resp_rate",
    "SysABP": "sys_bp",
    "NISysABP": "sys_bp_cuff",
    "DiasABP": "dia_bp",
    "NIDiasABP": "dia_bp_cuff",
    "Temp": "temperature_c",
    "FiO2": "fio2",
}
LAB_MAP = {
    "Creatinine": "creatinine",
    "Glucose": "glucose",
    "HCT": "hemoglobin",
    "Lactate": "lactate",
    "Platelets": "platelet_count",
    "K": "potassium",
    "Na": "sodium",
}
ICU_TYPES = {
    1: ("Coronary Care Unit (CCU)", "URGENT"),
    2: ("Cardiac Surgery Recovery Unit (CSRU)", "SURGICAL"),
    3: ("Medical Intensive Care Unit (MICU)", "URGENT"),
    4: ("Surgical Intensive Care Unit (SICU)", "SURGICAL"),
}
BASE_TIME = pd.Timestamp("2100-01-01")
RECORD_HOURS = 48


def read_records(raw: Path):
    """Yield (record_id, DataFrame[minutes, param, value]) from the three tarballs."""
    for name in ("set-a", "set-b", "set-c"):
        path = raw / f"{name}.tar.gz"
        if not path.exists():
            raise SystemExit(f"Missing {path}")
        with tarfile.open(path) as tar:
            for m in tar:
                if not m.isfile() or not m.name.endswith(".txt"):
                    continue
                df = pd.read_csv(io.BytesIO(tar.extractfile(m).read()))
                hh, mm = df["Time"].str.split(":", expand=True).astype(int).T.values
                df["minutes"] = hh * 60 + mm
                yield int(Path(m.name).stem), df.rename(columns={"Parameter": "param", "Value": "value"})


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--raw", default=str(BACKEND_DIR / "data" / "physionet2012" / "raw"))
    ap.add_argument("--out", default=str(BACKEND_DIR / "data" / "physionet2012"))
    args = ap.parse_args()
    raw, out = Path(args.raw), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    outcomes = pd.concat([pd.read_csv(raw / f"Outcomes-{s}.txt") for s in "abc"]).set_index("RecordID")
    stays, adms, pats, vitals, labs = [], [], [], [], []
    for i, (rid, df) in enumerate(read_records(raw)):
        if rid not in outcomes.index:
            continue
        o = outcomes.loc[rid]
        static = df[df["minutes"] == 0].set_index("param")["value"]
        icu_type = int(static.get("ICUType", 3))
        unit, adm_type = ICU_TYPES.get(icu_type, ICU_TYPES[3])
        intime = BASE_TIME + timedelta(days=3 * i)  # stays never overlap; stays within pandas datetime range
        ts = intime + pd.to_timedelta(df["minutes"], unit="m")

        v = df[df["param"].isin(VITAL_MAP)].assign(ts=ts, name=lambda d: d["param"].map(VITAL_MAP))
        v = v[v["value"] > 0]
        if v.empty:
            continue
        v.loc[v["name"] == "fio2", "value"] *= 100  # fraction -> %
        last_chart = v["ts"].max()

        died = int(o["In-hospital_death"]) == 1
        survival = int(o["Survival"]) if pd.notna(o["Survival"]) else -1
        los = max(float(o["Length_of_stay"]), 0)
        deathtime = None
        if died:
            deathtime = last_chart + timedelta(minutes=30) if 0 <= survival <= 2 else intime + timedelta(days=max(survival, 3))
        outtime = last_chart + timedelta(minutes=30) if deathtime is None or deathtime > last_chart else deathtime
        dischtime = deathtime if died else intime + timedelta(days=max(los, (outtime - intime).total_seconds() / 86400))

        stays.append({"subject_id": rid, "hadm_id": rid, "stay_id": rid, "first_careunit": unit, "last_careunit": unit,
                      "intime": intime, "outtime": outtime, "los": (outtime - intime).total_seconds() / 86400})
        adms.append({"subject_id": rid, "hadm_id": rid, "admittime": intime, "dischtime": dischtime, "deathtime": deathtime,
                     "admission_type": adm_type, "admission_location": "NOT RECORDED", "hospital_expire_flag": int(died)})
        age, sex = static.get("Age", np.nan), static.get("Gender", -1)
        pats.append({"subject_id": rid, "age": None if pd.isna(age) or age < 0 else int(age),
                     "sex": {0: "F", 1: "M"}.get(int(sex) if pd.notna(sex) else -1)})

        # Prefer the arterial line; fall back to the cuff where no arterial value was charted.
        wide = v.pivot_table(index="ts", columns="name", values="value", aggfunc="mean")
        for art, cuff in (("sys_bp", "sys_bp_cuff"), ("dia_bp", "dia_bp_cuff")):
            if cuff in wide:
                wide[art] = wide[art].fillna(wide[cuff]) if art in wide else wide[cuff]
                wide = wide.drop(columns=cuff)
        long = wide.reset_index().melt(id_vars="ts", var_name="vital_name", value_name="value").dropna()
        vitals.append(long.assign(subject_id=rid, hadm_id=rid, stay_id=rid))

        lab = df[df["param"].isin(LAB_MAP)].assign(ts=ts, lab_name=lambda d: d["param"].map(LAB_MAP))
        lab = lab[lab["value"] > 0].copy()
        lab.loc[lab["lab_name"] == "hemoglobin", "value"] /= 3  # estimated from hematocrit
        labs.append(lab.assign(subject_id=rid, hadm_id=rid)[["subject_id", "hadm_id", "ts", "lab_name", "value"]])
        if (i + 1) % 2000 == 0:
            print(f"{i + 1} records")

    pd.DataFrame(stays).to_csv(out / "icustays.csv", index=False)
    pd.DataFrame(adms).to_csv(out / "admissions.csv", index=False)
    pd.DataFrame(pats).to_csv(out / "patients.csv", index=False)
    v = pd.concat(vitals).rename(columns={"ts": "charttime"})
    v[["subject_id", "hadm_id", "stay_id", "charttime", "vital_name", "value"]].to_csv(out / "vitals.csv", index=False)
    pd.concat(labs).rename(columns={"ts": "charttime"}).to_csv(out / "labs.csv", index=False)
    # The challenge data has no diagnosis codes.
    pd.DataFrame(columns=["subject_id", "hadm_id", "seq_num", "icd_code", "icd_version"]).to_csv(out / "diagnoses_icd.csv", index=False)
    pd.DataFrame(columns=["icd_code", "icd_version", "long_title"]).to_csv(out / "d_icd_diagnoses.csv", index=False)
    (out / "dataset.json").write_text(
        json.dumps({"name": "PhysioNet/CinC Challenge 2012", "target": "in_hospital", "url": "https://physionet.org/content/challenge-2012/1.0.0/"}, indent=1) + "\n"
    )
    deaths = sum(a["hospital_expire_flag"] for a in adms)
    print(f"Wrote {len(stays)} stays ({deaths} in-hospital deaths) to {out}")


if __name__ == "__main__":
    main()
