"""Page 1 — Centre de détection: families of config/playbooks.json, family injection by the F1 rule and
injection of any attack class, traffic stream (seed, no ground truth shown), live zone (5 KPI, 2 charts, alerts table),
investigation (xai.expliquer_instance + MITRE), size of the attack 1 to 30, all the alerts, first alert pinned by itself, no « Tester le modèle »,
single report = analyst SOC (verified facts: class, score, MITRE, the 5 SHAP features), template v2 when the
LLM v2 server does not answer, sections shown as they are generated with a FAKE LLM v2 engine (thread of this process, no model)."""
import ast
import json
import threading
import unittest
from http.server import ThreadingHTTPServer

import _lab
import numpy as np

from demo_lab.core import report_v2 as rv
from demo_lab.core import resources as res
from demo_lab.ui import detect_html as D
from demo_lab.core import traffic as tf
from demo_lab.llm_server import server as S
from src_fl import demo_v2, rapports_v2

P1 = "views/p1_detection.py"
CUT = "Model confidence 100.0%: the evidence above supports"


def show_occlusion() -> bool:
    """SHOW_OCCLUSION of the page, read from its source (importing the page would run it)."""
    tree = ast.parse((_lab.LAB / P1).read_text(encoding="utf-8"))
    return next(ast.literal_eval(n.value) for n in tree.body
                if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "SHOW_OCCLUSION" for t in n.targets))


def eligible():
    """As the page: the F1 rule and the classes with enough windows well classified (cache of the model)."""
    b, f1 = res.ids_bundle(), res.class_f1()["f1"]
    y = np.asarray(b["y"]).astype(int)
    return b, y, tf.eligible_classes(f1, {c: int((y == i).sum()) for i, c in enumerate(b["classes"])}, res.classified_windows()["right"]), f1


def stream_of_the_page():
    b, y, el, _ = eligible()
    return tf.Stream(y, b["classes"], el, wrong=res.classified_windows()["wrong"])


class DisplayRule(unittest.TestCase):
    def test_last_line_without_final_punctuation_is_hidden(self):
        for text, shown, hidden in (
                ("- A complete line.\n- " + CUT, "- A complete line.", "- " + CUT),
                ("- One.\n- consistent with a", "- One.", "- consistent with a"),
                ("- One.\n- Two!", "- One.\n- Two!", None),
                ("- One.\n- Two (see T1498).", "- One.\n- Two (see T1498).", None),
                ('- He said "stop."', '- He said "stop."', None),
                ("- One.\n- Two?\n\n", "- One.\n- Two?", None),
                ("The ATT&CK model confidence is", "", "The ATT&CK model confidence is")):
            self.assertEqual(rv.trim_last_line(text), (shown, hidden), text)

    def test_only_llm_sections_and_raw_text_untouched(self):
        rep = {"origine": {"DETECT": "code", "ANALYSIS": "LLM", "RESPOND": "LLM", "RECOVER": "gabarit"},
               "sections": {"DETECT": "- Detected class: X", "ANALYSIS": "- a.\n- b cut", "RESPOND": "- r.",
                            "RECOVER": "- no dot"}, "texte": "unchanged"}
        before = repr(rep)
        out = {x["section"]: x for x in rv.display_sections(rep)}
        self.assertEqual((out["DETECT"]["text"], out["DETECT"]["hidden"]), ("- Detected class: X", None))
        self.assertEqual((out["ANALYSIS"]["text"], out["ANALYSIS"]["hidden"]), ("- a.", "- b cut"))
        self.assertEqual((out["RECOVER"]["text"], out["RECOVER"]["hidden"]), ("- no dot", None))   # template: as is
        self.assertEqual([x["label"] for x in out.values()], ["code", "LLM v2", "LLM v2", "gabarit v2"])
        self.assertEqual(repr(rep), before)                                       # the report is never changed


class Rule(unittest.TestCase):
    def test_families_of_the_playbooks(self):
        p = rapports_v2.playbooks()
        fams = tf.families()
        self.assertEqual(list(fams), ["DDoS", "DoS", "Mirai", "Recon", "Spoofing/MITM", "Web/injection", "Brute force",
                                      "Malware"])
        attacks = sorted(c for c, f in p["classes"].items() if f != tf.BENIGN)
        self.assertEqual(sorted(c for cs in fams.values() for c in cs), attacks)          # 33 attack classes, once each
        self.assertEqual(len(attacks) + 1, len(res.ids_bundle()["classes"]))               # + BENIGN = 34
        for c in attacks:
            self.assertEqual(tf.family_of(c), p["classes"][c])

    def test_family_injection_by_the_rule(self):
        b, y, el, f1 = eligible()
        self.assertEqual((tf.F1_MIN, tf.MIN_WINDOWS), (0.95, 20))
        self.assertEqual(list(el), ["DDoS", "DoS", "Mirai", "Recon", "Spoofing/MITM"])
        for fam, cs in el.items():
            for c in cs:
                self.assertEqual(tf.family_of(c), fam)
                self.assertGreaterEqual(f1[c], tf.F1_MIN)
                self.assertGreaterEqual(int((y == b["classes"].index(c)).sum()), tf.MIN_WINDOWS)
        for c in b["classes"]:                                   # every class outside the family menu fails the rule
            if c != tf.BENIGN and not any(c in cs for cs in el.values()):
                self.assertTrue(f1[c] < tf.F1_MIN or int((y == b["classes"].index(c)).sum()) < tf.MIN_WINDOWS, c)
        right = res.classified_windows()["right"]
        targets = tf.targets(el, right)                          # menu: families of the rule + the injectable classes, grouped
        self.assertEqual(sorted(n for k, n in targets if k == "class"), sorted(c for cs in tf.families().values() for c in cs
                                                                                if right[c] >= tf.RIGHT_MIN))
        self.assertEqual([n for k, n in targets if k == "family"], list(el))
        fam_seq = [n if k == "family" else tf.family_of(n) for k, n in targets]
        self.assertEqual(fam_seq, sorted(fam_seq, key=list(tf.families()).index))         # grouped by family

    def test_stream_seeded_random_not_sorted_on_success(self):
        b, y, el, _ = eligible()
        a, c = tf.Stream(y, b["classes"], el), tf.Stream(y, b["classes"], el)
        for s in (a, c):
            s.inject("DDoS")
        self.assertEqual([a.next_index() for _ in range(30)], [c.next_index() for _ in range(30)])
        pool = a._pool("DDOS-ICMP_FLOOD")
        self.assertFalse(np.array_equal(pool, np.sort(pool)))      # random draw order, fixed seed
        for cls in ("XSS", "BACKDOOR_MALWARE", "DICTIONARYBRUTEFORCE"):   # without the cache: any attack class, whatever its F1
            a.inject(cls)
            self.assertEqual(a.target_classes, [cls])
            i = a._draw(cls)
            self.assertEqual(b["classes"][int(y[i])], cls)
        for bad in ("BENIGN", "Brute force", "inconnue"):        # BENIGN, a family without class of the rule, unknown
            with self.assertRaises(ValueError):
                a.inject(bad)
        page = stream_of_the_page()
        for cls in ("RECON-PORTSCAN", "VULNERABILITYSCAN", "DDOS-SYN_FLOOD"):    # classes the model often gets wrong stay
            page.inject(cls)
        for cls in ("XSS", "BACKDOOR_MALWARE", "DICTIONARYBRUTEFORCE"):          # fewer than RIGHT_MIN windows well classified: out of the menu
            with self.assertRaises(ValueError):
                page.inject(cls)


