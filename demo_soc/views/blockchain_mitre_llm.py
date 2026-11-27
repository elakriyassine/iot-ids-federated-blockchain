"""PAGE 3 — Blockchain + MITRE + LLM.

Design decisions:
  D1 Besu is read ONLY on the « Verify on Blockchain » click; the snapshot (block + time) is kept until the next click.
  D2 protocol code checked against the PINNED_SHA256 of the validated dashboard page (adapters/chain_bridge.py).
  D3 incident class = last page-1 detection by default, otherwise a selector; no exact expert NB08b report -> NON CONFIRMÉ.
  D4 tamper demonstration on R4..R10 only, on an in-memory copy (never the file, never Besu).
  D5 BENIGN = « aucune technique ATT&CK — trafic normal ».
  D6 NB08b gauges shown as PRECOMPUTED evaluation, never as LIVE metrics.
  The INCIDENT ANALYSIS COMPLETE banner always states the blockchain state (VERIFIED / MISMATCH / NON CONFIRMÉ).
Additional rules:
  A changing the ledger or the round clears the previous tamper result at once; a new result only after the click.
  B the NB08b report is rendered as Markdown (titles, bold, sections) from its exact text: not one word changed; only
    the '$' sign is escaped (never a formula) and line breaks are kept as Markdown hard breaks.
v2: the chain state and « Verify on Blockchain » concern the Docker v2 run of the demos on the v2 chain
(references = registry of the run, Merkle roots recomputed now; agent names = addresses of the v2 network). The tamper
demonstration and the Besu metrics remain those of the v1 run (historical, labelled as such).
"""
import streamlit as st

from demo_soc.adapters import chain_bridge as cb
from demo_soc.adapters import dashboard_bridge as bridge
from demo_soc.components import chain_panels as ui
from demo_soc.components import v2_panels as V2
from demo_soc.components.badges import badge_html
from demo_soc.components.layout import page_header
from demo_soc.services import chain_service as cs
from demo_soc.services import scenario_service as sc

e = ui.e


def _clear_tamper() -> None:
    """A new ledger / round selection invalidates the previous tamper result."""
    st.session_state["p3_tamper"] = None


def _markdown_verbatim(text: str) -> str:
    """Exact NB08b text for st.markdown. Not one word changes: '$' is escaped (never a LaTeX formula) and
    each line break is kept as a Markdown hard break (two spaces before it), so lines are not merged."""
    return str(text).replace("$", "\\$").replace("\n", "  \n")

page_header("PAGE 3 · PREUVE ET RÉPONSE", "Blockchain + MITRE + LLM",
            "Vérification on-chain en lecture seule, intégrité des blocs, cartographie ATT&CK et rapport SOC.")
ui.inject_page_css()
st.session_state.setdefault("p3_state", None)
st.session_state.setdefault("p3_reads", 0)
st.session_state.setdefault("p3_tamper", None)

with st.spinner("Chargement des ledgers, du code du protocole et des artefacts…"):
    ledgers = bridge.load_ledgers()
    proto = cb.load_protocol()
    art = cb.load_chain_artefacts()
audit = art["besu_audit"]
run_v2 = cb.load_run_v2()                                    # run Docker v2 de la demo, chaine v2
refs = run_v2["refs"]["rounds"] if run_v2["ok"] else None

# ---------------------------------------------------------------------------- Verify on Blockchain (decision D1)
c1, c2 = st.columns([1, 3], vertical_alignment="center")
with c1:
    clicked = st.button("Verify on Blockchain", key="p3_verify", type="primary", width="stretch",
                        help="Lecture de FLTrustRegistry par .call() uniquement (environ 15 s). Aucune transaction.")
if clicked:
    with st.spinner("Lecture de Besu en lecture seule (environ 15 s)…"):
        st.session_state["p3_state"] = cb.read_snapshot()
        st.session_state["p3_reads"] += 1
state = st.session_state["p3_state"]
snap = state["snapshot"] if state else None
live = cs.is_live(snap)
result = cb.verify_v2(state, run_v2, cb)
with c2:
    if not state:
        st.markdown(ui.note("Besu n'a pas encore été lu dans cette session : aucune valeur on-chain n'est affichée."),
                    unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="ds-p3-note">Dernière lecture : {e(state["read_at"])} · '
                    f'{badge_html(cb.snapshot_label(snap), str(snap.get("reason") or ""))} · RPC {e(cb.rpc_state(snap))}'
                    f'{" · bloc " + e(str(snap.get("block_number"))) if live else ""}</div>', unsafe_allow_html=True)
