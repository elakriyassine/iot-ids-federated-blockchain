"""Page layout helpers (display only). Empty module slots are shown, never a value."""
import html

import streamlit as st

from demo_soc.components.badges import badge_html


def page_header(kicker: str, title: str, subtitle: str) -> None:
    st.markdown(
        f'<div class="ds-header"><div class="ds-kicker">{html.escape(kicker)}</div>'
        f'<h1 class="ds-title">{html.escape(title)}</h1>'
        f'<div class="ds-subtitle">{html.escape(subtitle)}</div></div>',
        unsafe_allow_html=True)


def skeleton_notice() -> None:
    st.markdown(
        '<div class="ds-notice">Squelette (Lot 1) : les modules ci-dessous sont des emplacements. '
        'Aucune valeur n\'est affichée tant que le lot correspondant n\'est pas validé.</div>',
        unsafe_allow_html=True)


def module_slot(title: str, description: str, planned_modes: tuple, lot: int) -> str:
    badges = " ".join(badge_html(m, f"Mode prévu pour ce module (Lot {lot})") for m in planned_modes)
    return (f'<div class="ds-slot"><div class="ds-slot-top"><span class="ds-slot-title">{html.escape(title)}</span>'
            f'<span class="ds-slot-lot">LOT {int(lot)}</span></div>'
            f'<div class="ds-slot-desc">{html.escape(description)}</div>'
            f'<div class="ds-slot-modes"><span class="ds-slot-label">mode prévu</span> {badges}</div>'
            f'<div class="ds-slot-empty">Module non encore livré — aucune donnée</div></div>')


def render_slots(slots: list, columns: int = 2) -> None:
    for start in range(0, len(slots), columns):
        cols = st.columns(columns, gap="medium")
        for col, slot in zip(cols, slots[start:start + columns]):
            with col:
                st.markdown(module_slot(*slot), unsafe_allow_html=True)
