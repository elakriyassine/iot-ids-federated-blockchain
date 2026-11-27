"""
SOC Dark Cybersecurity Theme and Styling Utilities for FL-IDS-IoT Dashboard.
Defines unified CSS tokens, animated metric cards, agent fleet cards, and sidebar styling.
"""

import streamlit as st

DARK_THEME_CSS = """
<style>
/* CSS Variables */
:root {
    --bg-main: #0a0e17;
    --bg-card: #111827;
    --border: #1e3a5f;
    --cyan: #00d4ff;
    --green: #10b981;
    --red: #ef4444;
    --orange: #f59e0b;
    --purple: #8b5cf6;
    --text1: #f1f5f9;
    --text2: #94a3b8;
}

/* Global Background and Typography */
html, body, [data-testid="stAppViewContainer"], .main {
    background-color: var(--bg-main) !important;
    color: var(--text1) !important;
    font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif !important;
}

/* Hide Streamlit Header, Footer, Toolbar, and Status Decoration */
header[data-testid="stHeader"],
header,
footer,
#MainMenu,
[data-testid="stToolbar"],
[data-testid="stDecoration"],
[data-testid="stStatusWidget"],
.stDeployButton {
    display: none !important;
    visibility: hidden !important;
    height: 0 !important;
}

/* Main Container Spacing */
.block-container {
    padding-top: 1rem !important;
    padding-bottom: 2rem !important;
    padding-left: 1.5rem !important;
    padding-right: 1.5rem !important;
    max-width: 100% !important;
}

/* Sidebar Styling */
[data-testid="stSidebar"] {
    background-color: var(--bg-main) !important;
    border-right: 1px solid var(--border) !important;
}

[data-testid="stSidebarNav"] {
    padding-top: 0.5rem !important;
}

[data-testid="stSidebarNav"] li div a {
    color: var(--text2) !important;
    font-size: 13px !important;
    font-weight: 600 !important;
    border-radius: 6px !important;
    padding: 8px 12px !important;
    transition: all 0.2s ease !important;
}

[data-testid="stSidebarNav"] li div a:hover {
    background-color: rgba(0, 212, 255, 0.08) !important;
    color: var(--cyan) !important;
}

[data-testid="stSidebarNav"] li div a[aria-current="page"] {
    background-color: rgba(0, 212, 255, 0.15) !important;
    color: var(--cyan) !important;
    border-left: 3px solid var(--cyan) !important;
}

/* Card Styling */
.soc-card {
    background-color: var(--bg-card);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 16px;
    box-shadow: 0 4px 20px rgba(0, 212, 255, 0.04);
}

/* Tables and DataFrames */
[data-testid="stDataFrame"] {
    background-color: var(--bg-card) !important;
    border: 1px solid var(--border) !important;
    border-radius: 8px !important;
}

/* Buttons */
.stButton > button {
    background: linear-gradient(135deg, rgba(0, 212, 255, 0.15), rgba(30, 58, 95, 0.4)) !important;
    color: var(--cyan) !important;
    border: 1px solid var(--border) !important;
    border-radius: 6px !important;
    font-weight: 700 !important;
    font-size: 13px !important;
    padding: 8px 16px !important;
    transition: all 0.25s ease !important;
}

.stButton > button:hover {
    background: linear-gradient(135deg, rgba(0, 212, 255, 0.3), rgba(0, 212, 255, 0.1)) !important;
    border-color: var(--cyan) !important;
    box-shadow: 0 0 12px rgba(0, 212, 255, 0.4) !important;
    color: #ffffff !important;
}

/* Selectbox and Inputs */
div[data-baseweb="select"] > div {
    background-color: var(--bg-card) !important;
    border-color: var(--border) !important;
    color: var(--text1) !important;
}

/* Metric Dividers and Subheadings */
h1, h2, h3, h4, h5, h6 {
    color: var(--text1) !important;
    font-weight: 700 !important;
    letter-spacing: -0.5px !important;
}
</style>
"""


def apply_theme():
    """Inject dark theme CSS into the current Streamlit page."""
    st.markdown(DARK_THEME_CSS, unsafe_allow_html=True)


def render_sidebar():
    """Render the compact SOC v2.0 sidebar."""
    with st.sidebar:
        st.markdown("""
        <div style="padding: 6px 0 14px 0;">
            <div style="font-size: 22px; font-weight: 800; color: #00d4ff; letter-spacing: 0.5px; line-height: 1.2;">
                FL-IDS-IoT
            </div>
            <div style="font-size: 11px; font-weight: 700; color: #94a3b8; text-transform: uppercase; letter-spacing: 1.5px; margin-top: 2px;">
                SOC v2.0
            </div>
        </div>
        """, unsafe_allow_html=True)

        st.markdown("<hr style='border: none; border-top: 1px solid #1e3a5f; margin: 12px 0;'>", unsafe_allow_html=True)

        st.markdown("""
        <div style="padding-top: 10px; font-size: 11px; color: #94a3b8; line-height: 1.8;">
            <div style="display: flex; align-items: center; gap: 8px;">
                <span style="display: inline-block; width: 8px; height: 8px; background: #10b981; border-radius: 50%; box-shadow: 0 0 8px #10b981;"></span>
                <span style="font-weight: 600; color: #f1f5f9;">Besu QBFT Consensus</span>
            </div>
            <div style="margin-left: 16px; color: #64748b;">34 Classes · 5 Agents Fleet</div>
        </div>
        """, unsafe_allow_html=True)
        _model_of_the_demos()


