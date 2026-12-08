"""Numpy inference for the GRU and attention-GRU models.

Training uses PyTorch (ml/deep.py); serving only needs the exported weights,
so the API does not depend on PyTorch.
"""
from __future__ import annotations

import numpy as np


def _sigmoid(x):
    return 1 / (1 + np.exp(-x))


def prepare(seq: np.ndarray, static: np.ndarray, norm: dict) -> tuple[np.ndarray, np.ndarray]:
    """Normalise, forward-fill within the window, and add observed masks.

    seq: (B, T, V) with NaN for missing; static: (B, S) with NaN for missing.
    Returns x: (B, T, 2V) and s: (B, 2S).
    """
    mean, std = np.asarray(norm["seq_mean"]), np.asarray(norm["seq_std"])
    z = (seq - mean) / std
    mask = ~np.isnan(z)
    filled = z.copy()
    for t in range(1, filled.shape[1]):
        gap = np.isnan(filled[:, t])
        filled[:, t][gap] = filled[:, t - 1][gap]
    filled = np.nan_to_num(filled, nan=0.0)
    x = np.concatenate([filled, mask.astype(float)], axis=2)

    smean, sstd = np.asarray(norm["static_mean"]), np.asarray(norm["static_std"])
    sz = (static - smean) / sstd
    smask = ~np.isnan(sz)
    s = np.concatenate([np.nan_to_num(sz, nan=0.0), smask.astype(float)], axis=1)
    return x.astype(np.float32), s.astype(np.float32)


class NumpyGRUModel:
    """Mirror of ml.deep.SequenceNet: GRU -> (optional attention pooling) -> MLP head."""

    def __init__(self, weights: dict[str, np.ndarray], attention: bool):
        self.w = weights
        self.attention = attention
        self.hidden = weights["gru.weight_hh_l0"].shape[1]

    def _gru(self, x: np.ndarray) -> np.ndarray:
        w, H = self.w, self.hidden
        Wi, Wh = w["gru.weight_ih_l0"], w["gru.weight_hh_l0"]
        bi, bh = w["gru.bias_ih_l0"], w["gru.bias_hh_l0"]
        B, T, _ = x.shape
        h = np.zeros((B, H), dtype=np.float32)
        outs = np.zeros((B, T, H), dtype=np.float32)
        for t in range(T):
            gi = x[:, t] @ Wi.T + bi
            gh = h @ Wh.T + bh
            r = _sigmoid(gi[:, :H] + gh[:, :H])
            z = _sigmoid(gi[:, H : 2 * H] + gh[:, H : 2 * H])
            n = np.tanh(gi[:, 2 * H :] + r * gh[:, 2 * H :])
            h = (1 - z) * n + z * h
            outs[:, t] = h
        return outs

    def forward(self, x: np.ndarray, s: np.ndarray) -> tuple[np.ndarray, np.ndarray | None]:
        """Logits (B,) and attention weights (B, T) when the model has attention."""
        w = self.w
        outs = self._gru(x)
        last = outs[:, -1]
        alpha = None
        if self.attention:
            e = np.tanh(outs @ w["attn.0.weight"].T + w["attn.0.bias"]) @ w["attn.2.weight"].T + w["attn.2.bias"]
            e = e[..., 0]
            e = e - e.max(axis=1, keepdims=True)
            alpha = np.exp(e) / np.exp(e).sum(axis=1, keepdims=True)
            context = (alpha[..., None] * outs).sum(axis=1)
            feats = np.concatenate([context, last, s], axis=1)
        else:
            feats = np.concatenate([last, s], axis=1)
        h1 = np.maximum(0, feats @ w["head.0.weight"].T + w["head.0.bias"])
        logit = (h1 @ w["head.3.weight"].T + w["head.3.bias"])[:, 0]
        return logit, alpha
