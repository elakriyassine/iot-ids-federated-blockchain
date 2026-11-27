"""Système fédéré en production, second page of the console (design of the validated mock-up).

Follows a real run of the v2 runtime. The page opens at rest: a run appears when it is in progress, when this session starts it, or on demand (« Historique », ?run=<folder>).
Everything comes from core/live_system.snapshot, which only reads what its background readers already hold, through core/run_view.py: a refresh never waits for `docker stats`
or for the chain, and nothing here is a fixed value.

Top to bottom: title · 1 Pilotage (2 buttons of start, stop, history, 5 services) · band of the run · 5 tiles · 2 round in progress (7 phases, row of the rounds) · 3 learning
(scores, trust heat map, 5 cards) · 4 decision of a round (cross evaluation, consensus) · 5 network · 6 proof (row of blocks, selected block, falsification on a copy) · 7 journals.
« Revérifier » reads every round again, at once; for the 3 Docker v2 runs it also goes through the validated reader of the dashboard. Live zones: st.fragment(run_every=...).
"""
from pathlib import Path

import time

import streamlit as st

from demo_lab.core import guide
from demo_lab.core import live_launch as LN
from demo_lab.core import live_system as LS
from demo_lab.core import resources as res
from demo_lab.core import run_view as V
from demo_lab.core import tamper_v2 as T
from demo_lab.core.safe import guarded
from demo_lab.ui import console as C
from demo_lab.ui import run_html as H
from demo_lab.ui import shell
from demo_soc.adapters import chain_bridge as cb
from demo_soc.services import chain_service as cs

e = H.e
LIVE_S = 2.0               # a run in progress
REST_S = 6.0               # nothing in progress: only the services and the end of a start
SERVICES_S = 3.0
TAIL = 50                  # last FIPA-ACL messages of the journal
GUIDE_KIND = "rehash"      # falsification of the guided demo
TAMPER_AGENT = "Gateway"   # registry on which a falsification is tried
LOG_TABS = ("Événements", "Messages FIPA-ACL", "Transactions Besu")
DEFAULT_ROUNDS = 10
HISTORY_SHOWN = 10         # runs of « Historique » before « Tout afficher »
BOOT_LOG_LINES = 200       # lines of the output of the launcher read for the steps of the start
CHANNEL_TEXT = {"hash du bloc": "hash du bloc", "chaînage": "chaînage", "racine de Merkle": "racine de Merkle", "autres copies": "autres copies", "valeur on-chain": "valeur on-chain"}

if "p3" not in st.session_state:
    st.session_state["p3"] = {"verify": None, "tamper": None, "notice": {}, "hist": False, "selected": {}, "round_choice": {}, "tab": 0, "cards": {}, "n_blocks": {}, "scroll": None}
P3 = st.session_state["p3"]
ss = st.session_state


def why(f: dict) -> tuple:
    at = time.strftime("%H:%M:%S", time.localtime(f["at"])) if f["at"] else "—"
    return f["label"], f"{f['source']} ; lu à {at}"


def verify(run: str) -> None:
    """Every round compared again, now. A Docker v2 run is also read by the validated reader of the dashboard."""
    t0 = time.perf_counter()
    LS.verify_now(run)
    P3["verify"] = {"run": run, "validated": None, "at": time.strftime("%H:%M:%S")}
    name = Path(run).name
    pinned = [sc for sc in LS.R.SCENARIOS if name == f"run_{sc}"]
    if pinned:
        state = cb.read_snapshot(pinned[0])
        result = cb.verify_v2(state, cb.load_run_v2(pinned[0]), cb)
        P3["verify"]["validated"] = {"live": bool(result and result["live"]), "result": result, "at": state["read_at"],
                                     "block": state["snapshot"].get("block_number"), "seconds": time.perf_counter() - t0}


def run_from_url() -> None:
    """?run=<folder of a run>: opens the page on this run (captures of the page, a link given to someone)."""
    if "p3_run" not in ss and "run" in st.query_params:
        for x in LS.list_runs():
            if x["name"] == st.query_params["run"]:
                ss["p3_run"] = x["dir"]


