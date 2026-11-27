"""Dashboard Streamlit SOC actualisé automatiquement depuis Redis."""

import html
import json
import os
import time

import streamlit as st

from components import (
    build_agent_status_cards,
    build_alerts_feed,
    build_blockchain_explorer,
    build_fl_convergence_chart,
    build_network_graph,
    build_trust_evolution_chart,
    build_vote_heatmap,
    get_llm_stats,
)
from redis_listener import (
    get_all_events,
    get_current_round,
    get_llm_reports,
    get_llm_status,
    get_redis_client,
    persist_events_snapshot,
)
from reports_display import render_llm_reports


st.set_page_config(
    page_title="FL-Chain-MAS SOC", page_icon="🛡️", layout="wide"
)
refresh_seconds = max(
    2, int(os.environ.get("DASHBOARD_REFRESH_SECONDS", "2"))
)
st.markdown(
    """
    <style>
    .metric-card {padding: 15px; border-radius: 10px; background: #f8f9fa;
      margin: 5px; text-align: center; border-left: 5px solid;}
    .alert-critical {background: #ffe0e0; padding: 10px;
      border-left: 4px solid red; margin: 5px 0;}
    .alert-warning {background: #fff5e0; padding: 10px;
      border-left: 4px solid orange; margin: 5px 0;}
    .alert-info {background: #e0f0ff; padding: 10px;
      border-left: 4px solid blue; margin: 5px 0;}
    .report-header {background: #2c3e50; color: white;
      padding: 8px 12px; border-radius: 4px; margin: 5px 0;}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("FL-Chain-MAS — Real-Time SOC Dashboard")
st.caption(
    "Federated Learning + Multi-Agent Consensus + Blockchain + "
    "LLM SOC Reports | CICIoT2023 IDS-IoT"
)

redis_client = get_redis_client()
if redis_client is None:
    st.error("Connexion Redis impossible")
    st.stop()

events = get_all_events(redis_client, limit=5000)
persist_events_snapshot(events)
reports = get_llm_reports(redis_client, limit=20)
current_round = get_current_round(events)
n_rounds = int(os.environ.get("N_ROUNDS", "10"))
llm_status = get_llm_status(events)
llm_stats = get_llm_stats(reports)

column_1, column_2, column_3, column_4, column_5 = st.columns(5)
column_1.metric("Current Round", f"{current_round} / {n_rounds}")
ready_agents = {
    event.get("agent_id")
    for event in events
    if event.get("type") == "AGENT_READY"
}
excluded_agents = {
    event.get("payload", {}).get("excluded_agent")
    for event in events
    if event.get("type") == "AGENT_EXCLUDED"
}
excluded_agents.discard(None)
column_2.metric("Active Agents", len(ready_agents - excluded_agents))
blocks = {
    event.get("payload", {}).get("block_index")
    for event in events
    if event.get("type") == "BLOCK_CREATED"
    and event.get("agent_id") == "gateway"
}
column_3.metric("Blocks in Chain", len(blocks))
detected = {
    event.get("payload", {}).get("detected_agent")
    for event in events
    if event.get("type") == "BYZANTINE_DETECTED"
}
detected.discard(None)
column_4.metric(
    "Byzantine Detected",
    len(detected),
    delta="ALERT" if detected else None,
    delta_color="inverse",
)
column_5.metric(
    "LLM Reports",
    llm_stats["total"],
    delta=f"LLM: {llm_status}",
)

st.divider()
st.subheader("Agent Fleet Status")
agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
cards = build_agent_status_cards(events, agents)
columns = st.columns(len(agents))
for index, card in enumerate(cards):
    with columns[index]:
        st.markdown(
            f"""
            <div class='metric-card' style='border-left-color:{card['color']}'>
              <h4>{card['agent_id'].upper()}</h4>
              <p><b>Status:</b> <span style='color:{card['color']}'>
                {card['status']}</span></p>
              <p><b>Trust:</b> {card['trust']:.3f}</p>
            </div>
            """,
            unsafe_allow_html=True,
        )

st.divider()
left, right = st.columns(2)
with left:
    st.plotly_chart(
        build_trust_evolution_chart(events, n_rounds),
        use_container_width=True,
    )
with right:
    st.plotly_chart(build_fl_convergence_chart(events), use_container_width=True)

vote_column, network_column = st.columns(2)
selected_round = max(1, current_round)
with vote_column:
    st.plotly_chart(
        build_vote_heatmap(events, selected_round), use_container_width=True
    )
with network_column:
    st.plotly_chart(
        build_network_graph(events, selected_round), use_container_width=True
    )

st.divider()
st.subheader("Blockchain Explorer")
blockchain_frame = build_blockchain_explorer(events)
if blockchain_frame.empty:
    st.info("Aucun bloc pour le moment.")
else:
    st.dataframe(blockchain_frame, use_container_width=True, hide_index=True)

st.divider()
st.subheader("LLM-Generated SOC Incident Reports")
st.caption(
    "Fine-tuned TinyLlama-1.1B (QLoRA v2 adapter), NIST SP 800-61 "
    "structure, MITRE ATT&CK mapping, and SHAP evidence loaded from NB08a."
)
render_llm_reports(reports)

st.divider()
st.subheader("Security Alerts (SOC)")
alerts = build_alerts_feed(events, limit=15)
if not alerts:
    st.info("Aucune alerte. Système sain.")
else:
    for alert in reversed(alerts):
        css_class = "alert-info"
        if alert.get("type") in {
            "BYZANTINE_DETECTED",
            "BLOCKCHAIN_DIVERGENCE",
        }:
            css_class = "alert-critical"
        elif alert.get("type") == "AGENT_EXCLUDED":
            css_class = "alert-warning"
        timestamp = alert.get("timestamp", "")[:19].replace("T", " ")
        label = alert.get("type", "UNKNOWN").replace("_", " ")
        details = html.escape(
            json.dumps(alert.get("payload", {}), sort_keys=True, default=str)
        )
        st.markdown(
            f"""
            <div class='{css_class}'>
              <b>[{timestamp}]</b> Round {alert.get('round', 0)} |
              <b>{label}</b> ({alert.get('agent_id', 'system')})<br/>
              <small>{details}</small>
            </div>
            """,
            unsafe_allow_html=True,
        )

st.caption(f"Actualisation automatique toutes les {refresh_seconds} secondes")
time.sleep(refresh_seconds)
st.rerun()
