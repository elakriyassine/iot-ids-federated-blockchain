"""Page 1 — Centre de détection (design of the validated mock-up).

In this order: title; 1 Flux: ▶ / ⏸, target of the injection grouped by family, size of the attack (1 to 30 windows), Injecter, band of numbers; 2 Trafic en direct: columns of the
last 30 seconds with the injection zones, alerts by family; 3 Alertes: all of them, newest on top; 4 Enquête in 3 steps: Détection, Explication (SHAP top 10 and occlusion of the window,
both computed now), Rapport (analyst SOC only: LLM v2 section by section with its steps, template v2 when its server does not answer; download of the report as displayed).
The page opens at rest. An alert is chosen by its number and stays pinned while the table goes on; the first alert of an injection pins itself when nothing is pinned. No
precomputed comparison on this page, the attention weights are not shown as an explanation, one report card only. The explanation is computed only when its step is open.
Traffic: real TEST windows of CICIoT2023 streamed one by one (core/traffic.py: BENIGN windows, and the injected attack), detected now by the model of config/modele_demo.json. The
live zone is an st.fragment refreshed while the traffic runs.
"""
import time

import numpy as np
import streamlit as st

from demo_lab.core import guide
from demo_lab.core import llm_stream
from demo_lab.core import occlusion as oc
from demo_lab.core import report_v2 as rv
from demo_lab.core import resources as res
from demo_lab.core import traffic as tf
from demo_lab.core.safe import guarded
from demo_lab.ui import console as C
from demo_lab.ui import detect_html as D
from demo_lab.ui import run_html as H
from demo_lab.ui import shell
from demo_lab.ui import style as S

e = S.e
TICK_S = 0.5             # refresh period of the live zone while the traffic runs
PER_TICK = 2             # windows detected per refresh (about 4 windows / s)
GUIDE_TARGET = "DDoS"    # family injected by the guided demo (classes of the F1 rule)
MAX_SEARCH = 80          # windows streamed at most by the guided demo to reach an alert
NEW_ALERT_S = 1.5        # an alert stays lit that long after it was detected
TABS = ("1 · Détection", "2 · Explication", "3 · Rapport")
GUIDE_SCROLL = {"inject": "sec_traffic", "analyze": "sec_case", "report": "sec_case"}
FLOW_TIP = "Trafic de démonstration tiré du jeu de test, classé en direct par le modèle."    # the only text of the ⓘ of « Flux »
SHOW_OCCLUSION = False   # bloc « Occlusion de la fenêtre (top 10) » masqué ; True pour le réafficher (le calcul reste fait)

bundle = res.ids_bundle()
f1r = res.class_f1()
y, classes = np.asarray(bundle["y"]).astype(int), bundle["classes"]
counts = {c: int((y == i).sum()) for i, c in enumerate(classes)}
classified = res.classified_windows()             # windows well / badly classified by the model (cache checked against it)
eligible = tf.eligible_classes(f1r["f1"], counts, classified["right"])
TARGETS = [f"{k}:{n}" for k, n in tf.targets(eligible, classified["right"])]
names = res.feature_names()
if "p1" not in st.session_state:
    st.session_state["p1"] = {"stream": tf.Stream(y, classes, eligible, wrong=classified["wrong"]), "running": False, "selected": None, "subject": None, "tab": 0, "target": f"family:{next(iter(eligible))}",
                              "notice": {}, "injected_at": 0, "seen": None, "size": tf.BURST}
P1 = st.session_state["p1"]
stream = P1["stream"]


def predict(i):
    return res.predict_window(bundle, i)


def last_alert():
    al = stream.alerts()
    return al[-1] if al else None


def of_last_injection(ev: dict) -> bool:
    """A window of the last injection (a false positive of the background is never « the alert of the injection »)."""
    return bool(stream.injections) and ev["injection"] == len(stream.injections) - 1


def guide_alert():
    """Guided demo: the latest alert of the family it has injected; a false alarm that came after it is not the story of this step."""
    al = [a for a in stream.alerts() if tf.family_of(a["class_name"]) == GUIDE_TARGET]
    return al[-1] if al else last_alert()


def until_alert():
    """Guided demo: stream until an alert of the injected burst is detected (bounded)."""
    for _ in range(MAX_SEARCH):
        if any(of_last_injection(a) for a in stream.alerts()):
            return
        pin_first_alert(stream.step(predict))