run_from_url()
act = guide.pending(ss, "p3")


def guide_block(s: dict) -> int:
    """Round the guide shows: the first exclusion, else the last block."""
    rows = s["rounds"]["value"]
    return next((x["round"] for x in rows if x["nouveaux_exclus"]), rows[-1]["round"] if rows else None)


if act == "run":
    active = LS.active_run()
    if active is None or LS.waiting_click(active):          # a prestarted run has no round to show yet
        finished = LS.default_run(finished=True)
        if finished is not None:
            ss["p3_run"] = finished

C.md(H.hero("Apprentissage fédéré · consensus par vote · blockchain", "Système fédéré en production",
            "Chaque round est entraîné par les objets IoT, voté par les agents, décidé par le contrat, agrégé, scellé dans un bloc puis vérifié sur la blockchain — en direct.",
            ("5 agents SPADE", "Prosody · XMPP", "Redis", "Besu QBFT · 4 validateurs", "FLTrustRegistry")))


# ------------------------------------------------------------------------------------------------ 1. Pilotage
def system_phase(s) -> str:
    """« starting » while the real system starts, « finishing » while the launcher checks the end of a run, else None (run_view.services)."""
    state = LS.read_state_file()
    if LN.launcher.finishing(state, LS.default_sources().containers):
        return "finishing"
    return "starting" if V.booting(s, LN.launcher.running(), False) else None


def boot_of(s):
    """Steps of the start of the real system (run_view.boot_steps), or None once R1 has opened. Prestarted run before its click: its steps,
    then « ready » when every step is done and the aggregator waits before openRound of R1."""
    pre = V.prestart_of(s)
    if system_phase(s) != "starting" and not pre:
        return None
    state = LS.read_state_file() or {}
    mine = LN.launcher.running()
    started = LN.launcher.started_at if mine and not pre else state.get("debut_epoch")
    log = LN.launcher.tail(BOOT_LOG_LINES) if mine or pre else []          # the prestarted run of lancer_demo.ps1 writes in the same file
    boot = V.boot_steps(log, LS.default_sources().containers, s, started, time.time())
    if pre:
        ready = pre["ready"] and all(x["done"] for x in boot["steps"])
        boot = {**boot, "ready": ready, "ready_s": time.time() - pre["since"] if ready and pre["since"] else None}
    return boot


def active_snapshot():
    """The run in progress (the lights follow it even when the page shows a finished run while the next one is prestarted)."""
    active = LS.active_run()
    return LS.snapshot(active) if active else None


@st.fragment(run_every=SERVICES_S)
def services_panel():
    with guarded("p3.services", P3["notice"]):
        phase = system_phase(active_snapshot())
        C.md(H.services_html(V.services(LS.system_snapshot(), LS.active_run() is not None, phase)))


def open_run(folder) -> None:
    if folder is None:
        ss.pop("p3_run", None)
    else:
        ss["p3_run"] = folder
    P3["hist"] = False


def prestart_line(pre, s_active) -> str:
    """One line of « Pilotage » about the prestarted run, whatever run the page shows."""
    label = f'{LN.SCENARIO_LABELS.get(pre["scenario"], pre["scenario"])}, {pre["rounds"]} round{"s" if pre["rounds"] > 1 else ""}'
    boot = boot_of(s_active) if s_active else None
    if boot and boot.get("ready"):
        return f'<div class="launch launch-end launch-ok">{e(H.READY_TEXT)} ({e(label)}).</div>'
    done = sum(x["done"] for x in boot["steps"]) if boot else 0
    total = len(boot["steps"]) if boot else 7
    return (f'<div class="launch launch-end">Pré-démarrage du système réel ({e(label)}) : {done}/{total} étapes faites ; '
            'un clic sur « Lancer » ouvre le round 1 dès qu\'il est prêt.</div>')


@st.fragment(run_every=SERVICES_S)
def prestart_panel():
    """The line of the prestarted run, refreshed like the lights (« Pilotage » itself is drawn again only when its buttons change)."""
    with guarded("p3.prestart", P3["notice"]):
        pre = LN.prestarted(LS.read_state_file())
        if pre and not pre["launched"] and not LN.launcher.pending:
            C.md(prestart_line(pre, active_snapshot()))


