"""NEWS2 (Royal College of Physicians, 2017), SpO2 scale 1.

Consciousness (ACVPU) is not in the monitor feed, so it is scored as Alert (0).
A missing parameter contributes 0.
"""
from __future__ import annotations

import math


def _band(value: float | None, bands: list[tuple[float, int]], above: int) -> int:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return 0
    for upper, score in bands:
        if value <= upper:
            return score
    return above


def news2(
    resp_rate: float | None,
    spo2: float | None,
    fio2: float | None,
    sys_bp: float | None,
    heart_rate: float | None,
    temperature_c: float | None,
) -> int:
    score = 0
    score += _band(resp_rate, [(8, 3), (11, 1), (20, 0), (24, 2)], 3)
    score += _band(spo2, [(91, 3), (93, 2), (95, 1)], 0)
    on_oxygen = fio2 is not None and not math.isnan(fio2) and fio2 > 21
    score += 2 if on_oxygen else 0
    score += _band(sys_bp, [(90, 3), (100, 2), (110, 1), (219, 0)], 3)
    score += _band(heart_rate, [(40, 3), (50, 1), (90, 0), (110, 1), (130, 2)], 3)
    score += _band(temperature_c, [(35.0, 3), (36.0, 1), (38.0, 0), (39.0, 1)], 2)
    return score


def news2_band(score: int) -> str:
    if score >= 7:
        return "high"
    if score >= 5:
        return "medium"
    return "low"
