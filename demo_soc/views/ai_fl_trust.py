"""PAGE 2 — AI + FL + Trust.

Provenance, strictly:
  attention of the analysed window + top-3            = LIVE (seed-42 model, same weights as the prediction)
  SHAP / PFI / fidelity / ECS / attention per class   = PRECOMPUTED (NB08a, federated MSCNN-BiLSTM-Attention model
                                                        05_final_fl_model.pth, same architecture as the main model)
  rounds / evaluation matrix / votes / consensus / trust / exclusion = EMPIRICAL REPLAY (final ledgers)
  penalty / threshold                                 = FLTrustRegistry.sol constants (PRECOMPUTED, read as text)
"""
import streamlit as st

from demo_soc.adapters import dashboard_bridge as bridge
from demo_soc.adapters import xai_bridge
from demo_soc.components import xai_fl_panels as ui
from demo_soc.components.layout import page_header
from demo_soc.services import fl_service, xai_service
from demo_soc.services import scenario_service as sc

PLAY_S = 2.0
FL_TIP = ("Calculé par NB08a sur le modèle fédéré MSCNN-BiLSTM-Attention models/05_final_fl_model.pth (même architecture que le modèle principal, "
          "poids fédérés ; pas les poids LIVE seed 42)")

page_header("PAGE 2 · INTELLIGENCE", "AI + FL + Trust",
            "Explication des détections, apprentissage fédéré et défense contre l'agent byzantin.")
ui.inject_page_css()
st.session_state.setdefault("p2_round", 1)
st.session_state.setdefault("p2_play", False)

with st.spinner("Chargement du modèle IDS, des artefacts XAI et des ledgers…"):
    bundle = bridge.load_ids_bundle()
    xai_res = xai_bridge.load_xai()
    ledgers = bridge.load_ledgers()

t1, t2, t3, t4 = st.tabs(["Détection expliquée", "SHAP / PFI", "Rounds R1 → R10", "Trust & défense byzantine"])