def chosen_by_hand() -> None:
    """The scenario or the number of rounds changed by the presenter: they no longer follow the prestarted run."""
    P3["by_hand"] = True


def control_panel() -> None:
    state = LS.read_state_file()
    containers = LS.default_sources().containers
    ro, busy = LN.readonly(), LN.launcher.busy(state, containers)
    finishing = LN.launcher.finishing(state, containers)
    pre = LN.prestarted(state)
    pre = pre if pre and not pre["launched"] else None              # a prestarted run waiting for its click
    run = LS.shown_run(ss)
    snap = LS.snapshot(run) if run and busy else None
    waiting = V.waiting_next(snap)
    P3["controls"] = (LN.launcher.controls(state, containers, waiting), time.monotonic())
    shown = (ss["p3_scenario"] if "p3_scenario" in ss else None, ss["p3_rounds"] if "p3_rounds" in ss else None)
    if pre and not P3.get("by_hand") and shown != (pre["scenario"], pre["rounds"]):
        ss["p3_scenario"], ss["p3_rounds"] = pre["scenario"], pre["rounds"]   # not chosen by hand: the settings of the prestarted run, so that the click opens its R1
    free = not busy or pre is not None
    with st.container(key="sec_pilot"):
        C.md(H.section_head(1, "Pilotage", "une commande, un seul run à la fois", provenance=C.prov(("LIVE", f"lance demo\\lancer_systeme_reel.ps1 -Demo, et rien d'autre ; les validateurs ne sont jamais concernés ; sortie du script dans {LN.LOG_FILE.name} ; pré-démarrage : le round 1 attend le clic (continuer_R01)"))))
        left, right = st.columns([7, 5], gap="medium")
        with left:
            a, b, c = st.columns([3, 1, 2], vertical_alignment="bottom")
            first_s = {} if "p3_scenario" in ss else {"index": LN.SCENARIOS.index(LN.DEFAULT_PRESTART[0])}   # a value set by the session: no default too
            first_r = {} if "p3_rounds" in ss else {"value": DEFAULT_ROUNDS}
            scenario = a.selectbox("Scénario", list(LN.SCENARIOS), key="p3_scenario", disabled=not free, format_func=C.option_labels(LN.SCENARIO_LABELS.get, LN.SCENARIOS),
                                   on_change=chosen_by_hand, **first_s)
            rounds = b.number_input("Rounds", 1, LN.MAX_ROUNDS, key="p3_rounds", disabled=not free, on_change=chosen_by_hand, **first_r)
            c.selectbox("Mode", [LN.MODE_LABEL], key="p3_mode", disabled=True, help=LN.MODE_HELP)
            d, f, g, h = st.columns([2, 2, 1, 1], vertical_alignment="bottom")
            auto = d.button("▶ Lancer en automatique", key="p3_start", type="primary", width="stretch", disabled=ro or finishing or LN.launcher.pending is not None or (busy and not waiting and not pre))
            step = f.button("⏭ Lancer round par round", key="p3_step", width="stretch", disabled=ro or finishing or LN.launcher.pending is not None or (busy and not pre))
            stop = g.button("■ Arrêter", key="p3_stop", width="stretch", disabled=ro or not busy or finishing)
            hist = h.button("Historique", key="p3_hist", width="stretch", help="Runs terminés, ouverts seulement à la demande")
            if ro:
                C.md(f'<div class="launch">Démarrage désactivé : {LN.READONLY_ENV}=1.</div>')
            elif finishing:
                tail = LN.launcher.tail(1)
                C.md(f'<div class="launch launch-end">Run terminé : le lanceur le vérifie encore (journaux, arrêt des conteneurs, présence XMPP, vérification on-chain). '
                     f'Les boutons reviennent à la fin de ces contrôles.{" Dernière ligne : " + e(tail[-1].strip()) if tail else ""}</div>')
            elif LN.launcher.pending:
                C.md('<div class="launch launch-end">Autre scénario ou autre nombre de rounds : le run pré-démarré s\'arrête, puis le run demandé démarre normalement.</div>')
            elif pre:
                prestart_panel()
            elif LN.launcher.running() and not snap:
                tail = LN.launcher.tail(1)
                C.md(f'<div class="launch">Démarrage du système… {e(tail[-1]) if tail else ""}</div>')
            elif LN.launcher.failures >= LN.MAX_FAILURES and LN.launcher.want:
                C.md(f'<div class="launch launch-end">Pré-démarrage arrêté après {LN.launcher.failures} échecs : voir {e(LN.LOG_FILE.name)}. « Lancer » démarre un run normalement.</div>')
            try:
                if auto and waiting:
                    LN.continue_all(run)
                    st.rerun()
                elif auto or step:
                    LN.launcher.start(scenario, rounds, state, containers, step=step)
                    ss.pop("p3_run", None)
                    st.rerun()
                if stop:
                    LN.launcher.stop()
            except LN.Refused as ex:
                C.md(f'<div class="launch">{e(str(ex))}</div>')
            if hist:
                P3["hist"] = not P3["hist"]
            if P3["hist"]:
                with st.container(key="p3_hist_box"):
                    C.md(H.history_html([]))
                    if st.button("Aucun run : page au repos", key="p3_open_none", width="stretch"):
                        open_run(None)
                        st.rerun()
                    chosen = None
                    rows = LS.history_rows()
                    for x in rows if P3.get("hist_all") else rows[:HISTORY_SHOWN]:
                        if st.button(H.history_label(x), key=f"p3_open_{x['name']}", width="stretch"):
                            chosen = x["dir"]
                    if len(rows) > HISTORY_SHOWN:
                        def show_all():
                            P3["hist_all"] = not P3.get("hist_all")

                        st.button(f"Afficher les {HISTORY_SHOWN} plus récents" if P3.get("hist_all") else f"Tout afficher ({len(rows)} runs)", key="p3_hist_all", on_click=show_all)
                    if chosen:
                        open_run(chosen)
                        st.rerun()
        with right:
            services_panel()


