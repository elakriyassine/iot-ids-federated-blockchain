"""PAGE 1 — SOC Command Center: LIVE detection on replayed real TEST windows, agents and timeline."""
import time

import streamlit as st

from demo_soc.adapters import dashboard_bridge as bridge
from demo_soc.components import soc_panels as ui
from demo_soc.components.badges import badge_html
from demo_soc.components.layout import page_header
from demo_soc.services import ledger_service, scenario_service as sc
from demo_soc.state import session

REFRESH_S = 1.5

page_header("PAGE 1 · OPÉRATIONS", "SOC Command Center",
            "Analyse en direct de fenêtres réelles du jeu TEST, alertes de détection et état du parc IoT.")
session.init_state()

with st.spinner("Chargement du modèle IDS et des fenêtres TEST…"):
    bundle = bridge.load_ids_bundle()
if not bundle["ok"]:
    st.error(f"Détection NON DISPONIBLE — {bundle['error']}")
    st.stop()


@st.cache_data(show_spinner=False)
def _order(key: str):
    return sc.build_order(key, bundle["y"], bundle["classes"])


labels = {s["key"]: s["label"] for s in sc.SCENARIOS}
c1, c2, c3, c4 = st.columns([3.2, 1, 1, 1], vertical_alignment="bottom")
with c1:
    st.selectbox("Scénario rejoué", sc.SCENARIO_KEYS, key="ds_scenario", format_func=lambda k: labels[k],
                 on_change=session.reset_replay, disabled=st.session_state["ds_running"])
with c2:
    st.button("START ANALYSIS", key="ds_start", type="primary", disabled=st.session_state["ds_running"],
              on_click=session.start, width="stretch")
with c3:
    st.button("STOP", key="ds_stop", disabled=not st.session_state["ds_running"], on_click=session.stop,
              width="stretch")
with c4:
    st.button("RÉINITIALISER", key="ds_reset", on_click=session.reset_replay, width="stretch")

scenario = sc.get_scenario(st.session_state["ds_scenario"])
order = _order(scenario["key"])
source = ("toutes les fenêtres TEST, ordre mélangé avec la graine 42" if scenario["kind"] == "mixed"
          else f"fenêtres TEST réelles de la classe {scenario['class']}, dans l'ordre du jeu TEST")
st.markdown(f'<div class="ds-scn">{badge_html("EMPIRICAL REPLAY", "Fenêtres réelles du jeu TEST")} '
            f'<b>{ui.e(scenario["label"])}</b> · {len(order)} fenêtres · {ui.e(source)} · '
            f'une fenêtre toutes les {REFRESH_S:g} s, rebouclage en fin de scénario</div>',
            unsafe_allow_html=True)


@st.fragment(run_every=REFRESH_S)
def live_panel():
    running = st.session_state["ds_running"]
    last = None
    if running:
        pos = sc.position(st.session_state["ds_cursor"], len(order))
        test_index = int(order[pos["offset"]])
        det = bridge.predict_window(bundle, test_index)
        meta = {"test_index": test_index, "time": time.strftime("%H:%M:%S"), **pos}
        session.record(st.session_state["ds_stats"], st.session_state["ds_feed"], det, meta)
        st.session_state["ds_cursor"] += 1
        st.session_state["ds_last"] = (det, meta)
    last = st.session_state.get("ds_last")
    state_txt = "ANALYSE EN COURS" if running else "ANALYSE ARRÊTÉE"
    st.markdown(f'<div class="ds-run ds-run-{"on" if running else "off"}"><span class="ds-dot"></span>{state_txt}</div>',
                unsafe_allow_html=True)
    left, right = st.columns([1.15, 1], gap="medium")
    with left:
        if last is not None:
            st.markdown(ui.detection_card(*last), unsafe_allow_html=True)
        else:
            st.markdown('<div class="ds-det ds-det-idle">Aucune détection : choisissez un scénario puis '
                        'START ANALYSIS.</div>', unsafe_allow_html=True)
    with right:
        st.markdown(ui.counters(st.session_state["ds_stats"]), unsafe_allow_html=True)
    st.markdown('<div class="ds-panel-head">Flux d\'alertes (12 dernières détections)</div>'
                + ui.feed(st.session_state["ds_feed"]), unsafe_allow_html=True)


live_panel()

ledgers = bridge.load_ledgers()
if ledgers.get("missing_agents") or not ledgers.get("rounds"):
    st.error(f"Ledgers finaux NON DISPONIBLES — manquants : {ledgers.get('missing_agents')}")
else:
    a_col, t_col = st.columns([1, 1.2], gap="medium")
    with a_col:
        cards = ledger_service.build_agents(ledgers, ledger_service.read_agent_config())
        st.markdown(ui.agents_panel(cards), unsafe_allow_html=True)
    with t_col:
        st.markdown(ui.timeline_panel(ledger_service.build_timeline(ledgers)), unsafe_allow_html=True)
