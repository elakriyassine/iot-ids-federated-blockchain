"""Page « Système v2 », shared by demo_soc, demo_lab and the dashboard (display + calls, nothing written).

  1. model of the demos (config/modele_demo.json, SHA-256 recomputed) ;
  2. displayed instance: TEST window -> xai.expliquer_instance (computed now) -> facts -> incident report chosen by
     rapport_demo of fix4c_resume.json: hybrid report of the LLM v2 if its server answers (127.0.0.1:18504, started by
     hand with --modele v2_rev3), otherwise the template report, shown as such ; origin badge of every section ;
  3. multi-agent system: one round of a Docker v2 run replayed from its files (FSM states, ACL messages, decision,
     exclusion, Besu block, gas) ;
  4. verification of the run: offline recomputation, then Verify on Blockchain (v2 chain, .call() only) on click.
"""
import json
import time
from pathlib import Path

import streamlit as st

from demo_soc.components import v2_panels as V
from demo_soc.components.badges import badge_html

ROOT = Path(__file__).resolve().parents[2]
EXPLICATIONS_FIX4A = ROOT / "results" / "metrics" / "08v2_explications_alertes.json"
RAPPORTS_08E = ROOT / "results" / "llm_v2" / "fix4c" / "rapports_v2"


@st.cache_resource(show_spinner=False)
def _test_windows():
    from src_fl import modele_demo
    return modele_demo.charger_donnees()["test"]


@st.cache_resource(show_spinner=False)
def _contexte():
    from src_fl import xai
    return xai.contexte_par_defaut()


def alertes_fix4a() -> list:
    """The 30 TEST alerts (graine 42): (alerte, indice TEST, classe predite), read in
    results/metrics/08v2_explications_alertes.json (NB08a v2)."""
    e = json.loads(EXPLICATIONS_FIX4A.read_text(encoding="utf-8"))
    return [(x["alerte"], int(x["indice_test"]), x["classe_predite"]) for x in e["alertes"]]


def rapport_08e(alerte: str, empreinte: str):
    """LLM v2 report saved by 08e for the same input (PRECOMPUTED), only if the input fingerprint is identical."""
    f = RAPPORTS_08E / f"{alerte}__llm_v2.json"
    if not f.exists():
        return None
    r = json.loads(f.read_text(encoding="utf-8"))
    return r if r.get("empreinte_entree") == empreinte else None


def section_modele():
    from src_fl import demo_v2
    st.markdown(V.css() + V.modele_html(demo_v2.modele_demo()), unsafe_allow_html=True)


def bandeau_rapport(sante=None):
    """Which report the demo shows (rapport_demo, PRECOMPUTED) and whether the LLM v2 server answers (LIVE).
    Returns the /health answer used (None if the server does not answer)."""
    from src_fl import demo_v2
    sante = demo_v2.sante_llm() if sante is None else sante
    choix = demo_v2.rapport_demo()
    dispo = demo_v2.llm_v2_disponible(sante)
    st.markdown(f'<div class="v2-card"><div class="v2-t">Rapport d\'incident de la démo : '
                f'{"LLM v2 (rapport hybride)" if choix["rapport"] == "llm_v2" else "gabarits"} '
                f'{badge_html("PRECOMPUTED", "rapport_demo lu dans results/metrics/fix4c_resume.json")} '
                f'{badge_html("LIVE" if dispo else "NON DISPONIBLE", "Sonde du serveur LLM v2, 127.0.0.1:18504")}</div>'
                f'<div class="v2-k">Règle fixée avant le calcul (08e) : LLM v2 s\'il passe les 5 critères '
                f'({sum(choix["criteres"].values())}/5 passés), sinon gabarits. Serveur LLM v2 : '
                f'{"chargé" if dispo else "non chargé — le rapport sera rédigé par les gabarits"}.</div></div>',
                unsafe_allow_html=True)
    return sante


def section_instance(prefix: str, extra_choice=None):
    """extra_choice: optional (label, test_index, alerte) offered first (demo_lab: window of the Lab 1)."""
    sante = bandeau_rapport()
    options = ([extra_choice] if extra_choice else []) + \
        [(f"{a} · {c} · TEST n° {i}", i, a) for a, i, c in alertes_fix4a()]
    sel = st.selectbox("Instance affichée (fenêtre TEST)", options, format_func=lambda o: o[0], key=f"{prefix}_v2_inst")
    rapport_fenetre(prefix, int(sel[1]), sel[2], sante)