with guarded("p3.control", P3["notice"]):
    control_panel()


# ------------------------------------------------------------------------------------------------ live part
def moved_cards(run: str, s: dict, threshold: float) -> set:
    """Agents whose status has just changed: their chip jumps once."""
    now = {x["agent"]: x["status"] for x in V.card_rows(s, threshold)}
    before = P3["cards"].get(run)
    P3["cards"][run] = now
    return {a for a, v in now.items() if before and before.get(a) != v}


def mission_part(run, s, n_planned) -> None:
    with st.container(key="sec_mission"):
        boot = boot_of(s)
        C.md(H.mission_html(s, n_planned, boot, LS.startup_history() if boot else None))
        waiting = V.waiting_next(s)
        with st.container(key="mode_row", horizontal=True, vertical_alignment="center"):
            C.md(H.mode_html(V.mode_line(s), waiting, V.identity(s)))
            if waiting:
                ready = waiting["verified"] or waiting["chain_silent"]
                if st.button(f"▶ Lancer le round {waiting['round']}", key="p3_next", type="primary", disabled=LN.readonly() or not ready):
                    try:
                        LN.continue_round(run, waiting["round"])
                    except LN.Refused as ex:
                        C.md(f'<div class="launch">{e(str(ex))}</div>')


def round_part(s, names) -> None:
    with st.container(key="sec_round"):
        p = V.phase_steps(s) if s else None
        if s is None:
            line, kind = "en attente du démarrage", "off"
        elif V.prestart_of(s):
            line, kind = ("prêt · R1 au clic", "ok") if V.prestart_of(s)["ready"] else ("pré-démarrage", "wait")
        elif s["run"]["live"] and s["progress"]["value"]["paused_round"]:
            line, kind = "en pause", "wait"
        elif s["run"]["live"] and s["progress"]["value"]["phase"]:
            line, kind = f"R{p['round']} · {s['progress']['value']['phase']} · {H.S.duration(p['elapsed_s'])}", "run"
        else:
            line, kind = f"{s['progress']['value']['rounds_done']} rounds terminés" if s["progress"]["value"]["rounds_done"] else s["run"]["status_label"], "off"
        provenance = C.prov(why(s["progress"])) if s else ""
        C.md(H.section_head(2, "Round en cours", "les 7 phases d'un round, dans l'ordre réel", H.badge(line, kind), provenance))
        C.md(H.phases_html(s, names))
        C.md(H.frise_html(s, names))


