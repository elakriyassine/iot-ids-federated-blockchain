r"""
demo_lab — SOC console of the defence: 2 pages (Centre de détection, Système fédéré en production), guided demonstration, system
reset, dark and light themes. Entirely v2; dashboard/ and demo_soc/ are imported read-only.

One-click launch (v2 containers, checks, LLM v2 server, this app, browser): demo\lancer_demo.ps1 ; stop:
demo\arreter_demo.ps1. By hand, from demo_lab\ with the Python of the v2 environment, no .pyc:
    $env:PYTHONDONTWRITEBYTECODE='1'; C:\PFE_IOT\env_v2\Scripts\python.exe -B -m streamlit run app.py --server.port 18503 --server.address 127.0.0.1
"""
import sys
from pathlib import Path

import streamlit as st

sys.dont_write_bytecode = True
_PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from demo_lab.core import live_system  # noqa: E402
from demo_lab.core import resources as res  # noqa: E402
from demo_lab.core import state as S  # noqa: E402
from demo_lab.core.safe import log  # noqa: E402
from demo_lab.ui import console as C  # noqa: E402
from demo_lab.ui import shell  # noqa: E402
from demo_lab.ui import theme as T  # noqa: E402

live_system.preheat()                 # live page ready from the opening of the console (background, once per process)
st.set_page_config(page_title="IoT SOC — Console", page_icon=":material/shield:", layout="wide", initial_sidebar_state="collapsed")
st.markdown(T.css(T.current(st.session_state)), unsafe_allow_html=True)

PAGES = [st.Page(S.PAGE1, title="Centre de détection", icon=":material/radar:", default=True),
         st.Page(S.PAGE3, title="Système fédéré en production", icon=":material/verified:")]
navigation = st.navigation(PAGES, position="hidden")

# heavy resources loaded once per server process (st.cache_resource), behind a single start screen
if "cs_ready" not in st.session_state:
    with st.spinner("Initialisation de la console…"):
        # only what page 1 needs: page 2 reads the files of a real run
        for load in (res.ids_bundle, res.xai, res.class_f1):
            load()                            # no bare expression (Streamlit « magic » used to print it)
    st.session_state["cs_ready"] = True

shell.top(S.PAGE3 if navigation.title.startswith("Système") else S.PAGE1)
shell.guide_banner()

try:
    navigation.run()
except Exception as ex:                       # never a trace on screen; logged in demo_lab/logs/
    log("page", ex)
    C.md(C.src("Action interrompue ; la console reste prête."))