class Indicators(unittest.TestCase):
    def stream(self):
        y = np.array([0] * 30 + [1] * 30)
        return tf.Stream(y, ["BENIGN", "DDOS-ICMP_FLOOD"], {"DDoS": ["DDOS-ICMP_FLOOD"]})

    def event(self, s, name, severity="CRITICAL", t=100.0):
        s.events.append({"n": len(s.events) + 1, "t": t, "class_name": name, "severity": severity, "alert": name != "BENIGN", "latency_ms": 1.0})

    def steps(self, s, times):
        """The real step of the stream, at the given times; the model answers the true class."""
        def predict(i):
            name = s.classes[int(s.y[i])]
            return {"class_name": name, "confidence": 1.0, "severity": "CRITICAL" if name != "BENIGN" else "INFO", "sev_color": "", "mitre_id": None,
                    "mitre_technique": None, "latency_ms": 1.0, "true_class_name": name}
        return [s.step(predict, clock=lambda t=t: t) for t in times]

    def test_zones_of_the_injections_on_the_clock_of_the_chart(self):
        """The zone covers the seconds where the windows of the burst were classified, read in the times of the stream; its label is
        the real target."""
        s = self.stream()
        self.assertEqual(s.injection_zones(30), [])
        self.steps(s, [100.0, 100.5])
        s.inject("DDOS-ICMP_FLOOD", clock=lambda: 100.6, n=3)
        self.assertEqual(s.injection_zones(30), [], "no window of the burst classified yet: no zone")
        evs = self.steps(s, [104.0 + 0.25 * i for i in range(40)])          # the first window comes seconds after the click
        mine = [e for e in evs if e["injection"] == 0]
        self.assertEqual(len(mine), 3)
        self.assertEqual({e["class_name"] for e in mine}, {"DDOS-ICMP_FLOOD"})
        self.assertFalse([e for e in evs if e["injection"] is None and e["class_name"] != "BENIGN"])
        last = int(evs[-1]["t"])
        zone = s.injection_zones(30)[0]
        self.assertEqual((zone["start"], zone["end"]), (29 - (last - int(mine[0]["t"])), 30 - (last - int(mine[-1]["t"]))), "the seconds of its windows")
        self.assertEqual((zone["windows"], zone["planned"], zone["done"], zone["label"]), (3, 3, True, "DDoS › DDOS-ICMP_FLOOD"))
        self.assertLess(zone["end"] - zone["start"], 30)
        s.inject("DDoS", clock=lambda: 120.0, n=30)
        self.steps(s, [120.0, 120.4, 120.8, 121.2])
        zone = s.injection_zones(30)[-1]
        self.assertEqual(zone["label"], "DDoS", "a family")
        self.assertFalse(zone["done"])
        self.assertEqual(zone["planned"], 30)
        self.steps(s, [200.0])
        self.assertEqual(s.injection_zones(30), [], "older than the chart")

    def test_a_burst_cut_by_the_next_one_ends(self):
        s = self.stream()
        s.inject("DDoS", clock=lambda: 100.0, n=30)
        self.steps(s, [100.0 + 0.25 * i for i in range(8)])
        s.inject("DDOS-ICMP_FLOOD", clock=lambda: 102.0, n=2)
        first = s.injection_zones(30)[0]
        self.assertTrue(first["done"])
        self.assertEqual(first["windows"], s.injections[0]["drawn"])
        self.assertLess(first["windows"], 30)

    def test_rate_only_while_the_stream_runs(self):
        """Stopped or in pause, no window arrives: no rate."""
        s = self.stream()
        self.steps(s, [100.0, 100.25, 100.5])
        self.assertIsNotNone(s.kpis(now=100.6)["rate"])
        self.assertIsNone(s.kpis(now=100.6, running=False)["rate"])
        h = D.kpis_html(s.kpis(now=100.6, running=False), {}, None)
        self.assertIn("<small>Débit</small><b>—</b>", h)
        h = D.traffic_html(s.last_seconds(30), [], s.kpis(now=100.6, running=False), False, False)
        self.assertIn("débit actuel</small><b class=\"c-bl\">—</b>", h)
        self.assertIn("flux en pause", h)
        self.assertNotIn("/s</b>", h)

    def test_seconds_of_the_chart_are_real_and_stop_in_pause(self):
        s = self.stream()
        self.assertEqual(s.last_seconds(30), [(age, 0, 0) for age in range(29, -1, -1)])
        for t, name in ((100.1, "BENIGN"), (100.9, "DDOS-ICMP_FLOOD"), (103.0, "BENIGN")):
            self.event(s, name, t=t)
        rows = s.last_seconds(30)
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows[-1], (0, 1, 0))
        self.assertEqual(rows[-4], (3, 1, 1))
        self.assertEqual(sum(n + a for _, n, a in rows), 3)

    def test_families(self):
        s = self.stream()
        for true, name in (("BENIGN", "DDOS-ICMP_FLOOD"), ("DDOS-ICMP_FLOOD", "DDOS-ICMP_FLOOD"), ("BENIGN", "BENIGN")):
            self.event(s, name)
            s.events[-1]["true_class"] = true
        self.assertFalse(hasattr(s, "false_alerts"), "FIX 15: no count of false alerts, nothing shows it")
        counts = dict(s.family_counts())
        self.assertEqual(list(counts), list(tf.families()))
        self.assertNotIn("BENIGN", counts)
        self.assertEqual(counts["DDoS"], 2)

    def test_size_of_the_attack(self):
        for n in (1, 10, 30):
            s = self.stream()
            s.inject("DDoS", n=n)
            self.assertEqual(s.burst, n)
            self.assertEqual(s.injections[-1]["n"], n)
        s = self.stream()
        s.inject("DDoS")
        self.assertEqual(s.burst, tf.BURST, "same default as before")
        self.assertEqual(tf.BURST, 10)
        for n in (0, 31, -1):
            with self.assertRaises(ValueError):
                self.stream().inject("DDoS", n=n)

    def test_the_injection_of_n_windows_draws_n_attack_windows_of_the_rule(self):
        b, y, el, _ = eligible()
        for n in (1, 7, 30):
            s = tf.Stream(y, b["classes"], el)
            s.inject("DDoS", n=n)
            attack = 0
            for _ in range(400):
                if s.burst == 0:
                    break
                if b["classes"][int(y[s.next_index()])] != "BENIGN":
                    attack += 1
            self.assertEqual((attack, s.burst), (n, 0))

    def test_same_draw_with_the_default_size(self):
        """The choice of the windows does not change: 10 windows give the draw of the former BURST."""
        b, y, el, _ = eligible()
        a, c = tf.Stream(y, b["classes"], el), tf.Stream(y, b["classes"], el)
        a.inject("DDoS")
        c.inject("DDoS", n=10)
        self.assertEqual([a.next_index() for _ in range(60)], [c.next_index() for _ in range(60)])

    def test_attack_windows_are_mixed_in_as_before(self):
        """Same rule of the mix: a burst takes ATTACK_SHARE of the steps, with the generator of the seed. Each block of draws starts
        with the position of its badly classified window, drawn with the same generator."""
        b, y, el, _ = eligible()
        s = stream_of_the_page()
        s.inject("DDoS", n=10)
        missed = [c for c in el["DDoS"] if len(res.classified_windows()["wrong"][c])]
        rng = np.random.default_rng(tf.SEED)
        left, want, got, n_bg, n_inj, at_inj = 10, [], [], 0, 0, None
        while left:
            attack = rng.random() < tf.ATTACK_SHARE
            if attack:
                left -= 1
                if n_inj % tf.MISS_EVERY == 0:
                    at_inj = int(rng.integers(tf.MISS_EVERY))
                hit = n_inj % tf.MISS_EVERY == at_inj
                n_inj += 1
                rng.integers(len(missed) if hit else len(el["DDoS"]))
            else:
                if n_bg % tf.FP_EVERY == 0:
                    rng.integers(tf.FP_EVERY)
                n_bg += 1
            want.append(attack)
            got.append(b["classes"][int(y[s.next_index()])] != "BENIGN")
        self.assertEqual(got, want)
        self.assertIn(False, got, "mixed with BENIGN windows")

    def test_only_benign_windows_without_an_injection(self):
        b, y, el, _ = eligible()
        s = tf.Stream(y, b["classes"], el)
        self.assertEqual({b["classes"][int(y[s.next_index()])] for _ in range(50)}, {"BENIGN"})

    def test_severities_and_dominant_family_are_counted(self):
        s = self.stream()
        self.assertEqual((s.severity_counts(), s.dominant_family()), ({}, None))
        self.event(s, "BENIGN", "BENIGN")
        self.event(s, "DDOS-ICMP_FLOOD", "HIGH")
        self.event(s, "DDOS-ICMP_FLOOD", "CRITICAL")
        self.event(s, "RECON-PORTSCAN", "MEDIUM")
        self.event(s, "RECON-PORTSCAN", "MEDIUM")
        self.event(s, "DDOS-UDP_FLOOD", "CRITICAL")
        self.assertEqual(list(s.severity_counts().items()), [("CRITICAL", 2), ("HIGH", 1), ("MEDIUM", 2)])
        self.assertEqual(s.dominant_family(), "DDoS")