banner_slot = st.empty()

t1, t2, t3, t4, t5 = st.tabs(["Réseau Besu", "Verify on Blockchain", "Falsification", "MITRE + rapport SOC",
                              "Métriques Besu"])

# ------------------------------------------------------------------------------------------------ 1. Réseau Besu
with t1:
    names = {str(a).lower(): n for n, a in run_v2["refs"]["adresses"].items()} if run_v2["ok"] else {}
    if live:
        st.markdown(ui.title("État lu maintenant sur la chaîne v2", "ON-CHAIN READ-ONLY",
                             tips=("Lu par .call() via le lecteur du dashboard (interpréteur env_v2)",)), unsafe_allow_html=True)
        st.markdown(ui.box(ui.kv([("chaîne (chainId)", snap.get("chain_id")), ("bloc lu", snap.get("block_number")),
                                  ("client", snap.get("client_version")), ("contrat", snap.get("contract_address")),
                                  ("code du contrat présent", snap.get("code_present")),
                                  ("round courant (currentRound)", snap.get("current_round"))])), unsafe_allow_html=True)
        last = str(snap.get("current_round"))
        rows = [[e(names.get(str(a.get("address", "")).lower(), "inconnu")), e(str(a.get("address"))),
                 e(f"{a.get('trust')} / 1000"), e("oui" if a.get("excluded") else "non"),
                 e("oui" if (a.get("active_in_round") or {}).get(last) else "non")] for a in snap.get("agents") or []]
        st.markdown(ui.title("Agents enregistrés dans FLTrustRegistry", "ON-CHAIN READ-ONLY"), unsafe_allow_html=True)
        st.markdown(ui.table(["agent", "adresse", "trust (getTrust)", "exclu (isExcluded)", f"actif au R{last}"], rows)
                    + ui.note("Noms des agents : adresses du réseau v2 (docker/besu/network_config.json)."),
                    unsafe_allow_html=True)
    else:
        why = "Besu n'a pas encore été lu (cliquez « Verify on Blockchain »)." if not state else \
            f"Lecture impossible : {snap.get('reason')}"
        st.markdown(ui.title("État on-chain", "NON CONFIRMÉ") + ui.note(why), unsafe_allow_html=True)
        if audit:
            st.markdown(ui.title("Run v1 (historique) : audit on-chain sauvegardé (lecture Besu passée, 18/09/2026)",
                                 "PRECOMPUTED"),
                        unsafe_allow_html=True)
            st.markdown(ui.box(ui.kv([("contrat", audit.get("contract_address")), ("round courant", audit.get("current_round")),
                                      ("audité le", audit.get("audited_at")), ("bloc de déploiement", audit.get("deployment_block"))])),
                        unsafe_allow_html=True)
            rows = [[e(n), e(str(v.get("address"))), e(f"{v.get('trust')} / 1000"), e("oui" if v.get("excluded") else "non")]
                    for n, v in (audit.get("agents_final") or {}).items()]
            st.markdown(ui.table(["agent", "adresse", "trust", "exclu"], rows), unsafe_allow_html=True)
    st.markdown(ui.title("Validateurs QBFT déclarés", "PRECOMPUTED",
                         tips=("Configuration docker-compose-besu.yml, pas un état live",))
                + ui.note(", ".join(cb.declared_validators()) + " — configuration du réseau (l'état des conteneurs "
                          "n'est pas lu ; la barre d'état ne sonde que le port RPC)."), unsafe_allow_html=True)

