"""Loads the trained models and scores one patient.

The model chosen by the benchmark (meta.json "selected") gives the risk. Each
model type has N_SEEDS members; the 10th to 90th percentile of the members'
calibrated risks is reported as the uncertainty range. Explanations come from
LightGBM TreeSHAP; the attention model also reports which hours it weighted.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import lru_cache

import lightgbm as lgb
import numpy as np

from .config import MODEL_DIR
from .features import FEATURE_NAMES, SEQ_HOURS, feature_label
from .sequence_model import NumpyGRUModel, prepare


@dataclass
class Score:
    risk: float
    low: float
    high: float
    drivers: list[dict]
    attention: list[float] | None = None
    members: dict[str, float] = field(default_factory=dict)


def _sigmoid(x):
    return 1 / (1 + np.exp(-x))


def _logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


@dataclass
class RiskModel:
    meta: dict
    lgbm: list[lgb.Booster]
    gru: list[NumpyGRUModel]
    attn: list[NumpyGRUModel]
    logreg: dict

    @property
    def version(self) -> str:
        return self.meta["version"]

    @property
    def selected(self) -> str:
        return self.meta["selected"]

    def _cal(self, kind: str, logits: np.ndarray) -> np.ndarray:
        c = self.meta["calibration"][kind]
        return _sigmoid(c["a"] * logits + c["b"])

    def score(self, features: dict[str, float], seq: np.ndarray, static: np.ndarray) -> Score:
        x_tab = np.array([[features[f] for f in FEATURE_NAMES]], dtype=float)
        xs, ss = prepare(seq[None], static[None], self.meta["norm"])
        per_kind: dict[str, np.ndarray] = {}
        attention = None
        per_kind["lgbm"] = np.array([self._cal("lgbm", _logit(b.predict(x_tab))[0]) for b in self.lgbm])
        for kind, members in (("gru", self.gru), ("attn", self.attn)):
            vals = []
            for m in members:
                lg, alpha = m.forward(xs, ss)
                vals.append(self._cal(kind, lg[0]))
                if alpha is not None:
                    attention = alpha[0] if attention is None else attention + alpha[0]
            per_kind[kind] = np.array(vals)
        lr = self.logreg
        z = (np.concatenate([np.where(np.isnan(x_tab), lr["median"], x_tab), np.isnan(x_tab)], axis=1) - lr["mean"]) / lr["std"]
        per_kind["logreg"] = np.array([self._cal("logreg", float(np.ravel(z @ lr["coef"] + lr["intercept"])[0]))])

        if self.selected == "ensemble":
            members = self.meta["ensemble_members"]
            # Pair seed i of each member type into one ensemble draw.
            draws = np.mean([per_kind[k] for k in members], axis=0)
        else:
            draws = per_kind[self.selected]
        risk = float(draws.mean())
        low, high = (float(np.percentile(draws, 10)), float(np.percentile(draws, 90))) if len(draws) > 1 else (risk, risk)

        contrib = self.lgbm[0].predict(x_tab, pred_contrib=True)[0][:-1]
        drivers = []
        for i in np.argsort(-contrib)[:3]:
            if contrib[i] <= 0:
                break
            name, val = FEATURE_NAMES[i], features[FEATURE_NAMES[i]]
            drivers.append(
                {"feature": name, "label": feature_label(name), "value": None if math.isnan(val) else round(val, 2), "impact": round(float(contrib[i]), 3)}
            )
        if attention is not None:
            attention = (attention / len(self.attn)).round(4).tolist()
        return Score(
            risk=risk,
            low=low,
            high=high,
            drivers=drivers,
            attention=attention,
            members={k: round(float(v.mean()), 4) for k, v in per_kind.items()},
        )


@lru_cache(maxsize=1)
def load_model() -> RiskModel | None:
    meta_path = MODEL_DIR / "meta.json"
    if not meta_path.exists() or not (MODEL_DIR / "lgbm_0.txt").exists():
        return None
    meta = json.loads(meta_path.read_text())
    if meta["feature_names"] != FEATURE_NAMES or len(meta["norm"]["seq_mean"]) == 0:
        raise RuntimeError("Model was trained on a different feature set; retrain with `python -m ml.train`.")
    n = meta["n_seeds"]
    lgbm = [lgb.Booster(model_file=str(MODEL_DIR / f"lgbm_{i}.txt")) for i in range(n)]
    gru = [NumpyGRUModel(dict(np.load(MODEL_DIR / f"gru_{i}.npz")), attention=False) for i in range(n)]
    attn = [NumpyGRUModel(dict(np.load(MODEL_DIR / f"attn_{i}.npz")), attention=True) for i in range(n)]
    logreg = dict(np.load(MODEL_DIR / "logreg.npz"))
    return RiskModel(meta, lgbm, gru, attn, logreg)
