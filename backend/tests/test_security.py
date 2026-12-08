from sqlalchemy import text

from app import crypto
from app.db import SessionLocal, engine
from app.models import Patient

from .test_api import admit, client, token  # noqa: F401


def test_patient_identifiers_are_encrypted_per_hospital(client):
    admit(client, "a")
    admit(client, "b")
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT hospital_id, mrn, display_name FROM patients")).all()
    assert rows and all(r.mrn.startswith("enc1:") and "TI-1" not in r.mrn for r in rows)
    # Same MRN in two hospitals gives different ciphertext, and one hospital's row will not open with the other's key.
    a, b = sorted(rows)
    assert a.mrn != b.mrn
    try:
        crypto.decrypt(a.mrn, b.hospital_id, "patients.mrn")
        raise AssertionError("decrypted with the wrong hospital's key")
    except Exception as e:
        assert not isinstance(e, AssertionError)
    with SessionLocal() as db:
        assert {p.mrn for p in db.query(Patient)} == {"TI-1"}
    # Staff still see the real identifiers.
    ward = client.get("/api/ward", headers=token(client, "a")).json()
    assert any(b["stay"] and b["stay"]["patient"]["mrn"] == "TI-1" for b in ward["beds"])


def test_lockout_after_repeated_failures(client):
    for _ in range(5):
        assert client.post("/api/auth/login", data={"username": "nurse@a.test", "password": "wrong"}).status_code == 401
    # Even the right password is refused while locked.
    assert client.post("/api/auth/login", data={"username": "nurse@a.test", "password": "pw"}).status_code == 423
    admin = token(client, "a")
    nurse_id = next(s["id"] for s in client.get("/api/staff", headers=admin).json() if s["role"] == "nurse")
    assert client.post(f"/api/security/users/{nurse_id}/unlock", headers=admin).status_code == 200
    assert client.post("/api/auth/login", data={"username": "nurse@a.test", "password": "pw"}).status_code == 200
    actions = [e["action"] for e in client.get("/api/audit", headers=admin).json()]
    assert "account_locked" in actions and "login_failed" in actions and "unlock_user" in actions


def test_password_policy(client):
    admin = token(client, "a")
    weak = client.post("/api/staff", json={"name": "X Y", "email": "x@a.test", "role": "nurse", "password": "password1"}, headers=admin)
    assert weak.status_code == 422
    r = client.post("/api/auth/password", json={"current_password": "pw", "new_password": "short"}, headers=admin)
    assert r.status_code == 422
    r = client.post("/api/auth/password", json={"current_password": "pw", "new_password": "Ward-rounds-2026"}, headers=admin)
    assert r.status_code == 200
    assert client.post("/api/auth/login", data={"username": "admin@a.test", "password": "Ward-rounds-2026"}).status_code == 200


def test_two_factor_sign_in(client):
    admin = token(client, "a")
    setup = client.post("/api/security/2fa/setup", headers=admin).json()
    assert setup["uri"].startswith("otpauth://totp/")
    assert client.post("/api/security/2fa/enable", json={"code": "000000"}, headers=admin).status_code == 400
    # Use the code for the next time step so it is not the one used to enable.
    code = crypto._hotp(setup["secret"], crypto.totp_step())
    assert client.post("/api/security/2fa/enable", json={"code": code}, headers=admin).status_code == 200
    first = client.post("/api/auth/login", data={"username": "admin@a.test", "password": "pw"}).json()
    assert first["mfa_required"] and "access_token" not in first
    # The same code cannot be replayed.
    assert client.post("/api/auth/login/mfa", json={"mfa_token": first["mfa_token"], "code": code}).status_code == 401
    nxt = crypto._hotp(setup["secret"], crypto.totp_step() + 1)
    r = client.post("/api/auth/login/mfa", json={"mfa_token": first["mfa_token"], "code": nxt})
    assert r.status_code == 200 and r.json()["access_token"]


def test_require_admin_2fa_blocks_admin_actions(client):
    admin = token(client, "a")
    # Cannot require it before having it yourself.
    assert client.put("/api/security/policy", json={"require_admin_2fa": True, "idle_timeout_minutes": 15}, headers=admin).status_code == 409
    setup = client.post("/api/security/2fa/setup", headers=admin).json()
    client.post("/api/security/2fa/enable", json={"code": crypto.totp_now(setup["secret"])}, headers=admin)
    assert client.put("/api/security/policy", json={"require_admin_2fa": True, "idle_timeout_minutes": 15}, headers=admin).status_code == 200
    with SessionLocal() as db:
        from app.models import User
        from app.security import create_token

        other = User(email="admin2@a.test", name="Admin Two", role="admin", password_hash="x", hospital_id=1)
        db.add(other)
        db.commit()
        tok = {"Authorization": f"Bearer {create_token(other)}"}
    assert client.get("/api/staff", headers=tok).status_code == 403
    assert client.get("/api/security/overview", headers=tok).status_code == 200


def test_support_access_is_time_limited_read_only_and_revocable(client):
    admin = token(client, "a")
    g = client.post("/api/security/support-grants", json={"minutes": 30, "reason": "Check alert settings"}, headers=admin).json()
    r = client.post("/api/auth/support-login", json={"code": g["code"]})
    assert r.status_code == 200 and r.json()["user"]["role"] == "support"
    sup = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/ward", headers=sup).json()["hospital"]["name"] == "Hospital A"
    assert client.put("/api/settings", json={"risk_alert_threshold": 0.2}, headers=sup).status_code == 403
    assert client.get("/api/staff", headers=sup).status_code == 403
    assert client.post(f"/api/security/support-grants/{g['id']}/revoke", headers=admin).status_code == 200
    assert client.get("/api/ward", headers=sup).status_code == 401
    assert client.post("/api/auth/support-login", json={"code": g["code"]}).status_code == 401
    # Another hospital's admin cannot see or revoke it, and support cannot sign in with a password.
    assert client.post(f"/api/security/support-grants/{g['id']}/revoke", headers=token(client, "b")).status_code == 404
    assert client.post("/api/auth/login", data={"username": "support@a.trusticu-support", "password": "x"}).status_code == 401


def test_audit_seal_detects_tampering(client):
    admin = token(client, "a")
    client.get("/api/ward", headers=admin)
    v = client.get("/api/security/audit/verify", headers=admin).json()
    assert v["checked"] > 0 and v["altered"] == 0
    with engine.begin() as conn:
        conn.execute(text("UPDATE audit_log SET detail = 'nothing to see' WHERE id = (SELECT MIN(id) FROM audit_log WHERE hospital_id = 1)"))
    v = client.get("/api/security/audit/verify", headers=admin).json()
    assert v["altered"] == 1
    csv = client.get("/api/security/audit/export", headers=admin)
    assert csv.status_code == 200 and "seal_ok" in csv.text and ",NO" in csv.text


def test_security_headers(client):
    r = client.get("/api/health")
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["Cache-Control"] == "no-store"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