def investigate(ev: dict) -> None:
    """The alert chosen, by its number. The traffic goes on: only « Pause du flux » stops it."""
    P1["selected"] = ev["n"]
    P1["subject"] = {"n": ev["n"], "test_index": ev["test_index"], "true_class": ev["true_class"], "class_name": ev["class_name"],
                     "label": f"alerte n° {ev['n']} · {ev['class_name']}"}


def pin_first_alert(ev: dict) -> bool:
    """The first alert of an injection pins itself if nothing is pinned. An alert of the background traffic does not."""
    if ev["alert"] and P1["selected"] is None and of_last_injection(ev):
        investigate(ev)
        return True
    return False


def target_label(t: str) -> str:
    kind, name = t.split(":", 1)
    if kind == "family":
        return f"{name} — famille"
    return f"{tf.family_of(name)} › {name}"


def inject(t: str, n: int) -> None:
    stream.inject(t.split(":", 1)[1], n=n)
    P1["target"], P1["injected_at"], P1["running"] = t, len(stream.events), True


def toggle() -> None:
    P1["running"] = not P1["running"]


def windows_label(n: int) -> str:
    return f"{n} fenêtre{'s' if n > 1 else ''}"


# ------------------------------------------------------------------------------------------------ guided demo
act = guide.pending(st.session_state, "p1")
if act:
    with guarded(f"guide.{act}", P1["notice"]):
        if act == "start":
            P1["running"] = True
            for _ in range(6):
                pin_first_alert(stream.step(predict))
        elif act == "inject":
            inject(f"family:{GUIDE_TARGET}", tf.BURST)
            until_alert()
        elif act == "analyze":
            until_alert()
            P1["running"] = False
            P1["tab"] = 1
            investigate(guide_alert())
        elif act == "report":
            P1["running"], P1["auto_report"] = False, True
            P1["tab"] = 2
    guide.done(st.session_state)

size = int(st.session_state["p1_size"]) if "p1_size" in st.session_state else P1["size"]
C.md(H.hero("Détection · explication · rapport", "Centre de détection",
            f"Le flux rejoue du trafic normal (fenêtres BENIGN du jeu de test CICIoT2023) ; chaque fenêtre est classée en direct par le modèle MSCNN-BiLSTM-Attention. "
            f"« Injecter » ajoute {windows_label(size)} d'attaque : l'alerte s'explique (SHAP) et donne un rapport d'incident."))

# ------------------------------------------------------------------------------------------------ 1. flux
with st.container(key="sec_flow"):
    C.md(H.section_head(1, "Flux", "démarrer, injecter une attaque, observer", provenance=C.prov(("LIVE", FLOW_TIP))))
    c1, c2, c3, c4 = st.columns([1.3, 2.6, 1.7, 1.5], vertical_alignment="bottom")
    c1.button("⏸ Pause du flux" if P1["running"] else "▶ Reprendre le flux" if stream.events else "▶ Démarrer le flux", key="p1_play", type="primary",
              width="stretch", on_click=toggle, help="En pause, le tableau ne bouge plus : on enquête au calme.")
    target = c2.selectbox("Attaque à injecter", TARGETS, key="p1_target", index=TARGETS.index(P1["target"]) if P1["target"] in TARGETS else 0, format_func=C.option_labels(target_label, TARGETS))
    size = c3.slider(f"Taille de l'attaque : {windows_label(size)}", tf.BURST_MIN, tf.BURST_MAX, P1["size"], key="p1_size", help="Nombre de fenêtres d'attaque à injecter")
    P1["size"] = int(size)
    if c4.button(f"☣ Injecter ({windows_label(int(size))})", key="p1_inject", width="stretch", disabled=not P1["running"]):
        with guarded("p1.inject", P1["notice"]):
            inject(target, int(size))
    flow_band = st.empty()


