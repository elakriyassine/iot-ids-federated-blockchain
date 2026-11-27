"""
Theme of the SOC console: the dark SOC theme of demo_soc (imported, never copied) and lab.css (console blocks, no
dimming of stale elements), plus the colour of each agent of the federation. Other display helpers: ui/console.py.
"""
from pathlib import Path

import streamlit as st

from demo_lab.core import resources  # noqa: F401  (project root on sys.path, dashboard/ first)
from demo_soc.components.theme import inject_css as inject_soc_css

LAB_CSS = Path(__file__).resolve().parents[1] / "assets" / "lab.css"
PRESENTATION_CSS = LAB_CSS.with_name("presentation.css")
AGENT_COLORS = {"ESP32": "#00d4ff", "RPi_Zero": "#8b5cf6", "RPi_3": "#10b981", "Jetson_Nano": "#ec4899",
                "Gateway": "#f59e0b"}


def inject_css() -> None:
    inject_soc_css()
    st.markdown(f"<style>{LAB_CSS.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def inject_presentation_css() -> None:
    """Mode présentation: larger type, secondary technical details folded (video projector)."""
    st.markdown(f"<style>{PRESENTATION_CSS.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