def rapport_fenetre(prefix: str, test_index: int, alerte: str = "DEMO", sante=None):
    """Button + result: explanation of TEST window n° test_index (unmodified) and incident report of the demo."""
    from src_fl import demo_v2, rapports
    if st.button("🔎 Expliquer cette instance et rédiger le rapport", key=f"{prefix}_v2_go", type="primary",
                 help="SHAP (protocole NB08a v2, environ 10 s) puis rapport : LLM v2 si son serveur répond "
                      "(environ 1 min), sinon gabarits"):
        X, y = _test_windows()
        i = int(test_index)
        from src_fl.xai import charger_noms
        classes = charger_noms()[1]
        t0 = time.perf_counter()
        with st.spinner("Explication SHAP de l'instance…"):
            expl, entree = demo_v2.entree_instance(X[i], alerte=alerte, classe_reelle=classes[int(y[i])],
                                                   contexte=_contexte())
        with st.spinner("Rédaction du rapport…"):
            rep = demo_v2.rapport_incident(entree, sante=sante)
        st.session_state[f"{prefix}_v2_res"] = {"expl": expl, "entree": entree, "rapport": rep, "indice": i,
                                                "secondes": time.perf_counter() - t0}
    res = st.session_state.get(f"{prefix}_v2_res")
    if res and res["indice"] != int(test_index):
        res = None                                    # another window was chosen: the previous result is not shown
    if not res:
        st.markdown(V.css() + '<div class="v2-k">Choisissez une instance puis cliquez « Expliquer ».</div>',
                    unsafe_allow_html=True)
        return
    st.markdown(V.css() + V.explication_html(res["expl"], res["entree"]) + V.rapport_html(res["rapport"]),
                unsafe_allow_html=True)
    ref = rapport_08e(res["entree"]["alerte"], rapports.empreinte(res["entree"]))
    if ref is not None and res["rapport"]["type"] != "llm_v2":
        with st.expander("Rapport LLM v2 enregistré par 08e pour cette même entrée (empreinte identique)"):
            st.markdown(f'{badge_html("PRECOMPUTED", "results/llm_v2/fix4c/rapports_v2, généré par 08e")} '
                        f'<span class="v2-k">contrôle : {"conforme" if ref["controle"]["conforme"] else "NON conforme"}'
                        f'</span>', unsafe_allow_html=True)
            st.code(ref["texte"], language=None)


def section_sma(prefix: str):
    from src_fl import demo_v2, runs_v2
    c1, c2 = st.columns([2, 3])
    with c1:
        sc = st.selectbox("Run multi-agents (FIX 3)", runs_v2.SCENARIOS,
                          index=runs_v2.SCENARIOS.index(demo_v2.SCENARIO_DEMO), key=f"{prefix}_v2_run")
    run = demo_v2.run(sc)
    n = len(run["registres"][runs_v2.AGREGATEUR])
    with c2:
        r = st.slider("Round", 1, n, min(7, n), key=f"{prefix}_v2_round")
    st.markdown(V.css() + V.sma_html(demo_v2.vue_sma(r, sc), run["run_id"]), unsafe_allow_html=True)
    return sc


def section_verification(prefix: str, sc: str):
    from demo_soc.adapters import chain_bridge as cb
    from src_fl import demo_v2
    st.markdown(V.css() + V.verification_html(demo_v2.verification_hors_ligne(sc)), unsafe_allow_html=True)
    key = f"{prefix}_v2_onchain"
    if st.button("Verify on Blockchain (chaîne v2, lecture seule)", key=f"{prefix}_v2_verify",
                 help="Lecture de FLTrustRegistry du run par .call() uniquement. Aucune transaction."):
        t0 = time.perf_counter()
        with st.spinner("Lecture de la chaîne v2 en lecture seule…"):
            st.session_state[key] = (sc, cb.read_snapshot(sc) | {"seconds": time.perf_counter() - t0})
    got = st.session_state.get(key)
    if not got or got[0] != sc:
        st.markdown('<div class="v2-k">La chaîne n\'a pas été lue pour ce run dans cette session : aucune valeur '
                    'on-chain n\'est affichée.</div>', unsafe_allow_html=True)
        return
    state = got[1]
    from demo_soc.services import chain_service as cs
    result = cb.verify_v2(state, cb.load_run_v2(sc), cb)
    ov = cs.overall(result)
    st.markdown(f'<div class="v2-card"><div class="v2-t">Verify on Blockchain — {V.e(sc)} '
                f'{badge_html(ov["label"]) if ov["label"] != "MISMATCH" else "MISMATCH"}</div>'
                f'<div class="v2-k">{V.e(ov["text"])} · lu à {V.e(state["read_at"])} ({state["seconds"]:.1f} s)'
                f'{" · " + V.e(str(state["snapshot"].get("reason"))) if not state["snapshot"].get("ok") else ""}'
                f'</div></div>', unsafe_allow_html=True)


def render(prefix: str, extra_choice=None):
    st.markdown("#### 1. Modèle de la démo")
    section_modele()
    st.markdown("#### 2. Instance affichée : explication et rapport d'incident")
    section_instance(prefix, extra_choice)
    st.markdown("#### 3. Système multi-agents (run Docker v2)")
    sc = section_sma(prefix)
    st.markdown("#### 4. Vérification du run")
    section_verification(prefix, sc)
