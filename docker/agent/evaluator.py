"""Évaluation locale et évaluation croisée autonome des pairs."""

import torch
from sklearn.metrics import accuracy_score, f1_score
from torch.utils.data import DataLoader, TensorDataset

from model import MSCNN_BiLSTM_Attention


def evaluate_state_dict(state_dict, X_val, y_val, batch_size):
    model = MSCNN_BiLSTM_Attention()
    model.load_state_dict(state_dict, strict=True)
    model.eval()
    dataset = TensorDataset(
        torch.as_tensor(X_val, dtype=torch.float32),
        torch.as_tensor(y_val, dtype=torch.long),
    )
    loader = DataLoader(dataset, batch_size=batch_size, shuffle=False)
    predictions = []
    targets = []
    with torch.no_grad():
        for X_batch, y_batch in loader:
            predictions.extend(model(X_batch).argmax(dim=1).cpu().tolist())
            targets.extend(y_batch.cpu().tolist())
    return {
        "f1_macro": float(
            f1_score(targets, predictions, average="macro", zero_division=0)
        ),
        "accuracy": float(accuracy_score(targets, predictions)),
    }


def cross_evaluate(neighbor_updates, X_val, y_val, my_agent_id, batch_size):
    scores = {}
    for agent_id in sorted(neighbor_updates):
        if agent_id == my_agent_id:
            continue
        metrics = evaluate_state_dict(
            neighbor_updates[agent_id]["state_dict"],
            X_val,
            y_val,
            batch_size,
        )
        scores[agent_id] = metrics["f1_macro"]
    return scores
