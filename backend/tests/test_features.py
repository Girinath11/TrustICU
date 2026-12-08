from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from app.features import FEATURE_NAMES, build_features

ADMIT = datetime(2026, 1, 1, 0, 0)
AT = ADMIT + timedelta(hours=30)


def _vitals(freq_minutes: int) -> pd.DataFrame:
    ts = pd.date_range(ADMIT, AT, freq=f"{freq_minutes}min")
    hours = (ts - ts[0]).total_seconds() / 3600
    return pd.DataFrame({"ts": ts, "heart_rate": 80 + hours, "spo2": 97.0, "sys_bp": 120.0})


def _labs() -> pd.DataFrame:
    return pd.DataFrame({"ts": [ADMIT + timedelta(hours=20)], "name": ["lactate"], "value": [3.1]})


def test_feature_order_is_fixed():
    f = build_features(_vitals(60), _labs(), AT, ADMIT)
    assert list(f) == FEATURE_NAMES


def test_minute_and_hourly_data_give_similar_features():
    """Training uses hourly charting, live scoring gets minute readings."""
    hourly = build_features(_vitals(60), _labs(), AT, ADMIT)
    minute = build_features(_vitals(1), _labs(), AT, ADMIT)
    for k in ("heart_rate__mean", "heart_rate__slope", "heart_rate__last", "spo2__mean"):
        assert abs(hourly[k] - minute[k]) < 1.5, k
    assert abs(hourly["heart_rate__slope"] - 1.0) < 0.05


def test_only_past_data_is_used():
    v = _vitals(60)
    future = pd.DataFrame({"ts": [AT + timedelta(hours=1)], "heart_rate": [250.0]})
    f = build_features(pd.concat([v, future]), _labs(), AT, ADMIT)
    assert f["heart_rate__max"] < 200


def test_missing_vitals_and_labs_are_nan():
    f = build_features(_vitals(60), _labs(), AT, ADMIT)
    assert np.isnan(f["resp_rate__mean"]) and f["resp_rate__hours_observed"] == 0
    assert f["lab_lactate__last"] == 3.1 and abs(f["lab_lactate__hours_since"] - 10) < 1e-9
    assert np.isnan(f["lab_sodium__last"])
