"""PyTorch sequence models (training only; serving uses app.sequence_model)."""
from __future__ import annotations

import numpy as np
import torch
from torch import nn

HIDDEN = 32
EPOCHS = 20
BATCH = 128
LR = 1e-3
WEIGHT_DECAY = 1e-4

torch.set_num_threads(4)


class SequenceNet(nn.Module):
    """GRU over 24 hourly steps; with attention, a learned weighting of the hours is pooled too."""

    def __init__(self, n_in: int, n_static: int, attention: bool, hidden: int = HIDDEN):
        super().__init__()
        self.attention = attention
        self.gru = nn.GRU(n_in, hidden, batch_first=True)
        if attention:
            self.attn = nn.Sequential(nn.Linear(hidden, 16), nn.Tanh(), nn.Linear(16, 1))
        n_head = hidden * (2 if attention else 1) + n_static
        self.head = nn.Sequential(nn.Linear(n_head, 32), nn.ReLU(), nn.Dropout(0.2), nn.Linear(32, 1))

    def forward(self, x, s):
        outs, _ = self.gru(x)
        last = outs[:, -1]
        if self.attention:
            alpha = torch.softmax(self.attn(outs).squeeze(-1), dim=1)
            context = (alpha.unsqueeze(-1) * outs).sum(dim=1)
            feats = torch.cat([context, last, s], dim=1)
        else:
            feats = torch.cat([last, s], dim=1)
        return self.head(feats).squeeze(-1)


def fit(x: np.ndarray, s: np.ndarray, y: np.ndarray, attention: bool, seed: int, epochs: int = EPOCHS) -> SequenceNet:
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    model = SequenceNet(x.shape[2], s.shape[1], attention)
    pos = max(1, int(y.sum()))
    # Square-root class weighting: helps the rare class without wrecking calibration.
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(np.sqrt((len(y) - pos) / pos), dtype=torch.float32))
    opt = torch.optim.Adam(model.parameters(), lr=LR, weight_decay=WEIGHT_DECAY)
    X, S, Y = torch.from_numpy(x), torch.from_numpy(s), torch.from_numpy(y.astype(np.float32))
    model.train()
    for _ in range(epochs):
        order = rng.permutation(len(y))
        for i in range(0, len(order), BATCH):
            idx = order[i : i + BATCH]
            opt.zero_grad()
            loss = loss_fn(model(X[idx], S[idx]), Y[idx])
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            opt.step()
    model.eval()
    return model


@torch.no_grad()
def predict_logits(model: SequenceNet, x: np.ndarray, s: np.ndarray) -> np.ndarray:
    return model(torch.from_numpy(x), torch.from_numpy(s)).numpy()


def export(model: SequenceNet) -> dict[str, np.ndarray]:
    return {k: v.detach().numpy().astype(np.float32) for k, v in model.state_dict().items()}
