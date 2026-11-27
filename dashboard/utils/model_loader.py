"""
IDS model loader and LIVE single-sample inference for the SOC dashboard.

Three distinct models — never confuse them:

  1. MSCNN_BiLSTM_Attention, seed 42  (models/mscnn_bilstm_attention_seed42.pth)
     Main model of the project (229 603 parameters; NB04 final selection, declared
     as a deviation from the original NB04 rule; == models/main_model.pth).
     Centralized IDS model used for LIVE detection in the dashboard.
     Label: "Main IDS model (NB04 final selection) — LIVE detection
             Rank #<read from 04_multiseed.csv> — mean multi-seed validation F1
             Checkpoint: seed 42"

  2. MSCNN_BiLSTM_Attention, FL weights  (models/05_final_fl_model.pth)
     Federated MSCNN-BiLSTM-Attention model of NB05 (same architecture as the
     main model, FL weights). Source of the PRECOMPUTED XAI of NB08a.
     Not loaded by this module.

  3. CNN_BiLSTM_Attention  (docker/shared/initial_model/model.pth ->
     docker/output/aggregator/final_global_model.pth)
     Model of the current Docker FL/MAS run (until the v2 runtime, which aligns Docker on
     the main model). Class kept below for later steps; never loaded as the IDS model.

READ-ONLY: never writes, never touches Docker, Redis or Besu.
Architecture classes are exact copies of notebooks/04_modele_dl.ipynb (cell 12),
with INPUT_DIM / N_CLASSES passed as constructor arguments.
"""

import hashlib
import os
from time import perf_counter
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd
import streamlit as st
import torch
import torch.nn as nn

from utils.blockchain_utils import get_mitre_info
from utils.data_loader import BASE_DIR

IDS_MODEL_NAME = "MSCNN_BiLSTM_Attention"
IDS_CHECKPOINT_REL = "models/mscnn_bilstm_attention_seed42.pth"
IDS_ROLE = "Main IDS model (NB04 final selection) — LIVE detection"
DOCKER_RUNTIME_MODEL_NAME = "CNN_BiLSTM_Attention"
FL_EXPERIMENTAL_CHECKPOINT_REL = "models/05_final_fl_model.pth"  # NB05 / NB08a

# Input contract: X_test.pkl sequences (NB02: SEQ_LEN=15, 39 standardized features)
EXPECTED_SEQ_LEN = 15
EXPECTED_N_FEATURES = 39

_ALL_RESULTS_REL = "results/metrics/04_all_results.csv"
_MULTISEED_REL = "results/metrics/04_multiseed.csv"
XAI_MODEL_SOURCE = FL_EXPERIMENTAL_CHECKPOINT_REL  # per NB08a code (cells 4 and 29)


# ============================================================================
# Architectures — exact copies of NB04 cell 12
# ============================================================================

class MSCNN_BiLSTM_Attention(nn.Module):
    """Multi-scale CNN (k=3, k=5) + BiLSTM + attention.
    Used here with the seed-42 centralized checkpoint (LIVE detection).
    The same architecture with FL weights is 05_final_fl_model.pth (not loaded here)."""

    def __init__(self, input_dim: int = 39, n_classes: int = 34):
        super().__init__()
        self.c3 = nn.Conv1d(input_dim, 64, 3, padding=1)
        self.g3 = nn.GroupNorm(8, 64)
        self.c5 = nn.Conv1d(input_dim, 64, 5, padding=2)
        self.g5 = nn.GroupNorm(8, 64)
        self.drop1 = nn.Dropout(0.3)
        self.bilstm = nn.LSTM(128, 64, num_layers=2,
                              batch_first=True, bidirectional=True,
                              dropout=0.3)
        self.attn = nn.Linear(128, 1)
        self.fc1 = nn.Linear(128, 64)
        self.drop2 = nn.Dropout(0.2)
        self.fc2 = nn.Linear(64, n_classes)

    def extract(self, x):
        x = x.permute(0, 2, 1)
        features = torch.cat((torch.relu(self.g3(self.c3(x))),
                              torch.relu(self.g5(self.c5(x)))), dim=1)
        output, _ = self.bilstm(self.drop1(features).permute(0, 2, 1))
        weights = torch.softmax(self.attn(output), dim=1)
        context = (weights * output).sum(dim=1)
        return torch.relu(self.fc1(context))

    def forward(self, x):
        return self.fc2(self.drop2(self.extract(x)))

    def get_attention_weights(self, x):
        x = x.permute(0, 2, 1)
        c3 = torch.relu(self.g3(self.c3(x)))
        c5 = torch.relu(self.g5(self.c5(x)))
        out = self.drop1(torch.cat([c3, c5], dim=1))
        out = out.permute(0, 2, 1)
        out, _ = self.bilstm(out)
        return torch.softmax(self.attn(out), dim=1)  # shape (batch, seq_len, 1)