# ---------------------------------------------------------------------------------------- 2. Verify on Blockchain
with t2:
    if refs is None:
        st.markdown(ui.title("Références locales", "NON CONFIRMÉ") + ui.note(f"Run v2 illisible : {run_v2['error']}"),
                    unsafe_allow_html=True)
    else:
        st.markdown(ui.title(f"Références locales du run v2 {run_v2['refs']['scenario']} recalculées maintenant", "LIVE",
                             "EMPIRICAL REPLAY",
                             tips=("Racines de Merkle et re-hash du modèle final recalculés dans cette session",
                                   "Registres des 6 processus du run FIX 3"))
                    + ui.note(f"Racine de Merkle = feuilles du bloc du round (mises à jour, votes, consensus, confiance, "
                              f"exclusions, poids, modèle global), recalculée depuis le registre. Contrat du run : "
                              f"{run_v2['refs']['contrat']}. Re-hash de modele_final.safetensors : "
                              f"0x{run_v2['refs']['rehash_final']}"), unsafe_allow_html=True)
    if not state:
        st.info("Cliquez « Verify on Blockchain » pour comparer ces références avec la chaîne.")
    elif result is not None and live:
        c = result["counts"]
        st.markdown(ui.title(f"Comparaison avec la chaîne — bloc {snap.get('block_number')}, lu à {state['read_at']}",
                             "ON-CHAIN READ-ONLY")
                    + ui.note(" · ".join(f"{k} : {v}" for k, v in sorted(c.items())) + f" · total {result['total']}"),
                    unsafe_allow_html=True)
        rows = []
        for r, items in result["rounds"].items():
            d = dict(items)
            act = [x for n, x in items if n.startswith("wasActiveInRound")]
            ok_act = sum(1 for x in act if x["label"] == cs.VERIFIED)
            sr = (snap.get("rounds") or {}).get(str(r)) or {}
            rows.append([f"R{r}", ui.short(cs.hx(sr.get("roundMerkleRoot"))), ui.short(refs[r]["root"]),
                         ui.result_chip(d["roundMerkleRoot = racine canonique"]["label"]),
                         ui.short(cs.hx(sr.get("roundGlobalModelHash"))),
                         ui.result_chip(d["roundGlobalModelHash = hash du ledger"]["label"]),
                         " ".join(ui.result_chip(d[k]["label"]) for k in ("roundActiveCount", "roundVoteCount", "roundExpectedVoteCount")),
                         f"{ok_act}/{len(act)}"])
        st.markdown(ui.table(["round", "Merkle on-chain", "racine canonique (LIVE)", "Merkle", "hash modèle on-chain",
                              "modèle", "actifs · votes · attendus", "wasActiveInRound"], rows), unsafe_allow_html=True)
        extra = [(n, x) for n, x in result["rounds"][result["last_round"]] if "re-hash" in n] + result["final"]
        st.markdown(ui.title(f"État final (R{result['last_round']}) et re-hash du modèle", "ON-CHAIN READ-ONLY")
                    + ui.table(["vérification", "valeur on-chain", "valeur locale", "résultat"],
                               [[e(n), e(str(x.get("live"))), e(str(x.get("local"))), ui.result_chip(x["label"])]
                                for n, x in extra]), unsafe_allow_html=True)
        bad = [(r, n, x) for r, items in result["rounds"].items() for n, x in items if x["label"] != cs.VERIFIED]
        if bad:
            st.markdown(ui.table(["round", "vérification", "on-chain", "local", "résultat"],
                                 [[f"R{r}", e(n), e(str(x.get("live"))), e(str(x.get("local"))), ui.result_chip(x["label"])]
                                  for r, n, x in bad]), unsafe_allow_html=True)
    else:
        st.markdown(ui.title("Comparaison avec la chaîne", "NON CONFIRMÉ")
                    + ui.note(f"Besu non lisible (lu à {state['read_at']}) : {snap.get('reason')}. Aucune valeur n'est "
                              "déclarée vérifiée sur la chaîne."), unsafe_allow_html=True)
        if run_v2["ok"]:
            st.markdown(V2.css() + V2.verification_html(run_v2["offline"])
                        + ui.note("Ceci n'est pas une vérification on-chain : c'est la cohérence avec la vérification "
                                  "enregistrée à la fin du run."), unsafe_allow_html=True)

