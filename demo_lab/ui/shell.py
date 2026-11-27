"""
What both pages share: the top of the page (logo, navigation, light of the state, theme button, menu « ⋯ » with the model, the guided demonstration, the reset and the
legend of provenance) and the banner of the guided demonstration.
"""
import streamlit as st

from demo_lab.core import guide
from demo_lab.core import live_system as LS
from demo_lab.core import run_view as V
from demo_lab.core import state as S
from demo_lab.core.safe import log
from demo_lab.ui import console as C
from demo_lab.ui import run_html as H
from demo_lab.ui import theme as T
from demo_soc.components.badges import MODES

STATUS_S = 2.0


def _model_html() -> str:
    try:
        from src_fl import demo_v2
        m = demo_v2.modele_demo()
    except Exception as ex:                # the menu opens without it
        log("menu.model", ex)
        return ""
    n_par = f'{m["n_parametres"]:,}'.replace(",", " ")
    return (f'<div class="more-t">Modèle de détection</div><div class="more-m">{C.e(m["nom"])} · {n_par} paramètres<br>SHA-256 {C.e(m["sha256"][:12])}… {"✓" if m["sha256_ok"] else "à vérifier"}<br>'
            f'F1-macro VAL {str(round(m["f1_macro_val"], 3)).replace(".", ",")} · TEST {str(round(m["f1_macro_test"], 3)).replace(".", ",")}</div>')


def _legend_html() -> str:
    return '<div class="ds-legend"><div class="more-t">Provenance (ⓘ de chaque section)</div><div class="lg-prov">' + "".join(f"<span><b>{C.e(k)}</b>{C.e(v[1])}</span>" for k, v in MODES.items()) + "</div></div>"


def _flow_status(ss) -> dict:
    p1 = ss["p1"] if "p1" in ss else None
    if p1 is None or not p1["stream"].events:
        return {"text": "Flux arrêté — prêt", "kind": "idle", "live": False}
    if p1["running"]:
        k = p1["stream"].kpis()
        return {"text": f"Flux en cours · BENIGN rejoué · {C.e(str(k['n']))} fenêtres", "kind": "ok", "live": True}
    return {"text": "Flux en pause", "kind": "wait", "live": False}


def run_status(ss) -> dict:
    run = LS.shown_run(ss)
    return V.status_line(LS.snapshot(run) if run else None)


@st.fragment(run_every=STATUS_S)
def _pill_run():
    try:
        C.md(H.pill(run_status(st.session_state)))
    except Exception as ex:                # the light never stops the page
        log("top.status", ex)


@st.fragment(run_every=1.0)
def _pill_flow():
    C.md(H.pill(_flow_status(st.session_state)))


def top(page: str) -> None:
    ss = st.session_state
    with st.container(key="top", horizontal=True, vertical_alignment="center"):
        C.md('<div class="brand"><span class="logo"></span>IoT SOC</div>')
        with st.container(key="nav", horizontal=True, vertical_alignment="center", width="content"):
            st.page_link(S.PAGE1, label="Centre de détection")
            st.page_link(S.PAGE3, label="Système fédéré en production")
        with st.container(key="top_right", horizontal=True, vertical_alignment="center", width="content"):
            if page == S.PAGE3:
                _pill_run()
            else:
                _pill_flow()
            st.button(T.button_label(ss), key="cs_theme", on_click=T.toggle, args=(ss,), help="Changer de thème")
            with st.container(key="cs_more", width="content"):
                with st.popover("⋯", help="Démonstration guidée, réinitialisation, modèle, provenance"):
                    C.md(_model_html())
                    if st.button("🎬 Démonstration guidée", key="cs_guide", type="primary", width="stretch"):
                        st.switch_page(guide.start(ss))
                    if st.button("🔄 Réinitialiser le système", key="cs_reset_ok", width="stretch", help="Toute la console revient à l'état de départ. Aucun fichier, résultat ni service n'est touché."):
                        S.reset(ss)
                        st.switch_page(S.PAGE1)
                    C.md(_legend_html())


def guide_banner() -> None:
    """Sticky card of the guided demonstration: step, text, next step, quit."""
    g = guide.current(st.session_state)
    slot = st.empty()                      # always one slot: the page keeps its positions when the banner goes
    if not g:
        return
    i, (_, _, name, text) = g
    with slot.container(key="guide"):
        with st.container(key="guide_row", horizontal=True, vertical_alignment="center"):
            C.md(f'<div><div class="gd-n">ÉTAPE {i + 1} / {len(guide.STEPS)} · {C.e(guide.BRICKS[guide.BRICK_OF_STEP[i]][0].upper())}</div><div class="gd-t">{C.e(name)}</div><div class="gd-p">{C.e(text)}</div></div>')
            last = i + 1 == len(guide.STEPS)
            if st.button("Terminer ✓" if last else "Étape suivante ▶", key="cs_guide_next", type="primary"):
                nxt = guide.advance(st.session_state)
                if nxt:
                    st.switch_page(nxt)
                st.rerun()
            if st.button("✕", key="cs_guide_stop", help="Quitter la démonstration guidée"):
                guide.stop(st.session_state)
                st.rerun()
        C.md(f'<div class="gd-bar"><i style="width:{100 * (i + 1) / len(guide.STEPS):.0f}%"></i></div>')


def scroll_to(key: str, nonce) -> None:
    """Brings a section into view, once, for a step of the guided demonstration."""
    st.html(f'<script data-n="{C.e(str(nonce))}">var x=window.document.querySelector(".st-key-{C.e(key)}");if(x)x.scrollIntoView({{behavior:"smooth",block:"center"}});</script>', unsafe_allow_javascript=True)


def scroll_right(key: str, nonce) -> None:
    """The row of the blocks follows the newest block."""
    st.html(f'<script data-n="{C.e(str(nonce))}">var x=window.document.querySelector(".st-key-{C.e(key)}");if(x)x.scrollLeft=x.scrollWidth;</script>', unsafe_allow_javascript=True)
