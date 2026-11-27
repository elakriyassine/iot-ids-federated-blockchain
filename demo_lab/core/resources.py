"""
Read-only resources of the SOC console, loaded once per server process (st.cache_resource).

  demo_soc.adapters.dashboard_bridge  load_ids_bundle (model of the demos + TEST windows + label encoder), predict_window
  core/v2_results.py                  NB08a v2 (PRECOMPUTED, model of the demos) and the TEST F1 per class of NB04
  core/traffic_cache.py               TEST windows well / badly classified by the model of the demos (cache checked, read only)
  demo_soc.services.fl_service        read_contract_constants (PENALTY / REWARD / THRESHOLD / TRUST_SCALE of the .sol)
No file is written; no fallback value: a failed load returns ok=False with the reason.
"""
import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from demo_soc.adapters import dashboard_bridge as bridge  # noqa: E402  (puts dashboard/ first on sys.path)
from demo_soc.services import fl_service  # noqa: E402

@st.cache_resource(show_spinner=False)
def ids_bundle() -> dict:
    """{ok, error, model, X, y, le, classes, info} — the bundle of demo_soc (seed-42 model, TEST windows)."""
    return bridge.load_ids_bundle()


@st.cache_resource(show_spinner=False)
def xai() -> dict:
    """{ok, error, xai, source}: NB08a v2 (PRECOMPUTED) on the model of the demos, xai_service format."""
    from demo_lab.core import v2_results
    try:
        return {"ok": True, "error": None, "xai": v2_results.nb08a_v2(PROJECT_ROOT), "source": v2_results.NB08A_V2_NPZ}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "xai": None, "source": v2_results.NB08A_V2_NPZ}


def feature_names() -> list:
    """Names of the 39 features (NB08a v2 artefact, same order as the model input)."""
    x = xai()
    return [str(n) for n in x["xai"]["feature_names"]] if x["ok"] else [f"feature {i}" for i in range(39)]


@st.cache_resource(show_spinner=False)
def class_f1() -> dict:
    """{ok, error, f1: {class: TEST F1}, source}: NB04 TEST F1 per class of the model of the demos (PRECOMPUTED)."""
    from demo_lab.core import v2_results
    b = ids_bundle()
    try:
        return {"ok": True, "error": None, "f1": v2_results.class_f1_test(PROJECT_ROOT, b["classes"]),
                "source": v2_results.NB04_METRICS}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "f1": None, "source": v2_results.NB04_METRICS}


@st.cache_resource(show_spinner=False)
def classified_windows() -> dict:
    """Windows of the TEST split well and badly classified by the model of the demos (core/traffic_cache.py), checked against the model and
    the data loaded now. ValueError otherwise: no fallback."""
    from demo_lab.core import traffic_cache
    return traffic_cache.load(ids_bundle())


def contract_constants(project_root: Path = PROJECT_ROOT) -> dict:
    """Trust rules read now in FLTrustRegistry.sol (never written in demo_lab)."""
    return fl_service.read_contract_constants(project_root)


def predict_window(bundle: dict, index: int) -> dict:
    """Unmodified TEST window: exactly demo_soc's dashboard_bridge.predict_window."""
    return bridge.predict_window(bundle, index)