# ------------------------------------------------------------------------------------------ 1. Détection expliquée
with t1:
    if not bundle["ok"]:
        st.error(f"Détection NON DISPONIBLE — {bundle['error']}")
    else:
        has_last = st.session_state.get("ds_last") is not None
        src = st.radio("Fenêtre expliquée", ["page1", "manual"], key="p2_src", horizontal=True,
                       index=0 if has_last else 1,
                       format_func=lambda k: {"page1": "Dernière détection de la page 1",
                                              "manual": "Choisir une fenêtre d'un scénario"}[k])
        det = meta = None
        if src == "page1":
            if has_last:
                det, meta = st.session_state["ds_last"]
            else:
                st.info("Aucune détection en page 1 dans cette session : lancez l'analyse en page 1 ou choisissez une fenêtre.")
        else:
            labels = {s["key"]: s["label"] for s in sc.SCENARIOS}
            c1, c2 = st.columns([3, 1], vertical_alignment="bottom")
            with c1:
                key = st.selectbox("Scénario", sc.SCENARIO_KEYS, key="p2_scn", format_func=lambda k: labels[k])
            order = sc.build_order(key, bundle["y"], bundle["classes"])
            with c2:
                win = st.number_input(f"Fenêtre (1 à {len(order)})", min_value=1, max_value=len(order), value=1,
                                      step=1, key="p2_win")
            test_index = int(order[int(win) - 1])
            det = bridge.predict_window(bundle, test_index)
            meta = {"test_index": test_index, **sc.position(int(win) - 1, len(order))}
        if det is not None:
            ok = det["correct"]
            verdict = ("CORRECT", "ds-p2-ok") if ok is True else ("ERREUR DU MODÈLE", "ds-p2-bad") if ok is False else ("NON CONFIRMÉ", "ds-p2-na")
            left, right = st.columns([1.35, 1], gap="medium")
            with left:
                st.markdown(ui.title("Attention temporelle de cette fenêtre", "LIVE",
                                     tips=("Poids d'attention calculés maintenant par le modèle seed 42 (mêmes poids que la prédiction)",)),
                            unsafe_allow_html=True)
                pre = xai_service.class_attention(xai_res["xai"], det["class_name"], bundle["classes"]) if xai_res["ok"] else None
                st.plotly_chart(ui.attention_figure(list(det["attention_weights"]), pre, det["class_name"]),
                                key="p2_att")
                if pre is not None:
                    st.markdown(ui.title("Courbe pointillée : attention moyenne de la classe", "PRECOMPUTED", tips=(FL_TIP,))
                                + '<div class="ds-p2-note">Comparaison seulement : moyenne NB08a calculée sur un autre modèle '
                                  '(modèle fédéré MSCNN-BiLSTM-Attention, même architecture que le modèle principal), pas sur cette fenêtre.</div>', unsafe_allow_html=True)
                else:
                    st.markdown('<div class="ds-p2-note">Attention moyenne PRECOMPUTED de la classe : NON DISPONIBLE '
                                '(artefact absent ou ordre des classes non vérifiable).</div>', unsafe_allow_html=True)
            with right:
                st.markdown(
                    '<div class="ds-p2-box">'
                    + ui.title("Classe prédite", "LIVE", "EMPIRICAL REPLAY",
                               tips=("Prédiction calculée maintenant", "Fenêtre réelle du jeu TEST rejouée"))
                    + f'<div class="ds-p2-class" style="color:{ui.e(det["sev_color"])}">{ui.e(det["class_name"])}</div>'
                    + '<div class="ds-p2-kv">'
                    + f'<div><span class="ds-k">confiance</span><span class="ds-v">{det["confidence"]:.4f}</span></div>'
                    + f'<div><span class="ds-k">classe réelle</span><span class="ds-v">{ui.e(str(det["true_class_name"]))}</span></div>'
                    + f'<div><span class="ds-k">verdict</span><span class="ds-v {verdict[1]}">{verdict[0]}</span></div>'
                    + f'<div><span class="ds-k">fenêtre TEST</span><span class="ds-v">n° {int(meta["test_index"])}</span></div>'
                    + f'<div><span class="ds-k">pas le plus regardé</span><span class="ds-v">t{int(det["attention_argmax_t"])}</span></div>'
                    + f'<div><span class="ds-k">MITRE</span><span class="ds-v">{ui.e(str(det["mitre_id"] or "—"))}</span></div>'
                    + '</div></div>', unsafe_allow_html=True)
                st.markdown(ui.title("Top-3 des classes", "LIVE", tips=("Probabilités softmax calculées maintenant",))
                            + ui.table(["classe", "probabilité"],
                                       [[ui.e(t["class_name"]), f'{t["prob"]:.4f}'] for t in det["top3"]]),
                            unsafe_allow_html=True)

# ---------------------------------------------------------------------------------------------------- 2. SHAP / PFI
with t2:
    if not xai_res["ok"]:
        st.error(f"Artefacts XAI NON DISPONIBLES — {xai_res['error']}")
    else:
        xai = xai_res["xai"]
        st.markdown(f'<div class="ds-p2-note">Toutes les valeurs de cet onglet sont PRECOMPUTED par NB08a sur le modèle '
                    f'fédéré MSCNN-BiLSTM-Attention <b>{ui.e(xai_service.SOURCE_MODEL)}</b> (même architecture que le modèle principal), '
                    f'et non sur les poids LIVE seed 42 '
                    f'(source : {ui.e(xai_service.SOURCE_FILE)}).</div>', unsafe_allow_html=True)
        a, b = st.columns(2, gap="medium")
        shap = xai_service.top_features(xai, "feature_importance_shap")
        pfi = xai_service.top_features(xai, "feature_importance_pfi")
        with a:
            st.markdown(ui.title("SHAP global — top 10", "PRECOMPUTED", tips=(FL_TIP,)), unsafe_allow_html=True)
            if shap:
                st.plotly_chart(ui.importance_figure(shap, "Importance moyenne |SHAP|", "#00d4ff"),
                                key="p2_shap")
            else:
                st.markdown('<div class="ds-p2-note">SHAP : NON DISPONIBLE</div>', unsafe_allow_html=True)
        with b:
            st.markdown(ui.title("Permutation Feature Importance — top 10", "PRECOMPUTED", tips=(FL_TIP,)),
                        unsafe_allow_html=True)
            if pfi:
                st.plotly_chart(ui.importance_figure(pfi, "Chute de F1 quand la feature est permutée", "#8b5cf6"),
                                key="p2_pfi")
            else:
                st.markdown('<div class="ds-p2-note">PFI : NON DISPONIBLE</div>', unsafe_allow_html=True)
        c, d = st.columns(2, gap="medium")
        with c:
            fid = xai_service.fidelity_rows(xai)
            st.markdown(ui.title("Fidélité des explications (masquage des K features)", "PRECOMPUTED", tips=(FL_TIP,))
                        + (ui.table(["K", "F1 sans masque", "F1 masque SHAP", "F1 masque aléatoire", "ratio"],
                                    [[r["K"], r["F1_no_mask"], r["F1_SHAP_mask"], r["F1_random_mask"], r["Ratio"]] for r in fid])
                           if fid else '<div class="ds-p2-note">NON DISPONIBLE</div>'), unsafe_allow_html=True)
        with d:
            ec = xai_service.ecs(xai)
            st.markdown(ui.title("Cohérence des explications (ECS)", "PRECOMPUTED", tips=(FL_TIP,))
                        + (ui.table(["groupe", "ECS"], [["global", f'{ec["global"]:.4f}']]
                                    + [[ui.e(g), f"{v:.4f}"] for g, v in ec["by_group"].items()])
                           if ec else '<div class="ds-p2-note">NON DISPONIBLE</div>'), unsafe_allow_html=True)

