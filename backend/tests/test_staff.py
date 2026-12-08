from .test_api import admit, client, send, token  # noqa: F401


def test_only_admins_manage_staff_and_settings(client):
    nurse = token(client, "a", "nurse")
    assert client.get("/api/staff", headers=nurse).status_code == 403
    assert client.get("/api/audit", headers=nurse).status_code == 403
    assert client.put("/api/settings", json={"risk_alert_threshold": 0.1}, headers=nurse).status_code == 403
    s = client.get("/api/settings", headers=nurse).json()
    assert s["can_edit"] is False and s["alert_rules"]["spo2_low"] == 88


def test_admin_creates_and_deactivates_staff(client):
    admin = token(client, "a")
    r = client.post("/api/staff", json={"name": "New Nurse", "email": "new@a.test", "role": "nurse", "password": "Long-password-7"}, headers=admin)
    assert r.status_code == 200, r.text
    uid = r.json()["id"]
    assert client.post("/api/auth/login", data={"username": "new@a.test", "password": "Long-password-7"}).status_code == 200
    assert client.patch(f"/api/staff/{uid}", json={"active": False}, headers=admin).json()["active"] is False
    assert client.post("/api/auth/login", data={"username": "new@a.test", "password": "Long-password-7"}).status_code == 401
    # Other hospitals' admins cannot touch this account.
    assert client.patch(f"/api/staff/{uid}", json={"active": True}, headers=token(client, "b")).status_code == 404
    actions = [e["action"] for e in client.get("/api/audit", headers=admin).json()]
    assert "create_user" in actions and "update_user" in actions


def test_admin_cannot_lock_themselves_out(client):
    admin = token(client, "a")
    me = client.get("/api/auth/me", headers=admin).json()
    assert client.patch(f"/api/staff/{me['id']}", json={"role": "nurse"}, headers=admin).status_code == 400


def test_custom_alert_rule_changes_what_fires(client):
    admin = token(client, "a")
    r = client.put("/api/settings", json={"risk_alert_threshold": 0.05, "alert_rules": {"heart_rate_high": 160}}, headers=admin)
    assert r.status_code == 200 and r.json()["alert_rules"]["heart_rate_high"] == 160
    admit(client, "a")
    send(client, "a", 1, heart_rate=150)
    assert not any(a["kind"] == "high_hr" for a in client.get("/api/alerts", headers=admin).json())
    assert client.put("/api/settings", json={"risk_alert_threshold": 0.05, "alert_rules": {"bogus": 1}}, headers=admin).status_code == 422


def test_acknowledgement_records_who_signed_off(client):
    admit(client, "a")
    send(client, "a", 1, heart_rate=150)
    nurse = token(client, "a", "nurse")
    alert = client.get("/api/alerts", headers=nurse).json()[0]
    assert client.post(f"/api/alerts/{alert['id']}/ack", headers=nurse).status_code == 200
    history = client.get("/api/alerts?open_only=false", headers=nurse).json()
    signed = next(a for a in history if a["id"] == alert["id"])
    assert signed["acknowledged"] and signed["acknowledged_by"] == "Nurse"


def test_notes_and_handover(client):
    stay = admit(client, "a")
    send(client, "a", 1, heart_rate=150, spo2=97, resp_rate=18, sys_bp=120, dia_bp=70)
    doctor = token(client, "a", "doctor")
    r = client.post(f"/api/stays/{stay}/notes", json={"text": "Started noradrenaline"}, headers=doctor)
    assert r.status_code == 200 and r.json()["author"] == "Doctor"
    assert client.post(f"/api/stays/{stay}/notes", json={"text": "x"}, headers=token(client, "b")).status_code == 404
    assert client.get(f"/api/stays/{stay}", headers=doctor).json()["notes"][0]["text"] == "Started noradrenaline"
    h = client.get("/api/handover", headers=doctor).json()
    assert len(h["patients"]) == 1 and h["patients"][0]["notes"][0]["text"] == "Started noradrenaline"
    assert h["prepared_by"] == "Doctor (doctor)"
    assert client.get("/api/handover", headers=token(client, "b")).json()["patients"] == []