def facts(entree: dict) -> dict:
    """Verified facts of the window that the analyst report must carry (score: format of the DETECT section)."""
    return {"classe": entree["classe_predite"], "score": f"{float(entree['score']) * 100:.1f}",
            "mitre_id": entree["mitre"]["technique_id"], "features": [f["feature"] for f in entree["top_features"]]}


class Composition(unittest.TestCase):
    """The console only chooses which real TEST windows it sends (demo_lab/config/trafic_demo.json); the model classifies each of them."""

    def test_the_cache_is_the_model_of_the_demos(self):
        import json
        cw = res.classified_windows()
        model = json.loads((_lab.LAB.parent / "config" / "modele_demo.json").read_text(encoding="utf-8"))
        self.assertEqual(cw["meta"]["modele"]["sha256"], model["sha256"])
        self.assertEqual(res.ids_bundle()["info"]["sha256"], model["sha256"])
        b, y = res.ids_bundle(), np.asarray(res.ids_bundle()["y"]).astype(int)
        self.assertAlmostEqual(1 - sum(len(v) for v in cw["wrong"].values()) / len(y), 0.9544, places=4, msg="accuracy of the model on TEST: 95,44 %")
        rng = np.random.default_rng(16)
        sample = [int(i) for i in cw["wrong"]["BENIGN"]] + [int(i) for i in rng.choice(len(y), 60, replace=False)]
        for i in sample:                                     # the cache says what the live model says, window by window
            d = res.predict_window(b, i)
            true = b["classes"][int(y[i])]
            self.assertEqual(d["class_name"] == true, i not in cw["predicted"], i)
            if i in cw["predicted"]:
                self.assertEqual(d["class_name"], cw["predicted"][i], i)

    def test_a_cache_of_another_model_is_refused(self):
        from demo_lab.core import traffic_cache
        fake = dict(res.ids_bundle())
        fake["info"] = {**fake["info"], "sha256": "0" * 64}
        with self.assertRaises(ValueError):
            traffic_cache.load(fake)

    def test_background_one_false_positive_in_each_block(self):
        cw = res.classified_windows()
        bad = set(int(i) for i in cw["wrong"]["BENIGN"])
        s = stream_of_the_page()
        b = res.ids_bundle()
        draws = [s.next_index() for _ in range(tf.FP_EVERY * 10)]
        self.assertEqual({b["classes"][int(b["y"][i])] for i in draws}, {"BENIGN"})
        self.assertEqual((tf.FP_EVERY, tf.FP_SHARE), (200, 0.005))
        for k in range(10):
            self.assertEqual(sum(i in bad for i in draws[k * 200:(k + 1) * 200]), 1, k)
        first = [n for n, i in enumerate(draws) if i in bad]
        self.assertNotEqual(first, [k * 200 + first[0] for k in range(10)], "a position drawn in each block, not a fixed period")

    def test_injection_one_error_in_each_block_when_the_target_has_any(self):
        cw = res.classified_windows()
        bad = set(int(i) for v in cw["wrong"].values() for i in v)
        for target, errors in (("Mirai", 1), ("DDoS", 1), ("DDOS-ICMP_FLOOD", 0)):   # the model never misses DDOS-ICMP_FLOOD on TEST
            s = stream_of_the_page()
            s.inject(target, n=20)
            got = []
            while s.burst:
                i = s.next_index()
                if s._from is not None:
                    got.append(i)
            self.assertEqual((len(got), sum(i in bad for i in got)), (20, errors), target)
        self.assertEqual(len(cw["wrong"]["DDOS-ICMP_FLOOD"]), 0)

    def test_summary_of_an_injection_counts_the_outputs_of_the_model(self):
        b = res.ids_bundle()
        s = stream_of_the_page()
        s.inject("Mirai", n=20)
        while s.burst:
            s.step(lambda i: res.predict_window(b, i))
        x = s.injection_summary()
        self.assertEqual((x["windows"], x["detected"] + x["confused"] + x["missed"], x["done"]), (20, 20, True))
        mine = [e for e in s.events if e["injection"] == 0]
        self.assertEqual(x["detected"], sum(e["class_name"] == e["true_class"] for e in mine))
        self.assertEqual((x["detected"], x["confused"], x["missed"]), (19, 1, 0))
        h = D.injection_line(x)
        self.assertIn("Injection famille Mirai : <b class=\"mono\">20</b> fenêtres · 19 détectées · 1 confondue · 0 non détectée", h)
        self.assertEqual(D.injection_line(None), "")
        self.assertIn("2/20</b> fenêtres · 1 détectée · 0 confondue · 1 non détectée",
                      D.injection_line({"target": "DDOS-ICMP_FLOOD", "family": False, "planned": 20, "windows": 2, "detected": 1, "confused": 0, "missed": 1, "done": False}))
        self.assertIn(h, D.traffic_html(s.last_seconds(30), s.injection_zones(30), s.kpis(), True, False, x))

    def test_overlapping_refreshes_never_mix_the_windows(self):
        """Seen in Chrome under load: « 21 fenêtres · 21 détectées · -1 confondue » for 20 windows. Two refreshes of the page overlap: a step runs
        while another one waits for the model. Each window keeps the injection it was drawn for."""
        b = res.ids_bundle()
        s = stream_of_the_page()
        s.inject("Mirai", n=20)
        depth = {"n": 0}

        def predict(i):
            if depth["n"] == 0:                       # an overlapping refresh steps the stream while this window is being classified
                depth["n"] += 1
                s.step(predict)
                depth["n"] -= 1
            return res.predict_window(b, i)
        while s.burst:
            s.step(predict)
        mine = [e for e in s.events if e["injection"] == 0]
        self.assertEqual(len(mine), 20)
        self.assertTrue(all(e["true_class"] != "BENIGN" for e in mine), "a BENIGN window tagged as injected")
        x = s.injection_summary()
        self.assertEqual(x["detected"] + x["confused"] + x["missed"], x["windows"])
        self.assertTrue(min(x["detected"], x["confused"], x["missed"]) >= 0)
        src = (_lab.LAB / P1).read_text(encoding="utf-8")
        self.assertIn('if P1["running"] and P1.setdefault("stepping", token) is token:', src, "one refresh at a time steps the stream")

    def test_classes_out_of_the_menu(self):
        right = res.classified_windows()["right"]
        gone = tf.removed(right)
        self.assertEqual(sorted(gone), sorted(["DDOS-HTTP_FLOOD", "DDOS-SLOWLORIS", "RECON-PINGSWEEP", "BROWSERHIJACKING", "COMMANDINJECTION",
                                               "SQLINJECTION", "UPLOADING_ATTACK", "XSS", "DICTIONARYBRUTEFORCE", "BACKDOOR_MALWARE"]))
        for c in gone:
            self.assertLess(right[c], tf.RIGHT_MIN, c)
        self.assertEqual(len(tf.injectable(right)) + len(gone), 33)


