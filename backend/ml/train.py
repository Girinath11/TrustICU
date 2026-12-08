"""Train and benchmark the mortality models.

    python -m ml.train                 # uses DATA_DIR (PhysioNet 2012 if converted, else the MIMIC demo)
    python -m ml.train --cache         # reuse the built windows between runs

Windows: every few hours of each ICU stay (--stride), starting 4 hours after admission.
Label, set by the dataset's dataset.json:
    24h          1 if the patient dies in hospital within the next 24 hours (MIMIC, exact times)
    in_hospital  1 if the patient dies later in this hospital stay (PhysioNet 2012, which
                 records survival only in whole days)

Models compared with the same 5-fold cross-validation, grouped by patient so
no patient is in both the training and the evaluation folds:
    logreg     logistic regression on the window features
    lgbm       LightGBM on the window features
    gru        GRU over 24 hourly vital-sign steps plus labs
    attn       GRU with temporal attention (learns which hours matter)
    ensemble   average of lgbm, gru and attn
    news2      NEWS2 early warning score (baseline, no training)

Every model is Platt-calibrated on its out-of-fold predictions. The model with
the best cross-validated AUPRC is used for live scoring. Final models are
trained on all windows with 5 random seeds each; the spread across seeds is the
uncertainty range shown on the dashboard.
"""
from __future__ import annotations

import argparse
import multiprocessing
import os
import json
import math
import pickle
import shutil
import time
from datetime import datetime, timedelta, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, precision_recall_curve, roc_auc_score, roc_curve
from sklearn.model_selection import StratifiedGroupKFold

from app import mimic, monitoring
from app.config import MODEL_DIR, RUNTIME_DIR
from app.features import FEATURE_NAMES, STATIC_NAMES, VITALS, build_features, build_sequence, feature_label, static_vector
from app.news2 import news2
from app.sequence_model import prepare
from ml import deep

STRIDE = timedelta(hours=2)  # overridden by --stride
FIRST_WINDOW = timedelta(hours=4)
HORIZON = timedelta(hours=24)
SEED = 42
N_SEEDS = 5
EPOCHS = deep.EPOCHS  # overridden by --epochs
ENSEMBLE = ["lgbm", "gru", "attn"]
MODEL_LABELS = {
    "logreg": "Logistic regression",
    "lgbm": "LightGBM (gradient boosting)",
    "gru": "GRU (recurrent neural network)",
    "attn": "GRU + temporal attention",
    "ensemble": "Ensemble (LightGBM + GRU + attention)",
    "news2": "NEWS2 baseline",
}

LGBM_PARAMS = {
    "objective": "binary",
    "learning_rate": 0.05,
    "num_leaves": 8,
    "min_data_in_leaf": 20,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "verbose": -1,
}
LGBM_ROUNDS = 200
# Larger datasets support bigger trees.
LGBM_LARGE = {"num_leaves": 31, "min_data_in_leaf": 50, "learning_rate": 0.05}
LGBM_LARGE_ROUNDS = 400
LARGE_N = 50_000
TARGETS = {
    "24h": "In-hospital death within the next 24 hours",
    "in_hospital": "In-hospital death during this hospital stay",
}


# --------------------------------------------------------------------------- data
MIN_AUROC = 0.6


_DATA: dict = {}


def _stay_windows(st) -> tuple[list[dict], list[np.ndarray], list[np.ndarray]]:
    v = _DATA["vitals"].get(st.stay_id)
    if v is None or len(v) < 4:
        return [], [], []
    lab = _DATA["labs"].get(st.hadm_id, _DATA["no_labs"])
    in_hospital = _DATA["target"] == "in_hospital"
    end = st.outtime
    if pd.notna(st.deathtime):
        end = min(end, st.deathtime)
    rows, seqs, statics = [], [], []
    t = st.intime + FIRST_WINDOW
    while t < end:
        feats = build_features(v, lab, t, st.intime)
        if in_hospital:
            label = int(st.hospital_expire_flag == 1)
        else:
            label = int(pd.notna(st.deathtime) and t < st.deathtime <= t + HORIZON)
        past = v[v["ts"] <= t]
        last = past.ffill().iloc[-1] if len(past) else None
        n2 = (
            news2(last.resp_rate, last.spo2, last.fio2, last.sys_bp, last.heart_rate, last.temperature_c)
            if last is not None
            else 0
        )
        rows.append({"subject_id": st.subject_id, "stay_id": st.stay_id, "t": t, "label": label, "news2": n2, **feats})
        seqs.append(build_sequence(v, t))
        statics.append(static_vector(feats))
        t += STRIDE
    return rows, seqs, statics