# --------------------------------------------------------------------------------------------- 3. Falsification
with t3:
    st.markdown(ui.title("Run v1 (historique) — falsification d'un bloc sur une copie en mémoire", "LIVE",
                         tips=("Copie profonde en mémoire : ni le fichier ni Besu ne sont modifiés",))
                + ui.note("L'attaquant « réhabilite » l'agent byzantin : le trust de jetson est remis à 1.0 dans un bloc "
                          "du ledger choisi. Rounds R4 à R10 uniquement (avant R4, ce trust vaut déjà 1.0)."),
                unsafe_allow_html=True)
    f1, f2, f3 = st.columns([1, 1, 1], vertical_alignment="bottom")
    with f1:
        agent = st.selectbox("Ledger", cs.AGENTS, index=cs.AGENTS.index(cs.TAMPER_AGENT), key="p3_t_agent",
                             on_change=_clear_tamper)
    with f2:
        rnd = st.selectbox("Round", cs.TAMPER_ROUNDS, key="p3_t_round", format_func=lambda r: f"R{r}",
                           on_change=_clear_tamper)
    with f3:
        if st.button("Falsifier la copie", key="p3_t_go", width="stretch"):
            st.session_state["p3_tamper"] = (agent, int(rnd))
    if st.session_state["p3_tamper"] and st.session_state["p3_tamper"] != (agent, int(rnd)):
        st.session_state["p3_tamper"] = None  # never show a result that does not match the selectors
    if not st.session_state["p3_tamper"]:
        st.markdown(ui.note("Choisissez un ledger et un round, puis cliquez « Falsifier la copie »."),
                    unsafe_allow_html=True)
    if st.session_state["p3_tamper"] and not ledgers["missing_agents"]:
        ag, rn = st.session_state["p3_tamper"]
        info = ledgers["agents"][ag]
        before = cb.file_sha(info["path"])
        if live:
            anchored = ((snap.get("rounds") or {}).get(str(rn)) or {}).get("roundMerkleRoot")
            anchored_label, anchored_txt = "ON-CHAIN READ-ONLY", "la racine lue sur la chaîne"
        elif audit:
            anchored = ((audit.get("rounds") or {}).get(str(rn)) or {}).get("canonical_merkle_root")
            anchored_label, anchored_txt = "PRECOMPUTED", "la racine de l'audit sauvegardé (Besu non lu)"
        else:
            anchored, anchored_label, anchored_txt = None, "NON CONFIRMÉ", "aucune racine ancrée disponible"
        t = cs.tamper(info["chain"], rn, cb.verify_chain, cb.hash_block, proto["merkle_fn"],
                      ledgers["rounds"][rn]["global"], anchored)
        s1 = t["step1"][0] if t["step1"] else None
        s2 = t["step2"][0] if t["step2"] else None
        html_steps = ui.step(1, f"Ledger {ag}, bloc {t['index']} (R{rn}) : trust de jetson {float(t['old']):.4g} → {float(t['new']):.1f}, hash "
                                f"stocké conservé — bloc {s1['index'] if s1 else '—'} invalide (hash recalculé ≠ hash stocké)",
                             bool(s1) and s1["hash_valid"] is False)
        if t["is_last"]:
            html_steps += ui.step(2, "Hash du bloc recalculé par l'attaquant : c'est le dernier bloc, aucun bloc suivant "
                                     "ne permet de voir la rupture dans la chaîne locale", None)
        else:
            html_steps += ui.step(2, f"Hash du bloc recalculé par l'attaquant : le bloc suivant ({s2['index'] if s2 else '—'}) "
                                     "ne pointe plus vers lui (previous_hash rompu)",
                                  bool(s2) and s2["previous_hash_valid"] is False)
        html_steps += ui.step(3, f"Racine canonique de la copie falsifiée {ui.short(t['tampered_root'])} comparée à "
                                 f"{anchored_txt} {ui.short(t['anchored_root'])}", t["root_differs"])
        after = cb.file_sha(info["path"])
        st.markdown(ui.box(html_steps) + ui.title("Racine de référence", anchored_label)
                    + ui.note(f"Fichier du ledger sur disque : SHA-256 {before[:16]}… avant, {after[:16]}… après — "
                              f"{'inchangé' if before == after else 'MODIFIÉ'}."), unsafe_allow_html=True)