def _model_of_the_demos():
    """Model of the demos (config/modele_demo.json, SHA-256 recomputed), shared panel of demo_soc."""
    import os
    import sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if root not in sys.path:
        sys.path.insert(0, root)
    from demo_soc.components.v2_panels import BADGE_CSS, modele_sidebar_html
    st.markdown(BADGE_CSS + modele_sidebar_html(), unsafe_allow_html=True)


def metric_card(value, label, color="#00d4ff", prefix="", suffix="", height="95px"):
    """
    Generate an animated metric card with colored top border and JS counter.
    """
    # Create deterministic numeric ID for the JS counter
    cid = f"mc_{abs(hash(str(label) + str(value))) % 10000000}"
    
    # Try parsing numeric target
    clean_val = str(value).replace('%', '').replace(',', '').strip()
    try:
        num_val = float(clean_val)
        is_float = ('.' in clean_val)
        decimals = len(clean_val.split('.')[1]) if is_float else 0
        can_animate = True
    except Exception:
        num_val = 0
        decimals = 0
        can_animate = False

    if can_animate:
        script = f"""
        <script>
        (function() {{
            const el = document.getElementById('{cid}');
            if (!el) return;
            const target = {num_val};
            const duration = 1000;
            const start = performance.now();
            function tick(now) {{
                const elapsed = now - start;
                const p = Math.min(elapsed / duration, 1.0);
                const ease = 1.0 - Math.pow(1.0 - p, 3);
                const cur = (target * ease).toFixed({decimals});
                el.innerText = '{prefix}' + cur + '{suffix}';
                if (p < 1.0) requestAnimationFrame(tick);
                else el.innerText = '{prefix}{value}{suffix}';
            }}
            requestAnimationFrame(tick);
        }})();
        </script>
        """
    else:
        script = ""

    html = f"""
    <div style="background-color: #111827; border: 1px solid #1e3a5f; border-top: 3px solid {color}; border-radius: 8px; padding: 10px 8px; height: {height}; box-shadow: 0 4px 16px rgba(0, 212, 255, 0.03); display: flex; flex-direction: column; justify-content: center; text-align: center;">
        <div id="{cid}" style="font-size: 22px; font-weight: 800; color: {color}; font-family: 'Inter', sans-serif; letter-spacing: -0.5px; line-height: 1.2;">
            {prefix}{value}{suffix}
        </div>
        <div style="font-size: 11px; font-weight: 600; color: #94a3b8; text-transform: uppercase; letter-spacing: 0.8px; margin-top: 4px; line-height: 1.2;">
            {label}
        </div>
    </div>
    {script}
    """
    return html


def agent_card(name, device, trust, is_excluded=False):
    """
    Generate an agent fleet card showing trust score and active/excluded status.
    """
    border_col = "#ef4444" if is_excluded else "#10b981"
    badge_bg = "rgba(239, 68, 68, 0.15)" if is_excluded else "rgba(16, 185, 129, 0.15)"
    badge_text = "#ef4444" if is_excluded else "#10b981"
    badge_label = "EXCLUDED" if is_excluded else "ACTIVE"
    pct = int(trust * 100) if trust <= 1.0 else int(trust / 10)
    bar_col = "#ef4444" if is_excluded else "#10b981"

    html = f"""
    <div style="background-color: #111827; border: 1px solid {border_col}; border-radius: 8px; padding: 10px 14px; margin-bottom: 7px; display: flex; align-items: center; justify-content: space-between; box-shadow: 0 2px 10px rgba(0,0,0,0.3);">
        <div style="flex: 1;">
            <div style="display: flex; align-items: center; gap: 8px;">
                <span style="font-weight: 700; font-size: 13px; color: #f1f5f9; text-transform: uppercase; letter-spacing: 0.5px;">{name}</span>
                <span style="font-size: 10px; color: #94a3b8; font-family: monospace; background: #1e3a5f; padding: 1px 6px; border-radius: 3px;">{device}</span>
            </div>
            <div style="display: flex; align-items: center; gap: 8px; margin-top: 6px;">
                <div style="flex: 1; background: #1e3a5f; height: 5px; border-radius: 3px; overflow: hidden;">
                    <div style="width: {pct}%; background: {bar_col}; height: 100%; border-radius: 3px;"></div>
                </div>
                <span style="font-size: 11px; color: {bar_col}; font-weight: 700; font-family: monospace; min-width: 32px;">{trust:.2f}</span>
            </div>
        </div>
        <div style="margin-left: 14px;">
            <span style="background: {badge_bg}; color: {badge_text}; border: 1px solid {border_col}; padding: 3px 8px; border-radius: 4px; font-size: 10px; font-weight: 800; letter-spacing: 0.8px;">
                {badge_label}
            </span>
        </div>
    </div>
    """
    return html
