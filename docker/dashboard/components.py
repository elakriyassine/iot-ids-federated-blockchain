"""Composants Plotly du tableau de bord SOC."""

import networkx as nx
import numpy as np
import pandas as pd
import plotly.graph_objects as go


AGENTS = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
AGENT_COLORS = {
    "esp32": "#3498db",
    "rpizero": "#9b59b6",
    "rpi3": "#e67e22",
    "jetson": "#e74c3c",
    "gateway": "#27ae60",
}
STATUS_COLORS = {
    "READY": "#95a5a6",
    "ACTIVE": "#3498db",
    "TRAINING": "#f39c12",
    "TRAINED": "#2ecc71",
    "WAITING_PEERS": "#95a5a6",
    "EVALUATING": "#9b59b6",
    "VOTED": "#1abc9c",
    "CONSENSUS": "#16a085",
    "SYNCED": "#2980b9",
    "BLOCK_ADDED": "#27ae60",
    "EXCLUDED": "#c0392b",
    "DONE": "#2c3e50",
    "WAITING": "#bdc3c7",
    "UNKNOWN": "#7f8c8d",
}


def _empty_figure(title):
    figure = go.Figure()
    figure.update_layout(title=title, height=400)
    figure.add_annotation(
        text="En attente de données réelles",
        x=0.5,
        y=0.5,
        xref="paper",
        yref="paper",
        showarrow=False,
    )
    return figure


def build_trust_evolution_chart(events, n_rounds=10):
    trust_events = [
        event
        for event in events
        if event.get("type") == "TRUST_UPDATED"
        and event.get("agent_id") == "gateway"
    ]
    if not trust_events:
        return _empty_figure("Trust Score Evolution (PoS-IDS)")
    rows = []
    for event in trust_events:
        for agent, score in event["payload"]["trust_scores"].items():
            rows.append(
                {"round": event["round"], "agent": agent, "trust": score}
            )
    frame = pd.DataFrame(rows).drop_duplicates(["round", "agent"], keep="last")
    figure = go.Figure()
    for agent in AGENTS:
        agent_data = frame[frame["agent"] == agent].sort_values("round")
        if agent_data.empty:
            continue
        figure.add_trace(
            go.Scatter(
                x=agent_data["round"],
                y=agent_data["trust"],
                mode="lines+markers",
                name=agent,
                line={"color": AGENT_COLORS[agent], "width": 2},
            )
        )
    figure.add_hline(
        y=0.2,
        line_dash="dash",
        line_color="red",
        annotation_text="Seuil d'exclusion",
    )
    figure.update_layout(
        title="Trust Score Evolution (PoS-IDS)",
        xaxis_title="Round",
        yaxis_title="Trust Score",
        xaxis={"range": [1, n_rounds]},
        yaxis={"range": [0, 1.05]},
        height=400,
    )
    return figure


def build_vote_heatmap(events, target_round):
    vote_events = [
        event
        for event in events
        if event.get("type") == "VOTE_CAST"
        and event.get("round") == target_round
    ]
    matrix = np.zeros((len(AGENTS), len(AGENTS)), dtype=int)
    labels = np.full((len(AGENTS), len(AGENTS)), "ABSTAIN", dtype=object)
    for event in vote_events:
        voter = event.get("agent_id")
        if voter not in AGENTS:
            continue
        row = AGENTS.index(voter)
        for candidate, decision in event.get("payload", {}).get("votes", {}).items():
            if candidate not in AGENTS:
                continue
            column = AGENTS.index(candidate)
            matrix[row, column] = {
                "ACCEPT": 1,
                "REJECT": -1,
                "ABSTAIN": 0,
            }.get(decision, 0)
            labels[row, column] = decision
    figure = go.Figure(
        data=go.Heatmap(
            z=matrix,
            x=AGENTS,
            y=AGENTS,
            colorscale=[
                [0, "#c0392b"],
                [0.5, "#95a5a6"],
                [1, "#27ae60"],
            ],
            zmin=-1,
            zmax=1,
            text=labels,
            texttemplate="%{text}",
            hovertemplate=(
                "Voter: %{y}<br>Votee: %{x}<br>Decision: %{text}<extra></extra>"
            ),
        )
    )
    figure.update_layout(
        title=f"Vote Matrix - Round {target_round}",
        xaxis_title="Votee",
        yaxis_title="Voter",
        height=400,
    )
    return figure