class AnalystReport(unittest.TestCase):
    def test_same_facts_as_the_window(self):
        from demo_lab.ui import console as C
        b, y, _, _ = eligible()
        i = int(np.flatnonzero(y == b["classes"].index("DDOS-ICMP_FLOOD"))[0])
        expl, entree = demo_v2.entree_instance(np.asarray(b["X"][i], dtype=np.float32), alerte=C.ALERT_ID,
                                               contexte=C.xai_context())
        with _lab.LLMDown():
            rep = demo_v2.rapport_incident(entree, sante=demo_v2.sante_llm())
        f = facts(entree)
        txt = rep["texte"]
        self.assertIn(f["classe"], txt)
        self.assertIn(f["score"], txt)
        self.assertTrue(f["mitre_id"])
        self.assertIn(f["mitre_id"], txt)
        self.assertEqual(len(f["features"]), 5)
        for feat in f["features"]:
            self.assertIn(feat, txt, feat)
        self.assertEqual(rep["origine"]["DETECT"], "code")

    def test_code_written_audiences_removed(self):
        self.assertFalse((_lab.LAB / "core" / "audiences.py").exists())
        self.assertFalse((_lab.LAB / "assets" / "rapports_fr.json").exists())
        src = (_lab.LAB / P1).read_text(encoding="utf-8")
        for w in ("audiences", "Responsable / manager", "Non-spécialiste", "Synthèse décisionnelle"):
            self.assertNotIn(w, src, w)


FIX4C_REPORTS = _lab.PROJECT_ROOT / "results" / "llm_v2" / "fix4c" / "rapports_v2"   # real LLM v2 outputs (read only)
X1000 = _lab.PROJECT_ROOT / "results" / "xai_1000"


def detect_lines(texte: str) -> list:
    """Bullet items of the DETECT block of a final report as DISPLAYED: read independently of report_v2, the
    line on the attention of the model hidden, « (not an attribution) » removed."""
    block = texte.split("\n\n")[0].split("\n")
    assert block[0] == "DETECT", block[0]
    items = [x[2:] if x.startswith("- ") else x for x in block[1:] if x.strip()]
    items = [x.replace(" (not an attribution)", "") for x in items if not ("attention" in x.lower() and "temporal focus" in x.lower())]
    return [y for x in items for y in trace_items(x)]


