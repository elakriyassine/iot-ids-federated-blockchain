"""Entraînement local réel et attaque byzantine post-entraînement.

Les attaques viennent de src_fl/attaques.py (définition unique, paramètres dans src_fl/config_byzantin.json).
Dans le conteneur, src_fl doit être copié dans docker/shared/src_fl (monté en /shared) : voir docker/README.md.
"""

import os
import sys
import time

import torch
from torch import nn
from torch.optim import AdamW
from torch.utils.data import DataLoader, TensorDataset

for _base in ("/shared", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")):
    if os.path.isdir(os.path.join(_base, "src_fl")):
        if _base not in sys.path:
            sys.path.insert(0, _base)
        break
from src_fl import attaques  # noqa: E402


def train_local(
    model,
    X,
    y,
    epochs,
    batch_size,
    class_weights,
    is_byzantine,
    byzantine_type,
    round_n,
    byzantine_start_round,
    lr,
    wd,
    clip,
    base_seed,
    seed_offset,
):
    seed = int(base_seed) + int(round_n) + int(seed_offset)
    torch.manual_seed(seed)
    generator = torch.Generator().manual_seed(seed)
    attacking = is_byzantine and round_n >= byzantine_start_round
    global_state = {
        key: tensor.detach().cpu().clone()
        for key, tensor in model.state_dict().items()
    }
    if attacking and byzantine_type == "label_flip":
        y = attaques.inverser_etiquettes(y, int(class_weights.numel()))
    optimizer = AdamW(model.parameters(), lr=lr, weight_decay=wd)
    criterion = nn.CrossEntropyLoss(weight=class_weights)
    dataset = TensorDataset(torch.as_tensor(X, dtype=torch.float32),
                            torch.as_tensor(y, dtype=torch.long))
    loader = DataLoader(
        dataset,
        batch_size=batch_size,
        shuffle=True,
        drop_last=True,
        generator=generator,
    )

    started_at = time.perf_counter()
    model.train()
    total_loss = 0.0
    n_batches = 0
    for _ in range(epochs):
        for X_batch, y_batch in loader:
            optimizer.zero_grad(set_to_none=True)
            logits = model(X_batch)
            loss = criterion(logits, y_batch)
            loss.backward()
            nn.utils.clip_grad_norm_(model.parameters(), clip)
            optimizer.step()
            total_loss += float(loss.item())
            n_batches += 1

    train_time = time.perf_counter() - started_at
    avg_loss = total_loss / max(1, n_batches)

    if attacking and byzantine_type == "signflip":
        model.load_state_dict(
            attaques.sign_flip(global_state, model.state_dict()), strict=True
        )
    elif attacking and byzantine_type == "gaussian":
        model.load_state_dict(
            attaques.bruit_gaussien(
                global_state,
                generator=torch.Generator().manual_seed(seed + 1_000_003),
            ),
            strict=True,
        )

    state_dict = {
        key: tensor.detach().cpu().clone()
        for key, tensor in model.state_dict().items()
    }
    return state_dict, avg_loss, train_time