def learn_part(run, s, n_planned, threshold) -> None:
    with st.container(key="sec_learn"):
        provenance = C.prov(why(s["rounds"]), why(s["registry"])) if s else ""
        C.md(H.section_head(3, "Apprentissage", "un round par colonne, dans les deux cartes ; le cadre cyan = round en cours", provenance=provenance))
        C.md(f'<div class="figs2">{H.scores_html(s, n_planned)}{H.heat_html(s, n_planned, threshold)}</div>')
        C.md(H.cards_html(s, threshold, moved_cards(run, s, threshold) if s else frozenset()))


def decision_part(run, s) -> None:
    with st.container(key="sec_decision"):
        choice = P3["round_choice"].get(run)
        d = V.decision_of(s, choice) if s else {"round": None, "options": [], "view": None, "live": None}
        provenance = C.prov(why(s["registry"]), why(s["chain"])) if s else ""
        C.md(H.section_head(4, f"Décision du round{' R' + str(d['round']) if d['round'] else ''}", "chaque agent teste les modèles des autres sur ses données ; le contrat compte les votes", provenance=provenance))
        if d["view"] is None:
            C.md('<div class="idle">L\'évaluation croisée et le consensus se remplissent avec les votes du premier round.</div>')
            return
        with st.container(key="rsel", horizontal=True, width="content"):
            def choose_round(r):
                P3["round_choice"][run] = r

            for r in d["options"]:
                st.button(f"R{r}", key=f"p3_r_{r}", type="primary" if r == d["round"] else "secondary", on_click=choose_round, args=(r,))
        C.md(f'<div class="dec">{H.matrix_html(d)}{H.consensus_html(d, V.decision_note(s, d), V.decision_state(s, d))}</div>')


def network_part(s) -> None:
    with st.container(key="sec_net"):
        diagram, line = H.network_html(s)
        kind = "run" if s and s["run"]["live"] and s["progress"]["value"]["phase_index"] is not None else "off"
        provenance = C.prov(why(s["agents"])) if s else ""
        C.md(H.section_head(5, "Réseau", "les transferts de la phase en cours", H.badge(line, kind), provenance))
        C.md(diagram)


def run_tamper(run_now, kind, block_round) -> None:
    """« Tenter »: the falsification on a copy in memory of the registry of TAMPER_AGENT, compared with the roots of the contract already read.
    Nothing is written, no transaction is sent. Called before the page is drawn, so that the row of blocks shows it at once."""
    regs = LS.registries(run_now)
    if T.possible(regs[TAMPER_AGENT], kind) is not None:
        return
    s_now = LS.snapshot(run_now)
    known = s_now["verification"]["value"]["rounds"] if s_now["verification"]["state"] == "ok" else {}
    roots = {r: x["merkle_root"] for r, x in known.items()} or None
    cheaters = V.cheaters_of(s_now["rounds"]["value"])
    P3["tamper"] = {**T.attempt({"registres": regs}, TAMPER_AGENT, kind, roots, block_round, cheaters), "run": run_now, "selected": block_round}


def clear_tamper() -> None:
    P3["tamper"] = None


def shown_tamper(run_now, block_round):
    """The falsification shown: the one of this run, of this block and of the option chosen in the menu (never the result of another choice)."""
    t = P3["tamper"]
    kind = ss["p3_kind"] if "p3_kind" in ss else next(iter(T.KINDS))
    return t if t and (t["kind"], t["run"], t.get("selected")) == (kind, run_now, block_round) else None


