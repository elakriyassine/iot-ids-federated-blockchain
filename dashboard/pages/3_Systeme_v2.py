"""
Système v2 — model of the demos (config/modele_demo.json), explanation of the displayed instance
(xai.expliquer_instance), incident report chosen by rapport_demo (results/metrics/fix4c_resume.json): hybrid report of
the LLM v2 (DETECT written by the code, ANALYSIS / RESPOND / RECOVER by the LLM) or the template report shown as such;
multi-agent system of the Docker v2 runs replayed from docker/output/run_<scenario>/ ; verification of the run (offline
recomputation, then the v2 chain on 127.0.0.1:18545, .call() only).

Same page as demo_soc and demo_lab (demo_soc.components.v2_page, read-only). Nothing is written.
"""
import os
import sys

import streamlit as st

DASHBOARD_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_ROOT = os.path.dirname(DASHBOARD_DIR)
for _p in (DASHBOARD_DIR, PROJECT_ROOT):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from utils.style import apply_theme, render_sidebar  # noqa: E402

st.set_page_config(page_title="Système v2 · FL-IDS-IoT SOC", layout="wide",
                   page_icon="🧩", initial_sidebar_state="expanded")
apply_theme()
render_sidebar()

from demo_soc.components import v2_page  # noqa: E402
from demo_soc.components.v2_panels import BADGE_CSS  # noqa: E402

st.markdown(BADGE_CSS, unsafe_allow_html=True)
st.title("🧩 Système v2 — rapport hybride et multi-agents")
st.caption("Modèle de la démo, explication de l'instance affichée, rapport d'incident, run Docker multi-agents de la v2 "
           "et preuve on-chain. Les pages FL Security et Intelligence montrent le run Docker v1 (historique).")
v2_page.render("db")