class CNN_BiLSTM_Attention(nn.Module):
    """Model of the final Docker FL/MAS runtime (initial_model/model.pth ->
    final_global_model.pth). Not the IDS model of the dashboard."""

    def __init__(self, input_dim: int = 39, n_classes: int = 34):
        super().__init__()
        self.conv1 = nn.Conv1d(input_dim, 64, 3, padding=1)
        self.gn1 = nn.GroupNorm(8, 64)
        self.conv2 = nn.Conv1d(64, 128, 3, padding=1)
        self.gn2 = nn.GroupNorm(8, 128)
        self.drop1 = nn.Dropout(0.3)
        self.bilstm = nn.LSTM(128, 64, num_layers=2,
                              batch_first=True, bidirectional=True,
                              dropout=0.3)
        self.attn = nn.Linear(128, 1)
        self.fc1 = nn.Linear(128, 64)
        self.drop2 = nn.Dropout(0.2)
        self.fc2 = nn.Linear(64, n_classes)

    def sequence_output(self, x):
        x = x.permute(0, 2, 1)
        x = torch.relu(self.gn1(self.conv1(x)))
        x = torch.relu(self.gn2(self.conv2(x)))
        x = self.drop1(x).permute(0, 2, 1)
        output, _ = self.bilstm(x)
        return output

    def extract(self, x):
        output = self.sequence_output(x)
        weights = torch.softmax(self.attn(output), dim=1)
        context = (weights * output).sum(dim=1)
        return torch.relu(self.fc1(context))

    def forward(self, x):
        return self.fc2(self.drop2(self.extract(x)))

    def get_attention_weights(self, x):
        output = self.sequence_output(x)
        return torch.softmax(self.attn(output), dim=1)


# ============================================================================
# Loading — explicit checkpoint, strict=True, visible errors, no fallback
# ============================================================================

def _full(rel):
    return os.path.join(BASE_DIR, rel.replace("/", os.sep))


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fail(info, code, message):
    info["ok"] = False
    info["error_code"] = code
    info["error"] = message
    return info


