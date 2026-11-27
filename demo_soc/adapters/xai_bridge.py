"""
Read-only access to the PRECOMPUTED NB08a artefacts through the dashboard loader (utils.data_loader.load_all_data).
Uses the same sys.path setup as dashboard_bridge (imported first). Nothing is written; no fallback value.
"""
import streamlit as st

from demo_soc.adapters import dashboard_bridge  # noqa: F401  (puts dashboard/ first on sys.path)
import utils.data_loader as _dl  # noqa: E402


@st.cache_resource(show_spinner=False)
def load_xai() -> dict:
    """{ok, error, xai, source}. xai = models/08a_explainability_artifacts.pkl as loaded by the dashboard."""
    data = _dl.load_all_data()
    xai = data.get("xai_artifacts")
    if xai is None:
        return {"ok": False, "error": (data.get("_errors") or {}).get("xai_artifacts"), "xai": None, "source": None}
    return {"ok": True, "error": None, "xai": xai, "source": (data.get("_sources") or {}).get("xai_artifacts")}