# ------------------------------------------------------------------------------------------------ 3. Rounds R1..R10
rounds = fl_service.build_rounds(ledgers) if not ledgers.get("missing_agents") else {}
ids = sorted(rounds)


def _prev():
    st.session_state["p2_play"] = False
    st.session_state["p2_round"] = max(ids[0], st.session_state["p2_round"] - 1)


def _next():
    st.session_state["p2_play"] = False
    st.session_state["p2_round"] = min(ids[-1], st.session_state["p2_round"] + 1)


def _toggle_play():
    if not st.session_state["p2_play"] and st.session_state["p2_round"] >= ids[-1]:
        st.session_state["p2_round"] = ids[0]
    st.session_state["p2_play"] = not st.session_state["p2_play"]


@st.fragment(run_every=PLAY_S)
def rounds_panel():
    if st.session_state["p2_play"]:
        if st.session_state["p2_round"] < ids[-1]:
            st.session_state["p2_round"] += 1
        else:
            st.session_state["p2_play"] = False
    c1, c2, c3, c4 = st.columns([1, 1, 1.2, 4], vertical_alignment="bottom")
    with c1:
        st.button("◀ Précédent", key="p2_prev", on_click=_prev, width="stretch")
    with c2:
        st.button("Suivant ▶", key="p2_next", on_click=_next, width="stretch")
    with c3:
        st.button("⏸ Pause" if st.session_state["p2_play"] else "▶ Lecture", key="p2_playbtn", on_click=_toggle_play,
                  width="stretch")
    with c4:
        st.select_slider("Round", options=ids, key="p2_round", format_func=lambda r: f"R{r}")
    r = st.session_state["p2_round"]
    rd = rounds[r]
    st.markdown(ui.title(f"Round R{r}", "EMPIRICAL REPLAY",
                         tips=("Valeurs lues dans les 5 ledgers finaux du run fédéré (identiques entre ledgers)",)),
                unsafe_allow_html=True)
    left, right = st.columns([1.3, 1], gap="medium")
    with left:
        agents = sorted(set(rd["voters"] or []) | set((rd["consensus"] or {}).keys()))
        if isinstance(rd["matrix"], dict) and isinstance(rd["votes"], dict):
            st.plotly_chart(ui.matrix_figure(rd["matrix"], rd["votes"], agents), key=f"p2_mx_{r}")
        else:
            st.markdown('<div class="ds-p2-note">Matrice d\'évaluation : NON CONFIRMÉ</div>', unsafe_allow_html=True)
    with right:
        recv = fl_service.reject_votes_received(rd) or {}
        rows = []
        for a in fl_service.AGENTS:
            cons = (rd["consensus"] or {}).get(a)
            cons_html = ('<span class="ds-p2-acc">ACCEPTED</span>' if cons == "ACCEPTED" else
                         '<span class="ds-p2-rej">REJECTED</span>' if cons == "REJECTED" else
                         '<span class="ds-p2-na">exclu / absent</span>' if a in (rd["excluded"] or []) else
                         '<span class="ds-p2-na">NON CONFIRMÉ</span>')
            v = recv.get(a)
            trust = (rd["trust"] or {}).get(a) if isinstance(rd["trust"], dict) else None
            rows.append([ui.e(a), f'{v["reject"]} REJECT / {v["accept"]} ACCEPT' if v else "—", cons_html,
                         "NON CONFIRMÉ" if trust is None else f"{float(trust):.2f}"])
        st.markdown(ui.table(["agent", "votes reçus", "consensus", "trust"], rows)
                    + f'<div class="ds-p2-src">votants : {len(rd["voters"] or [])} · votes : {rd["n_votes"]} · '
                      f'exclus : {ui.e(", ".join(rd["excluded"] or []) or "aucun")} · hash du modèle global : '
                      f'{ui.e(str(rd["model_hash"])[:16]) + "…" if rd["model_hash"] else "NON CONFIRMÉ"}</div>',
                    unsafe_allow_html=True)


