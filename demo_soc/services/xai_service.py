"""
PRECOMPUTED explainability of NB08a (models/08a_explainability_artifacts.pkl, loaded by the dashboard loader).
These values were computed on the federated MSCNN-BiLSTM-Attention model (models/05_final_fl_model.pth, same
architecture as the main model), NOT on the seed-42 weights used for the LIVE detection.
Pure functions: no I/O, no default value; a missing artefact returns None.
"""
import numpy as np

SOURCE_MODEL = "models/05_final_fl_model.pth"
SOURCE_FILE = "models/08a_explainability_artifacts.pkl"


def top_features(xai: dict, key: str, k: int = 10):
    """[(feature, value)] sorted by decreasing importance for key 'feature_importance_shap' or '..._pfi'."""
    if not xai or key not in xai or "feature_names" not in xai:
        return None
    vals = np.asarray(xai[key], dtype=float).reshape(-1)
    names = [str(n) for n in xai["feature_names"]]
    if len(vals) != len(names):
        return None
    order = np.argsort(-np.abs(vals))[:k]
    return [(names[i], float(vals[i])) for i in order]


def class_attention(xai: dict, class_name: str, label_classes):
    """PRECOMPUTED mean attention (15 values) of a class, ONLY if the class order of the artefact is exactly the
    label-encoder order (otherwise the row cannot be attributed: None, never a guess)."""
    if not xai or "attention_by_class" not in xai or "class_names" not in xai:
        return None
    names = [str(c) for c in xai["class_names"]]
    if names != [str(c) for c in label_classes] or class_name not in names:
        return None
    row = np.asarray(xai["attention_by_class"], dtype=float)[names.index(class_name)]
    return [float(v) for v in row]


def fidelity_rows(xai: dict):
    rows = (xai or {}).get("fidelity_results")
    if not isinstance(rows, list):
        return None
    keys = ("K", "F1_no_mask", "F1_SHAP_mask", "F1_random_mask", "Ratio")
    return [{k: r.get(k) for k in keys} for r in rows if isinstance(r, dict)]


def ecs(xai: dict):
    if not xai or "ecs_global" not in xai:
        return None
    by_group = xai.get("ecs_by_group") if isinstance(xai.get("ecs_by_group"), dict) else {}
    return {"global": float(xai["ecs_global"]), "by_group": {str(g): float(v) for g, v in by_group.items()}}