@st.cache_resource(show_spinner=False)
def load_ids_model(checkpoint_rel: str = IDS_CHECKPOINT_REL) -> Dict[str, Any]:
    """
    Load the IDS model. Never falls back to another checkpoint.

    Returns a dict:
      ok, error_code, error, model (None if not ok),
      model_name, role, checkpoint, sha256, params,
      csv_checks: {row_found, seed, csv_params, csv_checkpoint_name, name_match,
                   params_match, test_f1_macro, val_f1_macro},
      selection:  {rank, val_f1_macro_mean, val_f1_macro_std} or error text,
      display_label
    Error codes: FILE_NOT_FOUND, LOAD_FAILED, NOT_A_STATE_DICT, STRICT_MISMATCH,
                 CSV_ROW_NOT_FOUND, CSV_CHECKPOINT_MISMATCH, PARAM_MISMATCH.
    Warnings (model still usable): SELECTION_RANK_UNAVAILABLE.
    """
    info: Dict[str, Any] = {
        "ok": False, "error_code": None, "error": None, "warnings": [],
        "model": None, "model_name": IDS_MODEL_NAME, "role": IDS_ROLE,
        "checkpoint": checkpoint_rel, "sha256": None, "params": None,
        "csv_checks": {}, "selection": {}, "display_label": None,
    }
    path = _full(checkpoint_rel)

    # 1. file
    if not os.path.isfile(path):
        return _fail(info, "FILE_NOT_FOUND", f"{checkpoint_rel} not found")
    info["sha256"] = _sha256(path)

    # 2. load weights only
    try:
        state = torch.load(path, map_location="cpu", weights_only=True)
    except Exception as e:
        return _fail(info, "LOAD_FAILED", f"torch.load failed: {type(e).__name__}: {e}")
    if not isinstance(state, dict) or not all(torch.is_tensor(v) for v in state.values()):
        return _fail(info, "NOT_A_STATE_DICT", "checkpoint is not a plain state_dict of tensors")

    # 3. strict architecture match
    model = MSCNN_BiLSTM_Attention()
    own = model.state_dict()
    missing = [k for k in own if k not in state]
    unexpected = [k for k in state if k not in own]
    try:
        model.load_state_dict(state, strict=True)
    except RuntimeError as e:
        return _fail(info, "STRICT_MISMATCH",
                     f"strict=True failed (missing={len(missing)}, unexpected={len(unexpected)}): "
                     f"{str(e).splitlines()[0][:200]}")
    model.eval()
    info["params"] = int(sum(p.numel() for p in model.parameters()))

    # 4. consistency with 04_all_results.csv (row Modele == IDS_MODEL_NAME)
    try:
        df = pd.read_csv(_full(_ALL_RESULTS_REL))
        rows = df[df["Modele"] == IDS_MODEL_NAME]
    except Exception as e:
        return _fail(info, "CSV_ROW_NOT_FOUND", f"{_ALL_RESULTS_REL}: {type(e).__name__}: {e}")
    if len(rows) != 1:
        return _fail(info, "CSV_ROW_NOT_FOUND",
                     f"{_ALL_RESULTS_REL}: {len(rows)} rows for {IDS_MODEL_NAME}, expected 1")
    row = rows.iloc[0]
    csv_ck_name = os.path.basename(str(row["Checkpoint"]).replace("\\", "/"))
    checks = {
        "row_found": True,
        "seed": int(row["Seed"]),
        "csv_params": int(row["Parametres"]),
        "csv_checkpoint_name": csv_ck_name,
        "name_match": csv_ck_name == os.path.basename(checkpoint_rel),
        "params_match": int(row["Parametres"]) == info["params"],
        "test_f1_macro": float(row["Test_F1_macro"]),
        "val_f1_macro": float(row["Val_F1_macro"]),
    }
    info["csv_checks"] = checks
    if not checks["name_match"]:
        return _fail(info, "CSV_CHECKPOINT_MISMATCH",
                     f"CSV checkpoint {csv_ck_name} != {os.path.basename(checkpoint_rel)}")
    if not checks["params_match"]:
        return _fail(info, "PARAM_MISMATCH",
                     f"CSV Parametres {checks['csv_params']} != measured {info['params']}")

    # 5. selection rank (display only; missing -> warning, not fatal)
    try:
        ms = pd.read_csv(_full(_MULTISEED_REL))
        r = ms[ms["Modele"] == IDS_MODEL_NAME]
        if len(r) != 1:
            raise ValueError(f"{len(r)} rows for {IDS_MODEL_NAME}")
        info["selection"] = {
            "rank": int(r.iloc[0]["Rang_Multiseed_Validation"]),
            "val_f1_macro_mean": float(r.iloc[0]["Val_F1_macro_mean"]),
            "val_f1_macro_std": float(r.iloc[0]["Val_F1_macro_std"]),
        }
        rank_txt = f"Rank #{info['selection']['rank']} — mean multi-seed validation F1"
    except Exception as e:
        info["warnings"].append(f"SELECTION_RANK_UNAVAILABLE: {_MULTISEED_REL}: {e}")
        rank_txt = "Rank NON CONFIRMÉ — mean multi-seed validation F1"

    info["display_label"] = (
        f"{IDS_MODEL_NAME}\n{IDS_ROLE}\n{rank_txt}\nCheckpoint: seed {checks['seed']}"
    )
    info["model"] = model
    info["ok"] = True
    return info


def _is_canonical(model_path: str) -> bool:
    canon = os.path.normcase(os.path.abspath(_full(IDS_CHECKPOINT_REL)))
    given = model_path.replace("/", os.sep)
    if not os.path.isabs(given):
        given = os.path.join(BASE_DIR, given)
    return os.path.normcase(os.path.abspath(given)) == canon


def load_model(model_path: Optional[str] = None) -> Optional[MSCNN_BiLSTM_Attention]:
    """
    Backward-compatible wrapper for existing pages.

    model_path=None                -> canonical checkpoint (MSCNN_BiLSTM_Attention seed 42)
    model_path == canonical path   -> allowed (relative to project root or absolute)
    any other path                 -> ValueError (explicit refusal, never a fallback)

    Returns the model, or None if the canonical checkpoint fails to load; the
    reason is available in load_ids_model()["error_code"/"error"] and will be
    displayed by the pages at step 4.
    """
    if model_path is not None and not _is_canonical(model_path):
        raise ValueError(
            f"load_model refused '{model_path}': only the canonical IDS checkpoint "
            f"{IDS_CHECKPOINT_REL} is allowed (no alternative checkpoint, no fallback)")
    return load_ids_model()["model"]


# ============================================================================
# LIVE inference on one X_test sample (already standardized by NB02)
# ============================================================================

