"""Page 2 panels (display only): plotly figures and HTML tables. Every value comes from the caller."""
import html
from pathlib import Path

import plotly.graph_objects as go
import streamlit as st

from demo_soc.components.badges import badge_html

e = html.escape
CSS_PATH = Path(__file__).resolve().parents[1] / "assets" / "page2.css"
AGENT_COLORS = {"esp32": "#00d4ff", "rpizero": "#8b5cf6", "rpi3": "#10b981", "jetson": "#ef4444", "gateway": "#f59e0b"}
_LAYOUT = dict(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(13,20,36,.6)", font=dict(color="#e2e8f0", size=11),
               margin=dict(l=10, r=10, t=36, b=10), height=300)


def inject_page_css() -> None:
    st.markdown(f"<style>{CSS_PATH.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def title(text: str, *modes: str, tips: tuple = ()) -> str:
    badges = " ".join(badge_html(m, t) for m, t in zip(modes, tips or ("",) * len(modes)))
    return f'<div class="ds-p2-title">{e(text)} {badges}</div>'


def attention_figure(live, precomputed=None, class_name: str = "") -> go.Figure:
    steps = [f"t{i}" for i in range(len(live))]
    fig = go.Figure(go.Bar(x=steps, y=live, name="LIVE — modèle seed 42 (cette fenêtre)", marker_color="#00d4ff"))
    if precomputed is not None:
        fig.add_trace(go.Scatter(x=steps, y=precomputed, mode="lines+markers", line=dict(color="#94a3b8", dash="dot"),
                                 name=f"PRECOMPUTED — moyenne NB08a de {class_name} (modèle fédéré MSCNN-BiLSTM-Attention)"))
    fig.update_layout(**_LAYOUT, title="Attention temporelle sur les 15 pas de la fenêtre",
                      legend=dict(orientation="h", y=-0.25), yaxis_title="poids")
    return fig


def importance_figure(pairs, title_txt: str, color: str) -> go.Figure:
    pairs = list(reversed(pairs))
    fig = go.Figure(go.Bar(x=[v for _, v in pairs], y=[n for n, _ in pairs], orientation="h", marker_color=color,
                           text=[f"{v:.4f}" for _, v in pairs], textposition="outside"))
    top = max((abs(v) for _, v in pairs), default=1.0) or 1.0
    fig.update_traces(cliponaxis=False)
    fig.update_layout(**{**_LAYOUT, "height": 340}, title=title_txt, xaxis=dict(range=[0, top * 1.22]))
    return fig


def matrix_figure(matrix: dict, votes: dict, agents: list) -> go.Figure:
    targets = agents
    z, txt = [], []
    for ev in agents:
        row, trow = [], []
        for t in targets:
            v = (matrix.get(ev) or {}).get(t) if isinstance(matrix, dict) else None
            d = (votes.get(ev) or {}).get(t) if isinstance(votes, dict) else None
            row.append(v)
            trow.append("—" if v is None else f"{v:.3f}<br>{'ACCEPT' if d == 'ACCEPT' else 'REJECT' if d == 'REJECT' else '?'}")
        z.append(row)
        txt.append(trow)
    fig = go.Figure(go.Heatmap(z=z, x=targets, y=agents, text=txt, texttemplate="%{text}", zmin=0, zmax=1,
                               colorscale=[[0, "#7f1d1d"], [0.5, "#f59e0b"], [1, "#065f46"]], showscale=False))
    fig.update_layout(**{**_LAYOUT, "height": 330}, title="Évaluation croisée (F1) et vote de chaque évaluateur",
                      xaxis_title="modèle évalué", yaxis_title="évaluateur", yaxis_autorange="reversed")
    return fig


def trust_figure(traj: dict, threshold: float, exclusion: dict) -> go.Figure:
    fig = go.Figure()
    for a, vals in traj.items():
        fig.add_trace(go.Scatter(x=[f"R{i + 1}" for i in range(len(vals))], y=vals, mode="lines+markers", name=a,
                                 line=dict(color=AGENT_COLORS.get(a, "#e2e8f0"), width=3 if a == "jetson" else 2)))
    fig.add_hline(y=threshold, line=dict(color="#ef4444", dash="dash"),
                  annotation_text=f"seuil d'exclusion {threshold:.2f} (FLTrustRegistry.sol)", annotation_position="top left")
    for a, r in exclusion.items():
        if r is not None:
            fig.add_vline(x=f"R{r}", line=dict(color="#ef4444", dash="dot"))
            fig.add_annotation(x=f"R{r}", y=0.5, text=f"{a} exclu (R{r})", showarrow=False, xanchor="right",
                               xshift=-6, font=dict(color="#ef4444"))
    fig.update_layout(**{**_LAYOUT, "height": 380}, title="Trust des 5 agents par round", yaxis=dict(range=[0, 1.08]),
                      legend=dict(orientation="h", y=-0.2))
    return fig


def table(headers, rows) -> str:
    th = "".join(f"<th>{e(str(h))}</th>" for h in headers)
    tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<table class="ds-p2-table"><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>'