# ------------------------------------------------------------------------------------------------ live zone
@st.fragment(run_every=TICK_S if P1["running"] else None)
def live():
    with guarded("p1.live", P1["notice"]):
        pinned_now = False
        token = object()
        if P1["running"] and P1.setdefault("stepping", token) is token:     # two refreshes can overlap; one steps the stream (atomic setdefault)
            try:
                for _ in range(PER_TICK):
                    pinned_now = pin_first_alert(stream.step(predict)) or pinned_now
            finally:
                P1.pop("stepping", None)
        if pinned_now:                          # the investigation opens, out of this fragment
            st.rerun(scope="app")
        k = stream.kpis(running=P1["running"])
        with flow_band.container():
            C.md(D.kpis_html(k, stream.severity_counts(), stream.dominant_family()))
        with st.container(key="sec_traffic"):
            C.md(H.section_head(2, "Trafic en direct", "les 30 dernières secondes", provenance=C.prov(
                ("LIVE", "fenêtres classées à la seconde par le modèle de config/modele_demo.json ; familles de config/playbooks.json ; résumé de l'injection : sorties du modèle"),
                ("PRECOMPUTED", f"injection d'une famille : classes au F1 TEST ≥ {S.fr(tf.F1_MIN, 2)} (NB04, {f1r['source']}) et ≥ {tf.MIN_WINDOWS} fenêtres"))))
            C.md('<div class="two">' + D.traffic_html(stream.last_seconds(D.CHART_S), stream.injection_zones(D.CHART_S), k, P1["running"], stream.burst_running(), stream.injection_summary())
                 + D.families_html(stream.family_counts(), k["alerts"], k["n"]) + "</div>")
        with st.container(key="sec_alerts"):
            alerts = stream.alerts()[::-1]
            n = len(alerts)
            C.md(H.section_head(3, "Alertes", f"{S.num(n)} alerte{'s' if n > 1 else ''} au total · la plus récente en haut ; « Épingler » fixe l'enquête, le tableau continue de vivre",
                                provenance=C.prov(("LIVE", "fenêtres classées comme attaque par le modèle"))))
            if alerts:
                with st.container(key="p1_table"):
                    C.md(D.alerts_html(alerts, P1["selected"], time.time(), tf.family_of, NEW_ALERT_S))
                    chosen = None
                    with st.container(key="p1_pins"):
                        for x in alerts:
                            pinned = x["n"] == P1["selected"]
                            if st.button("épinglée" if pinned else "Épingler", key=f"p1_pin_{x['n']}", type="primary" if pinned else "secondary"):
                                chosen = x
                    if chosen:
                        investigate(chosen)
                        st.rerun(scope="app")
            else:
                C.md(f'<div class="idle">{"Aucune alerte : le trafic rejoué est normal (BENIGN) et le modèle le classe bien. Cliquez « Injecter »." if stream.events else "Flux arrêté. Cliquez « Démarrer le flux » : seules des fenêtres BENIGN arrivent."}</div>')


live()

# ------------------------------------------------------------------------------------------------ 4. investigation
sub = P1["subject"]
ex = d = None


def explanation():
    """SHAP of the window (about 10 s the first time, kept by C.explain) and its detection."""
    window = bundle["X"][sub["test_index"]]
    with st.spinner("Explication de la fenêtre (SHAP, environ 10 s)…"):
        return C.explain(window, sub["test_index"], sub["true_class"])


