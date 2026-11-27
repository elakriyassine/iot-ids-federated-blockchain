"""
Evaluation a posteriori, sur TEST, du modele global final du run Docker/Besu (17-18/09/2026).

Lecture seule : docker/agent/model.py (classe importee par importlib, sans executer le reste de l'agent),
docker/output/aggregator/final_global_model.pth, data/processed/X_test.pkl, y_test.pkl, models/label_encoder.pkl.
Seule ecriture : analysis/10_docker_final_model_eval.json.

Lancement (Python systeme, sans .pyc) :
    python -B analysis/eval_docker_final_model.py
"""
import hashlib
import importlib.util
import json
import os
import pickle
import sys
from datetime import datetime, timezone

sys.dont_write_bytecode = True

import numpy as np
import torch
from sklearn.metrics import accuracy_score, f1_score

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL_PY = os.path.join(ROOT, "docker", "agent", "model.py")
WEIGHTS = os.path.join(ROOT, "docker", "output", "aggregator", "final_global_model.pth")
X_TEST = os.path.join(ROOT, "data", "processed", "X_test.pkl")
Y_TEST = os.path.join(ROOT, "data", "processed", "y_test.pkl")
LABEL_ENCODER = os.path.join(ROOT, "models", "label_encoder.pkl")
OUT = os.path.join(ROOT, "analysis", "10_docker_final_model_eval.json")

SEQ_LEN, N_FEATURES, N_CLASSES = 15, 39, 34
BATCH = 512


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def load_model_class():
    spec = importlib.util.spec_from_file_location("docker_agent_model", MODEL_PY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.MSCNN_BiLSTM_Attention


def load_pickle(path):
    with open(path, "rb") as f:
        return pickle.load(f)


def main():
    torch.manual_seed(42)
    model_cls = load_model_class()
    model = model_cls(input_dim=N_FEATURES, seq_len=SEQ_LEN, n_classes=N_CLASSES)
    n_params = sum(p.numel() for p in model.parameters())

    state = torch.load(WEIGHTS, map_location="cpu", weights_only=True)
    model.load_state_dict(state, strict=True)
    model.eval()

    X = np.asarray(load_pickle(X_TEST), dtype=np.float32)
    y = np.asarray(load_pickle(Y_TEST)).astype(np.int64).ravel()
    assert X.shape[1:] == (SEQ_LEN, N_FEATURES), X.shape
    assert len(X) == len(y)

    preds = []
    with torch.no_grad():
        for start in range(0, len(X), BATCH):
            logits = model(torch.from_numpy(X[start:start + BATCH]))
            preds.append(logits.argmax(dim=1).numpy())
    y_pred = np.concatenate(preds)

    class_names = [str(c) for c in load_pickle(LABEL_ENCODER).classes_]
    assert len(class_names) == N_CLASSES
    labels = list(range(N_CLASSES))
    f1_per_class = f1_score(y, y_pred, labels=labels, average=None, zero_division=0)
    support = np.bincount(y, minlength=N_CLASSES)

    result = {
        "description": "Modele sequentiel du runtime Docker (classe MSCNN_BiLSTM_Attention de docker/agent/model.py), "
                       "modele global final du run Docker/Besu 10 rounds, evalue a posteriori sur TEST.",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
        "model_class": "docker/agent/model.py::MSCNN_BiLSTM_Attention",
        "model_dims": {"input_dim": N_FEATURES, "seq_len": SEQ_LEN, "n_classes": N_CLASSES},
        "n_parameters": int(n_params),
        "weights_file": "docker/output/aggregator/final_global_model.pth",
        "weights_sha256": sha256(WEIGHTS),
        "load_state_dict_strict": True,
        "test_set": {"X": "data/processed/X_test.pkl", "y": "data/processed/y_test.pkl",
                     "n_windows": int(len(y)), "x_test_sha256": sha256(X_TEST), "y_test_sha256": sha256(Y_TEST)},
        "test_accuracy_pct": round(float(accuracy_score(y, y_pred)) * 100, 4),
        "test_f1_macro": round(float(f1_score(y, y_pred, average="macro", zero_division=0)), 4),
        "test_f1_weighted": round(float(f1_score(y, y_pred, average="weighted", zero_division=0)), 4),
        "f1_per_class": {class_names[i]: {"f1": round(float(f1_per_class[i]), 4), "support": int(support[i])}
                         for i in labels},
        "n_classes_f1_zero": int(sum(1 for i in labels if f1_per_class[i] == 0.0)),
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print(json.dumps({k: result[k] for k in ("n_parameters", "weights_sha256", "test_accuracy_pct",
                                              "test_f1_macro", "test_f1_weighted", "n_classes_f1_zero")}, indent=2))


if __name__ == "__main__":
    main()
