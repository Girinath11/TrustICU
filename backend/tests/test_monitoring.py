from datetime import timedelta

import numpy as np
import pytest
from sklearn.metrics import roc_auc_score

from app import monitoring as mon

from .test_api import T0, admit, client, send, token  # noqa: F401


def test_psi_is_zero_for_same_distribution_and_large_for_a_shift():
    rng = np.random.default_rng(0)
    train = rng.normal(80, 10, 5000)
    ref = mon.reference(train)
    assert mon.psi(ref, rng.normal(80, 10, 2000)) < mon.PSI_WATCH
    assert mon.psi(ref, rng.normal(100, 10, 2000)) > mon.PSI_SHIFT
    assert mon.status(mon.psi(ref, rng.normal(100, 10, 2000))) == "shift"


def test_psi_notices_missing_values():
    ref = mon.reference(np.r_[np.arange(100.0), [np.nan] * 5])
    assert mon.psi(ref, np.r_[np.arange(50.0), [np.nan] * 50]) > mon.PSI_SHIFT


def test_auroc_matches_sklearn_with_ties():
    rng = np.random.default_rng(1)
    y = rng.integers(0, 2, 300)
    p = np.round(rng.random(300) + y * 0.3, 1)
    assert mon.auroc(y, p) == pytest.approx(roc_auc_score(y, p))
    assert mon.auroc(np.zeros(5), np.arange(5.0)) is None


def test_monitoring_scores_finished_stays(client):
    stay = admit(client, "a")
    for i in range(0, 300, 61):
        send(client, "a", i, heart_rate=120, spo2=90, resp_rate=26, sys_bp=95, dia_bp=50)
    r = client.post(
        "/api/device/end-stay",
        json={"bed": "ICU-01", "ts": (T0 + timedelta(hours=6)).isoformat(), "status": "deceased"},
        headers={"X-Device-Key": "key-a"},
    )
    assert r.status_code == 200, r.text
    m = client.get("/api/monitoring", headers=token(client, "a")).json()
    if not m["available"]:
        pytest.skip("no trained model with reference data")
    assert m["n_recent"] >= 1 and len(m["drift"]) == len(mon.DRIFT_FEATURES)
    perf = m["live_performance"]
    assert perf["n_stays"] == 1 and perf["n_deaths"] == 1 and perf["n_positive"] == perf["n_predictions"]
    assert client.get("/api/monitoring", headers=token(client, "b")).json()["live_performance"]["n_stays"] == 0
    assert client.get(f"/api/stays/{stay}", headers=token(client, "a")).status_code == 200


def test_drift_status_needs_enough_patients():
    assert mon.status(0.9, n_stays=5) == "few patients"
    assert mon.status(0.9, n_stays=50) == "shift"
    assert mon.status(None, n_stays=50) == "no data"
