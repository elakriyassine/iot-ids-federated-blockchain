"""
demo_soc — entry point.

Launch with the Python of the v2 environment (SHAP of the displayed instance) and without writing .pyc:
    $env:PYTHONDONTWRITEBYTECODE = '1'
    Set-Location demo_soc
    C:\\PFE_IOT\\env_v2\\Scripts\\python.exe -B -m streamlit run app.py --server.port 18502 --server.address 127.0.0.1

The validated dashboard (dashboard/) is imported read-only.
"""
import sys
from pathlib import Path

import streamlit as st

_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from demo_soc.components import v2_panels  # noqa: E402
from demo_soc.components.badges import legend_html  # noqa: E402
from demo_soc.components.status_bar import render_status_bar  # noqa: E402
from demo_soc.components.theme import inject_css  # noqa: E402

st.set_page_config(page_title="IoT SOC — Live Demo", page_icon=":material/shield:", layout="wide",
                   initial_sidebar_state="expanded")
inject_css()

PAGES = [
    st.Page("views/command_center.py", title="SOC Command Center", icon=":material/radar:", default=True),
    st.Page("views/ai_fl_trust.py", title="AI + FL + Trust", icon=":material/psychology:"),
    st.Page("views/blockchain_mitre_llm.py", title="Blockchain + MITRE + LLM", icon=":material/link:"),
    st.Page("views/systeme_v2.py", title="Système v2 (rapport hybride, multi-agents)", icon=":material/hub:"),
]
navigation = st.navigation(PAGES, position="sidebar")

with st.sidebar:
    st.markdown('<div class="ds-brand"><div class="ds-brand-title">IoT SOC</div>'
                '<div class="ds-brand-sub">IDS · Federated Learning · Besu</div></div>',
                unsafe_allow_html=True)
    st.markdown(v2_panels.modele_sidebar_html(), unsafe_allow_html=True)
    st.markdown(legend_html(), unsafe_allow_html=True)

render_status_bar()
navigation.run()