def _chunk(idx: list[int]) -> tuple[list, list, list]:
    out = ([], [], [])
    for i in idx:
        for acc, part in zip(out, _stay_windows(_DATA["stays"][i])):
            acc.extend(part)
    return out


def build_windows(workers: int = os.cpu_count() or 1) -> tuple[pd.DataFrame, np.ndarray, np.ndarray]:
    stays = list(mimic.stays().itertuples())
    labs = mimic.labs_long()
    _DATA.update(
        stays=stays,
        target=mimic.dataset_info()["target"],
        vitals={k: g for k, g in mimic.vitals_wide().groupby("stay_id")},
        labs={k: g for k, g in labs.groupby("hadm_id")},
        no_labs=labs.iloc[:0],
    )
    chunks = [list(range(i, len(stays), workers * 8)) for i in range(workers * 8)]
    if workers > 1:
        # fork shares the loaded data with the workers instead of copying it
        with multiprocessing.get_context("fork").Pool(workers) as pool:
            parts = pool.map(_chunk, chunks)
    else:
        parts = [_chunk(c) for c in chunks]
    rows = [r for p in parts for r in p[0]]
    seqs = [x for p in parts for x in p[1]]
    statics = [x for p in parts for x in p[2]]
    return pd.DataFrame(rows), np.stack(seqs), np.stack(statics)


def norm_stats(seq: np.ndarray, static: np.ndarray) -> dict:
    flat = seq.reshape(-1, seq.shape[2])
    s_std = np.nanstd(static, axis=0)
    v_std = np.nanstd(flat, axis=0)
    return {
        "seq_mean": np.nan_to_num(np.nanmean(flat, axis=0)).tolist(),
        "seq_std": np.where(np.nan_to_num(v_std) > 0, v_std, 1.0).tolist(),
        "static_mean": np.nan_to_num(np.nanmean(static, axis=0)).tolist(),
        "static_std": np.where(np.nan_to_num(s_std) > 0, s_std, 1.0).tolist(),
    }


# --------------------------------------------------------------------------- models
def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def sigmoid(x):
    return 1 / (1 + np.exp(-x))


def fit_logreg(X: np.ndarray, y: np.ndarray) -> dict:
    """Median-imputed, standardised logistic regression with missing flags, stored as plain arrays."""
    med = np.nanmedian(X, axis=0)
    med = np.where(np.isnan(med), 0.0, med)
    Z = _logreg_design(X, {"median": med, "mean": None, "std": None})
    mean, std = Z.mean(axis=0), Z.std(axis=0)
    std = np.where(std > 0, std, 1.0)
    clf = LogisticRegression(C=0.05, max_iter=2000).fit((Z - mean) / std, y)
    return {"median": med, "mean": mean, "std": std, "coef": clf.coef_[0], "intercept": clf.intercept_[0]}


def _logreg_design(X, p):
    miss = np.isnan(X).astype(float)
    return np.concatenate([np.where(np.isnan(X), p["median"], X), miss], axis=1)


def logreg_logits(p: dict, X: np.ndarray) -> np.ndarray:
    Z = (_logreg_design(X, p) - p["mean"]) / p["std"]
    return Z @ p["coef"] + p["intercept"]


def fit_lgbm(X, y, seed):
    large = len(y) >= LARGE_N
    params = {**LGBM_PARAMS, **(LGBM_LARGE if large else {}), "seed": seed}
    return lgb.train(params, lgb.Dataset(X, y, feature_name=FEATURE_NAMES), LGBM_LARGE_ROUNDS if large else LGBM_ROUNDS)


def train_and_predict(kind: str, tr, te, X, xs, ss, y) -> np.ndarray:
    """Logits on the test indices from a model trained on the train indices."""
    if kind == "logreg":
        return logreg_logits(fit_logreg(X[tr], y[tr]), X[te])
    if kind == "lgbm":
        return logit(fit_lgbm(X[tr], y[tr], SEED).predict(X[te]))
    model = deep.fit(xs[tr], ss[tr], y[tr], attention=(kind == "attn"), seed=SEED, epochs=EPOCHS)
    return deep.predict_logits(model, xs[te], ss[te])


# --------------------------------------------------------------------------- evaluation
def bootstrap_ci(y, p, groups, metric, n=500):
    rng = np.random.default_rng(SEED)
    uniq = np.unique(groups)
    by = {g: np.flatnonzero(groups == g) for g in uniq}
    vals = []
    for _ in range(n):
        idx = np.concatenate([by[g] for g in rng.choice(uniq, size=len(uniq), replace=True)])
        if y[idx].min() != y[idx].max():
            vals.append(metric(y[idx], p[idx]))
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


