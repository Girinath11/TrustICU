from app.news2 import news2, news2_band


def test_normal_vitals_score_zero():
    assert news2(16, 98, 21, 120, 75, 37.0) == 0


def test_sick_patient_scores_high():
    # RR 26 (3) + SpO2 90 (3) + oxygen (2) + SBP 88 (3) + HR 135 (3) + temp 39.5 (2)
    assert news2(26, 90, 40, 88, 135, 39.5) == 16
    assert news2_band(16) == "high"


def test_missing_values_contribute_nothing():
    assert news2(None, None, None, None, None, None) == 0
    assert news2(float("nan"), 98, float("nan"), 120, 75, None) == 0
