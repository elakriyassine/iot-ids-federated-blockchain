"""
Display helpers of the SOC console: short titles, one sober source line per block, the detailed provenance
label in an « ⓘ provenance » tooltip (data-prov = one of the 7 labels of demo_soc/components/badges.py), KPI cards,
chips, service probes, explanation figures. Display only; values come from the callers (read in the result files or
computed now).
"""
import html
import time

import numpy as np
import streamlit as st

from demo_soc.components.badges import MODES

e = html.escape
PROBE_TTL_S = 10.0                  # service probes re-run at most every 10 s per session (time displayed)
ENGLISH = "Rapport en anglais, langue des référentiels NIST / MITRE."


def md(text: str) -> None:
    st.markdown(text, unsafe_allow_html=True)


def prov(*items) -> str:
    """« ⓘ provenance » tooltip: items = (label, explanation); label one of the 7 provenance labels."""
    for label, _ in items:
        assert label in MODES, label
    tip = " · ".join(f"{label} : {why}" for label, why in items)
    return (f'<span class="cs-prov" data-prov="{e("|".join(x for x, _ in items))}" title="{e(tip, quote=True)}">'
            "ⓘ</span>")


def src(text: str, *items) -> str:
    """One sober, true source line, small and grey, with its provenance tooltip."""
    return f'<div class="cs-src">{e(text)} {prov(*items) if items else ""}</div>'


def chip(text: str, kind: str = "ok") -> str:
    return f'<span class="cs-chip cs-chip-{kind}">{e(text)}</span>'


def table(headers, rows) -> str:
    h = "".join(f"<th>{e(str(x))}</th>" for x in headers)
    b = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="cs-tablewrap"><table class="cs-table"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'


# ------------------------------------------------------------------------------------------------ service probes
def probes(force: bool = False) -> dict:
    """{at, model, chain, llm, llm_ok}: model of the demos (SHA-256 recomputed once), v2 chain (read-only JSON-RPC),
    LLM v2 server (/health). Re-run at most every PROBE_TTL_S seconds per session; the report decides LLM v2 or
    template with a fresh probe at the click."""
    from demo_lab.core import chain_live
    from src_fl import demo_v2
    cached = st.session_state.get("cs_probes")
    if force or not cached or time.time() - cached["t"] > PROBE_TTL_S:
        try:
            model = demo_v2.modele_demo()
        except Exception:
            model = None
        health = demo_v2.sante_llm()
        cached = {"t": time.time(), "at": time.strftime("%H:%M:%S"), "model": model, "chain": chain_live.read_state(),
                  "llm": health, "llm_ok": demo_v2.llm_v2_disponible(health)}
        st.session_state["cs_probes"] = cached
    return cached


def services_html(p: dict) -> str:
    """One line per service: name, state (✓ when the service answers, otherwise the fallback actually used, in
    grey) and the line's own provenance tooltip, on the same line."""
    m, c = p["model"], p["chain"]
    rows = [("Modèle", chip("SHA ✓", "ok") if m and m["sha256_ok"] else chip("SHA à vérifier", "muted"),
             prov(("LIVE", f"SHA-256 du fichier du modèle recalculé à {p['at']} et comparé à config/modele_demo.json"))),
            ("Besu", chip(f"bloc {c['block']}", "ok") if c["ok"] else chip("preuve enregistrée", "muted"),
             prov(("LIVE", f"chaîne v2 lue en JSON-RPC à {p['at']} (bloc {c['block']})") if c["ok"] else
                  ("PRECOMPUTED", f"chaîne v2 sans réponse à {p['at']} : vérification enregistrée du run affichée"))),
            ("LLM v2", chip("prêt ✓", "ok") if p["llm_ok"] else chip("gabarit v2", "muted"),
             prov(("LIVE", f"serveur LLM v2 prêt (/health, {p['at']})") if p["llm_ok"] else
                  ("LIVE", f"serveur LLM v2 sans réponse à {p['at']} : rapport analyste par le gabarit v2")))]
    return "".join(f'<div class="cx-svc"><span>{e(n)}</span><span>{v}</span>{t}</div>' for n, v, t in rows)


# ------------------------------------------------------------------------------------------------ figures
# ------------------------------------------------------------------------------------------------ explanation
EXPL_MAX = 12                        # bounded memory: oldest explanations dropped first
ALERT_ID = "INCIDENT"                # alert identifier written in the report facts (rapports.construire_entree)


@st.cache_resource(show_spinner=False)
def xai_context():
    from src_fl import xai
    return xai.contexte_par_defaut()


def explain(window, test_index: int, true_class: str) -> dict:
    """xai.expliquer_instance of `window` (SHAP KernelExplainer of NB08a v2 + attention) and the facts of the report,
    kept in session by the SHA-256 of the window bytes."""
    import hashlib
    from collections import OrderedDict
    from src_fl import demo_v2
    w = np.ascontiguousarray(window, dtype=np.float32)
    sha = hashlib.sha256(w.tobytes()).hexdigest()
    cache = st.session_state.get("cs_expl")
    if not isinstance(cache, OrderedDict):
        cache = st.session_state["cs_expl"] = OrderedDict()
    if sha not in cache:
        t0 = time.perf_counter()
        expl, entree = demo_v2.entree_instance(w, alerte=ALERT_ID, classe_reelle=true_class, contexte=xai_context())
        cache[sha] = {"expl": expl, "entree": entree, "seconds": time.perf_counter() - t0, "window_sha": sha,
                      "test_index": int(test_index)}
        while len(cache) > EXPL_MAX:
            cache.popitem(last=False)
    cache.move_to_end(sha)
    return cache[sha]


# ------------------------------------------------------------------------------------------------ reruns
def rerun_here() -> None:
    """Rerun the fragment when it runs alone (a click inside it), the app otherwise: Streamlit refuses a
    fragment-scoped rerun during a full run of the app (guided demonstration, page switch, tests)."""
    from streamlit.runtime.scriptrunner import get_script_run_ctx
    ctx = get_script_run_ctx()
    st.rerun(scope="fragment" if ctx is not None and ctx.fragment_ids_this_run else "app")


# ------------------------------------------------------------------------------------------------ selectors
def option_labels(fmt, ids):
    """format_func of a selectbox whose options are stable internal identifiers (scenario names, falsification kinds).
    Labels are computed once; a value that is already a label (AppTest select_index passes the formatted option) or any
    unknown value is shown as text: never an exception on screen."""
    labels = {}
    for i in ids:
        try:
            labels[i] = str(fmt(i))
        except Exception:                     # noqa: BLE001 — a label must never break the page
            labels[i] = str(i)

    def format_func(x):
        return labels[x] if x in labels else str(x)
    return format_func