def trace_items(item: str) -> list:
    """Read independently of report_v2: the line of run traceability on separate lines, only the fields with a value, one sentence
    when the hash has no Besu transaction."""
    if not item.startswith("FIX3 traceability: ") or item.startswith("FIX3 traceability: not available"):
        return [item]
    import re
    head, rest = item.split(" Round: ", 1)
    out = ["Model: " + head[len("FIX3 traceability: "):], "Round: " + rest.split(" ")[0]]
    out.append("Global model hash (prefix): " + re.search(r"Global model hash \(prefix\): (\S+)", item).group(1))
    ledger = re.search(r"Ledger block hash \(prefix\): (.*?) (?=Besu )", item).group(1)
    if ledger != "not available":
        out.append("Ledger block hash (prefix): " + ledger)
    tx = re.search(r"(Besu transaction registerGlobalModelHash \(prefix\): .*)$", item)
    out.append(tx.group(1) if tx else "This model hash is not anchored on Besu.")
    return out


def original(item: str) -> str:
    """Line of the final report an item comes from (« (not an attribution) » is removed at display; the traceability is split)."""
    if item == "This model hash is not anchored on Besu.":
        return "Besu anchoring: not available for this model hash"
    return item.replace("ATT&CK context: ", "ATT&CK context (not an attribution): ").replace("Model: ", "FIX3 traceability: ", 1)


def card_sections(card: str) -> dict:
    """{section: [items]} of a rendered report card; AssertionError if a section is not one bullet list."""
    import html
    import re
    secs = re.findall(r'<div class="v2-sec"><b>([A-Z]+)</b><span class="v2-o [^"]+">[^<]*</span>(?:<span[^>]*>[^<]*'
                      r'</span>)?<ul class="v2-list">((?:<li>[^<]*</li>)*)</ul></div>', card)
    assert secs, card[:300]
    return {n: [html.unescape(x) for x in re.findall(r"<li>([^<]*)</li>", b)] for n, b in secs}


def report_card(at) -> str:
    cards = [m.value for m in at.main.markdown if 'class="v2-card"' in m.value]
    assert len(cards) == 1, len(cards)
    return cards[0]


class ReportDisplay(unittest.TestCase):
    """DETECT read in the final text when the server does not return it; one bullet list per section."""

    def stored(self, name="A01__llm_v2.json"):
        import json
        d = json.loads((FIX4C_REPORTS / name).read_text(encoding="utf-8"))
        return {"type": d["type"], "texte": d["texte"], "sections": d["sections"], "origine": dict(demo_v2.ORIGINE)}

    def test_detect_of_the_llm_v2_report_is_read_in_the_final_text(self):
        for name in ("A01__llm_v2.json", "A30__llm_v2.json", "B30__llm_v2.json"):
            rep = self.stored(name)
            self.assertNotIn("DETECT", rep["sections"])                  # the cause of the empty card
            secs = {x["section"]: x for x in rv.display_sections(rep)}
            self.assertEqual(list(secs), ["DETECT", *rapports_v2.SECTIONS_LLM])
            self.assertEqual(rv.items(secs["DETECT"]["text"]), detect_lines(rep["texte"]))
            self.assertGreaterEqual(len(detect_lines(rep["texte"])), 4)
            self.assertIn(rapports_v2.decouper(rep["texte"])["DETECT"], rep["texte"])

    def test_every_line_of_a_section_is_a_bullet(self):
        rep = self.stored()
        for x in rv.display_sections(rep):
            h = rv.section_html(x["section"], x["origin"], x["text"])
            self.assertNotIn("\n", h)
            self.assertNotIn("<pre>", h)
            items = card_sections(h)[x["section"]]
            self.assertEqual(len(items), len([ln for ln in x["text"].split("\n") if ln.strip()]))
            self.assertFalse([i for i in items if i.startswith("-")], items)
            self.assertTrue(all(i in rep["texte"] or original(i) in rep["texte"] for i in items), items)   # text unchanged
        self.assertEqual(rv.items("- a\n\n- b - c\nplain"), ["a", "b - c", "plain"])

    def test_cut_last_line_still_hidden(self):
        rep = self.stored()
        rep["sections"] = {**rep["sections"], "RECOVER": rep["sections"]["RECOVER"] + "\n- Then the team"}
        rec = next(x for x in rv.display_sections(rep) if x["section"] == "RECOVER")
        self.assertEqual(rec["hidden"], "- Then the team")
        self.assertNotIn("Then the team", rv.section_html("RECOVER", "LLM", rec["text"]))

    def test_attention_hidden_and_download_as_displayed(self):
        """No line on the attention of the model, no « (not an attribution) », in the card or the download;
        an ordinary use of the word stays; the report itself is never changed."""
        for name in ("A01__llm_v2.json", "A30__llm_v2.json", "B30__llm_v2.json"):
            rep = self.stored(name)
            before = repr(rep)
            self.assertIn("(attention)", rep["texte"])                   # the line exists in the report
            shown = [i for x in rv.display_sections(rep) for i in rv.items(x["text"])]
            self.assertFalse([i for i in shown if rv.about_attention(i) or "(not an attribution)" in i], shown)
            plain = rv.plain_text(rep)
            self.assertEqual(plain.split("\n")[0], "DETECT")
            self.assertEqual([ln[2:] for ln in plain.split("\n") if ln.startswith("- ")], shown)
            self.assertEqual(repr(rep), before)
        self.assertEqual(rv.shown_line("- Requires immediate attention."), "- Requires immediate attention.")
        self.assertIsNone(rv.shown_line("- The attention of the model peaks at T6."))

    def test_traceability_on_separate_lines_with_its_values_only(self):
        """Display only: one line per field that has a value; the hash of a Docker v2 run anchored on Besu keeps its transaction."""
        none = ("- FIX3 traceability: input model of the FIX3 runs (a, b) Round: 1 Global model hash (prefix): 54ef Ledger block hash (prefix): not available "
                "Besu anchoring: not available for this model hash")
        self.assertEqual(rv.trace_lines(none), ["- Model: input model of the FIX3 runs (a, b)", "- Round: 1", "- Global model hash (prefix): 54ef",
                                                "- This model hash is not anchored on Besu."])
        anchored = ("- FIX3 traceability: global model of a FIX3 run (a) Round: 10 Global model hash (prefix): aa11 Ledger block hash (prefix): bb22 "
                    "Besu transaction registerGlobalModelHash (prefix): cc33, block 1234")
        self.assertEqual(rv.trace_lines(anchored), ["- Model: global model of a FIX3 run (a)", "- Round: 10", "- Global model hash (prefix): aa11",
                                                    "- Ledger block hash (prefix): bb22", "- Besu transaction registerGlobalModelHash (prefix): cc33, block 1234"])
        ledger = anchored.replace("Besu transaction registerGlobalModelHash (prefix): cc33, block 1234", "Besu anchoring: not available for this model hash")
        self.assertEqual(rv.trace_lines(ledger)[-2:], ["- Ledger block hash (prefix): bb22", "- This model hash is not anchored on Besu."])
        self.assertEqual(rv.trace_lines("- FIX3 traceability: not available (model not produced by a FIX3 run)"),
                         ["- FIX3 traceability: not available (model not produced by a FIX3 run)"])
        for line in (none, anchored, ledger):
            self.assertEqual(" ".join(rv.trace_lines(line)).count("not available"), 0)

    def test_chip_of_the_output_control(self):
        """« conforme », else the differences, each of them visible."""
        self.assertEqual(D.control_html({"conforme": True, "conforme_mitre": True, "motifs": []}), '<span class="rep-chip rep-ok">contrôle de sortie : conforme</span>')
        h = D.control_html({"conforme": False, "conforme_mitre": True, "motifs": ["section RECOVER absente", "ID T9999 hors table"]})
        self.assertIn("contrôle de sortie : 2 écarts", h)
        self.assertIn("<li>section RECOVER absente</li><li>ID T9999 hors table</li>", h)
        self.assertNotIn("conforme", h)

    def test_template_report_has_its_detect(self):
        from demo_lab.ui import console as C
        b, y, _, _ = eligible()
        i = int(np.flatnonzero(y == b["classes"].index("DDOS-ICMP_FLOOD"))[0])
        _, entree = demo_v2.entree_instance(np.asarray(b["X"][i], dtype=np.float32), alerte=C.ALERT_ID,
                                            contexte=C.xai_context())
        with _lab.LLMDown():
            rep = demo_v2.rapport_incident(entree, sante=demo_v2.sante_llm())
        self.assertEqual(rep["type"], "gabarit")
        secs = {x["section"]: x for x in rv.display_sections(rep)}
        self.assertEqual(rv.items(secs["DETECT"]["text"]), detect_lines(rep["texte"]))