def build_fl_convergence_chart(events):
    train_events = [
        event for event in events if event.get("type") == "TRAIN_COMPLETE"
    ]
    if not train_events:
        return _empty_figure("FL Convergence (F1 Macro)")
    frame = pd.DataFrame(
        [
            {
                "round": event["round"],
                "agent": event["agent_id"],
                "local_f1": event["payload"]["local_f1"],
            }
            for event in train_events
        ]
    ).drop_duplicates(["round", "agent"], keep="last")
    average = frame.groupby("round", as_index=False)["local_f1"].mean()
    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=average["round"],
            y=average["local_f1"],
            mode="lines+markers",
            name="F1 moyen agents actifs",
            line={"color": "#2ecc71", "width": 3},
        )
    )
    figure.update_layout(
        title="FL Convergence (F1 Macro)",
        xaxis_title="Round",
        yaxis_title="F1 Macro",
        height=400,
    )
    return figure


def build_agent_status_cards(events, agents):
    from redis_listener import get_agent_status, get_latest_trust_scores

    trust_scores = get_latest_trust_scores(events)
    return [
        {
            "agent_id": agent,
            "status": get_agent_status(events, agent),
            "trust": trust_scores.get(agent, 1.0),
            "color": STATUS_COLORS.get(
                get_agent_status(events, agent), STATUS_COLORS["UNKNOWN"]
            ),
        }
        for agent in agents
    ]


def build_network_graph(events, target_round):
    vote_events = [
        event
        for event in events
        if event.get("type") == "VOTE_CAST"
        and event.get("round") == target_round
    ]
    graph = nx.DiGraph()
    graph.add_nodes_from(AGENTS)
    for event in vote_events:
        voter = event.get("agent_id")
        if voter not in AGENTS:
            continue
        for candidate, decision in event.get("payload", {}).get("votes", {}).items():
            if candidate in AGENTS:
                graph.add_edge(voter, candidate, decision=decision)
    positions = nx.circular_layout(graph)
    figure = go.Figure()
    for source, target, data in graph.edges(data=True):
        x0, y0 = positions[source]
        x1, y1 = positions[target]
        color = {
            "ACCEPT": "#27ae60",
            "REJECT": "#c0392b",
            "ABSTAIN": "#95a5a6",
        }.get(data.get("decision"), "#95a5a6")
        figure.add_trace(
            go.Scatter(
                x=[x0, x1],
                y=[y0, y1],
                mode="lines",
                line={"color": color, "width": 2},
                showlegend=False,
                hoverinfo="none",
            )
        )
    figure.add_trace(
        go.Scatter(
            x=[positions[agent][0] for agent in AGENTS],
            y=[positions[agent][1] for agent in AGENTS],
            mode="markers+text",
            marker={
                "size": 40,
                "color": [AGENT_COLORS[agent] for agent in AGENTS],
            },
            text=AGENTS,
            textposition="top center",
            showlegend=False,
        )
    )
    figure.update_layout(
        title=f"Agent Network - Round {target_round}",
        xaxis={"showgrid": False, "showticklabels": False, "zeroline": False},
        yaxis={"showgrid": False, "showticklabels": False, "zeroline": False},
        height=500,
    )
    return figure


def build_alerts_feed(events, limit=15):
    alert_types = {
        "BYZANTINE_DETECTED",
        "AGENT_EXCLUDED",
        "BLOCKCHAIN_DIVERGENCE",
        "BLOCKCHAIN_VERIFIED",
        "NO_ACCEPTED_UPDATE",
        "LLM_REPORT_ERROR",
    }
    deduplicated = {}
    for event in events:
        if event.get("type") not in alert_types:
            continue
        payload = event.get("payload", {})
        subject = payload.get("detected_agent") or payload.get("excluded_agent")
        key = (event.get("type"), event.get("round"), subject)
        deduplicated[key] = event
    return sorted(
        deduplicated.values(), key=lambda event: event.get("timestamp", "")
    )[-limit:]


def build_blockchain_explorer(events):
    block_events = [
        event
        for event in events
        if event.get("type") == "BLOCK_CREATED"
        and event.get("agent_id") == "gateway"
    ]
    rows = []
    for event in block_events:
        payload = event.get("payload", {})
        rows.append(
            {
                "round": event.get("round"),
                "block_index": payload.get("block_index"),
                "block_hash": f"{payload.get('block_hash', '')[:16]}...",
                "previous_hash": f"{payload.get('previous_hash', '')[:16]}...",
                "timestamp": event.get("timestamp"),
            }
        )
    return pd.DataFrame(rows).drop_duplicates("block_index", keep="last")


def get_llm_stats(reports):
    if not reports:
        return {"total": 0, "byz": 0, "excl": 0, "avg_len": 0}
    successful = [
        report for report in reports if report.get("status", "ok") == "ok"
    ]
    average_length = (
        sum(len(report.get("report", "")) for report in successful)
        // len(successful)
        if successful
        else 0
    )
    return {
        "total": len(reports),
        "byz": sum(
            report.get("event_type") == "BYZANTINE_DETECTED"
            for report in reports
        ),
        "excl": sum(
            report.get("event_type") == "AGENT_EXCLUDED"
            for report in reports
        ),
        "avg_len": average_length,
    }