with t3:
    if not ids:
        st.error(f"Ledgers finaux NON DISPONIBLES — manquants : {ledgers.get('missing_agents')}")
    else:
        rounds_panel()

# ------------------------------------------------------------------------------------- 4. Trust & défense byzantine
with t4:
    if not ids:
        st.error("Ledgers finaux NON DISPONIBLES")
    else:
        consts = fl_service.read_contract_constants()
        traj = fl_service.trust_trajectories(rounds)
        excl = {a: fl_service.exclusion_round(rounds, a) for a in fl_service.AGENTS}
        st.markdown(ui.title("Trajectoires de trust R1 → R10", "EMPIRICAL REPLAY",
                             tips=("Trust lu dans les ledgers finaux",)), unsafe_allow_html=True)
        same = {}
        for ag, vals in traj.items():
            same.setdefault(tuple(vals), []).append(ag)
        overlap = [g for g in same.values() if len(g) > 1]
        st.plotly_chart(ui.trust_figure(traj, consts["threshold"], excl), key="p2_trust")
        if overlap:
            st.markdown('<div class="ds-p2-note">Courbes superposées (trajectoires identiques) : '
                        + " ; ".join(ui.e(", ".join(g)) for g in overlap) + "</div>", unsafe_allow_html=True)
        a, b = st.columns([1.2, 1], gap="medium")
        with a:
            rows = []
            for ag in fl_service.AGENTS:
                rej = [r for r in ids if ag in (rounds[r]["rejected"] or [])]
                last = traj[ag][-1]
                rows.append([ui.e(ag), ", ".join(f"R{r}" for r in rej) or "aucun",
                             f"R{excl[ag]}" if excl[ag] else "—", "NON CONFIRMÉ" if last is None else f"{float(last):.2f}"])
            st.markdown(ui.title("Rejets et exclusion par agent", "EMPIRICAL REPLAY",
                                 tips=("Rejets, exclusions et trust lus dans les ledgers finaux",))
                        + ui.table(["agent", "rejeté aux rounds", "exclu à", f"trust final (R{ids[-1]})"], rows),
                        unsafe_allow_html=True)
        with b:
            raw = consts["raw"]
            st.markdown(ui.title("Règles du contrat FLTrustRegistry", "PRECOMPUTED",
                                 tips=(f"Constantes lues dans {consts['source']} (contrat non appelé)",))
                        + ui.table(["constante", "valeur", "normalisé"],
                                   [["TRUST_SCALE", raw["TRUST_SCALE"], "1.00"],
                                    ["PENALTY", raw["PENALTY"], f'{consts["penalty"]:.2f}'],
                                    ["THRESHOLD", raw["THRESHOLD"], f'{consts["threshold"]:.2f}'],
                                    ["REWARD", raw["REWARD"], f'{consts["reward"]:.2f}']])
                        + f'<div class="ds-p2-src">source : {ui.e(consts["source"])}</div>', unsafe_allow_html=True)