class Charts(unittest.TestCase):
    """HTML of the charts: every number is the one given, none is added."""

    def test_columns_are_the_seconds_given(self):
        rows = [(1, 3, 0), (0, 2, 4)]
        zone = lambda start, end, windows, label, done=True: {"start": start, "end": end, "target": label, "label": label, "windows": windows, "planned": windows, "done": done}
        h = D.traffic_html(rows, [zone(1, 2, 10, "DDoS")], {"rate": 4.0}, True, True)
        self.assertEqual(h.count('class="tcol"'), 2)
        self.assertEqual(h.count('class="tseg al"'), 1)
        self.assertEqual(h.count('class="tseg nm"'), 2)
        self.assertRegex(h, r'tseg al" style="height:66\.67%"><b>4</b>')
        self.assertIn("☣ 10 fenêtres · DDoS", h)
        two = D.traffic_html(rows, [zone(2, 3, 1, "DDoS"), zone(5, 6, 4, "DoS")], {"rate": 4.0}, True, True)
        self.assertEqual((two.count("☣"), two.count('class="injb"')), (2, 2), "the chip of the burst and one label: never one over the other")
        self.assertIn("☣ 4 fenêtres · DoS", two)
        self.assertNotIn("☣ 1 fenêtre · DDoS", two)
        self.assertIn('class="injb injb-r"', D.traffic_html(rows, [zone(28, 29, 1, "DDoS")], {"rate": 4.0}, True, False))
        self.assertIn("☣ 29 fenêtres · Mirai › MIRAI-GREIP_FLOOD", D.traffic_html(rows, [zone(3, 9, 29, "Mirai › MIRAI-GREIP_FLOOD")], {"rate": 4.0}, True, False))
        self.assertIn("☣ 12/29 fenêtres · Mirai", D.traffic_html(rows, [{**zone(3, 9, 12, "Mirai"), "planned": 29, "done": False}], {"rate": 4.0}, True, True))
        self.assertIn("☣ attaque en cours", h)
        self.assertIn("30 dernières s : 9 fenêtres · 4 en alerte", h)

    def test_zone_is_behind_the_bars(self):
        """The bars keep their colours (sky blue normal, pink in alert): the zone of the injection is drawn behind them."""
        import re
        css = (_lab.LAB / "assets" / "lab.css").read_text(encoding="utf-8")
        z = {sel: int(re.search(r"\n" + re.escape(sel) + r"\{[^}]*z-index:(\d+)", css).group(1)) for sel in (".injb", ".tcol")}
        self.assertLess(z[".injb"], z[".tcol"], z)

    def test_empty_chart_has_no_negative_value_and_says_stopped(self):
        s = tf.Stream(np.array([0, 1]), ["BENIGN", "X"], {})
        h = D.traffic_html(s.last_seconds(30), [], s.kpis(), False, False)
        self.assertEqual(h.count('class="tseg'), 0)
        self.assertIn("flux arrêté", h)
        self.assertNotIn("-1", h.split("tcx")[0])

    def test_families_without_benign(self):
        h = D.families_html([("DDoS", 8), ("Recon", 2)], 10, 40)
        self.assertNotIn("<span>BENIGN</span>", h)
        self.assertIn("75,0 %", h)
        self.assertRegex(h, r"DDoS</span>.*width:100%")
        self.assertRegex(h, r"Recon</span>.*width:25%")
        self.assertIn("—", D.families_html([], 0, 0))

    def test_all_the_alerts_newest_first(self):
        events = [{"n": n, "t": 100.0 + n, "class_name": "DDOS-UDP_FLOOD", "confidence": 1.0, "severity": "CRITICAL", "mitre_id": "T1498"} for n in range(120, 0, -1)]
        h = D.alerts_html(events, 3, 500.0, tf.family_of, 1.5)
        self.assertEqual(h.count("<tr class="), 120)
        self.assertEqual(h.count('class="pin"'), 1)
        self.assertLess(h.index(">120<"), h.index(">119<"))