def report_part(ex: dict) -> None:
    from src_fl import demo_v2, rapports_v2
    choice = demo_v2.rapport_demo()
    reports = st.session_state.setdefault("p1_report", {})
    go_report = st.button("📝 Générer le rapport", key="p1_report_go", type="primary") or P1.pop("auto_report", False)
    sha = ex["window_sha"]
    area = st.container()
    if go_report:
        with area:
            steps = ("DETECT", *rapports_v2.SECTIONS_LLM)
            progress = st.empty()
            progress.markdown(D.report_steps_html(steps, 1), unsafe_allow_html=True)
            slots = {s: st.empty() for s in steps}
            detect = rapports_v2.bloc_detect(ex["entree"]).split("\n", 1)[1]
            slots["DETECT"].markdown(rv.section_html("DETECT", "code", rv.shown_text(detect)), unsafe_allow_html=True)
            t0 = time.perf_counter()
            for s in rapports_v2.SECTIONS_LLM:
                slots[s].markdown(f'<div class="v2-sec"><b>{s}</b> <span class="v2-k">rédaction…</span></div>', unsafe_allow_html=True)

            def on_section(name, text):
                progress.markdown(D.report_steps_html(steps, steps.index(name) + 1), unsafe_allow_html=True)
                shown = rv.shown_text(rv.trim_last_line(text)[0])     # same display rule as the card
                slots[name].markdown(rv.section_html(name, "LLM", shown, f' <span class="v2-k">{time.perf_counter() - t0:.0f} s</span>'), unsafe_allow_html=True)

            rep = demo_v2.rapport_incident(ex["entree"], generer=lambda en: llm_stream.stream_report(en, on_section), sante=demo_v2.sante_llm())
            progress.empty()
            for sl in slots.values():
                sl.empty()
        reports[sha] = {**reports.get(sha, {}), "rapport": rep, "seconds": time.perf_counter() - t0}
    res_rep = reports.get(sha) or {}
    with area:
        if res_rep.get("rapport"):
            rep = res_rep["rapport"]
            body = "".join(rv.section_html(x["section"], x["origin"], x["text"]) for x in rv.display_sections(rep))
            ctrl = rep["controle"]
            ok = ctrl["conforme"] and ctrl["conforme_mitre"]
            head = ("Rapport hybride du LLM v2" if rep["type"] == "llm_v2" else "Rapport par le gabarit v2")
            who = ("ANALYSIS, RESPOND et RECOVER rédigés par le LLM v2 ; DETECT écrit par le code" if rep["type"] == "llm_v2" else "gabarit v2 du projet (serveur LLM v2 non joint)")
            prov = C.prov(("LIVE", f"rapport généré maintenant ; choix de la démo : {choice['rapport']} ({choice['source']}) ; évalué dans 08e"))
            C.md(f'<div class="v2-card"><h3 class="cx-sec"><span>{e(head)}</span>{prov}</h3><div class="v2-k">{e(who)} · {res_rep["seconds"]:.0f} s · {e(C.ENGLISH)}</div>{body}'
                 + D.control_html(ctrl) + "</div>")
            st.download_button("⬇ Télécharger le rapport (.txt)", rv.plain_text(rep), file_name=f"rapport_incident_alerte_{sub['n']}.txt", mime="text/plain", key="p1_report_dl", on_click="ignore")
        elif not go_report:
            C.md(f'<div class="pnote">Rapport hybride du LLM v2, section par section. {e(C.ENGLISH)}</div>')


with st.container(key="sec_case"):
    C.md(H.section_head(4, f"Enquête — {sub['label']} · épinglée" if sub else "Enquête", provenance=C.prov(("LIVE", "inférence et SHAP calculés maintenant sur la fenêtre de l'alerte"), ("EMPIRICAL REPLAY", "fenêtre réelle du jeu TEST de CICIoT2023"))))
    if sub is None:
        C.md('<div class="idle">Aucune alerte épinglée. Démarrez le flux puis cliquez « Injecter » : la première alerte de l\'attaque s\'épingle ici automatiquement.</div>')
    else:
        def open_tab(i):
            P1["tab"] = i

        with st.container(key="p1_tabs", horizontal=True):
            for i, name in enumerate(TABS):
                st.button(name, key=f"p1_tab_{i}", type="primary" if P1["tab"] == i else "secondary", on_click=open_tab, args=(i,))
        if P1["tab"] == 0:
            with guarded("p1.detect", P1["notice"]):
                d = predict(sub["test_index"])
                C.md(D.detection_html(d, tf.family_of))
        elif P1["tab"] == 1:
            with guarded("p1.explain", P1["notice"]):
                ex = explanation()
                d = predict(sub["test_index"])
                occ = oc.occlusion(bundle["model"], bundle["X"][sub["test_index"]], d["class_id"])
                occ_block = D.occlusion_html(oc.top(occ["drops"], names)) if SHOW_OCCLUSION else ""
                C.md('<div class="two eq">' + D.shap_html(D.shap_rows(ex["expl"], names), ex["expl"]["classe_predite"]) + occ_block + "</div>")
        else:
            with guarded("p1.report", P1["notice"]):
                ex = explanation()
                report_part(ex)

if act in GUIDE_SCROLL:                     # the step shows what it talks about
    shell.scroll_to(GUIDE_SCROLL[act], act)
if P1["notice"].get("text"):
    C.md(C.src(P1["notice"].pop("text")))
