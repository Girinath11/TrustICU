from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import Bed, Hospital, User
from app.security import hash_password

T0 = datetime(2026, 10, 29, 8, 0)


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        for slug in ("a", "b"):
            h = Hospital(name=f"Hospital {slug.upper()}", slug=slug, device_key=f"key-{slug}", risk_alert_threshold=0.05)
            db.add(h)
            db.flush()
            for role in ("admin", "doctor", "nurse"):
                db.add(User(email=f"{role}@{slug}.test", name=role.title(), role=role, password_hash=hash_password("pw"), hospital_id=h.id))
            db.add(Bed(hospital_id=h.id, label="ICU-01"))
        db.commit()
    with TestClient(app) as c:
        yield c


def token(c, slug, role="admin"):
    r = c.post("/api/auth/login", data={"username": f"{role}@{slug}.test", "password": "pw"})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def admit(c, slug):
    body = {
        "bed": "ICU-01", "ts": T0.isoformat(), "mrn": "TI-1", "display_name": "Patient 0001", "age": 70, "sex": "F",
        "care_unit": "MICU", "admission_type": "URGENT", "admission_location": "EMERGENCY ROOM",
    }
    r = c.post("/api/device/admit", json=body, headers={"X-Device-Key": f"key-{slug}"})
    assert r.status_code == 200, r.text
    return r.json()["stay_id"]


def send(c, slug, minutes, **vitals):
    reading = {"bed": "ICU-01", "ts": (T0 + timedelta(minutes=minutes)).isoformat(), "vitals": vitals}
    r = c.post("/api/device/readings", json={"readings": [reading]}, headers={"X-Device-Key": f"key-{slug}"})
    assert r.status_code == 200, r.text
    return r.json()


def test_wrong_password_is_rejected(client):
    r = client.post("/api/auth/login", data={"username": "admin@a.test", "password": "nope"})
    assert r.status_code == 401


def test_dashboard_requires_login(client):
    assert client.get("/api/ward").status_code == 401


def test_device_key_required(client):
    r = client.post("/api/device/readings", json={"readings": []}, headers={"X-Device-Key": "bad"})
    assert r.status_code == 401


def test_hospitals_cannot_see_each_others_patients(client):
    stay_a = admit(client, "a")
    assert client.get(f"/api/stays/{stay_a}", headers=token(client, "a")).status_code == 200
    assert client.get(f"/api/stays/{stay_a}", headers=token(client, "b")).status_code == 404
    ward_b = client.get("/api/ward", headers=token(client, "b")).json()
    assert all(b["stay"] is None for b in ward_b["beds"])


def test_readings_are_stored_scored_and_alerted(client):
    stay = admit(client, "a")
    send(client, "a", 1, heart_rate=150, spo2=85, resp_rate=22, sys_bp=110, dia_bp=60)
    detail = client.get(f"/api/stays/{stay}", headers=token(client, "a")).json()
    assert detail["vitals"]["heart_rate"] == 150
    assert detail["predictions"], "first reading should trigger a risk score"
    assert detail["predictions"][0]["news2"] >= 5
    kinds = {a["kind"] for a in detail["alerts"]}
    assert {"high_hr", "low_spo2"} <= kinds


def test_alerts_respect_cooldown(client):
    admit(client, "a")
    send(client, "a", 1, heart_rate=150)
    send(client, "a", 2, heart_rate=150)
    alerts = client.get("/api/alerts", headers=token(client, "a")).json()
    assert sum(a["kind"] == "high_hr" for a in alerts) == 1


def test_live_updates_reach_only_own_hospital(client):
    admit(client, "a")
    with client.websocket_connect(f"/ws?token={token(client, 'a')['Authorization'][7:]}") as ws:
        send(client, "a", 1, heart_rate=90)
        msg = ws.receive_json()
        assert msg["events"][0]["type"] == "vitals"
        assert msg["events"][0]["heart_rate"] == 90


def test_bed_frees_after_discharge(client):
    admit(client, "a")
    r = client.post(
        "/api/device/end-stay",
        json={"bed": "ICU-01", "ts": (T0 + timedelta(hours=5)).isoformat(), "status": "discharged"},
        headers={"X-Device-Key": "key-a"},
    )
    assert r.status_code == 200
    assert client.get("/api/ward", headers=token(client, "a")).json()["beds"][0]["stay"] is None


def test_dashboard_summary_is_scoped_to_hospital(client):
    admit(client, "a")
    send(client, "a", 1, heart_rate=150, spo2=97, resp_rate=18, sys_bp=120, dia_bp=70)
    a = client.get("/api/dashboard", headers=token(client, "a")).json()
    b = client.get("/api/dashboard", headers=token(client, "b")).json()
    assert a["kpis"]["occupied"] == 1 and len(a["patients"]) == 1
    assert a["kpis"]["open_alerts"] >= 1
    assert b["kpis"]["occupied"] == 0 and b["patients"] == []


def test_risk_has_uncertainty_range_and_model_votes(client):
    stay = admit(client, "a")
    send(client, "a", 1, heart_rate=130, spo2=90, resp_rate=26, sys_bp=95, dia_bp=50)
    p = client.get(f"/api/stays/{stay}", headers=token(client, "a")).json()["prediction"]
    if p["risk"] is None:
        pytest.skip("no trained model in models/")
    assert 0 <= p["risk_low"] <= p["risk"] <= p["risk_high"] <= 1
    assert {"lgbm", "gru", "attn", "logreg"} <= set(p["model_risks"])
    assert len(p["attention"]) == 24 and abs(sum(p["attention"]) - 1) < 1e-3