def tamper_panel(run_now, block_round) -> None:
    with st.container(key="tamper"):
        regs = LS.registries(run_now)
        kind = st.selectbox("Tenter une falsification sur une copie du registre", list(T.KINDS), key="p3_kind", format_func=C.option_labels(T.KINDS.get, T.KINDS))
        reason = T.possible(regs[TAMPER_AGENT], kind)
        with st.container(key="tamper_btns", horizontal=True):
            st.button("Tenter", key="p3_tamper", disabled=reason is not None, on_click=run_tamper, args=(run_now, kind, block_round))
            t = shown_tamper(run_now, block_round)
            if t:
                st.button("Effacer la falsification", key="p3_tamper_clear", on_click=clear_tamper)
        if reason:
            C.md(f'<div class="pnote">{e(reason)}</div>')
        if t:
            C.md(H.tamper_html(t, T.CHANNELS, CHANNEL_TEXT))
        else:
            C.md('<div class="pnote">La falsification porte sur une copie en mémoire ; le registre et la chaîne ne sont jamais modifiés.</div>')


def chain_part(run, s, threshold) -> None:
    with st.container(key="sec_chain"):
        if s is None:
            C.md(H.section_head(6, "Preuve blockchain", "un bloc par round, chaîné au précédent, ancré sur Besu puis vérifié automatiquement", H.badge("aucun bloc", "off")))
            C.md('<div class="idle">Le premier bloc est créé à la fin du round 1, puis vérifié sur la blockchain.</div>')
            return
        rows = V.block_rows(s, threshold)
        ok = sum(x["state"] == "verified" for x in rows)
        badge = H.badge(f"{ok} / {len(rows)} blocs vérifiés" if rows else "aucun bloc", "ok" if rows and ok == len(rows) else "off")
        C.md(H.section_head(6, "Preuve blockchain", "un bloc par round, chaîné au précédent, ancré sur Besu puis vérifié automatiquement", badge, C.prov(why(s["registry"]), why(s["chain"]))))
        if not rows:
            C.md('<div class="idle">Le premier bloc est créé à la fin du round 1, puis vérifié sur la blockchain.</div>')
            return
        chosen = P3["selected"].get(run)
        selected = chosen if chosen in {x["round"] for x in rows} else rows[-1]["round"]
        def choose_block(r):
            P3["selected"][run] = r

        if act == "tamper":                       # the menu shows the falsification of the guided demo, drawn with its block
            ss["p3_kind"] = GUIDE_KIND
            run_tamper(run, GUIDE_KIND, selected)
        t = shown_tamper(run, selected)
        tampered = set(t["rounds"]) if t else set()
        with st.container(key="chain_row", horizontal=True):
            for b in rows:
                with st.container(key=f"blk_{b['round']}", width=190):
                    C.md(H.block_card(b, b["round"] == selected, b is rows[0], b["round"] in tampered))
                    st.button(f"R{b['round']}", key=f"p3_block_{b['round']}", on_click=choose_block, args=(b["round"],))
        if P3["n_blocks"].get(run) != len(rows):
            P3["n_blocks"][run] = len(rows)
            shell.scroll_right("chain_row", len(rows))
        left, right = st.columns([1.1, 1], gap="medium")
        with left:
            C.md(H.selected_html(next(x for x in rows if x["round"] == selected), s["registry"]["value"]))
            clicked = st.button("Revérifier maintenant", key="p3_verify", help="Lecture du contrat par .call() et eth_getLogs. Aucune transaction.")
            if clicked:
                with st.spinner("Lecture du contrat…"):
                    verify(run)
            done = P3["verify"]
            if done and done["run"] == run:
                val = done["validated"]
                if val and val["live"]:
                    ov = cs.overall(val["result"])
                    C.md(f'<div class="pnote val-ok">Lecteur validé du dashboard : {e(ov["text"])} · lu à {e(val["at"])} · bloc {e(str(val["block"]))} · {H.S.fr(val["seconds"])} s</div>')
                elif val:
                    C.md(f'<div class="pnote">Lecteur validé du dashboard : chaîne sans réponse à {e(val["at"])}.</div>')
                elif done["at"]:
                    C.md(f'<div class="pnote">Revérifié à {e(done["at"])}.</div>')
        with right:
            with guarded("p3.ledger", P3["notice"]):
                tamper_panel(run, selected)


