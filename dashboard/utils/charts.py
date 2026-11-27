"""
Plotly Chart Utilities for FL-IDS-IoT SOC Dashboard.
Provides the standard DARK_LAYOUT theme, _apply_dark_layout(), and the two chart
generators still used by the pages (gauge, SHAP horizontal bar).
"""

import plotly.graph_objects as go
import numpy as np

import copy

# Standard Plotly Dark Layout Tokens
DARK_LAYOUT = dict(
    plot_bgcolor='#111827',
    paper_bgcolor='#111827',
    font=dict(color='#f1f5f9', family='Inter, sans-serif'),
    margin=dict(l=40, r=20, t=40, b=40),
    xaxis=dict(
        gridcolor='#1e3a5f',
        linecolor='#1e3a5f',
        zerolinecolor='#1e3a5f',
        tickfont=dict(color='#94a3b8', size=11),
    ),
    yaxis=dict(
        gridcolor='#1e3a5f',
        linecolor='#1e3a5f',
        zerolinecolor='#1e3a5f',
        tickfont=dict(color='#94a3b8', size=11),
    ),
    legend=dict(
        bgcolor='rgba(17, 24, 39, 0.8)',
        bordercolor='#1e3a5f',
        font=dict(color='#f1f5f9', size=11),
    ),
)


def _apply_dark_layout(fig, **kwargs):
    """Safely apply dark theme layout merging custom kwargs over default DARK_LAYOUT."""
    merged = copy.deepcopy(DARK_LAYOUT)
    for k, v in kwargs.items():
        if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
            merged[k].update(v)
        else:
            merged[k] = v
    fig.update_layout(**merged)
    return fig


def create_gauge_chart(value, title, min_val=0.0, max_val=1.0, color="#00d4ff", is_pct=False):
    """
    Plotly indicator gauge for compliance and restitution rates.
    """
    display_val = value * 100 if is_pct else value
    range_max = 100.0 if is_pct else max_val

    fig = go.Figure(go.Indicator(
        mode="gauge+number",
        value=display_val,
        number=dict(
            suffix="%" if is_pct else "",
            valueformat=".1f" if is_pct else ".3f",
            font=dict(color=color, size=24, family="Inter")
        ),
        title=dict(
            text=title,
            font=dict(color='#94a3b8', size=12, family="Inter")
        ),
        gauge=dict(
            axis=dict(range=[min_val, range_max], tickcolor="#1e3a5f", tickfont=dict(color="#64748b", size=9)),
            bar=dict(color=color, thickness=0.35),
            bgcolor="#111827",
            borderwidth=1,
            bordercolor="#1e3a5f",
            steps=[
                dict(range=[min_val, range_max * 0.7], color="rgba(30, 58, 95, 0.3)"),
                dict(range=[range_max * 0.7, range_max], color="rgba(0, 212, 255, 0.1)")
            ]
        )
    ))

    fig.update_layout(
        paper_bgcolor='#111827',
        plot_bgcolor='#111827',
        font=dict(color='#f1f5f9', family='Inter'),
        height=140,
        margin=dict(l=20, r=20, t=25, b=15)
    )
    return fig


def create_shap_horizontal_bar(names, values, title="SHAP Top Features"):
    """
    Horizontal bar chart for top SHAP / PFI feature importances.
    """
    order = np.argsort(values)
    s_names = [names[i] for i in order]
    s_vals = [values[i] for i in order]

    fig = go.Figure(go.Bar(
        x=s_vals,
        y=s_names,
        orientation='h',
        marker=dict(
            color='#00d4ff',
            line=dict(color='#10b981', width=1)
        ),
        text=[f"{v:.4f}" for v in s_vals],
        textposition='outside',
        textfont=dict(color='#94a3b8', size=9)
    ))

    return _apply_dark_layout(
        fig,
        height=380,
        title=dict(text=title, font=dict(size=12, color='#94a3b8')),
        margin=dict(l=110, r=40, t=40, b=30),
        xaxis=dict(
            title=dict(text="Importance Value", font=dict(color='#94a3b8', size=11)),
            gridcolor='#1e3a5f'
        ),
        yaxis=dict(
            tickfont=dict(color='#f1f5f9', size=10)
        ),
        showlegend=False
    )
