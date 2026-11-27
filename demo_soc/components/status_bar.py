"""Service status bar (display only; the measures come from services.status_service)."""
import html

import streamlit as st

from demo_soc.components.badges import badge_html
from demo_soc.services.status_service import get_service_statuses


def status_bar_html(statuses: dict) -> str:
    tiles = []
    for it in statuses["items"]:
        cls = "ok" if it["ok"] else ("na" if it["mode"] == "NON DISPONIBLE" else "off")
        tiles.append(
            f'<div class="ds-svc ds-svc-{cls}" title="{html.escape(it["detail"], quote=True)}">'
            f'<div class="ds-svc-head"><span class="ds-dot"></span>'
            f'<span class="ds-svc-name">{html.escape(it["name"])}</span></div>'
            f'<div class="ds-svc-state">{html.escape(it["state"])}</div>'
            f'<div class="ds-svc-mode">{badge_html(it["mode"], it["detail"])}</div></div>')
    return (f'<div class="ds-statusbar">{"".join(tiles)}</div>'
            f'<div class="ds-status-note">Sondes exécutées à {html.escape(statuses["checked_at"])} · '
            f'lecture seule : aucun service n\'est démarré, arrêté ou interrogé par cette application</div>')


def render_status_bar() -> None:
    st.markdown(status_bar_html(get_service_statuses()), unsafe_allow_html=True)
