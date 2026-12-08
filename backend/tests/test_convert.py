import io
import sys
import tarfile

import pandas as pd

from ml import convert_physionet2012 as conv

RECORD = """Time,Parameter,Value
00:00,RecordID,{rid}
00:00,Age,67
00:00,Gender,0
00:00,ICUType,3
00:30,HR,95
00:30,NISysABP,120
00:30,NIDiasABP,60
01:00,SysABP,110
01:00,FiO2,0.5
01:00,HCT,30
05:00,HR,-1
47:00,HR,100
"""


def _tar(path, name, rids):
    with tarfile.open(path, "w:gz") as tar:
        for rid in rids:
            data = RECORD.format(rid=rid).encode()
            info = tarfile.TarInfo(f"{name}/{rid}.txt")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def test_converter_maps_records_to_trusticu_tables(tmp_path, monkeypatch):
    raw, out = tmp_path / "raw", tmp_path / "out"
    raw.mkdir()
    for name, rid in (("set-a", 1), ("set-b", 2), ("set-c", 3)):
        _tar(raw / f"{name}.tar.gz", name, [rid])
        (raw / f"Outcomes-{name[-1]}.txt").write_text(
            "RecordID,SAPS-I,SOFA,Length_of_stay,Survival,In-hospital_death\n" + f"{rid},10,5,6,{1 if rid == 2 else -1},{int(rid == 2)}\n"
        )
    monkeypatch.setattr(sys, "argv", ["x", "--raw", str(raw), "--out", str(out)])
    conv.main()

    stays = pd.read_csv(out / "icustays.csv", parse_dates=["intime", "outtime"])
    adm = pd.read_csv(out / "admissions.csv", parse_dates=["deathtime"])
    v = pd.read_csv(out / "vitals.csv")
    labs = pd.read_csv(out / "labs.csv")
    assert len(stays) == 3 and adm["hospital_expire_flag"].sum() == 1
    assert (stays["outtime"] - stays["intime"]).max() <= pd.Timedelta(hours=48)
    # the early death is placed at the end of the record, inside the stay window
    died = adm[adm.hadm_id == 2].iloc[0]
    assert died.deathtime == stays[stays.stay_id == 2].iloc[0].outtime
    one = v[v.stay_id == 1]
    assert set(one.vital_name) == {"heart_rate", "sys_bp", "dia_bp", "fio2"}
    assert sorted(one[one.vital_name == "sys_bp"].value) == [110.0, 120.0]  # cuff fills the gap, arterial kept
    assert one[one.vital_name == "fio2"].value.iloc[0] == 50.0
    assert -1 not in one.value.values
    assert labs.iloc[0].lab_name == "hemoglobin" and labs.iloc[0].value == 10.0
    assert pd.read_csv(out / "patients.csv").iloc[0].sex == "F"