def predict_sample(model: nn.Module, x_sample: np.ndarray, label_encoder: Any,
                   xai_artifacts: Optional[Dict[str, Any]] = None,
                   y_true: Optional[int] = None) -> Dict[str, Any]:
    """
    Real inference on one (15, 39) sample. No extra preprocessing: X_test.pkl is
    already standardized (NB02 cell 6: StandardScaler fit on Train, applied to Test).
    """
    errors = []
    arr = np.asarray(x_sample, dtype=np.float32)
    single = (EXPECTED_SEQ_LEN, EXPECTED_N_FEATURES)
    if arr.shape == single:
        arr = arr[np.newaxis, ...]
    elif arr.shape != (1,) + single:
        raise ValueError(
            f"predict_sample expects shape {single} or {(1,) + single}, got {arr.shape}")
    if not np.isfinite(arr).all():
        raise ValueError("predict_sample: input contains NaN or Inf")
    tensor = torch.as_tensor(arr, dtype=torch.float32)

    model.eval()
    with torch.no_grad():
        t0 = perf_counter()
        logits = model(tensor)
        latency_ms = (perf_counter() - t0) * 1000.0
        probs = torch.softmax(logits, dim=1)[0]
        attn = model.get_attention_weights(tensor)  # (1, seq_len, 1)
    attention = attn[0, :, 0].cpu().numpy()         # exactly one sample -> (seq_len,)

    top_idx = torch.argsort(probs, descending=True)[:3].tolist()
    class_id = int(top_idx[0])
    conf = float(probs[class_id].item())

    def _name(cid):
        if label_encoder is None:
            errors.append("LABEL_ENCODER_MISSING")
            return f"CLASS_{cid}"
        try:
            return str(label_encoder.inverse_transform([cid])[0])
        except Exception as e:
            errors.append(f"LABEL_DECODE_FAILED({cid}): {type(e).__name__}")
            return f"CLASS_{cid}"

    class_name = _name(class_id)
    top3 = [{"class_id": int(c), "class_name": _name(int(c)), "prob": float(probs[c].item())}
            for c in top_idx]

    true_id = None if y_true is None else int(y_true)
    true_name = None if true_id is None else _name(true_id)
    correct = None if true_id is None else bool(true_id == class_id)
    correct_label = {True: "CORRECT", False: "WRONG", None: "NON CONFIRMÉ"}[correct]

    # Severity rules (unchanged display logic)
    if class_name.upper() == "BENIGN":
        severity, sev_color = "BENIGN", "#10b981"
        mitre_id, mitre_technique = (None, "Normal Traffic")
    else:
        mitre_id, mitre_technique = get_mitre_info(class_name)
        if conf > 0.95:
            severity, sev_color = "CRITICAL", "#ef4444"
        elif conf > 0.85:
            severity, sev_color = "HIGH", "#f59e0b"
        elif conf > 0.70:
            severity, sev_color = "MEDIUM", "#8b5cf6"
        else:
            severity, sev_color = "LOW", "#00d4ff"

    # Top-5 GLOBAL SHAP features (PRECOMPUTED, not per-sample, other weights)
    top5_shap = []
    if xai_artifacts and "feature_importance_shap" in xai_artifacts and "feature_names" in xai_artifacts:
        try:
            shap_vals = np.abs(np.array(xai_artifacts["feature_importance_shap"]))
            f_names = list(xai_artifacts["feature_names"])
            idx = np.argsort(shap_vals)[-5:][::-1]
            top5_shap = [{"feature": f_names[i], "value": float(shap_vals[i])} for i in idx]
        except Exception as e:
            errors.append(f"SHAP_TOP5_FAILED: {type(e).__name__}: {e}")

    return {
        "class_id": class_id,
        "class_name": class_name,
        "confidence": conf,
        "top3": top3,
        "true_class_id": true_id,
        "true_class_name": true_name,
        "correct": correct,
        "correct_label": correct_label,
        "severity": severity,
        "sev_color": sev_color,
        "mitre_id": mitre_id,
        "mitre_technique": mitre_technique,
        "latency_ms": latency_ms,
        "attention_weights": attention,
        "attention_argmax_t": int(attention.argmax()),
        "top5_shap": top5_shap,
        "top5_shap_scope": ("GLOBAL feature importance, PRECOMPUTED by NB08a on the "
                            f"federated MSCNN-BiLSTM-Attention model {XAI_MODEL_SOURCE} (same "
                            "architecture as the main model, FL weights, not the LIVE seed-42 "
                            "weights) — not specific to this sample"),
        "provenance": {
            "prediction": "LIVE",
            "attention": "LIVE (same weights as the prediction)",
            "top5_shap": "PRECOMPUTED",
            "model": IDS_MODEL_NAME,
            "checkpoint": IDS_CHECKPOINT_REL,
        },
        "errors": list(dict.fromkeys(errors)),
    }
