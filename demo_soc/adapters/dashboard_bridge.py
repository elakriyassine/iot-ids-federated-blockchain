"""
Bridge to the validated dashboard modules — READ-ONLY.

dashboard/ is put first on sys.path so that `utils` is dashboard/utils (demo_soc has no utils package).
Only these dashboard functions are used, exactly as the dashboard uses them:
  utils.model_loader.load_ids_model / predict_sample   (LIVE inference on real TEST windows)
  utils.data_loader.load_all_data / load_final_ledgers (X_test, y_test, label encoder, final ledgers)
Nothing is written. No fallback: a failed load is returned as an error, never replaced by a value.
"""
import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DASHBOARD_DIR = PROJECT_ROOT / "dashboard"
sys.path[:] = [str(DASHBOARD_DIR)] + [p for p in sys.path if p != str(DASHBOARD_DIR)]

import utils.data_loader as _dl  # noqa: E402
import utils.model_loader as _ml  # noqa: E402


@st.cache_resource(show_spinner=False)
def load_ids_bundle() -> dict:
    """Model + TEST data, loaded once per server process. Returns {ok, error, model, X, y, classes, info}."""
    info = _ml.load_ids_model()
    if not info["ok"]:
        return {"ok": False, "error": f"{info['error_code']}: {info['error']}", "info": info}
    data = _dl.load_all_data()
    X, y, le = data.get("X_test"), data.get("y_test"), data.get("label_encoder")
    missing = [k for k, v in (("X_test", X), ("y_test", y), ("label_encoder", le)) if v is None]
    if missing:
        errs = {k: (data.get("_errors") or {}).get(k) for k in missing}
        return {"ok": False, "error": f"données TEST non chargées : {errs}", "info": info}
    return {"ok": True, "error": None, "model": info["model"], "X": X, "y": y, "le": le,
            "classes": [str(c) for c in le.classes_], "info": info}


def predict_window(bundle: dict, index: int) -> dict:
    """LIVE inference of the real TEST window `index` with the dashboard's predict_sample (no extra processing)."""
    i = int(index)
    return _ml.predict_sample(bundle["model"], bundle["X"][i], bundle["le"], None, int(bundle["y"][i]))


@st.cache_resource(show_spinner=False)
def load_ledgers() -> dict:
    """Final ledgers of the Docker FL run (EMPIRICAL REPLAY), through the dashboard loader."""
    return _dl.load_final_ledgers()