def logs_part(s) -> None:
    with st.container(key="sec_logs"):
        C.md(H.section_head(7, "Journaux", "le plus récent en haut", provenance=C.prov(why(s["messages"]), why(s["chain"]), why(s["events"])) if s else ""))
        rows = [] if s is None else (V.log_events(s) if P3["tab"] == 0 else V.log_messages(s) if P3["tab"] == 1 else V.log_transactions(s))
        with st.container(key="logtabs", horizontal=True, vertical_alignment="center"):
            def choose_tab(i):
                P3["tab"] = i

            for i, name in enumerate(LOG_TABS):
                st.button(name, key=f"p3_tab_{i}", type="primary" if P3["tab"] == i else "secondary", on_click=choose_tab, args=(i,))
            live = bool(s and s["run"]["live"])
            C.md(f'<div class="logrt"><span class="dot {"k-ok live" if live else "k-off"}"></span>{"en direct · " if live else ""}{len(rows)} lignes</div>')
        C.md(H.log_html(rows))


def guide_step(run, s) -> None:
    """What a step of the guided demonstration opens, with the same state as the clicks of the presenter."""
    if act in ("scores", "decision", "network", "block", "tamper", "run"):
        if s is not None and act == "decision":
            P3["round_choice"][run] = guide_block(s)
        if s is not None and act == "block":
            P3["selected"][run] = guide_block(s)


def status_key(run, s) -> tuple:
    return (LN.launcher.running(), run, s["run"]["status"] if s else None, s["progress"]["value"]["paused_round"] if s else None, LS.active_run(),
            bool(V.prestart_of(s)))


def keep_prestarted(state) -> None:
    """At each refresh, the console keeps a run prestarted (core/live_launch.Launcher.keep); the R1 wait of the active run is read in the
    journal of its aggregator."""
    active = LS.active_run()
    pre = V.prestart_of(LS.snapshot(active)) if active else None
    if LN.launcher.keep(state, LS.default_sources().containers, pre["since"] if pre else None):
        st.rerun(scope="app")


live_now = LS.active_run() is not None or LN.launcher.running()


@st.fragment(run_every=LIVE_S if live_now else REST_S)
def live_panel():
    with guarded("p3.live", P3["notice"]):
        run = LS.shown_run(ss)
        if act == "block" and run:                                  # the step shows the verification: read now, not when the readers get to it
            with st.spinner("Lecture du contrat…"):
                verify(run)
        s = LS.snapshot(run, tail=TAIL) if run else None
        key = status_key(run, s)
        if P3.setdefault("status_key", key) != key:                 # once per change: the buttons follow
            P3["status_key"] = key
            st.rerun(scope="app")
        state = LS.read_state_file()
        keep_prestarted(state)
        now = LN.launcher.controls(state, LS.default_sources().containers, V.waiting_next(s))
        drawn, drawn_at = P3.get("controls", (now, 0.0))
        if LN.stale(drawn, now, drawn_at, time.monotonic()):         # buttons drawn by a run of the page that is not the last state: drawn again
            st.rerun(scope="app")
        constants = res.contract_constants()
        threshold = constants["threshold"]
        n_planned = int(ss["p3_rounds"]) if "p3_rounds" in ss else DEFAULT_ROUNDS
        names = LS.PHASES
        guide_step(run, s)
        mission_part(run, s, n_planned)
        C.md(H.tiles_html(s, constants))
        round_part(s, names)
        learn_part(run, s, n_planned, threshold)
        decision_part(run, s)
        network_part(s)
        chain_part(run, s, threshold)
        logs_part(s)
        if act:
            guide.done(ss)
            target = {"scores": "sec_learn", "decision": "sec_decision", "network": "sec_net", "block": "sec_chain", "tamper": "sec_chain"}.get(act)
            if target:
                shell.scroll_to(target, act)


live_panel()

if P3["notice"].get("text"):
    C.md(C.src(P3["notice"].pop("text")))