def evaluate(y, p, groups, calibrated: bool) -> dict:
    out = {
        "auroc": float(roc_auc_score(y, p)),
        "auroc_ci95": bootstrap_ci(y, p, groups, roc_auc_score),
        "auprc": float(average_precision_score(y, p)),
        "auprc_ci95": bootstrap_ci(y, p, groups, average_precision_score),
    }
    fpr, tpr, _ = roc_curve(y, p)
    prec, rec, _ = precision_recall_curve(y, p)
    out["roc"] = _thin(fpr, tpr)
    out["pr"] = _thin(rec[::-1], prec[::-1])
    if calibrated:
        out["brier"] = float(brier_score_loss(y, p))
        bins = [0, 0.02, 0.05, 0.1, 0.2, 0.4, 1.0]
        names = [f"{lo:.0%} to {hi:.0%}" for lo, hi in zip(bins[:-1], bins[1:])]
        band = pd.cut(p, bins, labels=names, include_lowest=True)
        cal = (
            pd.DataFrame({"band": band.astype(str), "p": p, "y": y})
            .groupby("band", observed=True, sort=False)
            .agg(predicted=("p", "mean"), observed=("y", "mean"), n=("y", "size"))
            .reset_index()
        )
        cal["order"] = cal["band"].map({n: i for i, n in enumerate(names)})
        out["calibration"] = cal.sort_values("order").drop(columns="order").to_dict(orient="records")
        # Sensitivity and alert burden at a few thresholds.
        out["thresholds"] = [
            {
                "threshold": t,
                "flagged_share": float((p >= t).mean()),
                "sensitivity": float(((p >= t) & (y == 1)).sum() / max(1, y.sum())),
                "ppv": float(((p >= t) & (y == 1)).sum() / max(1, (p >= t).sum())),
            }
            for t in alert_thresholds(p)
        ]
    return out


def alert_thresholds(p: np.ndarray) -> list[float]:
    """Round risk levels that would flag about 30%, 20%, 10% and 5% of scored hours."""
    out = []
    for share in (0.3, 0.2, 0.1, 0.05):
        q = float(np.quantile(p, 1 - share))
        step = 0.01 if q < 0.1 else 0.05
        t = max(step, round(q / step) * step)
        if t not in out:
            out.append(round(t, 2))
    return out


def _thin(x, y, n=60):
    """Keep about n points of a curve for the dashboard."""
    idx = np.unique(np.linspace(0, len(x) - 1, min(n, len(x))).astype(int))
    return [[round(float(x[i]), 4), round(float(y[i]), 4)] for i in idx]


def platt(raw_logits, y) -> tuple[float, float]:
    m = LogisticRegression(C=1e6, max_iter=1000).fit(raw_logits.reshape(-1, 1), y)
    return float(m.coef_[0][0]), float(m.intercept_[0])