# --------------------------------------------------------------------------------------- 4. MITRE + rapport SOC
classes = [s["class"] for s in sc.SCENARIOS if s["kind"] == "class"]
has_last = st.session_state.get("ds_last") is not None
with t4:
    src = st.radio("Classe de l'incident", ["page1", "manual"], key="p3_src", horizontal=True, index=0 if has_last else 1,
                   format_func=lambda k: {"page1": "Dernière détection de la page 1", "manual": "Choisir une classe"}[k])
    cls = None
    if src == "page1":
        if has_last:
            det, meta = st.session_state["ds_last"]
            cls = str(det["class_name"])
            st.markdown(ui.note(f"Détection LIVE de la page 1 : fenêtre TEST n° {meta.get('test_index')} → {cls}"),
                        unsafe_allow_html=True)
        else:
            st.info("Aucune détection en page 1 dans cette session : lancez l'analyse en page 1 ou choisissez une classe.")
    else:
        cls = st.selectbox("Classe", classes, key="p3_cls")
    llm = art["llm_results"] or {}
    mv = None
    if cls:
        rep = cb.select_report(llm.get("comparisons") or [], cls)
        mv = cs.mitre_view(cls, rep, cb.get_mitre_info, cb.MITRE_PROVENANCE)
        left, right = st.columns([1, 1.4], gap="medium")
        with left:
            st.markdown(ui.title("MITRE ATT&CK canonique", "LIVE",
                                 tips=("Résolution maintenant avec la table canonique du dashboard (étape 7.13)",)),
                        unsafe_allow_html=True)
            if mv["benign"]:
                st.markdown(ui.box('<div class="ds-p3-mitre">aucune technique ATT&amp;CK — trafic normal</div>'),
                            unsafe_allow_html=True)
            else:
                prov = mv["provenance"] or {}
                st.markdown(ui.box(f'<div class="ds-p3-mitre">{e(str(mv["canonical_id"]))}</div>'
                                   + ui.note(f"{mv['canonical_name']}"
                                             + (f" · confiance {prov.get('confidence')} · {prov.get('attack_url')}" if prov else ""))),
                            unsafe_allow_html=True)
            st.markdown(ui.title("Génération LLM en direct", "NON DISPONIBLE",
                                 tips=("Modèle TinyLlama / peft absents de cette installation (audit Lot 0-bis)",)),
                        unsafe_allow_html=True)
            g = cs.gauges(llm)
            st.markdown(ui.title("Évaluation NB08b du modèle de rapport", "PRECOMPUTED",
                                 tips=("Évaluation NB08b sauvegardée — ce ne sont pas des métriques LIVE",))
                        + ui.box(ui.compare_bar("Couverture MITRE des rapports", *g["mitre"], unit="%")
                                 + ui.compare_bar("Conformité NIST (moyenne)", *g["nist"]))
                        + ui.note("Évaluation NB08b sauvegardée (jeu de test du notebook) — jamais recalculée ici."),
                        unsafe_allow_html=True)
        with right:
            if mv["report"] is None:
                st.markdown(ui.title("Rapport SOC", "NON CONFIRMÉ")
                            + ui.note(f"Aucun rapport expert NB08b pour la classe exacte {cls} : aucun rapport de "
                                      "substitution n'est affiché."), unsafe_allow_html=True)
            else:
                r = mv["report"]
                state_txt = "" if mv["benign"] and mv["saved_id"] is None else \
                    f" · MITRE du rapport {mv['saved_id']} → {mv['state']}"
                st.markdown(ui.title(f"Rapport SOC NB08b — {r.get('incident_id')} (expert){state_txt}", "PRECOMPUTED",
                                     tips=("Rapport généré par NB08b (TinyLlama QLoRA), affiché sans modification",))
                            + (ui.note(mv["note"]) if mv["note"] else ""), unsafe_allow_html=True)
                with st.container(border=True, height=460, key="p3_report_box"):
                    st.markdown(_markdown_verbatim(r.get("response_ft")))

# ------------------------------------------------------------------------------------------- 5. Métriques Besu
with t5:
    mt = cs.metrics_view(art["besu_metrics"])
    gm = mt["global"]
    st.markdown(ui.title("Run v1 (historique) — transactions (module de métriques de l'Aggregator)", "PRECOMPUTED",
                         tips=(f"Export du {mt['exported_at']}",))
                + ui.box(ui.kv([("transactions", gm["total_transactions"]), ("réussies", gm["successful_transactions"]),
                                ("échouées", gm["failed_transactions"]), ("taux de succès", f"{gm['success_rate']} %"),
                                ("gas total", gm["total_gas_used"]), ("latence moyenne", f"{gm['avg_tx_latency_ms']} ms")])),
                unsafe_allow_html=True)
    rows = [[f"R{x['round']}", e(str(x["tx_count"])), e(str(x["successful_tx"])), e(str(x["gas_used"])),
             e(str(x["avg_latency_ms"])), e(str(x["max_latency_ms"])),
             e("–".join(str(b) for b in (x["block_span"] or [])))] for x in mt["rounds"]]
    st.markdown(ui.table(["round", "tx", "réussies", "gas", "latence moy. (ms)", "latence max (ms)", "blocs"], rows)
                + ui.note("Champs vides dans les 10 rounds, non affichés : " + ", ".join(mt["empty"]) + ". Les votes et "
                          "hashes enregistrés on-chain sont vérifiés dans l'onglet « Verify on Blockchain »."),
                unsafe_allow_html=True)

# --------------------------------------------------------------------------- banner (always states the chain state)
incident = {"class_name": cls,
            "mitre": "aucune technique (trafic normal)" if mv and mv["benign"] else (mv["canonical_id"] if mv else "—"),
            "report_label": ("PRECOMPUTED" if mv and mv["report"] is not None else "NON CONFIRMÉ")}
banner_slot.markdown(ui.banner(cs.banner(state, result, incident)), unsafe_allow_html=True)
