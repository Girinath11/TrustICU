"""Is the model still behaving? Input drift against training, and accuracy on stays that have ended."""
from __future__ import annotations

from datetime import timedelta

import numpy as np
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from .. import monitoring as mon
from ..db import get_db
from ..features import feature_label
from ..models import Prediction, Stay, User
from ..risk import load_model
from ..security import current_user

router = APIRouter(prefix="/api", tags=["monitoring"])
BANDS = [(0, 0.02, "0% to 2%"), (0.02, 0.05, "2% to 5%"), (0.05, 0.1, "5% to 10%"), (0.1, 1.01, "10% or more")]


def _bins(edges: list[float], fmt) -> list[str]:
    lo = ["below " + fmt(edges[0])] if edges else []
    mid = [f"{fmt(a)} to {fmt(b)}" for a, b in zip(edges, edges[1:])]
    hi = [fmt(edges[-1]) + " or more"] if edges else []
    return [*lo, *mid, *hi, "missing"]


def _performance(db: Session, hospital_id: int, target: str) -> dict:
    """Every scored hour of a finished stay, labelled the way the model was trained: death within
    the next 24 h, or death later in the same hospital stay."""
    rows = (
        db.query(Prediction.risk, Prediction.ts, Stay.status, Stay.end_time, Stay.id, Stay.died_in_hospital)
        .join(Stay, Prediction.stay_id == Stay.id)
        .filter(Stay.hospital_id == hospital_id, Stay.status != "active", Prediction.risk.isnot(None))
        .all()
    )
    if not rows:
        return {"n_predictions": 0, "n_stays": 0, "n_deaths": 0}
    p = np.array([r.risk for r in rows])
    if target == "in_hospital":
        y = np.array([int(r.status == "deceased" or bool(r.died_in_hospital)) for r in rows])
    else:
        y = np.array([int(r.status == "deceased" and r.end_time is not None and r.end_time - r.ts <= timedelta(hours=24)) for r in rows])
    stays = {r.id: r.status for r in rows}
    bands = []
    for lo, hi, label in BANDS:
        m = (p >= lo) & (p < hi)
        if m.any():
            bands.append({"band": label, "n": int(m.sum()), "predicted": float(p[m].mean()), "observed": float(y[m].mean())})
    return {
        "n_predictions": int(len(p)),
        "n_stays": len(stays),
        "n_deaths": int(len({r.id for r in rows if r.status == "deceased" or r.died_in_hospital})),
        "n_positive": int(y.sum()),
        "auroc": mon.auroc(y, p),
        "brier": float(np.mean((p - y) ** 2)),
        "mean_predicted": float(p.mean()),
        "observed_rate": float(y.mean()),
        "calibration": bands,
    }


@router.get("/monitoring")
def monitoring(hours: int = 72, user: User = Depends(current_user), db: Session = Depends(get_db)):
    model = load_model()
    ref = (model.meta.get("reference") if model else None) or None
    if ref is None:
        return {"available": False}
    hours = min(max(hours, 6), 24 * 30)
    hid = user.hospital_id
    latest = db.query(func.max(Prediction.ts)).join(Stay, Prediction.stay_id == Stay.id).filter(Stay.hospital_id == hid).scalar()
    recent = []
    if latest is not None:
        recent = (
            db.query(Prediction)
            .join(Stay, Prediction.stay_id == Stay.id)
            .filter(Stay.hospital_id == hid, Prediction.ts > latest - timedelta(hours=hours), Prediction.risk.isnot(None))
            .all()
        )
    pct = lambda x: f"{x * 100:.1f}%"  # noqa: E731
    n_stays = len({p.stay_id for p in recent})

    risk_vals = [r.risk for r in recent]
    risk_psi = mon.psi(ref["risk"], risk_vals)
    drift = []
    for f in mon.DRIFT_FEATURES:
        r = ref["features"].get(f)
        if r is None:
            continue
        vals = [np.nan if (p.features or {}).get(f) is None else p.features[f] for p in recent if p.features is not None]
        v = np.asarray(vals, dtype=float)
        score = mon.psi(r, v)
        drift.append(
            {
                "feature": f,
                "label": feature_label(f),
                "psi": score,
                "status": mon.status(score, n_stays),
                "n": int(len(v)),
                "train_median": r["median"],
                "live_median": float(np.nanmedian(v)) if len(v) and not np.isnan(v).all() else None,
                "train_missing": r["shares"][-1],
                "live_missing": float(np.isnan(v).mean()) if len(v) else None,
            }
        )
    drift.sort(key=lambda d: -(d["psi"] or 0))

    # Average live risk per 6 h block, to spot a slow creep.
    trend = {}
    for p in recent:
        key = p.ts.replace(minute=0, second=0, microsecond=0) - timedelta(hours=p.ts.hour % 6)
        trend.setdefault(key, []).append(p.risk)
    ref_mean_risk = model.meta["results"][model.meta["selected"]].get("calibration")
    worst = max([risk_psi or 0, *[d["psi"] or 0 for d in drift]])
    return {
        "available": True,
        "model_version": model.version,
        "window_hours": hours,
        "monitor_time": latest,
        "n_recent": len(recent),
        "overall": mon.status(worst if recent else None, n_stays),
        "n_stays": n_stays,
        "min_stays": mon.MIN_STAYS,
        "thresholds": {"watch": mon.PSI_WATCH, "shift": mon.PSI_SHIFT},
        "risk": {
            "psi": risk_psi,
            "status": mon.status(risk_psi, n_stays),
            "bins": _bins(ref["risk"]["edges"], pct),
            "train": ref["risk"]["shares"],
            "live": mon._shares(ref["risk"]["edges"], np.asarray(risk_vals, dtype=float)) if risk_vals else None,
            "train_median": ref["risk"]["median"],
            "live_median": float(np.median(risk_vals)) if risk_vals else None,
        },
        "drift": drift,
        "risk_trend": [{"ts": k, "mean": float(np.mean(v)), "n": len(v)} for k, v in sorted(trend.items())],
        "training_prevalence": model.meta.get("prevalence"),
        "training_calibration": ref_mean_risk,
        "live_performance": _performance(db, hid, model.meta.get("target_key", "24h")),
        "target": model.meta.get("target"),
        "target_key": model.meta.get("target_key", "24h"),
        "overlap_warning": True,  # the simulator replays the training patients
    }