# --------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", action="store_true", help="reuse built windows from data/runtime")
    ap.add_argument("--stride", type=float, default=None, help="hours between windows (default 2, or 4 for big datasets)")
    ap.add_argument("--epochs", type=int, default=None, help="GRU training epochs (default 20, or 8 for big datasets)")
    args = ap.parse_args()
    global STRIDE, EPOCHS
    big = len(mimic.stays()) > 2000
    STRIDE = timedelta(hours=args.stride or (4 if big else 2))
    EPOCHS = args.epochs or (8 if big else deep.EPOCHS)
    info = mimic.dataset_info()
    t0 = time.time()

    cache = RUNTIME_DIR / f"windows-{mimic.DATA_DIR.name}-{STRIDE.total_seconds() / 3600:g}h.pkl"
    if args.cache and cache.exists():
        df, seq, static = pickle.loads(cache.read_bytes())
    else:
        print("Building windows from", mimic.DATA_DIR)
        df, seq, static = build_windows()
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(pickle.dumps((df, seq, static)))
    X = df[FEATURE_NAMES].to_numpy(dtype=float)
    y = df["label"].to_numpy()
    groups = df["subject_id"].to_numpy()
    patient_pos = df.groupby("subject_id")["label"].transform("max").to_numpy()
    print(f"{len(df)} windows, {df.stay_id.nunique()} stays, {df.subject_id.nunique()} patients, {y.sum()} positive")

    kinds = ["logreg", "lgbm", "gru", "attn"]
    oof = {k: np.zeros(len(df)) for k in kinds}
    cv = StratifiedGroupKFold(n_splits=5, shuffle=True, random_state=SEED)
    for fold, (tr, te) in enumerate(cv.split(X, patient_pos, groups)):
        norm = norm_stats(seq[tr], static[tr])  # normalisation from the training fold only
        xs, ss = prepare(seq, static, norm)
        for k in kinds:
            oof[k][te] = train_and_predict(k, tr, te, X, xs, ss, y)
        print(f"fold {fold}: {y[te].sum()} positives in {len(te)} windows ({time.time() - t0:.0f}s)")

    calib = {k: platt(oof[k], y) for k in kinds}
    probs = {k: sigmoid(calib[k][0] * oof[k] + calib[k][1]) for k in kinds}
    probs["ensemble"] = np.mean([probs[k] for k in ENSEMBLE], axis=0)
    results = {k: evaluate(y, probs[k], groups, calibrated=True) for k in probs}
    results["news2"] = evaluate(y, df["news2"].to_numpy(dtype=float), groups, calibrated=False)
    for k, r in results.items():
        print(f"  {k:9s} AUROC {r['auroc']:.3f} {r['auroc_ci95']}  AUPRC {r['auprc']:.3f}")
    # Best AUPRC among models that also rank patients clearly better than chance; with few deaths
    # a near-chance model can top AUPRC by luck alone.
    usable = [k for k in probs if results[k]["auroc"] >= MIN_AUROC] or ["ensemble"]
    selected = max(usable, key=lambda k: results[k]["auprc"])
    print("selected for live scoring:", selected)

    # Final models on all windows, N_SEEDS each.
    norm = norm_stats(seq, static)
    xs, ss = prepare(seq, static, norm)
    if MODEL_DIR.exists():
        shutil.rmtree(MODEL_DIR)
    MODEL_DIR.mkdir(parents=True)
    lr = fit_logreg(X, y)
    np.savez(MODEL_DIR / "logreg.npz", **lr)
    lgbm_final = None
    for i in range(N_SEEDS):
        booster = fit_lgbm(X, y, SEED + i)
        booster.save_model(str(MODEL_DIR / f"lgbm_{i}.txt"))
        lgbm_final = lgbm_final or booster
        for kind in ("gru", "attn"):
            m = deep.fit(xs, ss, y, attention=(kind == "attn"), seed=SEED + i, epochs=EPOCHS)
            np.savez(MODEL_DIR / f"{kind}_{i}.npz", **deep.export(m))
        print(f"final seed {i} done ({time.time() - t0:.0f}s)")

    gain = lgbm_final.feature_importance("gain")
    top = sorted(zip(FEATURE_NAMES, gain), key=lambda kv: -kv[1])[:10]
    version = datetime.now(timezone.utc).strftime("trusticu-%Y%m%d-%H%M")
    meta = {
        "version": version,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "dataset": info["name"],
        "dataset_url": info.get("url"),
        "target": TARGETS[info["target"]],
        "target_key": info["target"],
        "selected": selected,
        "model_labels": MODEL_LABELS,
        "ensemble_members": ENSEMBLE,
        "n_seeds": N_SEEDS,
        "feature_names": FEATURE_NAMES,
        "static_names": STATIC_NAMES,
        "sequence_vitals": VITALS,
        "norm": norm,
        "calibration": {k: {"a": a, "b": b} for k, (a, b) in calib.items()},
        "n_windows": int(len(df)),
        "n_stays": int(df.stay_id.nunique()),
        "n_patients": int(df.subject_id.nunique()),
        "n_positive_windows": int(y.sum()),
        "n_positive_patients": int(df.groupby("subject_id")["label"].max().sum()),
        "prevalence": float(y.mean()),
        "window_stride_hours": STRIDE.total_seconds() / 3600,
        "results": results,
        # training distributions of the live model's risk and the watched inputs, for drift monitoring
        "reference": {
            "risk": monitoring.reference(probs[selected]),
            "features": {f: monitoring.reference(df[f].to_numpy(dtype=float)) for f in monitoring.DRIFT_FEATURES},
        },
        "top_features": [{"feature": f, "label": feature_label(f), "gain": float(g)} for f, g in top],
        "training_seconds": round(time.time() - t0),
        "warning": (
            "Trained on the small open demo set (about 100 patients). Scores demonstrate the pipeline and are not for clinical use."
            if info.get("demo")
            else f"Research model trained on {info['name']}. Not validated for clinical use."
        ),
    }
    (MODEL_DIR / "meta.json").write_text(json.dumps(meta, indent=1, default=lambda o: None if isinstance(o, float) and math.isnan(o) else o))
    print(f"Saved {version} to {MODEL_DIR} in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    main()
