"""Model monitoring: input drift against the training data and live performance on finished stays.

Drift uses the population stability index (PSI) over the training deciles of each input. A common
rule of thumb: below 0.1 is stable, 0.1 to 0.25 is worth watching, above 0.25 is a real shift.
"""
from __future__ import annotations

import math

import numpy as np

# A small, readable set of inputs to watch; each is stored with every live prediction.
DRIFT_FEATURES = [
    "heart_rate__mean",
    "spo2__mean",
    "resp_rate__mean",
    "sys_bp__mean",
    "temperature_c__mean",
    "lab_lactate__last",
    "lab_creatinine__last",
    "hours_since_admit",
]
PSI_WATCH, PSI_SHIFT = 0.1, 0.25
# PSI compares populations; over a handful of patients it mostly measures who is in the beds.
MIN_STAYS = 20
EPS = 1e-4


def reference(values) -> dict:
    """Decile edges and the share of each bin (plus missing) in the training data."""
    v = np.asarray(values, dtype=float)
    present = v[~np.isnan(v)]
    edges = np.unique(np.quantile(present, np.linspace(0.1, 0.9, 9))).tolist() if len(present) else []
    return {
        "edges": edges,
        "shares": _shares(edges, v),
        "median": float(np.median(present)) if len(present) else None,
        "n": int(len(v)),
    }


def _shares(edges: list[float], v: np.ndarray) -> list[float]:
    """Share of values in each bin defined by edges, with a final bin for missing values."""
    if len(v) == 0:
        return [0.0] * (len(edges) + 2)
    present = v[~np.isnan(v)]
    counts = np.bincount(np.searchsorted(edges, present, side="right"), minlength=len(edges) + 1).astype(float)
    return [*(counts / len(v)).tolist(), float(np.isnan(v).mean())]


def psi(ref: dict, values) -> float | None:
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return None
    r = np.maximum(np.asarray(ref["shares"]), EPS)
    live = np.maximum(np.asarray(_shares(ref["edges"], v)), EPS)
    return float(np.sum((live - r) * np.log(live / r)))


def status(p: float | None, n_stays: int | None = None) -> str:
    if p is None:
        return "no data"
    if n_stays is not None and n_stays < MIN_STAYS:
        return "few patients"
    return "stable" if p < PSI_WATCH else "watch" if p < PSI_SHIFT else "shift"


def auroc(y: np.ndarray, p: np.ndarray) -> float | None:
    """Rank-based AUROC (Mann-Whitney), None unless both outcomes are present."""
    pos, neg = p[y == 1], p[y == 0]
    if len(pos) == 0 or len(neg) == 0:
        return None
    order = np.argsort(np.concatenate([pos, neg]), kind="mergesort")
    ranks = np.empty(len(order))
    allv = np.concatenate([pos, neg])[order]
    # average ranks for ties
    i = 0
    while i < len(allv):
        j = i
        while j + 1 < len(allv) and allv[j + 1] == allv[i]:
            j += 1
        ranks[order[i : j + 1]] = (i + j) / 2 + 1
        i = j + 1
    r_pos = ranks[: len(pos)].sum()
    return float((r_pos - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def clean(x):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else x
