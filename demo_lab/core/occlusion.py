"""
Occlusion of one window (earlier design of demo_lab/core/detection.py), computed now: each of the 39 features
is replaced by 0 (= mean after standardisation) on the 15 steps, one batch of 40 windows; the drop of the probability of
the predicted class shows what the model relies on for THIS window. Pure function, nothing written.
"""
import numpy as np
import torch

N_FEATURES, SEQ_LEN = 39, 15


def occlusion(model, window, target: int) -> dict:
    """{target, base_prob, drops[39]}. Deterministic (eval mode, no gradient)."""
    w = np.asarray(window, dtype=np.float32)
    if w.shape != (SEQ_LEN, N_FEATURES):
        raise ValueError(f"window shape {w.shape}, expected {(SEQ_LEN, N_FEATURES)}")
    batch = np.repeat(w[None], N_FEATURES + 1, axis=0)
    for j in range(N_FEATURES):
        batch[j + 1, :, j] = 0.0
    model.eval()
    with torch.no_grad():
        p = torch.softmax(model(torch.as_tensor(batch)), dim=1).numpy()[:, int(target)]
    return {"target": int(target), "base_prob": float(p[0]), "drops": (p[0] - p[1:]).astype(float)}


def top(drops, names, k: int = 10) -> list:
    """[(name, drop)] of the k largest drops (ties broken by feature index)."""
    order = np.argsort(-np.asarray(drops, dtype=float), kind="stable")[:int(k)]
    return [(str(names[i]), float(drops[i])) for i in order]