class Page(unittest.TestCase):
    def run_traffic(self):
        at = _lab.page(_lab.app_test(), P1)
        t = _lab.visible(at.main)
        self.assertIn("Flux arrêté — prêt", t, "opens at rest")
        self.assertIn("Flux arrêté. Cliquez « Démarrer le flux »", t)
        self.assertTrue(at.button(key="p1_inject").disabled, "nothing to inject into")
        self.assertIsNone(at.session_state["p1"]["subject"])
        labels = list(at.selectbox(key="p1_target").options)       # AppTest gives the formatted options
        self.assertEqual(len(labels), len(tf.targets(eligible()[2], res.classified_windows()["right"])))
        self.assertEqual(labels[0], "DDoS — famille")
        self.assertIn("Recon › RECON-PORTSCAN", labels)
        self.assertNotIn("Web/injection › XSS", labels, "FIX 16: one window well classified only")
        at.button(key="p1_play").click().run()
        for _ in range(2):
            at.run()
        self.assertFalse(at.button(key="p1_inject").disabled)
        at.button(key="p1_inject").click().run()
        for _ in range(12):
            at.run()
        _lab.clean(at)
        s = at.session_state["p1"]["stream"]
        self.assertGreater(len(s.events), 20)
        self.assertTrue(s.alerts())
        t = _lab.visible(at.main)
        self.assertNotIn("classe réelle", t.lower())                # the class of a window is never shown
        for w in ("Fenêtres analysées", "Alertes", "Famille dominante", "Débit", "Latence moyenne", "Alertes par famille"):
            self.assertIn(w, t)
        for theme in (False, True):                                 # the false alerts are gone, in both themes
            if theme:
                at.button(key="cs_theme").click().run()
            self.assertNotIn("fausse", (_lab.visible(at.main) + _lab.md(at.main)).lower())
        self.assertFalse(at.get("plotly_chart"))
        self.assertFalse(at.get("arrow_data_frame"))
        self.assertFalse(_lab.forbidden_in(t), _lab.forbidden_in(t))
        self.assertLessEqual(set(_lab.provenances(at.main)), set(_lab.LABELS))
        h = _lab.md(at.main)                                        # the ⓘ of « Flux » says only this; no number of the composition
        self.assertIn('title="LIVE : Trafic de démonstration tiré du jeu de test, classé en direct par le modèle."', h)
        for number in ("0,5 %", "99,5", "0.005", "95 %", "graine", "part_mal"):
            self.assertNotIn(number, t + h, number)
        sub = at.session_state["p1"]["subject"]
        if sub:                                                     # the pinned alert is a window of the injection, never of the background
            ev = next(x for x in s.events if x["n"] == sub["n"])
            self.assertEqual(ev["injection"], len(s.injections) - 1)
        self.assertIn("Injection famille DDoS : ", h)
        return at

    def test_traffic_investigation_and_reports(self):
        with _lab.LLMDown():
            at = self.run_traffic()
            sub = at.session_state["p1"]["subject"]
            self.assertIsNotNone(sub, "the first alert of the injection pins itself")
            at.button(key=f"p1_tab_{1}").click().run()
            _lab.clean(at)
            t = _lab.visible(at.main)
            self.assertIn("Enquête — alerte", t)
            self.assertEqual(t.count("SHAP de cette fenêtre"), 1)
            self.assertEqual(t.count("Occlusion de la fenêtre"), 1 if show_occlusion() else 0, "Occlusion de la fenêtre")
            at.button(key="p1_tab_0").click().run()
            self.assertIn("MITRE ATT&CK", _lab.visible(at.main))
            labels = [b.label for b in at.button if str(b.key).startswith("p1_tab_")]
            self.assertEqual(labels, ["1 · Détection", "2 · Explication", "3 · Rapport"], "no « Tester le modèle »")
            self.assertNotIn("Tester le modèle", _lab.visible(at.main))
            self.assertFalse((_lab.LAB / "core" / "model_test.py").exists())
            at.button(key="p1_tab_2").click().run()
            at.button(key="p1_report_go").click().run()
            _lab.clean(at)
            cur = next(iter(at.session_state["p1_report"].values()))
            rep = cur["rapport"]
            self.assertEqual(rep["type"], "gabarit")
            self.assertEqual(set(cur), {"rapport", "seconds"})          # analyst SOC report only
            t = _lab.visible(at.main)
            for w in ("gabarit v2", "Rapport en anglais, langue des référentiels NIST / MITRE.", "DETECT", "RESPOND", "RECOVER"):
                self.assertIn(w, t)
            for w in ("Responsable / manager", "Non-spécialiste", "Synthèse décisionnelle", "Explication en langage simple"):
                self.assertNotIn(w, t)
            self.assertNotIn(rep["texte"], [c.value for c in at.code])   # no raw-text copy of the card
            self.assertFalse(_lab.forbidden_in(t), _lab.forbidden_in(t))
            self.assertFalse(_lab.duplicates(at), _lab.duplicates(at))
            for _ in range(2):                                          # end of generation, then a rerun
                secs = card_sections(report_card(at))
                self.assertEqual(list(secs), list(rep["origine"]))
                self.assertEqual(secs["DETECT"], detect_lines(rep["texte"]))     # DETECT not empty
                self.assertFalse([i for v in secs.values() for i in v if i.startswith("-")])
                at.run()

    def test_first_alert_of_the_injection_pins_itself_and_a_false_alert_before_does_not(self):
        with _lab.LLMDown():
            at = _lab.page(_lab.app_test(), P1)
            at.button(key="p1_play").click().run()
            P = at.session_state["p1"]
            stream = P["stream"]
            for _ in range(60):                                  # until a false alert, or long enough without one
                at.run()
                if stream.alerts():
                    break
            self.assertIsNone(P["selected"], "no injection yet: a false alert is not pinned")
            at.button(key="p1_inject").click().run()
            for _ in range(25):
                at.run()
                if P["selected"] is not None:
                    break
            self.assertGreater(P["selected"], P["injected_at"])
            pinned = next(x for x in stream.events if x["n"] == P["selected"])
            self.assertTrue(pinned["alert"])
            self.assertEqual(pinned["n"], min(x["n"] for x in stream.alerts() if x["n"] > P["injected_at"]), "the first one")

    def test_pin_stays_and_is_not_stolen_and_the_table_goes_on(self):
        with _lab.LLMDown():
            at = self.run_traffic()
            stream = at.session_state["p1"]["stream"]
            other = stream.alerts()[-1]["n"]
            at.button(key=f"p1_pin_{other}").click().run()
            _lab.clean(at)
            self.assertEqual(at.session_state["p1"]["subject"]["n"], other)
            self.assertTrue(at.session_state["p1"]["running"], "choosing an alert does not stop the traffic")
            self.assertEqual(at.button(key=f"p1_pin_{other}").label, "épinglée")
            at.button(key="p1_inject").click().run()
            before = len(stream.alerts())
            for _ in range(40):
                at.run()
                if len(stream.alerts()) > before + 2:
                    break
            self.assertGreater(len(stream.alerts()), before)
            self.assertEqual(at.session_state["p1"]["subject"]["n"], other, "new alerts do not steal the investigation")
            self.assertIn(f"Enquête — alerte n° {other}", _lab.visible(at.main))
            shown = [int(str(b.key).split("_")[-1]) for b in at.button if str(b.key).startswith("p1_pin_")]
            self.assertEqual(shown, [x["n"] for x in stream.alerts()[::-1]], "all the alerts, newest first")
            self.assertIn(f"{len(stream.alerts())} alertes au total", _lab.visible(at.main))

    def test_pause_of_the_traffic_keeps_the_table_still(self):
        with _lab.LLMDown():
            at = self.run_traffic()
            at.button(key="p1_play").click().run()
            n = len(at.session_state["p1"]["stream"].events)
            for _ in range(3):
                at.run()
            self.assertEqual(len(at.session_state["p1"]["stream"].events), n)
            self.assertIn("▶ Reprendre le flux", [b.label for b in at.button])
            self.assertIn("Flux en pause", _lab.visible(at.main))
            self.assertTrue(at.button(key="p1_inject").disabled)
            h = _lab.md(at.main)
            self.assertIn("<small>Débit</small><b>—</b>", h, "FIX 14b, P1-2: no rate in pause")
            self.assertIn("flux en pause", h)

    def test_slider_changes_the_injection(self):
        with _lab.LLMDown():
            at = _lab.page(_lab.app_test(), P1)
            self.assertEqual((at.slider(key="p1_size").min, at.slider(key="p1_size").max, at.slider(key="p1_size").value), (1, 30, 10))
            at.button(key="p1_play").click().run()
            at.slider(key="p1_size").set_value(3).run()
            self.assertEqual(at.button(key="p1_inject").label, "☣ Injecter (3 fenêtres)")
            self.assertIn("ajoute 3 fenêtres d'attaque", _lab.visible(at.main))
            at.button(key="p1_inject").click().run()
            stream = at.session_state["p1"]["stream"]
            self.assertEqual(stream.injections[-1]["n"], 3)
            at.slider(key="p1_size").set_value(1).run()
            self.assertEqual(at.button(key="p1_inject").label, "☣ Injecter (1 fenêtre)")

    def test_band_of_numbers(self):
        with _lab.LLMDown():
            at = self.run_traffic()
            t = _lab.visible(at.main)
            stream = at.session_state["p1"]["stream"]
            self.assertIn(stream.dominant_family(), t)
            self.assertRegex(t, r"\d+,\d /s")
            counts = stream.severity_counts()
            self.assertIn(f"CRITICAL {counts['CRITICAL'] if 'CRITICAL' in counts else 0}", t)
            self.assertNotIn("fausse", t.lower())

    def test_report_sections_as_they_are_generated(self):
        eng = FakeEngineV2()
        old_engine, S.Handler.engine = S.Handler.engine, eng
        srv = ThreadingHTTPServer(("127.0.0.1", 0), S.Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        old = demo_v2.LLM_PORT
        demo_v2.LLM_PORT = srv.server_address[1]
        try:
            at = self.run_traffic()
            at.button(key="p1_tab_2").click().run()
            at.button(key="p1_report_go").click().run()
            _lab.clean(at)
            rep = next(iter(at.session_state["p1_report"].values()))["rapport"]
            self.assertEqual(rep["type"], "llm_v2")
            self.assertEqual(eng.streamed, list(rapports_v2.SECTIONS_LLM))       # one section at a time
            t = _lab.visible(at.main)
            self.assertIn("Rapport hybride du LLM v2", t)
            self.assertIn("contrôle de sortie", t)
            self.assertNotIn("DETECT", rep["sections"])                 # as the real server (cause of an earlier bug)
            for _ in range(2):                                          # end of generation, then a rerun
                secs = card_sections(report_card(at))
                self.assertEqual(list(secs), ["DETECT", *rapports_v2.SECTIONS_LLM])
                self.assertEqual(secs["DETECT"], detect_lines(rep["texte"]))     # DETECT not empty
                self.assertEqual(secs["RESPOND"], ["Isolate the device."])
                at.run()
        finally:
            demo_v2.LLM_PORT = old
            srv.shutdown()
            srv.server_close()
            S.Handler.engine = old_engine


class GuideOpensTheTab(unittest.TestCase):
    """Seen in the browser: during the guided demonstration the report was written in a hidden tab."""

    def test_each_step_shows_its_tab(self):
        with _lab.LLMDown():
            at = _lab.app_test()
            at.button(key="cs_guide").click().run()
            for step, tab in ((1, 0), (2, 1), (3, 2)):
                at.button(key="cs_guide_next").click().run()
                self.assertEqual(at.session_state["guide"]["step"], step)
                self.assertFalse(at.exception)
                self.assertEqual(at.session_state["p1"]["tab"], tab, step)
            self.assertEqual(tf.family_of(at.session_state["p1"]["subject"]["class_name"]), "DDoS")

    def test_the_alert_of_the_guide_is_of_the_injected_family(self):
        src = (_lab.LAB / "views" / "p1_detection.py").read_text(encoding="utf-8")
        self.assertIn("investigate(guide_alert())", src)
        self.assertIn('if tf.family_of(a["class_name"]) == GUIDE_TARGET]', src)


class FakeEngineV2:
    """Same interface as llm_server.engine_v2.EngineV2 (health, rapport with on_section); fixed sections, no model."""
    modele = "v2_rev3"

    def __init__(self):
        self.streamed = []

    def health(self):
        info = demo_v2.llm_v2()
        return {"description": "FAKE v2", "gguf_sha256": info["gguf_sha256"], "provenance_ok": True,
                "format": "Q8_0", "chat_format": info["chat_format"]}

    def rapport(self, entree, on_section=None):
        sections = {"ANALYSIS": "- The traffic matches the detected class.",
                    "RESPOND": "- Isolate the device.", "RECOVER": "- Restore the service."}
        for s in rapports_v2.SECTIONS_LLM:
            self.streamed.append(s)
            if on_section:
                on_section(s, sections[s])
        return {"texte": rapports_v2.assembler(entree, sections), "sections": sections, "etapes": [], "controle": {},
                "contenu_llm": None, "jetons_generes": 0, "duree_s": 0.1, "llm": {"gguf_sha256": "fake"}}


if __name__ == "__main__":
    unittest.main()
