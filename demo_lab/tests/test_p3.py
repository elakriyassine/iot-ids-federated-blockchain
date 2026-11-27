"""Système fédéré en production. The page opens on real files with stand-ins for Docker and the chain: no network, no Docker call. Checked: the page opens at
rest, every section of the design, a run in progress that moves without any action, a finished run dated, automatic verification on a local EVM, the 7 falsifications on any run, demonstration
runs always marked, no forbidden word, read-only reader and validated reader of the dashboard, nothing fixed, no value of the mock-up. Scores, heat map, cards, matrix, consensus, events of the
band and blocks equal to the real files; packets following the real phase; pause between rounds; both themes readable."""
import ast
import json
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import _lab
import test_live_system as TL

from demo_lab.core import chain_live
from demo_lab.core import live_launch as LN
from demo_lab.core import live_system as LS
from demo_lab.core import run_view as V
from demo_lab.core import tamper_v2 as T
from demo_lab.ui import run_html as H
from demo_lab.ui import style as S
from demo_lab.ui import theme as TH
from src_fl import demo_v2, runs_v2

P3 = "views/p3_preuve.py"
SC = "2att_collusion_r1"
REF = str(runs_v2.dossier_run(SC))
FLIP = str(runs_v2.dossier_run("1att_sign_flip_r1"))
NOISE = str(runs_v2.dossier_run("1att_bruit_gaussien_r1"))
THRESHOLD = 0.2
CONSTANTS = {"raw": {"PENALTY": 150, "TRUST_SCALE": 1000}, "threshold": THRESHOLD}


def blocks_of(run=REF) -> list:
    return json.loads((Path(run) / "aggregateur" / "registre.json").read_text(encoding="utf-8"))


def history_of(run=REF) -> list:
    return json.loads((Path(run) / "aggregateur" / "historique.json").read_text(encoding="utf-8"))


def snap(run=REF, **k):
    return LS.snapshot(run, TL.sources(**k), tail=5)


def plain(html_text: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html_text).split())


class WithStandIns(unittest.TestCase):
    """The default sources of the page read fake Docker and a silent chain, at each snapshot."""
    src_kwargs = {}

    def setUp(self):
        self.previous = LS._default
        LS._default = TL.sources(**self.src_kwargs)
        self.addCleanup(setattr, LS, "_default", self.previous)
        orig = LS.read_state_file
        LS.read_state_file = lambda: None
        self.addCleanup(setattr, LS, "read_state_file", orig)

    def open(self, run=REF):
        at = _lab.page(_lab.app_test(), P3)
        if run:
            _lab.open_run(at, run)
        _lab.clean(at)
        return at


class Falsifications(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rn = demo_v2.run(SC)
        cls.roots = {r: v["root"] for r, v in demo_v2.references_onchain(SC)["rounds"].items()}

    def test_clean_copy_not_flagged(self):
        others = {a: r for a, r in self.rn["registres"].items() if a not in ("ESP32", runs_v2.AGREGATEUR)}
        found = T.detect(self.rn["registres"]["ESP32"], others, self.roots)
        self.assertEqual({k: v[0] for k, v in found.items()}, {k: False for k in T.CHANNELS})

    def test_seven_falsifications_detected_on_the_reference_run(self):
        self.assertEqual(len(T.KINDS), 7)
        for agent in ("Gateway", "ESP32"):
            for kind in T.KINDS:
                with self.subTest(agent=agent, kind=kind):
                    r = T.attempt(self.rn, agent, kind, self.roots)
                    self.assertTrue(r["detected"])
                    self.assertTrue(r["original_intact"])
                    self.assertTrue(r["detections"]["autres copies"][0])
                    if kind == "rehash":                       # the fraudster rebuilt the block: chaining reveals it
                        self.assertFalse(r["detections"]["hash du bloc"][0])
                        self.assertTrue(r["detections"]["chaînage"][0])
                    if kind not in ("swap",):
                        self.assertTrue(r["detections"]["valeur on-chain"][0], kind)

    def test_results_of_the_reference_run_are_kept(self):
        """Same falsified values as before the StopIteration correction."""
        r = T.attempt(self.rn, "Gateway", "trust", self.roots)
        self.assertEqual(r["round"], 7)
        self.assertEqual(r["what"], "confiance de RPi_Zero : 0,10 → 1,00")
        r = T.attempt(self.rn, "Gateway", "exclusion", self.roots)
        self.assertEqual(r["what"], "exclusion de RPi_Zero, Gateway effacée")

    def registry(self, scenario, n=None):
        reg = json.loads((runs_v2.dossier_run(scenario) / "gateway" / "registre.json").read_text(encoding="utf-8"))
        return reg[:n] if n else reg

    def test_run_without_exclusion_never_crashes(self):
        """Sign-flip: no exclusion in 10 rounds (StopIteration before the correction)."""
        reg = self.registry("1att_sign_flip_r1")
        for kind in T.KINDS:
            with self.subTest(kind):
                if kind == "exclusion":
                    self.assertEqual(T.possible(reg, kind), "aucune exclusion dans ce registre pour l'instant")
                    with self.assertRaises(ValueError):
                        T.apply([dict(b) for b in reg], kind)
                else:
                    self.assertIsNone(T.possible(reg, kind))
                    run = {"registres": {"Gateway": reg, "ESP32": reg, "RPi_3": reg}}
                    r = T.attempt(run, "Gateway", kind)
                    self.assertTrue(r["detected"], kind)
                    self.assertTrue(r["original_intact"])

    def test_run_in_progress_before_any_exclusion(self):
        for n, impossible in ((1, {"exclusion", "swap"}), (3, {"exclusion"})):
            reg = self.registry(SC, n)
            run = {"registres": {"Gateway": reg, "ESP32": reg}}
            for kind in T.KINDS:
                with self.subTest(n=n, kind=kind):
                    if kind in impossible:
                        self.assertIsNotNone(T.possible(reg, kind))
                    else:
                        self.assertIsNone(T.possible(reg, kind))
                        self.assertTrue(T.attempt(run, "Gateway", kind)["detected"], kind)

    def test_an_agent_at_full_trust_still_gets_a_changed_value(self):
        reg = self.registry(SC, 1)
        run = {"registres": {"Gateway": reg, "ESP32": reg}}
        r = T.attempt(run, "Gateway", "trust")
        self.assertTrue(r["detected"])
        self.assertIn("1,00 → 0,50 (déjà au maximum : valeur baissée)", r["what"])

    def test_the_selected_block_is_the_one_falsified(self):
        """The block selected on the page; an option without meaning on it takes the nearest block, and says so."""
        for kind in T.KINDS:
            for r in (1, 4, 10):
                if kind == "exclusion":
                    continue
                with self.subTest(kind=kind, r=r):
                    t = T.attempt(self.rn, "Gateway", kind, self.roots, r)
                    self.assertTrue(t["detected"])
                    if kind == "swap" and r == 10:
                        self.assertEqual((t["rounds"], t["moved"]), ([9, 10], "R10 est le dernier bloc : échangé avec le précédent"))
                    elif kind == "swap":
                        self.assertEqual((t["rounds"], t["moved"]), ([r, r + 1], None))
                    else:
                        self.assertEqual((t["round"], t["rounds"], t["moved"]), (r, [r], None))
        t = T.attempt(self.rn, "Gateway", "exclusion", self.roots, 10)
        self.assertEqual((t["round"], t["moved"]), (7, "le bloc R10 n'a pas d'exclusion : bloc de l'exclusion"))
        self.assertEqual(T.attempt(self.rn, "Gateway", "exclusion", self.roots, 7)["moved"], None)
        late = {"registres": {a: reg[:9] for a, reg in self.rn["registres"].items()}}
        t = T.attempt(late, "Gateway", "vote", None, 10)
        self.assertEqual((t["round"], t["moved"]), (9, "le bloc R10 n'est pas encore dans cette copie : son dernier bloc"))
        self.assertNotRegex(" ".join(T.attempt(self.rn, "Gateway", k, self.roots, 10)["what"] for k in ("trust", "rehash")), r"\d\.\d", "French numbers")

    def test_the_cheater_is_the_one_of_the_run(self):
        """A block does not say who is malicious; without an exclusion, the run says it (historique.json)."""
        reg = self.registry("1att_sign_flip_r1")
        run = {"registres": {"Gateway": reg, "ESP32": reg}}
        self.assertIn("confiance de Gateway", T.attempt(run, "Gateway", "trust", None, 10, ["Gateway"])["what"])
        self.assertIn("confiance de ESP32", T.attempt(run, "Gateway", "trust", None, 10)["what"], "nothing known: the lowest trust")

    def test_first_line_says_the_copy_and_the_block(self):
        t = T.attempt(self.rn, "Gateway", "swap", self.roots, 10)
        h = plain(H.tamper_html(t, T.CHANNELS, {c: c for c in T.CHANNELS}))
        self.assertTrue(h.startswith("Copie du registre de Gateway, blocs R9 et R10"), h[:80])
        self.assertIn("R10 est le dernier bloc", h)
        h = plain(H.tamper_html(T.attempt(self.rn, "Gateway", "trust", self.roots, 10), T.CHANNELS, {c: c for c in T.CHANNELS}))
        self.assertTrue(h.startswith("Copie du registre de Gateway, bloc R10"), h[:80])

    def test_empty_registry(self):
        for kind in T.KINDS:
            self.assertEqual(T.possible([], kind), "aucun bloc dans ce registre pour l'instant")


class Launch(WithStandIns):
    def launcher(self, tmp):
        calls = []

        class Fake:
            def __init__(self):
                self.ended = False
                self.pid = 4242

            def poll(self):
                return 0 if self.ended else None

        def popen(argv, **k):
            calls.append((list(argv), k))
            return Fake()
        return LN.Launcher(popen=popen, log_file=Path(tmp) / "l.log"), calls

    def test_closed_list(self):
        self.assertTrue(LN.allowed_argv(LN.start_argv("2att_collusion_r1", 10)))
        self.assertTrue(LN.allowed_argv(LN.start_argv("2att_collusion_r1", 3, True)))
        self.assertEqual(LN.start_argv("2att_collusion_r1", 3)[-1], "-Demo", "automatic: the same command as before")
        self.assertEqual(LN.start_argv("2att_collusion_r1", 3, True)[-2:], ["-Demo", "-RoundParRound"])
        self.assertTrue(LN.allowed_argv(LN.stop_argv()))
        base = [*LN.POWERSHELL, str(LN.START_SCRIPT)]
        for bad in (["docker", "compose", "up"], [*base, "-Scenario", "autre", "-Rounds", "3", "-Demo"], [*base, "-Scenario", "2att_collusion_r1", "-Rounds", "11", "-Demo"],
                    [*base, "-Scenario", "2att_collusion_r1", "-Rounds", "0", "-Demo"], [*base, "-Scenario", "2att_collusion_r1", "-Rounds", "3"],
                    [*base, "-Scenario", "2att_collusion_r1", "-Rounds", "3", "-Demo", "-WhatIf"], [*base, "-Scenario", "2att_collusion_r1", "-Rounds", "3", "-RoundParRound"], [*LN.POWERSHELL, "autre.ps1"], ["powershell", "-c", "docker ps"]):
            self.assertFalse(LN.allowed_argv(bad), bad)

    def test_read_only_refuses_everything_and_starts_nothing(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "1"}):
            l, calls = self.launcher(d)
            with self.assertRaises(LN.Refused):
                l.start("2att_collusion_r1", 3, None, {})
            with self.assertRaises(LN.Refused):
                l.stop()
            self.assertEqual(calls, [])

    def test_one_run_at_a_time(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "0"}):
            l, calls = self.launcher(d)
            l.start("2att_collusion_r1", 3, None, {})
            self.assertEqual(calls[0][0], LN.start_argv("2att_collusion_r1", 3))
            with self.assertRaises(LN.Refused):
                l.start("2att_collusion_r1", 3, None, {})
            l.process.ended = True
            running = {LN.AGGREGATOR: {"state": "running"}}
            with self.assertRaises(LN.Refused):
                l.start("2att_collusion_r1", 3, {"statut": "en_cours"}, running)
            l.start("2att_collusion_r1", 3, {"statut": "en_cours"}, {LN.AGGREGATOR: {"state": "exited"}})      # stale state file
            l.stop()
            self.assertEqual(calls[-1][0], LN.stop_argv())
            self.assertEqual(len(calls), 3)

    def test_output_of_the_script_is_read_from_its_file(self):
        with tempfile.TemporaryDirectory() as d:
            l, _ = self.launcher(d)
            self.assertEqual(l.tail(), [])
            (Path(d) / "l.log").write_text("\n".join(f"ligne {i}" for i in range(50)), encoding="utf-8")
            self.assertEqual(l.tail(2), ["ligne 48", "ligne 49"])

    def test_automatic_and_round_by_round_from_the_page(self):
        at = self.open(None)
        self.assertTrue(at.button(key="p3_start").disabled)
        self.assertTrue(at.button(key="p3_step").disabled)
        self.assertTrue(at.button(key="p3_stop").disabled)
        self.assertIn("Démarrage désactivé", _lab.visible(at.main))
        self.assertEqual(list(at.selectbox(key="p3_mode").options), [LN.MODE_LABEL])
        self.assertEqual(at.number_input(key="p3_rounds").value, 10)
        with mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "0"}):
            at.run()
            self.assertFalse(at.button(key="p3_start").disabled)
            self.assertFalse(at.button(key="p3_step").disabled)
            self.assertTrue(at.button(key="p3_stop").disabled)
            with mock.patch.object(LN.launcher, "start") as started:
                at.button(key="p3_start").click().run()
            self.assertEqual(started.call_args[0][:2], ("2att_collusion_r1", 10))
            self.assertEqual(started.call_args[1], {"step": False})
            with mock.patch.object(LN.launcher, "start") as started:
                at.button(key="p3_step").click().run()
            self.assertEqual(started.call_args[1], {"step": True})

    def test_end_of_a_run_in_both_modes(self):
        """After the aggregator, the start script still checks the run (journals, docker stop, XMPP presence, on-chain verification,
        68 to 73 s on 02/11/2026): « Arrêter » is off, nothing is left to stop. When the script has ended, the 2 buttons of start come back."""
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "0"}):
            for step in (False, True):
                with self.subTest(step=step):
                    l, _ = self.launcher(d)
                    l.start("2att_collusion_r1", 3, None, {}, step=step)
                    running, stopped = {LN.AGGREGATOR: {"state": "running"}}, {LN.AGGREGATOR: {"state": "exited"}}
                    mine = {"statut": "en_cours", "pid": 4242}
                    self.assertEqual(l.controls({"statut": "termine", "pid": 1}, stopped, None), (True, False, False, False), "starting: the state file is the one of the run before")
                    self.assertEqual(l.controls({"statut": "demarrage", "pid": 4242}, stopped, None), (True, False, False, False))
                    self.assertEqual(l.controls(mine, running, None), (True, False, False, False), "running")
                    if step:
                        self.assertEqual(l.controls(mine, running, {"round": 2}), (True, False, True, False), "in pause: « Lancer en automatique » on")
                    self.assertEqual(l.controls(mine, stopped, None), (True, True, False, False), "aggregator ended, the script checks the run")
                    self.assertEqual(l.controls({**mine, "statut": "termine"}, stopped, None), (True, True, False, False))
                    self.assertFalse(l.finishing(mine, None), "Docker silent: not known")
                    l.process.ended = True
                    self.assertEqual(l.controls({**mine, "statut": "termine"}, stopped, None), (False, False, False, False), "the script has ended: the buttons come back")

    def test_buttons_drawn_again_when_they_are_not_those_of_now(self):
        """The live part compares, at each refresh, the buttons drawn with those of now: a redraw of the page that was lost is asked
        again, at most once a second."""
        self.assertTrue(LN.stale((True, True, False), (False, False, False), 100.0, 101.5))
        self.assertFalse(LN.stale((True, True, False), (False, False, False), 100.0, 100.5), "just drawn: no loop of redraws")
        self.assertFalse(LN.stale((False, False, False), (False, False, False), 0.0, 999.0))
        src = (_lab.LAB / P3).read_text(encoding="utf-8")
        self.assertIn('P3["controls"] = (LN.launcher.controls(state, containers, waiting), time.monotonic())', src)
        self.assertIn("if LN.stale(drawn, now, drawn_at, time.monotonic()):", src)

    def test_page_while_the_script_checks_the_end_of_the_run(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "0"}):
            l, _ = self.launcher(d)
            (Path(d) / "l.log").write_text("  messages ACL refuses : 0\n", encoding="utf-8")
            l.process = l.popen(["x"])
            LS.read_state_file = lambda: {"statut": "en_cours", "pid": 4242, "dossier_run": "live/x", "run_id": "a-1"}
            LS._default.runner.states[LN.AGGREGATOR] = "exited"                 # the fake Docker read at each snapshot
            with mock.patch.object(LN, "launcher", l):
                at = self.open(REF)
                self.assertTrue(at.button(key="p3_stop").disabled, "nothing left to stop")
                self.assertTrue(at.button(key="p3_start").disabled)
                self.assertTrue(at.button(key="p3_step").disabled)
                t = _lab.visible(at.main)
                self.assertIn("Run terminé : le lanceur le vérifie encore", t)
                self.assertIn("Dernière ligne : messages ACL refuses : 0", t)
                self.assertEqual(at.session_state["p3"]["controls"][0], (True, True, False, False))
                l.process.ended = True
                LS.read_state_file = lambda: {"statut": "termine", "pid": 4242, "dossier_run": "live/x", "run_id": "a-1"}
                at.run()
                self.assertFalse(at.button(key="p3_start").disabled)
                self.assertFalse(at.button(key="p3_step").disabled)
                self.assertTrue(at.button(key="p3_stop").disabled)
                self.assertNotIn("le lanceur le vérifie encore", _lab.visible(at.main))

    def test_files_that_end_a_pause(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "0"}):
            folder = Path(d) / LS.R.AGREGATEUR
            folder.mkdir()
            with self.assertRaises(LN.Refused):
                LN.continue_round(d, 2)                    # a run started in automatic never waits
            with self.assertRaises(LN.Refused):
                LN.continue_all(d)
            (folder / LN.STEP_FLAG).write_bytes(b"x")
            LN.continue_round(d, 3)
            self.assertTrue((folder / "continuer_R03").exists())
            for bad in (1, 0, 11):
                with self.assertRaises(LN.Refused):
                    LN.continue_round(d, bad)
            LN.continue_all(d)
            self.assertTrue((folder / LN.CONTINUE_ALL).exists())
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted([LN.STEP_FLAG, "continuer_R03", LN.CONTINUE_ALL]))
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "1"}):
            folder = Path(d) / LS.R.AGREGATEUR
            folder.mkdir()
            (folder / LN.STEP_FLAG).write_bytes(b"x")
            for call in (lambda: LN.continue_round(d, 2), lambda: LN.continue_all(d)):
                with self.assertRaises(LN.Refused):
                    call()
            self.assertEqual([p.name for p in folder.iterdir()], [LN.STEP_FLAG])

    def test_scenarios_of_the_button_are_those_the_runtime_has(self):
        have = sorted(p.stem for p in (_lab.PROJECT_ROOT / "docker" / "shared_v2" / "scenarios").glob("*.json"))
        self.assertEqual(sorted(LN.SCENARIOS), have)
        self.assertEqual(sorted(LN.SCENARIO_LABELS), have)
        for name in have:
            sc = json.loads((_lab.PROJECT_ROOT / "docker" / "shared_v2" / "scenarios" / f"{name}.json").read_text(encoding="utf-8"))
            self.assertEqual(sc["defense"], "Vote_Confiance_v2")



class Rest(WithStandIns):
    """Design rule: the page opens at rest, nothing old; the runs that have ended open on demand."""

    def test_nothing_old_at_the_opening(self):
        at = self.open(None)
        t = _lab.visible(at.main)
        self.assertIn("Système prêt — aucun run en cours", t)
        self.assertIn("Aucun run en cours", t)
        self.assertNotIn("Bloc sélectionné", t)
        self.assertNotIn("F1 de chaque modèle", t)
        self.assertNotIn("ON-CHAIN VERIFIED", t)
        self.assertFalse([b for b in at.button if str(b.key).startswith("p3_block_")])
        self.assertFalse(_lab.forbidden_in(t), _lab.forbidden_in(t))
        self.assertIsNone(LS.shown_run({}))

    def test_history_only_on_demand(self):
        at = self.open(None)
        self.assertFalse([b for b in at.button if str(b.key).startswith("p3_open_")])
        at.button(key="p3_hist").click().run()
        _lab.clean(at)
        rows = [b for b in at.button if str(b.key).startswith("p3_open_run")]
        every = LS.history_rows()
        self.assertEqual([b.key for b in rows], [f"p3_open_{x['name']}" for x in every[:10]], "FIX 14b: the 10 newest first")
        self.assertIn("Runs terminés", _lab.visible(at.main))
        if len(every) > 10:
            self.assertEqual(at.button(key="p3_hist_all").label, f"Tout afficher ({len(every)} runs)")
            at.button(key="p3_hist_all").click().run()
            _lab.clean(at)
            self.assertEqual(len([b for b in at.button if str(b.key).startswith("p3_open_run")]), len(every))
            self.assertTrue(all(H.history_label(x) in [b.label for b in at.button] for x in every), "each line keeps its verdict")
        at.button(key=f"p3_open_{Path(REF).name}").click().run()
        _lab.clean(at)
        self.assertEqual(at.session_state["p3_run"], REF)
        self.assertIn("Bloc sélectionné", _lab.visible(at.main))
        at.run()
        self.assertFalse([b for b in at.button if str(b.key).startswith("p3_open_")], "closed once a run is chosen")
        at.button(key="p3_hist").click().run()
        at.button(key="p3_open_none").click().run()
        self.assertNotIn("p3_run", at.session_state)
        self.assertIn("Système prêt", _lab.visible(at.main))

    def test_a_run_in_progress_is_shown_without_asking(self):
        session = {}
        with mock.patch.object(LS, "active_run", lambda: REF):
            self.assertEqual(LS.shown_run(session), REF)
        with mock.patch.object(LS, "active_run", lambda: None):
            self.assertEqual(LS.shown_run(session), REF, "it stays shown when it ends")
            self.assertIsNone(LS.shown_run({}))

    def test_active_run_reads_the_state_file(self):
        LS.read_state_file = lambda: {"statut": "termine", "dossier_run": "live/x", "run_id": "a-1"}
        self.assertIsNone(LS.active_run())
        LS.read_state_file = lambda: {"statut": "en_cours", "dossier_run": "live/x", "run_id": "a-1"}
        LS._default.containers = {"v2-fix3-aggregator": {"state": "running"}}
        self.assertEqual(Path(LS.active_run()), LS.OUTPUT / "live" / "x")
        LS._default.containers = {"v2-fix3-aggregator": {"state": "exited", "exit_code": 1}}
        self.assertIsNone(LS.active_run(), "aggregator stopped: not in progress")

    def test_history_rows_say_the_verdict_of_the_launcher(self):
        rows = {x["name"]: x for x in LS.history_rows()}
        x = rows["run_2att_collusion_r1"]
        self.assertEqual(x["n_rounds"], json.loads((Path(REF) / "aggregateur" / "resultat.json").read_text(encoding="utf-8"))["n_rounds"])
        self.assertIn("run_2att_collusion_r1", {Path(r["dir"]).name for r in LS.history_rows()})
        label = H.history_label({**x, "verified": True, "finished_at": 1793446508.0, "demo": True})
        self.assertRegex(label, r"\d\d/\d\d \d\d:\d\d · 2att_collusion_r1 · 10 rounds · démo — vérifié ✓")
        self.assertIn("non vérifié", H.history_label({**x, "verified": False}))


class Sections(WithStandIns):
    def test_order_of_the_page(self):
        t = _lab.visible(self.open().main)
        order = ["Pilotage", "ÉCOULÉ", "F1 macro VAL global", "Round en cours", "Frise des rounds", "un round par colonne", "Scores VAL du modèle global", "Confiance de chaque agent",
                 "Décision du round", "F1 de chaque modèle", "Consensus calculé par le contrat", "Réseau", "Preuve blockchain", "Bloc sélectionné", "Journaux"]
        at = [t.index(x) for x in order]
        self.assertEqual(at, sorted(at), [x for x in order])

    def test_no_forbidden_word_and_no_plotly(self):
        at = self.open()
        t = _lab.visible(at.main)
        self.assertFalse(_lab.forbidden_in(t), _lab.forbidden_in(t))
        self.assertFalse(at.get("plotly_chart"))
        self.assertFalse(_lab.duplicates(at), _lab.duplicates(at))
        for gone in ("Reproductibilité", "NB07", "Laboratoire"):
            self.assertNotIn(gone, t)

    def test_a_silent_chain_is_said_and_never_verified(self):
        at = self.open()
        t = _lab.visible(at.main)
        self.assertIn("chaîne sans réponse", t)
        self.assertNotIn("ON-CHAIN VERIFIED", t)
        self.assertIn("0 / 10 blocs vérifiés", t)

    def test_finished_run_is_dated(self):
        t = _lab.visible(self.open().main)
        self.assertRegex(t, r"run terminé le \d\d/\d\d/\d{4} à \d\d:\d\d")
        self.assertIn("Run terminé", t)
        self.assertIn("2att_collusion_r1", t)

    def test_every_section_at_rest_has_its_empty_state(self):
        t = _lab.visible(self.open(None).main)
        for needle in ("en attente du démarrage", "Le premier bloc est créé à la fin du round 1", "L'évaluation croisée et le consensus se remplissent", "aucun trafic", "Rien pour l'instant", "rôle connu après R1"):
            self.assertIn(needle, t)

    def test_refresh_without_a_loop(self):
        src = (_lab.LAB / P3).read_text(encoding="utf-8")
        # a third live zone, the line of the prestarted run (« Pilotage » is drawn again only when its buttons change: the line stayed at « 5/7 »)
        self.assertEqual(re.findall(r"@st\.fragment\(run_every=[^)]*\)\s*\ndef (\w+)", src), ["services_panel", "prestart_panel", "live_panel"])
        self.assertNotIn("time.sleep", src)


class Scores(unittest.TestCase):
    """F1 macro and ACC are those of historique.json; the runtime computes no weighted F1 and none is shown."""

    def setUp(self):
        self.s = snap()
        self.rows = self.s["rounds"]["value"]

    def test_columns_equal_the_history_of_the_three_runs(self):
        for run in (REF, FLIP, NOISE):
            h = history_of(run)
            s = snap(run)
            cols = V.score_columns(s["rounds"]["value"], len(h))
            self.assertEqual([c["f1"] for c in cols], [x["val_f1"] for x in h])
            self.assertEqual([c["acc"] for c in cols], [x["val_acc"] / 100 for x in h])

    def test_html_writes_each_value_in_its_bar_at_its_height(self):
        h = H.scores_html(self.s, 10)
        for x in history_of():
            self.assertIn(f'<div class="bar f1" style="height:{100 * x["val_f1"]:.1f}%"><b>{V.frc(x["val_f1"])}</b></div>', h)
            self.assertIn(f'<div class="bar acc" style="height:{100 * x["val_acc"] / 100:.1f}%"><b>{V.frc(x["val_acc"] / 100)}</b></div>', h)
        self.assertEqual(h.count('class="bar f1"'), 10)

    def test_no_weighted_f1(self):
        from src_fl import simulation
        self.assertNotIn("F1_weighted", simulation.metriques.__code__.co_consts)
        for source in ("core/run_view.py", "ui/run_html.py", "views/p3_preuve.py"):
            text = (_lab.LAB / source).read_text(encoding="utf-8")
            self.assertNotIn("val_f1_w", text, source)
            self.assertNotIn("F1 pondéré", text, source)
        self.assertNotIn("pondéré", _lab.visible(type("B", (), {"markdown": [type("M", (), {"value": H.scores_html(self.s, 10) + H.tiles_html(self.s, CONSTANTS)})()]})()))

    def test_background_comes_from_the_decisions_of_the_block(self):
        cols = V.score_columns(self.rows, 10)
        for c, x, b in zip(cols, history_of(), blocks_of()):
            accepted = b["contenu"]["acceptes"]
            bad = [a for a in accepted if a in x["malveillants"]]
            self.assertEqual(c["kind"], "bad" if bad or b["contenu"]["aucun_accepte"] else "good", c["round"])
        self.assertEqual([c["kind"] for c in cols], ["bad"] * 7 + ["good"] * 3, "the reference run")
        one = {**self.rows[7], "acceptes_malveillants": ["Gateway"]}
        self.assertEqual(V.column_kind(one), "bad")
        self.assertEqual(V.column_kind({**self.rows[7], "aucun_accepte": True}), "bad")
        self.assertEqual(V.column_kind(self.rows[7]), "good")
        self.assertEqual(H.scores_html(self.s, 10).count("slot slot-bad"), 7)

    def test_current_round_framed_and_future_empty(self):
        cols = V.score_columns(self.rows[:2], 5, 3)
        self.assertEqual([c["current"] for c in cols], [False, False, True, False, False])
        self.assertEqual(cols[3]["f1"], None)

    def test_head_of_the_chart(self):
        d = V.f1_delta(self.rows[:9])
        self.assertAlmostEqual(d["delta"], self.rows[8]["val_f1"] - self.rows[7]["val_f1"])
        self.assertEqual(d["previous_round"], 8)
        self.assertEqual(V.f1_delta([])["value"], None)
        self.assertIsNone(V.f1_delta(self.rows[:1])["delta"])

    def test_old_run_without_acc_is_not_invented(self):
        row = {**self.rows[0], "val_acc": None}
        self.assertIsNone(V.score_columns([row], 1)[0]["acc"])
        self.assertIsNone(V.f1_delta([row])["acc"])


class HeatMap(unittest.TestCase):
    """Each cell is the trust of the block of its round."""

    def test_cells_equal_the_blocks_of_the_three_runs(self):
        for run in (REF, FLIP, NOISE):
            blocks = blocks_of(run)
            rows = V.heat_rows(blocks, len(blocks), THRESHOLD)
            self.assertEqual([x["agent"] for x in rows], list(V.AGENTS))
            for x in rows:
                for c, b in zip(x["cells"], blocks):
                    self.assertEqual(c["trust"], b["contenu"]["confiance"][x["agent"]], (run, x["agent"], c["round"]))

    def test_threshold_and_cross(self):
        blocks = blocks_of()
        gateway = next(x for x in V.heat_rows(blocks, 10, THRESHOLD) if x["agent"] == "Gateway")["cells"]
        self.assertEqual([c["below"] for c in gateway[:7]], [False] * 6 + [True])
        self.assertEqual([c["cross"] for c in gateway], [False] * 6 + [True] * 4)
        self.assertEqual([c["gone"] for c in gateway], [False] * 7 + [True] * 3)
        esp = next(x for x in V.heat_rows(blocks, 10, THRESHOLD) if x["agent"] == "ESP32")["cells"]
        self.assertFalse(any(c["cross"] or c["below"] for c in esp))

    def test_threshold_comes_from_the_caller(self):
        rows = V.heat_rows(blocks_of()[:2], 2, 0.9)
        self.assertTrue(next(x for x in rows if x["agent"] == "Gateway")["cells"][1]["below"])

    def test_html(self):
        s = snap()
        h = H.heat_html(s, 10, THRESHOLD)
        self.assertEqual(h.count('class="hc'), 50)
        self.assertEqual(h.count("hc thr"), 2)
        self.assertEqual(h.count('class="hc hc-ex"'), 6)
        self.assertEqual(h.count("<sup>✕</sup>"), 2)
        self.assertIn("seuil d'exclusion 0,20", h)
        self.assertIn(">0,85<", h)
        self.assertIn("hsl(150,68%,58%)", h, "full trust: green")
        self.assertIn("exclus on-chain au R7", h)

    def test_round_in_progress_and_rounds_to_come(self):
        rows = V.heat_rows(blocks_of()[:2], 4, THRESHOLD, 3)
        cells = rows[0]["cells"]
        self.assertEqual([c["current"] for c in cells], [False, False, True, False])
        self.assertIsNone(cells[3]["trust"])


class KeyEvents(unittest.TestCase):
    """The events of the band are deduced from the real decisions of each run, never written."""

    def setUp(self):
        self.rows = snap()["rounds"]["value"]

    def test_reference_run(self):
        ex = [{"agent": a, "round": 7, "block": 1} for a in ("RPi_Zero", "Gateway")]
        events = V.key_events(self.rows, ex)
        self.assertEqual([x["text"] for x in events], ["R1 · RPi_Zero, Gateway acceptés", "R2 · RPi_Zero, Gateway rejetés", "R7 · exclusion on-chain",
                                                       f"R8 · reprise du F1 {V.frc(self.rows[6]['val_f1'])} → {V.frc(self.rows[7]['val_f1'])}"])
        self.assertEqual([x["kind"] for x in events], ["wait", "wait", "bad", "ok"])

    def test_exclusion_is_on_chain_only_if_read_on_the_chain(self):
        self.assertIn("R7 · exclusion", [x["text"] for x in V.key_events(self.rows)])
        self.assertNotIn("R7 · exclusion on-chain", [x["text"] for x in V.key_events(self.rows)])

    def test_other_runs_give_other_events(self):
        for run in (FLIP, NOISE):
            rows = snap(run)["rounds"]["value"]
            events = V.key_events(rows, None)
            for x in events:
                row = rows[x["round"] - 1]
                if "accepté" in x["text"]:
                    self.assertEqual(x["text"], f"R{row['round']} · {V.plural('accepté', row['acceptes_malveillants'])}", run)
                if "rejeté" in x["text"]:
                    self.assertTrue(any(row["consensus"].get(a) == "REJECTED" for a in row["malveillants"]), run)
                if "exclusion" in x["text"]:
                    self.assertTrue(row["nouveaux_exclus"], run)
                if "reprise" in x["text"]:
                    before = rows[x["round"] - 2]
                    self.assertEqual((V.column_kind(before), V.column_kind(row)), ("bad", "good"), run)
                    self.assertGreater(round(row["val_f1"], 3), round(before["val_f1"], 3))
                self.assertNotIn("tricheurs", x["text"])
            self.assertEqual(len([x for x in events if "reprise" in x["text"]]), min(1, len(LS.recoveries(rows))), "the first recovery only")

    def test_one_cheater_is_written_in_the_singular(self):
        """« R1 · Gateway accepté », never « tricheurs »."""
        rows = snap(FLIP)["rounds"]["value"]
        accepted = [x for x in rows if x["acceptes_malveillants"]]
        if accepted:
            self.assertIn(f"R{accepted[0]['round']} · Gateway accepté", [x["text"] for x in V.key_events(rows)])
        self.assertEqual(V.plural("rejeté", ["Gateway"]), "Gateway rejeté")
        self.assertEqual(V.plural("accepté", ["RPi_Zero", "Gateway"]), "RPi_Zero, Gateway acceptés")

    def test_every_round_with_a_cheater_in_the_global_has_its_dot(self):
        """A dot on the cell of each round where a malicious model is accepted, the text only for the first one."""
        for run in (REF, FLIP, NOISE):
            s = snap(run)
            rows = s["rounds"]["value"]
            want = [x["round"] for x in rows if x["acceptes_malveillants"]]
            self.assertEqual([c["round"] for c in V.round_cells(s) if c["cheater_in"]], want, run)
            h = H.mission_html(s, 10)
            self.assertEqual(h.count('<b class="adot" title'), len(want), run)
            self.assertEqual("modèle malveillant accepté dans le global du round" in h, bool(want), run)
            self.assertLessEqual(len([x for x in V.key_events(rows) if "accepté" in x["text"]]), 1, run)

    def test_no_event_without_a_decision(self):
        self.assertEqual(V.key_events([], None), [])
        first = {**self.rows[1], "round": 1, "consensus": {a: "ABSTAIN" for a in V.AGENTS}, "acceptes_malveillants": [], "nouveaux_exclus": []}
        self.assertEqual(V.key_events([first], None), [])

    def test_a_recovery_needs_a_global_model_with_a_cheater_or_frozen_before(self):
        """A simple variation of the F1 is not an event."""
        a = {**self.rows[7], "round": 1, "acceptes_malveillants": [], "malveillants": [], "consensus": {}, "nouveaux_exclus": [], "aucun_accepte": False, "val_f1": 0.5}
        high = {**a, "round": 2, "val_f1": 0.6}
        self.assertEqual(V.key_events([a, high], None), [], "honest before: a variation")
        frozen = {**a, "aucun_accepte": True}
        self.assertEqual([x["text"] for x in V.key_events([frozen, high], None)], ["R2 · reprise du F1 0,500 → 0,600"])
        self.assertEqual(V.key_events([frozen, {**high, "val_f1": 0.45}], None), [], "the F1 must rise")

    def test_on_two_alternate_lines_at_the_start_of_their_round(self):
        h = H.mission_html(snap(), 10)
        ticks = re.findall(r'class="tick k-(\w+)" style="left:([\d.]+)%;top:(\d+)px">([^<]+)<', h)
        self.assertEqual([x[3] for x in ticks[:2]], ["R1 · RPi_Zero, Gateway acceptés", "R2 · RPi_Zero, Gateway rejetés"])
        self.assertEqual([x[1] for x in ticks[:2]], ["0.00", "10.00"])
        self.assertEqual([x[2] for x in ticks[:4]], ["0", "22", "0", "22"])


class Band(unittest.TestCase):
    def test_cells_of_the_rounds(self):
        s = snap()
        self.assertEqual({x["state"] for x in V.round_cells(s)}, {"anchored"}, "silent chain: anchored, never verified")
        s["verification"] = {"state": "ok", "value": {"rounds": {1: {"label": V.VERIFIED, "n_ok": 47, "n": 47}, 3: {"label": V.MISMATCH, "n_ok": 46, "n": 47}}}}
        cells = V.round_cells(s)
        self.assertEqual(cells[0]["state"], "verified")
        self.assertEqual(cells[1]["state"], "anchored")
        self.assertEqual(cells[2]["state"], "anchored", "a real difference is never verified")
        self.assertIn('class="sg sg-verified"', H.mission_html(s, 10))
        self.assertIn("R1 ✓", H.mission_html(s, 10))
        self.assertIn("R2 …", H.mission_html(s, 10))

    def test_at_rest(self):
        h = H.mission_html(None, 10)
        self.assertEqual(h.count('class="sg sg-todo"'), 10)
        self.assertIn("En attente", h)
        self.assertEqual(H.mission_html(None, 3).count("sg-todo"), 3)
        self.assertIn("F1 macro VAL global", H.tiles_html(None, CONSTANTS))

    def test_tiles_are_those_of_the_files(self):
        s = snap()
        t = V.tiles(s, CONSTANTS)
        h = history_of()
        self.assertEqual(t["f1"]["series"], [x["val_f1"] for x in h])
        self.assertEqual(t["f1"]["acc"], h[-1]["val_acc"] / 100)
        self.assertEqual(t["trust"]["cheaters"], ["RPi_Zero", "Gateway"])
        self.assertEqual(t["trust"]["excluded_at"], 7)
        self.assertEqual(t["trust"]["penalty"], 0.15)
        self.assertEqual(t["blocks"]["value"], 10)
        self.assertEqual(t["tx"]["value"], s["transactions"]["value"]["n"])
        self.assertEqual(t["verified"]["total"], 10)

    def test_trust_of_the_cheaters_before_the_end_of_round_1(self):
        """Before the end of R1 the roles are not known; « aucun tricheur dans ce run » only for a scenario without attacker."""
        s = snap()
        s["rounds"]["value"], s["registry"]["value"]["aggregator_blocks"] = [], []
        t = plain(H.tiles_html(s, CONSTANTS))
        self.assertIn("Confiance tricheurs — connue après le 1er round", t)
        self.assertNotIn("aucun tricheur", t)
        self.assertEqual(V.scenario_attackers("2att_collusion_r1"), ["RPi_Zero", "Gateway"])
        self.assertEqual(V.scenario_attackers("1att_sign_flip_r1"), ["Gateway"])
        self.assertIsNone(V.scenario_attackers("inconnu"))
        honest = snap()
        for x in honest["rounds"]["value"]:
            x["malveillants"], x["acceptes_malveillants"], x["nouveaux_exclus"] = [], [], []
        self.assertNotIn("aucun tricheur dans ce run", plain(H.tiles_html(honest, CONSTANTS)), "the scenario declares attackers")
        with mock.patch.object(V, "scenario_attackers", lambda sc: []):
            self.assertIn("aucun tricheur dans ce run", plain(H.tiles_html(honest, CONSTANTS)))
            self.assertIn("connue après le 1er round", plain(H.tiles_html(s, CONSTANTS)))

    def test_a_run_says_it_is_a_demonstration(self):
        s = snap()
        self.assertEqual(V.identity(None), "")
        self.assertEqual(V.identity(s), SC)
        s["run"]["demo"] = {"is_demo": True, "banner": LS.DEMO_TEXT}
        self.assertIn("limites de CPU des objets IoT non simulées", V.identity(s))
        self.assertIn("limites de CPU des objets IoT non simulées", H.mode_html(V.mode_line(s), None, V.identity(s)))

    def test_status_line(self):
        self.assertEqual(V.status_line(None)["text"], "Système prêt — aucun run en cours")
        s = snap()
        self.assertEqual(V.status_line(s)["text"], "Run terminé — 0/10 rounds vérifiés")
        s["verification"] = {"state": "connexion", "value": None}
        self.assertEqual(V.status_line(s)["text"], "Run terminé — vérification en cours")

    def test_phases_of_a_finished_run(self):
        s = snap()
        steps = V.phase_steps(s)
        self.assertEqual([x["state"] for x in steps["steps"]], ["done"] * 7)
        self.assertEqual(steps["filled"], 1.0)
        self.assertEqual(H.phases_html(s, LS.PHASES).count('class="ps ps-done'), 7)

    def test_frise_has_a_line_per_round_with_measured_durations(self):
        s = snap()
        f = V.frise(s)
        self.assertEqual([x["round"] for x in f["rows"]], list(range(1, 11)))
        for x in f["rows"]:
            self.assertEqual([p["index"] for p in x["parts"]], list(range(len(x["parts"]))))
            self.assertAlmostEqual(x["total"], sum(y["duration_s"] for y in s["progress"]["value"]["phase_history"][x["round"]] if y["duration_s"] is not None))
        self.assertEqual(f["longest"], max(x["total"] for x in f["rows"]))


class Cards(unittest.TestCase):
    def test_cards_say_what_the_last_block_says(self):
        s = snap()
        last = blocks_of()[-1]["contenu"]
        rows = {x["agent"]: x for x in V.card_rows(s, THRESHOLD)}
        self.assertEqual(rows["Gateway"]["status"], "EXCLU")
        self.assertEqual(rows["Gateway"]["excluded_round"], 7)
        self.assertEqual(rows["ESP32"]["status"], last["consensus"]["ESP32"])
        for a, x in rows.items():
            self.assertEqual(x["trust"], last["confiance"][a])
            self.assertEqual(x["own_f1"], last["f1_propres"].get(a))
        self.assertEqual([a for a, x in rows.items() if x["malicious"]], ["RPi_Zero", "Gateway"])

    def test_each_status_and_stamp(self):
        s = snap()
        h = H.cards_html(s, THRESHOLD)
        self.assertEqual(h.count('class="agc'), 5)
        self.assertEqual(h.count("EXCLU · R7"), 2)
        self.assertEqual(h.count('class="stamp"'), 2, "only the excluded agents have a stamp")
        self.assertEqual(h.count('class="chip k-ok">ACCEPTED'), 3)
        self.assertEqual(plain(h).count("malveillant"), 2)
        self.assertEqual(h.count('class="spin"'), 0, "a finished run does not spin")

    def test_ring_is_the_trust(self):
        h = H.cards_html(snap(), THRESHOLD)
        self.assertIn(f'stroke-dasharray="{0.1 * H.RING:.1f} {H.RING}"', h)
        self.assertIn(f'stroke-dasharray="{1.0 * H.RING:.1f} {H.RING}"', h)

    def test_evolution_before_the_exclusion(self):
        s = snap()
        s["registry"]["value"]["aggregator_blocks"] = blocks_of()[:3]
        s["rounds"]["value"] = s["rounds"]["value"][:3]
        h = H.cards_html(s, THRESHOLD)
        self.assertIn("▼ 0,85 → 0,70", h)
        self.assertIn("= stable", h)
        self.assertEqual(h.count('class="chip k-wait">REJECTED'), 2)

    def test_status_jumps_only_when_asked(self):
        s = snap()
        self.assertEqual(H.cards_html(s, THRESHOLD).count("chip pop"), 0)
        self.assertEqual(H.cards_html(s, THRESHOLD, {"ESP32"}).count("chip pop"), 1)


class Decision(unittest.TestCase):
    def test_html_of_the_matrix_equals_the_block_of_every_round(self):
        s = snap()
        for b in blocks_of():
            c = b["contenu"]
            d = V.decision_of(s, c["round"])
            self.assertEqual(d["round"], c["round"])
            h = H.matrix_html(d)
            self.assertEqual(h.count("<td "), len(c["actifs"]) ** 2)
            self.assertEqual(h.count("propre</small>"), len(c["actifs"]))
            cheaters = history_of()[c["round"] - 1]["malveillants"]
            for i in c["actifs"]:
                for j in c["actifs"]:
                    if i != j:
                        word = c["votes"][i][j] + ("*" if i in cheaters and len(cheaters) >= 2 else "")
                        kind = "ok" if c["votes"][i][j] == "ACCEPT" else "no"
                        self.assertIn(f'<td class="c-{kind}">{V.frc(c["scores"][i][j])}<small>{word}</small></td>', h)

    def test_consensus_equals_the_block(self):
        s = snap()
        for b in blocks_of():
            c = b["contenu"]
            d = V.decision_of(s, c["round"])
            h = H.consensus_html(d, "note")
            for x in d["view"]["consensus"]:
                self.assertEqual(x["decision"], c["consensus"][x["agent"]])
                self.assertEqual(x["trust"], c["confiance"][x["agent"]])
                self.assertIn(f'{x["accept"]}<small>sur {len(c["actifs"]) - 1}</small>', h)
            n = len(c["actifs"]) - 1
            self.assertIn(f"{LS.majority_of(n)} ACCEPT sur {n}", h)

    def test_trust_move_is_the_difference_of_two_blocks(self):
        s = snap()
        d = V.decision_of(s, 3)
        gateway = next(x for x in d["view"]["consensus"] if x["agent"] == "Gateway")
        self.assertEqual(gateway["trust_before"], blocks_of()[1]["contenu"]["confiance"]["Gateway"])
        self.assertIn("▼ 0,15", H.consensus_html(d, ""))
        self.assertIn("= stable", H.consensus_html(d, ""))
        self.assertIn("<small>initiale</small>", H.consensus_html(V.decision_of(s, 1), ""))
        self.assertNotIn("pas de majorité", H.consensus_html(V.decision_of(s, 1), ""))
        self.assertIn("<small>sans majorité</small>", H.consensus_html(V.decision_of(s, 1), ""))

    def test_a_single_cheater_never_votes_in_concert(self):
        """The star needs at least 2 malicious agents in the round (collusion); its legend too."""
        for run, star in ((FLIP, False), (NOISE, False), (REF, True)):
            s = snap(run)
            h = H.matrix_html(V.decision_of(s, 1))
            self.assertEqual("*</small>" in h, star, run)
            self.assertEqual("vote concerté" in h, star, run)
        h = H.matrix_html(V.decision_of(snap(), 8))
        self.assertNotIn("*</small>", h, "after the exclusion no cheater is left")

    def test_both_tables_have_the_same_drawing(self):
        s = snap()
        d = V.decision_of(s, 3)
        for h in (H.matrix_html(d), H.consensus_html(d, "n")):
            self.assertIn('<table class="mx">', h)
            self.assertTrue(h.startswith('<div class="panel dec-panel">'))
            self.assertEqual(h.count('<tr><th scope="row"'), len(d["view"]["active"]))

    def test_note_comes_from_the_decisions(self):
        s = snap()
        self.assertIn("RPi_Zero, Gateway acceptés", V.decision_note(s, V.decision_of(s, 1)))
        self.assertIn("reste inchangé", V.decision_note(s, V.decision_of(s, 3)))
        self.assertIn("Exclusion :", V.decision_note(s, V.decision_of(s, 7)))
        self.assertIn("seuls honnêtes", V.decision_note(s, V.decision_of(s, 8)))

    def test_default_round_is_the_last_block_and_a_choice_is_kept(self):
        s = snap()
        self.assertEqual(V.decision_of(s)["round"], 10)
        self.assertEqual(V.decision_of(s, 4)["round"], 4)
        self.assertEqual(V.decision_of(s, 99)["round"], 10, "a round that does not exist")
        self.assertEqual(V.decision_of(s)["options"], list(range(1, 11)))

    def live(self, votes, decisions=None):
        s = snap()
        s["registry"]["value"]["aggregator_blocks"] = []
        s["rounds"]["value"] = []
        s["live_round"] = {"round": 1, "active": list(V.AGENTS), "votes": votes, "decisions": decisions or {}, "n_votes": sum(len(v) for v in votes.values()), "n_expected": 20}
        return s

    def test_during_the_round_only_the_votes_read_on_the_chain(self):
        s = self.live({"ESP32": {"Gateway": "REJECT", "RPi_3": "ACCEPT"}})
        d = V.decision_of(s)
        self.assertEqual(d["round"], 1)
        self.assertEqual(d["view"]["matrix"]["ESP32"]["Gateway"]["vote"], "REJECT", "the row of the evaluator")
        self.assertIsNone(d["view"]["matrix"]["Gateway"]["ESP32"]["vote"])
        h = H.matrix_html(d)
        self.assertEqual(h.count("<small>REJECT</small>"), 1)
        self.assertEqual(h.count("<small>ACCEPT</small>"), 1)
        self.assertEqual(h.count("vote à venir"), 18)
        self.assertNotRegex(h, r"\d,\d{3}", "no F1 before the block")
        self.assertEqual(V.decision_note(s, d), "")
        self.assertEqual(V.decision_state(s, d)["text"], "votes en cours 2/20")
        table = H.consensus_html(d, "x")
        gateway = next(x for x in d["view"]["consensus"] if x["agent"] == "Gateway")
        self.assertEqual((gateway["accept"], gateway["reject"], gateway["decision"]), (0, 1, None))
        self.assertIn("en attente", table)

    def test_no_vote_yet_shows_the_last_block_and_never_a_progress(self):
        s = snap()
        s["live_round"] = {"round": 11, "active": ["ESP32", "RPi_3"], "votes": {}, "decisions": {}, "n_votes": 0, "n_expected": 2}
        self.assertEqual(V.decision_of(s)["round"], 10)
        d = V.decision_of(s, 11)
        self.assertEqual(V.decision_state(s, d)["text"], "votes en cours 0/2")

    def test_decision_of_the_contract_as_soon_as_it_is_read(self):
        s = self.live({"ESP32": {"Gateway": "REJECT"}}, {"Gateway": "REJECTED"})
        self.assertIn(">REJECTED<", H.consensus_html(V.decision_of(s), "x"))

    def test_line_of_state_follows_the_real_data(self):
        """Votes on the chain, then the decision of the contract (ConsensusResult of finalizeVoting), then the block and its check."""
        everyone = {a: {b: "ACCEPT" for b in V.AGENTS if b != a} for a in V.AGENTS}
        s = self.live(everyone)
        self.assertEqual(V.decision_state(s, V.decision_of(s))["text"], "votes reçus 20/20 · en attente de finalizeVoting")
        s = self.live(everyone, {a: "ACCEPTED" for a in V.AGENTS})
        state = V.decision_state(s, V.decision_of(s))
        self.assertEqual(state["text"], "décision du contrat lue (finalizeVoting) · bloc R1 en préparation")
        self.assertNotIn("votes en cours", state["text"])
        s = snap()
        self.assertEqual(V.decision_state(s, V.decision_of(s, 3))["text"], "bloc R3 écrit · vérification on-chain en cours")
        s["verification"] = {"state": "ok", "value": {"rounds": {3: {"label": V.VERIFIED, "n_ok": 47, "n": 47}}}}
        d = V.decision_of(s, 3)
        self.assertEqual(V.decision_state(s, d), {"text": "bloc R3 écrit et vérifié", "kind": "ok"})
        h = H.consensus_html(d, V.decision_note(s, d), V.decision_state(s, d))
        self.assertIn('<b class="dstate k-ok">bloc R3 écrit et vérifié</b> · Aucun modèle accepté', h)


class Network(unittest.TestCase):
    def test_packets_of_each_phase(self):
        active = ["ESP32", "RPi_3"]
        self.assertEqual(V.packets_of(None, active, 5), [])
        self.assertEqual(V.packets_of(0, active, 5), [], "local training: no traffic")
        self.assertEqual(V.packets_of(2, active, 5), [], "local evaluation")
        self.assertEqual({(k, l) for _, k, l in V.packets_of(1, active, 5)}, {("weights", "poids"), ("acl", "ACL · modèle prêt")})
        self.assertEqual({(k, l) for _, k, l in V.packets_of(3, active, 5)}, {("acl", "ACL · votes"), ("tx", "tx submitVote")})
        self.assertEqual({(k, l) for _, k, l in V.packets_of(4, active, 5)}, {("tx", "tx finalizeVoting"), ("acl", "ACL · décision")})
        self.assertEqual({(k, l) for _, k, l in V.packets_of(5, active, 5)}, {("weights", "poids acceptés"), ("acl", "ACL · global prêt"), ("acl", "ACL · global")})
        self.assertEqual({(k, l) for _, k, l in V.packets_of(6, active, 5)}, {("tx", "tx ancrage"), ("block", "bloc #5")})
        self.assertEqual({k for _, k, _ in V.packets_of(6, active, None)}, {"tx"}, "no block number without the chain")

    def test_only_active_agents_send(self):
        packets = V.packets_of(3, ["ESP32"], 5)
        self.assertEqual({r[1] for r, _, _ in packets}, {"ESP32"})

    def test_routes_are_drawn_for_every_packet(self):
        for phase in range(7):
            for route, kind, label in V.packets_of(phase, list(V.AGENTS), 9):
                self.assertTrue(H._route(route).startswith("M"), route)

    def running(self, phase, state="VOTE"):
        s = snap()
        p = s["progress"]["value"]
        s["run"]["live"], s["run"]["status"] = True, "en_cours"
        p.update(phase_index=phase, phase=LS.PHASES[phase], round=11, paused_round=None)
        s["agents"]["value"]["ESP32"] = {"state": state, "label": "Vote", "round": 11, "fraction": 0.5}
        return s

    def test_diagram_follows_the_real_phase(self):
        diagram, line = H.network_html(self.running(3))
        self.assertIn("tx submitVote", diagram)
        self.assertIn("lk-tx flow", diagram)
        self.assertIn("nl-tx on", diagram)
        self.assertEqual(line, V.NET_LINE[3])
        self.assertNotIn("nl-block on", diagram)
        diagram, _ = H.network_html(self.running(0))
        self.assertNotIn('class="pk', diagram)
        self.assertNotIn(" on\"", diagram)

    def test_excluded_agents_send_nothing_and_are_marked(self):
        n = V.network(self.running(3))
        self.assertTrue(n["agents"]["Gateway"]["off"])
        self.assertIn("exclu au R7", n["agents"]["Gateway"]["action"])
        self.assertFalse([r for r, _, _ in n["packets"] if r[1] in ("Gateway", "RPi_Zero")])
        self.assertEqual({r[1] for r, _, _ in n["packets"]}, {"ESP32", "RPi_3", "Jetson_Nano"})

    def test_action_of_an_agent_is_its_state(self):
        n = V.network(self.running(3, "ENTRAINEMENT"))
        self.assertEqual(n["agents"]["ESP32"]["action"], "entraîne localement")
        for state in LS.AGENT_STATES:
            self.assertIn(state, V.AGENT_ACTIONS)

    def test_no_packet_when_nothing_runs(self):
        self.assertEqual(V.network(None)["packets"], [])
        self.assertEqual(V.network(snap())["packets"], [])
        self.assertNotIn('class="pk', H.network_html(snap())[0])

    def test_head_is_read_on_the_chain(self):
        s = self.running(6)
        s["chain"] = {"state": "ok", "value": {"head": 4242, "transactions": [], "exclusions": []}}
        self.assertIn("bloc #4242", H.network_html(s)[0])

    def test_scales_with_the_page_and_no_fixed_width(self):
        diagram = H.network_html(snap())[0]
        self.assertIn(f'viewBox="0 0 {H.NET_W} {H.NET_H}"', diagram)
        self.assertRegex((_lab.LAB / "assets" / "lab.css").read_text(encoding="utf-8"), r"\.topo\{display:block;width:100%;height:auto;max-width:1500px;margin:0 auto\}")


class Blocks(WithStandIns):
    def test_rows_equal_the_blocks(self):
        s = snap()
        rows = V.block_rows(s, THRESHOLD)
        for x, b in zip(rows, blocks_of()):
            self.assertEqual((x["round"], x["hash"], x["previous"], x["merkle"], x["global_hash"]), (b["index"], b["hash_bloc"], b["precedent"], b["racine_merkle"], b["contenu"]["global_hash"]))
            self.assertEqual(x["accepted"], b["contenu"]["acceptes"])
            self.assertEqual(x["n_votes"], sum(len(v) for v in b["contenu"]["votes"].values()))
        self.assertEqual(rows[0]["decision"], "2 acceptés · RPi_Zero, Gateway")
        self.assertEqual(rows[0]["kind"], "wait")
        self.assertEqual(rows[2]["decision"], "2 rejetés · 3 abstentions")
        self.assertEqual(rows[7]["decision"], "3 acceptés · honnêtes")
        flip = V.block_rows(snap(FLIP), THRESHOLD)
        for x in flip:
            self.assertNotIn("tricheurs", x["decision"])
            self.assertNotIn("…", x["decision"])
            if "Gateway" in x["accepted"]:
                self.assertEqual(x["decision"], f"{len(x['accepted'])} acceptés · dont Gateway")
        self.assertEqual(rows[7]["kind"], "ok")
        self.assertIn("RPi_Zero", rows[6]["excluded_text"])
        self.assertIn("< 0,20", rows[6]["excluded_text"])
        self.assertIn("depuis R7", rows[8]["excluded_text"])
        self.assertEqual(rows[0]["excluded_text"], "aucun")

    def test_silent_chain_never_says_verified(self):
        rows = V.block_rows(snap(), THRESHOLD)
        self.assertEqual({x["state"] for x in rows}, {"waiting"})
        self.assertIn("vérif…", H.block_card(rows[0], False))
        self.assertNotIn('class="lnk"', H.block_card(rows[0], False))
        self.assertIn('class="lnk"', H.block_card(rows[1], False, False))
        self.assertIn("en cours…", H.selected_html(rows[0], snap()["registry"]["value"]))

    def test_verified_block(self):
        s = snap()
        s["verification"] = {"state": "ok", "value": {"rounds": {1: {"label": V.VERIFIED, "n_ok": 47, "n": 47, "differences": []}, 2: {"label": V.MISMATCH, "n_ok": 46, "n": 47, "differences": ["vote X"]}}}}
        rows = V.block_rows(s, THRESHOLD)
        self.assertIn("✓ 47/47", H.block_card(rows[0], False))
        self.assertIn("✗ 46/47", H.block_card(rows[1], False))
        self.assertIn("ON-CHAIN VERIFIED 47/47", H.selected_html(rows[0], s["registry"]["value"]))
        self.assertIn("décisions du contrat = console ✓", H.selected_html(rows[0], s["registry"]["value"]))
        self.assertIn("vote X", H.selected_html(rows[1], s["registry"]["value"]))

    def test_card_has_only_the_essential_and_the_panel_all_the_detail(self):
        s = snap()
        s["chain"] = {"state": "ok", "value": {"transactions": [{"round": 1, "block": 77, "gas": 1000}, {"round": 1, "block": 78, "gas": 500}], "head": 1, "exclusions": []}}
        row = V.block_rows(s, THRESHOLD)[0]
        card = plain(H.block_card(row, False))
        self.assertIn("Besu #78 · 2 tx", card)
        self.assertNotIn("Merkle", card)
        panel = plain(H.selected_html(row, s["registry"]["value"]))
        for label in ("intègre", "copies identiques", "décision", "modèles acceptés", "F1 macro", "ACC", "actifs · votes", "confiance", "exclus", "hash du bloc", "bloc précédent", "racine de Merkle",
                      "modèle global", "ancrage Besu", "bloc #78 · 2 transactions · gas 1 500", "vérification", "contrat"):
            self.assertIn(label, panel)
        self.assertNotIn("pondéré", panel)

    def test_click_on_a_block_opens_its_panel(self):
        at = self.open()
        self.assertIn("R10 ·", _lab.visible(at.main))
        at.button(key="p3_block_7").click().run()
        _lab.clean(at)
        h = _lab.md(at.main)
        self.assertIn("RPi_Zero, Gateway".split(",")[0], _lab.visible(at.main))
        self.assertEqual(at.session_state["p3"]["selected"][REF], 7)
        self.assertEqual(h.count('class="blk sel"'), 1)
        self.assertRegex(_lab.visible(at.main), r"bloc R7 · ")

    def test_round_buttons_choose_the_decision(self):
        at = self.open()
        self.assertEqual(at.button(key="p3_r_10").proto.type, "primary")
        at.button(key="p3_r_7").click().run()
        _lab.clean(at)
        self.assertIn("Décision du round R7", _lab.visible(at.main))
        self.assertEqual(at.button(key="p3_r_7").proto.type, "primary")
        self.assertEqual(at.button(key="p3_r_10").proto.type, "secondary")


class Journals(WithStandIns):
    def test_three_tabs_newest_first(self):
        at = self.open()
        self.assertEqual([b.label for b in at.button if str(b.key).startswith("p3_tab_")], ["Événements", "Messages FIPA-ACL", "Transactions Besu"])
        t = _lab.visible(at.main)
        self.assertIn("exclusion de", t)
        self.assertLess(t.index("reprise du F1"), t.index("rejet par le vote"))
        at.button(key="p3_tab_1").click().run()
        self.assertIn("signature ✓", _lab.visible(at.main))
        at.button(key="p3_tab_2").click().run()
        self.assertIn("Rien pour l'instant", _lab.visible(at.main), "silent chain: no transaction read")

    def test_transactions_and_their_summary(self):
        s = snap()
        s["chain"] = {"state": "ok", "value": {"transactions": [{"round": 1, "block": 7, "gas": 91692, "sender": "ESP32", "type": "submitVote"}], "head": 1, "exclusions": []}}
        rows = V.log_transactions(s)
        self.assertEqual(rows[0]["text"], "[#7] ESP32 · submitVote · gas 91 692 ✓")
        self.assertEqual(rows[1]["text"], "bilan : 1 transactions · vérification en cours")
        self.assertNotIn('class="lt"', H.log_html(rows), "FIX 14b, P2-9: no time read, no column of times")

    def test_time_of_a_transaction_is_the_time_of_its_besu_block(self):
        """Timestamp of the block, read with eth_getBlockByNumber by the chain reader."""
        import time as _time
        s = snap()
        s["chain"] = {"state": "ok", "value": {"transactions": [{"round": 1, "block": 7, "gas": 9, "sender": "ESP32", "type": "submitVote", "time": 1793621079},
                                                                {"round": 1, "block": 8, "gas": 9, "sender": "RPi_3", "type": "submitVote", "time": None}], "head": 1, "exclusions": []}}
        rows = V.log_transactions(s)
        self.assertEqual([x["t"] for x in rows], [1793621079, None, 1793621079])
        h = H.log_html(rows)
        self.assertIn(f'<span class="lt">{_time.strftime("%H:%M:%S", _time.localtime(1793621079))}</span>', h)
        self.assertIn('<span class="lt">—</span>', h, "a time not read: a dash, never an empty cell")
        self.assertNotIn('<span class="lt"></span>', h)


class Pause(unittest.TestCase):
    """The view of a run round by round, from the lines of the journal of the aggregator. The runtime part: tests/test_fix14_pause.py."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp(prefix="fix14_"))
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.run_ = TL.FakeRun(tmp / "run")
        self.src = TL.sources(state_reader=lambda: {"run_id": TL.RUN_ID, "statut": "en_cours", "rounds": 3})

    def look(self):
        return LS.snapshot(self.run_.dir, self.src, tail=1)

    def pause(self, r, end=None):
        lines = [f"[14:40:00] aggregateur | R{r:02d} etat OUVERTURE_ROUND", f"[14:40:01] aggregateur | R{r:02d} pause : attente de continuer_R{r:02d}"]
        if end is not None:
            lines.append(f"[14:50:00] aggregateur | R{r:02d} pause levee apres {end} s")
        self.run_.append(LS.R.AGREGATEUR, "journal.log", lines)

    def test_without_the_flag_nothing_says_pause(self):
        self.run_.add_round(1)
        s = self.look()
        p = s["progress"]["value"]
        self.assertFalse(p["step_mode"])
        self.assertIsNone(p["paused_round"])
        self.assertIsNone(V.waiting_next(s))
        self.assertIn("automatique", V.mode_line(s)["text"])

    def test_pause_is_seen_and_waits_for_the_verification(self):
        self.run_.add_round(1)
        (self.run_.dir / LS.R.AGREGATEUR / LS.STEP_FLAG).write_text("x", encoding="ascii")
        self.pause(2)
        for a in LS.R.NOMS:                                   # the agents wait for the opening: no phase has started
            self.run_.state(a, 2, "ATTENTE_ROUND")
        s = self.look()
        p = s["progress"]["value"]
        self.assertTrue(p["step_mode"])
        self.assertEqual(p["paused_round"], 2)
        self.assertIsNone(p["phase_index"], "no phase during a pause")
        self.assertEqual(V.mode_line(s)["text"], "round par round · en pause")
        w = V.waiting_next(s)
        self.assertEqual((w["round"], w["done"], w["verified"]), (2, 1, False))
        self.assertIn("round 1 terminé · chaîne sans réponse · le système attend", H.mode_html(V.mode_line(s), {**w}))
        self.assertIn("terminé et vérifié", H.mode_html(V.mode_line(s), {**w, "verified": True}))
        self.assertEqual(V.packets_of(p["phase_index"], ["ESP32"], 1), [])
        self.assertIn("Run en pause", V.status_line(s)["text"])

    def test_the_wait_is_not_in_the_duration_of_the_round(self):
        self.run_.add_round(1)
        (self.run_.dir / LS.R.AGREGATEUR / LS.STEP_FLAG).write_text("x", encoding="ascii")
        self.pause(2, 599)
        self.run_.append(LS.R.AGREGATEUR, "journal.log", ["[14:50:30] aggregateur | R02 etat COLLECTE"])
        s = self.look()
        p = s["progress"]["value"]
        self.assertIsNone(p["paused_round"])
        first = p["phase_history"][2][0]
        self.assertEqual(p["pauses"][2]["seconds"], 599)
        self.assertEqual(first["started_at"], p["pauses"][2]["end"], "the round starts at the end of the pause")
        row = next(x for x in V.frise(s)["rows"] if x["round"] == 2)
        self.assertEqual(row["pause_s"], 599)
        self.assertIn("pause avant R2 · 9 min 59 s, hors durée du round", H.frise_html(s, LS.PHASES))

    def test_a_journal_without_pause_has_the_same_timeline(self):
        self.run_.add_round(1)
        s = self.look()
        self.assertEqual(s["progress"]["value"]["pauses"], {})
        self.assertNotIn("⏸", H.frise_html(s, LS.PHASES))


class Theme(WithStandIns):
    def test_contrast_of_both_palettes(self):
        for name in (TH.DARK, TH.LIGHT):
            ratio, text, surface = TH.worst_contrast(name)
            self.assertGreaterEqual(ratio, 4.5, (name, text, surface))

    def test_contrast_function(self):
        self.assertAlmostEqual(TH.contrast("#000000", "#FFFFFF"), 21.0, places=3)
        self.assertAlmostEqual(TH.contrast("#FFFFFF", "#000000"), 21.0, places=3)

    def test_dark_palette_is_the_one_of_the_mock_up(self):
        d = TH.TOKENS[TH.DARK]
        self.assertEqual((d["bg"], d["card"], d["card2"], d["line"], d["line2"], d["tx"], d["mut"], d["cy"], d["gr"], d["am"], d["rd"], d["vi"]),
                         ("#060A14", "#0B1120", "#0A0F1C", "#18223A", "#223052", "#E2E8F0", "#94A3B8", "#22D3EE", "#34D399", "#FBBF24", "#F87171", "#A78BFA"))

    def test_light_is_a_real_palette(self):
        light = TH.TOKENS[TH.LIGHT]
        self.assertEqual(set(light), set(TH.TOKENS[TH.DARK]))
        self.assertGreater(TH.luminance(light["bg"]), 0.8)
        self.assertEqual(light["card"], "#FFFFFF")
        self.assertLess(TH.luminance(light["tx"]), 0.05)
        css = (_lab.LAB / "assets" / "lab.css").read_text(encoding="utf-8")
        self.assertNotIn("invert(", css, "not an inversion")

    def test_backgrounds_of_the_columns_are_clear_in_both_themes(self):
        """A marked background and a line of 3 px at the top of the column, in both palettes; sign-flip: the rounds where
        Gateway is in the global model are red."""
        css = TH.CSS_FILE.read_text(encoding="utf-8")
        for k in ("colbad", "colbadline", "colgood", "colgoodline"):
            self.assertIn(k, TH.TOKENS[TH.DARK])
            self.assertIn(k, TH.TOKENS[TH.LIGHT])
        rule = lambda sel: css[css.index("\n" + sel + "{"):][:css[css.index("\n" + sel + "{"):].index("}")]
        self.assertIn("box-shadow:inset 0 3px 0 var(--colbadline)", rule(".slot-bad"))
        bdec = css[css.index("\n.bdec{"):]
        bdec = bdec[:bdec.index("}")]
        self.assertIn("white-space:normal", bdec, "P2-4: the pill of a block wraps, never cut")
        self.assertNotIn("ellipsis", bdec)
        self.assertIn("box-shadow:inset 0 3px 0 var(--colgoodline)", rule(".slot-good"))
        for theme in (TH.DARK, TH.LIGHT):
            alpha = float(TH.TOKENS[theme]["colbad"].rsplit(",", 1)[1].rstrip(")"))
            self.assertGreaterEqual(alpha, 0.15, theme)
        s = snap(FLIP)
        h = H.scores_html(s, 10)
        want = ["bad" if x["acceptes_malveillants"] or x["aucun_accepte"] else "good" for x in s["rounds"]["value"]]
        self.assertEqual(re.findall(r'class="slot slot-(bad|good)', h), want)

    def test_every_variable_of_the_css_exists(self):
        css = (_lab.LAB / "assets" / "lab.css").read_text(encoding="utf-8")
        known = set(TH.TOKENS[TH.DARK]) | {f"ph{i}" for i in range(7)} | {f"f-{k}" for k in TH.FLOWS}
        used = set(re.findall(r"var\(--([\w-]+)", css))
        local = set(re.findall(r"--([\w-]+):", css))
        self.assertEqual(used - known - local, set())

    def test_the_button_changes_the_theme_and_the_choice_is_kept_on_both_pages(self):
        at = _lab.app_test()
        self.assertEqual(at.button(key="cs_theme").label, "☀ Mode clair")
        self.assertIn(f"--bg:{TH.TOKENS[TH.DARK]['bg']}", _lab.md(at.main))
        at.button(key="cs_theme").click().run()
        _lab.clean(at)
        self.assertEqual(at.button(key="cs_theme").label, "☾ Mode sombre")
        self.assertIn(f"--bg:{TH.TOKENS[TH.LIGHT]['bg']}", _lab.md(at.main))
        _lab.page(at, P3)
        self.assertIn(f"--bg:{TH.TOKENS[TH.LIGHT]['bg']}", _lab.md(at.main))
        self.assertEqual(at.button(key="cs_theme").label, "☾ Mode sombre")
        _lab.page(at, "views/p1_detection.py")
        self.assertIn(f"--bg:{TH.TOKENS[TH.LIGHT]['bg']}", _lab.md(at.main))
        at.button(key="cs_theme").click().run()
        self.assertIn(f"--bg:{TH.TOKENS[TH.DARK]['bg']}", _lab.md(at.main))


class NothingOfTheMockUp(unittest.TestCase):
    """The figures of the mock-up are invented: none of them is written in the code of the console."""
    VALUES = {0.537, 0.75, 0.749, 0.912, 0.948, 0.947, 0.905, 0.941, 0.94, 92.5, 121086, 109400, 109390, 91692, 3013639, 1377124, 38, 14.5, 6.5, 2654435761, 1103515245, 193}
    TEXTS = ("3 013 639", "1 377 124", "47/47", "29/29", "5,7 ms", "T1499.002", "DDOS-HTTP_FLOOD", "ack_count", "≈ 92", "≈ 193", "0,537", "0,750", "01/11 16:03")

    def files(self):
        for folder in ("core", "ui", "views"):
            yield from (_lab.LAB / folder).glob("*.py")
        yield _lab.LAB / "app.py"

    def test_no_value_of_the_mock_up(self):
        hits = []
        for path in self.files():
            source = path.read_text(encoding="utf-8")
            for n in ast.walk(ast.parse(source)):
                if isinstance(n, ast.Constant):
                    if type(n.value) in (int, float) and n.value in self.VALUES:
                        hits.append((path.name, n.lineno, n.value))
                    if isinstance(n.value, str) and any(x in n.value for x in self.TEXTS):
                        hits.append((path.name, n.lineno, n.value[:40]))
        self.assertEqual(hits, [])


class RunInProgress(unittest.TestCase):
    """A run that grows while the page is open, with its contract on a local EVM: nothing else than a refresh of the page."""

    def setUp(self):
        self.chain = TL.LocalChain("test_only_read_methods_leave_the_process")
        self.chain.setUp()
        self.addCleanup(self.chain.doCleanups)
        self.previous = LS._default
        self.src = self.chain.src
        LS._default = self.src
        self.addCleanup(setattr, LS, "_default", self.previous)
        self.run_ = self.chain.run_
        patcher = mock.patch.object(LS, "active_run", lambda: str(self.run_.dir))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.at = _lab.page(_lab.app_test(), P3)

    def look(self):
        self.at.run()
        _lab.clean(self.at)
        return _lab.visible(self.at.main)

    def test_the_page_follows_the_run_without_any_action(self):
        t = self.look()
        self.assertIn("automatique", t)
        self.assertIn("aucun bloc", t)
        self.assertNotIn("terminé le", t)
        for r in (1, 2):
            self.chain.anchor(r)
            self.run_.add_round(r)
            t = self.look()
            self.assertIn(f"{r} / {r} blocs vérifiés", t)
            self.assertIn("✓ 47/47", t)
            self.assertIn("ON-CHAIN VERIFIED 47/47", t)
            self.assertIn("Bloc sélectionné", t)
        self.at.button(key="p3_tab_2").click().run()
        t = _lab.visible(self.at.main)
        self.assertIn("submitVote", t)
        self.assertIn("décisions du contrat = console ✓", t)
        self.assertFalse(_lab.forbidden_in(t), _lab.forbidden_in(t))

    def test_votes_of_the_round_in_progress_come_from_the_chain(self):
        self.chain.open_round(1)
        s = LS.snapshot(self.run_.dir, self.src, tail=1)
        self.run_.state(LS.R.AGREGATEUR, 1, "COLLECTE")
        s = LS.snapshot(self.run_.dir, self.src, tail=1)
        live = s["live_round"]
        self.assertEqual(live["round"], 1)
        self.assertEqual(live["n_expected"], 20)
        self.assertEqual(live["n_votes"], sum(len(v) for v in live["votes"].values()))
        self.assertGreater(live["n_votes"], 0)
        self.assertEqual(live["votes"], blocks_of()[0]["contenu"]["votes"])

    def test_a_real_difference_is_red(self):
        self.chain.anchor(1)
        self.run_.add_round(1)
        reg = json.loads((self.run_.dir / "aggregateur" / "registre.json").read_text(encoding="utf-8"))
        reg[0]["contenu"]["confiance"]["Gateway"] = 0.5
        (self.run_.dir / "aggregateur" / "registre.json").write_text(json.dumps(reg), encoding="utf-8")
        self.src.files = {}
        self.src.verifications = {}
        self.src.chains[str(self.run_.dir)].verified = {}
        t = self.look()
        self.assertIn("MISMATCH", t)
        self.assertIn("✗", t)

    def test_card_says_what_the_agent_is_doing_with_its_wheel(self):
        self.run_.add_round(1)
        self.run_.state("ESP32", 2, "VOTE")
        self.run_.state(LS.R.AGREGATEUR, 2, "COLLECTE")
        s = LS.snapshot(self.run_.dir, self.src, tail=1)
        row = next(x for x in V.card_rows(s, THRESHOLD) if x["agent"] == "ESP32")
        self.assertEqual((row["doing"], row["busy"]), ("vote", True))
        self.assertIn('class="spin"', H.cards_html(s, THRESHOLD))

    def test_elapsed_and_left(self):
        self.run_.add_round(1)
        s = LS.snapshot(self.run_.dir, self.src, tail=1)
        c = V.clocks(s)
        self.assertIsNotNone(c["elapsed_s"])
        self.assertEqual(c["left_s"], s["progress"]["value"]["eta_s"])


class Falsification(WithStandIns):
    def click(self, at, kind):
        at.selectbox(key="p3_kind").set_value(kind).run()
        at.button(key="p3_tamper").click().run()
        _lab.clean(at)
        return at.session_state["p3"]["tamper"]

    def test_seven_on_the_reference_run(self):
        at = self.open()
        for kind in T.KINDS:
            t = self.click(at, kind)
            self.assertTrue(t["detected"], kind)
            k = sum(1 for ch in T.CHANNELS if t["detections"][ch][0] is True)
            v = _lab.visible(at.main)
            self.assertIn(f"FALSIFICATION DÉTECTÉE — {k} / 5 contrôles", v)
            self.assertIn("registre d'origine intact", v)
            self.assertIn("non comparé", v)                              # silent chain here

    def test_impossible_falsification_is_disabled_with_its_reason(self):
        at = self.open(FLIP)
        at.selectbox(key="p3_kind").set_value("exclusion").run()
        _lab.clean(at)
        self.assertTrue(at.button(key="p3_tamper").disabled)
        self.assertIn("aucune exclusion dans ce registre pour l'instant", _lab.visible(at.main))
        self.assertTrue(self.click(at, "vote")["detected"])

    def test_falsification_of_the_selected_block(self):
        """The block selected in the row of blocks is the one falsified, and the first line says so."""
        at = self.open()
        at.button(key="p3_block_4").click().run()
        t = self.click(at, "vote")
        self.assertEqual((t["round"], t["selected"]), (4, 4))
        self.assertIn("Copie du registre de Gateway, bloc R4", _lab.visible(at.main))
        at.button(key="p3_block_10").click().run()
        _lab.clean(at)
        self.assertNotIn("FALSIFICATION DÉTECTÉE", _lab.visible(at.main), "another block: the result of R4 is not shown")
        t = self.click(at, "swap")
        self.assertEqual(t["rounds"], [9, 10])
        self.assertIn("Copie du registre de Gateway, blocs R9 et R10", _lab.visible(at.main))

    def test_result_hidden_when_the_choice_or_the_run_changes(self):
        at = self.open()
        self.click(at, "trust")
        self.assertIn("FALSIFICATION DÉTECTÉE", _lab.visible(at.main))
        at.selectbox(key="p3_kind").set_value("vote").run()
        self.assertNotIn("FALSIFICATION DÉTECTÉE", _lab.visible(at.main))
        self.click(at, "vote")
        _lab.open_run(at, FLIP)
        self.assertNotIn("FALSIFICATION DÉTECTÉE", _lab.visible(at.main))


class RealBlock(WithStandIns):
    """What the cards, the matrix and the consensus say is what the block of the round says."""

    def test_matrix_equals_the_block_of_every_round_of_the_three_runs(self):
        for run in (REF, FLIP, str(runs_v2.dossier_run("1att_bruit_gaussien_r1"))):
            for b in blocks_of(run):
                c = b["contenu"]
                view = LS.round_view(b)
                self.assertEqual(view["active"], c["actifs"])
                for i in c["actifs"]:
                    for j in c["actifs"]:
                        cell = view["matrix"][i][j]
                        if i == j:
                            self.assertEqual(cell, {"f1": c["f1_propres"][i], "vote": None})
                        else:
                            self.assertEqual(cell, {"f1": c["scores"][i][j], "vote": c["votes"][i][j]})

    def test_the_rule_of_the_contract_gives_the_decision_of_every_block(self):
        """The majority shown is the one of FLTrustRegistry.sol: counted again here, it gives the decision written in each real block."""
        n = 0
        for run in (REF, FLIP, str(runs_v2.dossier_run("1att_bruit_gaussien_r1"))):
            for b in blocks_of(run):
                c = b["contenu"]
                for x in LS.round_view(b)["consensus"]:
                    want = "ACCEPTED" if x["accept"] >= x["majority"] else "REJECTED" if x["reject"] >= x["majority"] else "ABSTAIN"
                    self.assertEqual(x["decision"], want, (run, c["round"], x))
                    self.assertEqual(x["decision"], c["consensus"][x["agent"]])
                    self.assertEqual(x["trust"], c["confiance"][x["agent"]])
                    self.assertEqual(x["weight"], c["poids"].get(x["agent"]))
                    self.assertLessEqual(x["accept"] + x["reject"], len(c["actifs"]) - 1)      # a voter may abstain
                    n += 1
        self.assertGreater(n, 100)
        self.assertEqual((LS.majority_of(4), LS.majority_of(3), LS.majority_of(2), LS.majority_of(1)), (3, 2, 2, None))

    def test_a_vote_cast_is_counted_where_it_was_cast(self):
        b = json.loads(json.dumps(blocks_of()[0]))
        b["contenu"]["votes"]["ESP32"]["Gateway"] = "ACCEPT"
        before = next(x for x in LS.round_view(blocks_of()[0])["consensus"] if x["agent"] == "Gateway")
        after = next(x for x in LS.round_view(b)["consensus"] if x["agent"] == "Gateway")
        self.assertEqual(after["accept"] - before["accept"], int(blocks_of()[0]["contenu"]["votes"]["ESP32"]["Gateway"] != "ACCEPT"))


class ValidatedReader(WithStandIns):
    def test_reference_run_also_goes_through_the_reader_of_the_dashboard(self):
        stub = _lab.StubReader(_lab.simulated_live_v2(demo_v2.references_onchain(SC)))
        restore = _lab.install(stub)
        try:
            at = self.open()
            at.button(key="p3_verify").click().run()
            _lab.clean(at)
            self.assertEqual(stub.runs, [SC])
            t = _lab.visible(at.main)
            self.assertIn("Lecteur validé du dashboard", t)
            self.assertIn("111/111", t)
            self.assertFalse(_lab.forbidden_in(t), _lab.forbidden_in(t))
        finally:
            restore()

    def test_chain_silent_for_the_validated_reader(self):
        stub = _lab.StubReader(_lab.offline())
        restore = _lab.install(stub)
        try:
            at = self.open()
            at.button(key="p3_verify").click().run()
            _lab.clean(at)
            self.assertIn("Lecteur validé du dashboard : chaîne sans réponse", _lab.visible(at.main))
        finally:
            restore()


class ChainLive(unittest.TestCase):
    def test_read_only_methods(self):
        for m in ("eth_sendTransaction", "eth_sendRawTransaction", "personal_unlockAccount", "eth_call"):
            with self.assertRaises(ValueError):
                chain_live.rpc(m)
        self.assertEqual(chain_live.config(), {"chain_id": 1337, "validators": 4})
        self.assertEqual((chain_live.HOST, chain_live.PORT), ("127.0.0.1", 18545))


class Startup(WithStandIns):
    """The start of the real system, read in its traces; nothing is sped up, nothing is simulated."""

    def full(self, t0):
        c = {n: {"state": "running", "health": "healthy" if n in (LS.LD.REDIS_CONTAINER, "v2-prosody") else None, "started_at": t0 + 30, "finished_at": None,
                 "exit_code": None, "oom": None} for n in V.RUN_CONTAINERS}
        return c

    def test_steps_come_from_the_traces(self):
        t0 = 1000.0
        b = V.boot_steps([], {}, None, t0, t0 + 12)
        self.assertEqual([x["done"] for x in b["steps"]], [False] * 7, "nothing yet")
        self.assertEqual(b["elapsed_s"], 12)
        self.assertEqual(b["steps"][2]["label"], f"conteneurs 0/{len(V.RUN_CONTAINERS)} démarrés")
        b = V.boot_steps(["[1/8] Controles", "[4/8] Dossier neuf et contrat neuf"], {}, None, t0, t0 + 20)
        self.assertTrue(b["steps"][0]["done"])
        old = {n: {**x, "started_at": t0 - 600} for n, x in self.full(t0).items()}
        self.assertFalse(V.boot_steps([], old, None, t0, t0)["steps"][2]["done"], "a container of the run before is not started by this run")
        s = snap()
        s["startup"]["value"]["connected"] = ["ESP32", "RPi_3"]
        s["xmpp"] = {"state": "ok", "value": {"presence": {"ESP32": True, "RPi_3": False}}}
        b = V.boot_steps([], self.full(t0), s, t0, t0 + 70)
        labels = [x["label"] for x in b["steps"]]
        self.assertEqual(labels[2:], [f"conteneurs {len(V.RUN_CONTAINERS)}/{len(V.RUN_CONTAINERS)} démarrés", "Redis et Prosody sains", "agents connectés 2/5",
                                      "agrégateur connecté", "présence XMPP 1/5"])
        self.assertEqual([x["done"] for x in b["steps"]], [True, True, True, True, False, False, False])
        self.assertFalse([x for x in labels if "données" in x or "modèle" in x], "no step without a trace")

    def test_the_start_ends_when_round_1_opens(self):
        s = snap()
        self.assertTrue(V.booting(None, True, False))
        self.assertFalse(V.booting(None, False, False), "nothing started")
        self.assertFalse(V.booting(None, True, True), "the launcher checks the end of a run")
        self.assertFalse(V.booting(s, True, False), "R1 has opened")
        s["rounds"]["value"], s["progress"]["value"]["round"], s["run"]["status"] = [], None, "demarrage"
        s["progress"]["value"]["processes"][LS.R.AGREGATEUR] = None
        self.assertTrue(V.booting(s, False, False), "en_cours.json says « demarrage »")
        s["progress"]["value"]["round"], s["run"]["status"] = 1, "en_cours"
        self.assertTrue(V.booting(s, True, False), "the agents wait for R1, the aggregator has not opened it: run of 07/11/2026 at 14:19:45")
        s["progress"]["value"]["processes"][LS.R.AGREGATEUR] = {"round": 1, "state": "OUVERTURE_ROUND"}
        self.assertFalse(V.booting(s, True, False))

    def test_spade_is_amber_while_the_system_starts_and_red_only_for_a_failure(self):
        system = {"containers": {"state": "ok", "value": {n: {"state": "exited", "health": None, "started_at": None} for n in V.RUN_CONTAINERS}},
                  "prosody": False, "redis": {"state": "indisponible"}, "head": None, "llm": {"state": "ok", "value": {"busy": False}}}
        bad = V.services(system, True)
        self.assertEqual([x["kind"] for x in bad[:3]], ["bad"] * 3, "a real failure")
        up = V.services(system, True, "starting")
        self.assertEqual([(x["kind"], x["value"]) for x in up[:3]], [("wait", "démarrage…")] * 3)
        self.assertEqual(bad[3]["kind"], "bad")
        self.assertEqual(up[3]["kind"], "off", "no red while the system starts, Besu included")
        end = V.services(system, True, "finishing")
        self.assertEqual(end[0]["value"], "contrôles de fin…")
        self.assertNotIn("bad", [x["kind"] for x in end[:3]])
        h = H.services_html(up)
        self.assertEqual(h.count('class="svc k-wait"'), 3)

    def test_typical_start_is_measured_on_the_runs_that_have_ended(self):
        with tempfile.TemporaryDirectory() as d:
            rows = []
            for name, opened in (("run_x_20261102_150955_demo", "15:11:15"), ("run_x_20261102_235930_demo", "00:01:10"), ("run_x_20261103_100000_demo", "10:01:30")):
                (Path(d) / name / "aggregateur").mkdir(parents=True)
                (Path(d) / name / "aggregateur" / "journal.log").write_text(f"[{opened}] aggregateur | agent SPADE aggregator@prosody connecte (TLS verifie)\n[{opened}] aggregateur | R01 etat OUVERTURE_ROUND\n", encoding="utf-8")
                rows.append({"dir": str(Path(d) / name), "demo": True, "status": "termine"})
            self.assertEqual([LS.startup_seconds(x["dir"]) for x in rows], [80, 100, 90], "the third one starts before midnight")
            h = LS.startup_history(rows + [{**rows[0], "status": "interrompu"}])
            self.assertEqual((h["median_s"], h["n"]), (90, 3))
            self.assertIn("journal de l'agrégateur", h["source"])
            self.assertEqual(LS.startup_history([])["median_s"], None)
            t = plain(H.boot_html(V.boot_steps(["[4/8] x"], {}, None, 1000.0, 1075.0), h))
            self.assertIn("Démarrage du système réel · 1 min 15 s depuis le lancement", t)
            self.assertIn("Le démarrage prend quelques minutes (médiane 1 min 30 s sur 3 runs terminés", t)
            self.assertIn("✓ contrôles et chaîne Besu", t)
            self.assertIn("○ contrat du run déployé", t)
            self.assertNotIn("médiane", plain(H.boot_html(V.boot_steps([], {}, None, 1000.0, 1001.0), LS.startup_history([]))), "no typical value without a run")

    def test_page_while_the_system_starts(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "0"}):
            (Path(d) / "l.log").write_text("[1/8] Controles\n[2/8] Avant toute action\n[3/8] Chaine Besu v2\n", encoding="utf-8")
            class Fake:
                pid = 77
                def poll(self):
                    return None
            l = LN.Launcher(popen=lambda argv, **k: Fake(), log_file=Path(d) / "l.log")
            l.process, l.started_at = Fake(), time.time() - 42
            LS.read_state_file = lambda: {"statut": "termine", "pid": 1, "dossier_run": "live/x", "run_id": "a-1"}
            # the system starts, its Prosody port is not open yet, whatever the real port of this machine does
            with mock.patch.object(LN, "launcher", l), mock.patch.object(LS.LD, "probe_tcp", lambda port: False):
                at = self.open(None)
                h = _lab.md(at.main)
                self.assertIn("Démarrage du système réel", h)
                self.assertIn("depuis le lancement", h)
                self.assertIn("○ contrôles et chaîne Besu", plain(h))
                self.assertIn('class="svc k-wait"', h)
                self.assertNotIn('class="svc k-bad"', h)


class Falsified(WithStandIns):
    """What a falsification changes is shown, block by block and control by control; only a copy in memory changes."""

    @classmethod
    def setUpClass(cls):
        cls.rn = demo_v2.run(SC)
        cls.roots = {r: v["root"] for r, v in demo_v2.references_onchain(SC)["rounds"].items()}

    def test_each_detection_has_its_values(self):
        for kind in T.KINDS:
            with self.subTest(kind=kind):
                t = T.attempt(self.rn, "Gateway", kind, self.roots, 7, ["RPi_Zero", "Gateway"])
                for ch in T.CHANNELS:
                    proofs = t["evidence"][ch]
                    self.assertEqual(bool(proofs), t["detections"][ch][0] is True, (kind, ch))
                    for p in proofs:
                        self.assertNotEqual(p["copy"], p["reference"], (kind, ch, p))
                        self.assertTrue(p["source"])
                if t["evidence"]["valeur on-chain"]:
                    self.assertEqual(t["evidence"]["valeur on-chain"][0]["source"], "contrat du run, roundMerkleRoot")
                    self.assertEqual(t["evidence"]["valeur on-chain"][0]["reference"], self.roots[t["evidence"]["valeur on-chain"][0]["round"]][:T.SHOWN])

    def test_the_result_shows_the_five_controls(self):
        t = T.attempt(self.rn, "Gateway", "vote", self.roots, 7)
        h = H.tamper_html(t, T.CHANNELS, {c: c for c in T.CHANNELS})
        k = sum(1 for ch in T.CHANNELS if t["detections"][ch][0] is True)
        self.assertEqual(h.count("✗ DÉTECTÉ"), k)
        self.assertEqual(h.count("✓ inchangé"), 5 - k)
        self.assertEqual(h.count('<ul class="proof">'), k)
        self.assertIn("Le registre réel et la blockchain sont inchangés : seule une copie en mémoire a été modifiée.", plain(h))
        self.assertIn("(contrat du run, roundMerkleRoot)", plain(h))
        self.assertIn("– non comparé", H.tamper_html(T.attempt(self.rn, "Gateway", "vote", None, 7), T.CHANNELS, {c: c for c in T.CHANNELS}), "silent chain")

    def test_the_falsified_block_is_marked_and_the_real_one_keeps_its_check(self):
        s = snap()
        s["verification"] = {"state": "ok", "value": {"rounds": {7: {"label": V.VERIFIED, "n_ok": 47, "n": 47, "differences": []}}}}
        b = next(x for x in V.block_rows(s, THRESHOLD) if x["round"] == 7)
        h = H.block_card(b, True, False, True)
        self.assertIn('<div class="tmk">copie falsifiée</div>', h)
        self.assertIn("✓ 47/47", h)
        self.assertNotIn("copie falsifiée", H.block_card(b, True, False))

    def test_page_marks_the_block_and_clears_it(self):
        at = self.open()
        at.button(key="p3_block_7").click().run()
        at.selectbox(key="p3_kind").set_value("vote").run()
        at.button(key="p3_tamper").click().run()
        _lab.clean(at)
        h = _lab.md(at.main)
        self.assertEqual(h.count("copie falsifiée"), 1, "the block falsified, at once")
        self.assertIn("seule une copie en mémoire a été modifiée", _lab.visible(at.main))
        at.button(key="p3_tamper_clear").click().run()
        _lab.clean(at)
        self.assertIsNone(at.session_state["p3"]["tamper"])
        self.assertNotIn("copie falsifiée", _lab.md(at.main))
        self.assertNotIn("FALSIFICATION DÉTECTÉE", _lab.visible(at.main))


class Width(unittest.TestCase):
    """The 2 pages take the whole width; the network keeps the size of its text on a lower drawing; the ribbon EXCLU stays in its card."""

    def rule(self, css, sel):
        i = css.index("\n" + sel + "{") + 1
        return css[i:css.index("}", i)]

    def test_no_maximum_width_and_a_thin_equal_margin(self):
        css = TH.CSS_FILE.read_text(encoding="utf-8")
        main = self.rule(css, '[data-testid="stMainBlockContainer"],.stMainBlockContainer')
        self.assertIn("max-width:none", main)
        self.assertIn("padding:18px 20px 48px", main)
        self.assertNotIn("1360px", css)

    def test_network_lower_with_the_same_text(self):
        css = TH.CSS_FILE.read_text(encoding="utf-8")
        self.assertIn("font:600 13px", self.rule(css, ".nt"))
        self.assertIn("font-size:11px", self.rule(css, ".ns"))
        self.assertNotIn("max-height", self.rule(css, ".topo"), "a maximum height would shrink the text of the drawing")
        self.assertLess(H.NET_H, 420)
        ys = list(H.AGENT_Y)
        self.assertTrue(all(b - a > H.AGENT_H for a, b in zip(ys, ys[1:])), "agents never overlap")
        self.assertLessEqual(ys[-1] + H.AGENT_H, H.NET_H)
        vs = list(H.VALIDATOR_Y)
        self.assertTrue(all(b - a > H.VALIDATOR_H for a, b in zip(vs, vs[1:])))
        self.assertLessEqual(vs[-1] + H.VALIDATOR_H, H.NET_H)
        self.assertLessEqual(H.REDIS_Y + H.HUB_H, H.NET_H)
        self.assertGreater(H.REDIS_Y, H.PROSODY_Y + H.HUB_H)
        h = H.network_html(None)[0]
        self.assertIn(f'viewBox="0 0 {H.NET_W} {H.NET_H}"', h)

    def test_ribbon_inside_its_card(self):
        css = TH.CSS_FILE.read_text(encoding="utf-8")
        stamp = self.rule(css, ".stamp")
        self.assertNotRegex(stamp, r"(right|left|top):-", "never pushed out of its card")
        self.assertIn("background:var(--stamp)", stamp)
        self.assertEqual(H.cards_html(snap(), THRESHOLD).count('<div class="stamp">EXCLU · R7</div>'), 2, "same text")


class Finishing(WithStandIns):
    """Finishing touches of the two pages."""

    def test_no_count_of_transactions_per_validator(self):
        h, _ = H.network_html(snap())
        self.assertNotIn("inclut les tx", h)
        self.assertEqual(h.count("valide (QBFT) · bloc"), 4)
        self.assertIn(str(snap()["transactions"]["value"]["n"]), plain(H.tiles_html(snap(), CONSTANTS)), "the total stays in its tile")


class Prestart(WithStandIns):
    """A run prestarted by demo/lancer_demo.ps1 or by the console; a click with its settings opens its R1 (continuer_R01), other settings stop it
    and start the run asked normally; after the end of a run the next one is prestarted; replaced after RENEW_S; never in read-only mode."""

    def setUp(self):
        super().setUp()
        self.out = Path(tempfile.mkdtemp(prefix="fix16_"))
        self.addCleanup(shutil.rmtree, self.out, ignore_errors=True)
        patch = mock.patch.object(LN, "OUTPUT", self.out)
        patch.start()
        self.addCleanup(patch.stop)
        self.env = mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "0"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.alive = set()
        self.calls = []

    def launcher(self):
        test = self

        class Fake:
            def __init__(self):
                self.ended, self.pid = False, 5000 + len(test.calls)

            def poll(self):
                return 0 if self.ended else None

        def popen(argv, **k):
            self.calls.append(list(argv))
            return Fake()
        return LN.Launcher(popen=popen, log_file=self.out / "l.log", is_alive=lambda pid: pid in self.alive)

    def run_folder(self, name="run_2att_collusion_r1_20261107_150000_demo", launched=False):
        agg = self.out / "live" / name / LS.R.AGREGATEUR
        agg.mkdir(parents=True)
        (agg / LN.PRESTART_FLAG).write_bytes(b"x")
        if launched:
            (agg / LN.OPEN_FIRST).write_bytes(b"")
        return agg

    def state(self, name="run_2att_collusion_r1_20261107_150000_demo", statut="en_cours", rounds=2, pid=777):
        return {"statut": statut, "dossier_run": f"live/{name}", "scenario": SC, "rounds": rounds, "pid": pid, "pre_demarrage": True, "run_id": name}

    RUNNING = {LN.AGGREGATOR: {"state": "running"}}
    STOPPED = {LN.AGGREGATOR: {"state": "exited"}}

    def test_closed_list(self):
        self.assertEqual(LN.start_argv(SC, 10, prestart=True)[-2:], ["-Demo", "-PreDemarrage"])
        self.assertTrue(LN.allowed_argv(LN.start_argv(SC, 10, prestart=True)))
        self.assertFalse(LN.allowed_argv(LN.start_argv(SC, 10, True, True)), "the mode is chosen at the click")
        base = [*LN.POWERSHELL, str(LN.START_SCRIPT)]
        self.assertFalse(LN.allowed_argv([*base, "-Scenario", SC, "-Rounds", "3", "-PreDemarrage"]), "always -Demo")
        self.assertEqual(LN.start_argv(SC, 10), [*base, "-Scenario", SC, "-Rounds", "10", "-Demo"], "automatic: the command of before")

    def test_click_with_its_settings_opens_r1_and_starts_nothing(self):
        for step, files in ((False, [LN.OPEN_FIRST, LN.PRESTART_FLAG]), (True, [LN.OPEN_FIRST, LN.PRESTART_FLAG, LN.STEP_FLAG])):
            with self.subTest(step=step):
                name = f"run_{step}"
                agg = self.run_folder(name)
                l = self.launcher()
                self.assertEqual(l.start(SC, 2, self.state(name), self.RUNNING, step=step), "prestarted")
                self.assertEqual(sorted(p.name for p in agg.iterdir()), sorted(files))
                self.assertEqual(self.calls, [], "no script started: the R1 of the prestarted run opens")
                with self.assertRaises(LN.Refused):                      # launched: a run in progress, one at a time
                    l.start(SC, 2, self.state(name), self.RUNNING, step=step)

    def test_other_settings_stop_it_then_start_normally(self):
        self.run_folder()
        l = self.launcher()
        self.alive.add(777)
        self.assertEqual(l.start(SC, 3, self.state(), self.RUNNING), "replaced")
        self.assertEqual(self.calls, [LN.stop_argv()])
        self.assertEqual(l.pending, (SC, 3, False))
        self.assertIsNone(l.keep(self.state(statut="interrompu"), self.STOPPED), "its launcher still ends the run")
        l.stopper.ended = True
        self.alive.clear()
        self.assertEqual(l.keep(self.state(statut="interrompu"), self.STOPPED), "start")
        self.assertEqual(self.calls[-1], LN.start_argv(SC, 3), "normal start, no prestart flag")
        self.assertEqual(l.want, (SC, 3))

    def test_after_the_end_of_a_run_the_next_one_is_prestarted(self):
        self.run_folder(launched=True)
        l = self.launcher()
        l.want = (SC, 2)
        self.alive.add(777)
        self.assertIsNone(l.keep(self.state(statut="termine"), self.STOPPED), "the launcher still checks the end")
        self.alive.clear()
        self.assertEqual(l.keep(self.state(statut="termine"), self.STOPPED), "prestart")
        self.assertEqual(self.calls, [LN.start_argv(SC, 2, prestart=True)])
        self.assertIsNone(l.keep(self.state(statut="termine"), self.STOPPED), "its own script runs")
        self.assertEqual(len(self.calls), 1)

    def test_settings_read_again_from_the_run_that_ended(self):
        """Seen during the checks: a change of a source file makes Streamlit import the modules again, the launcher of the console is new and has
        forgotten its settings. A run clicked and seen running by this console gives them again when it ends; a run it never saw running does not
        (demo/lancer_demo.ps1 may be prestarting at that very moment)."""
        self.run_folder(launched=True)
        fresh = self.launcher()                                   # the module imported again during the run
        self.assertIsNone(fresh.keep(self.state(), self.RUNNING))
        self.assertIsNone(fresh.want)
        self.assertEqual(fresh.keep(self.state(statut="termine"), self.STOPPED), "prestart")
        self.assertEqual(self.calls[-1], LN.start_argv(SC, 2, prestart=True))
        other = self.launcher()                                   # a console that never saw that run running
        self.assertIsNone(other.keep(self.state(statut="termine"), self.STOPPED))
        self.assertIsNone(other.want)
        self.assertEqual(len(self.calls), 1)

    def test_a_prestarted_run_waiting_too_long_is_replaced(self):
        self.run_folder()
        l = self.launcher()
        now = 10_000.0
        self.assertIsNone(l.keep(self.state(), self.RUNNING, ready_since=now - 60, now=now))
        self.assertEqual(l.want, (SC, 2), "a run prestarted by lancer_demo.ps1 is adopted")
        self.assertEqual(l.keep(self.state(), self.RUNNING, ready_since=now - LN.RENEW_S - 1, now=now), "renew")
        self.assertEqual(self.calls, [LN.stop_argv()])
        self.assertIsNone(l.keep(self.state(), self.RUNNING, ready_since=now - LN.RENEW_S - 1, now=now), "one stop at a time")

    def test_failures_stop_the_prestarts_and_a_click_resets_them(self):
        l = self.launcher()
        l.want = (SC, 2)
        for k in range(LN.MAX_FAILURES):
            self.run_folder(f"run_{k}")
            l.keep(self.state(f"run_{k}", statut="echec"), self.STOPPED, now=1000.0 + k * LN.RETRY_S)
            l.process.ended = True
        self.assertEqual(l.failures, LN.MAX_FAILURES)
        n = len(self.calls)
        self.assertIsNone(l.keep(self.state("run_1", statut="echec"), self.STOPPED, now=99_999.0))
        self.assertEqual(len(self.calls), n, "no more prestart")
        self.run_folder("run_ok", launched=True)
        l._count(self.state("run_ok", statut="termine"))
        self.assertEqual(l.failures, 0)

    def test_stop_ends_the_prestarts(self):
        self.run_folder()
        l = self.launcher()
        l.keep(self.state(), self.RUNNING)
        l.stop()
        self.assertEqual((l.want, l.pending, self.calls), (None, None, [LN.stop_argv()]))
        self.assertIsNone(l.keep(self.state(statut="interrompu"), self.STOPPED, now=99_999.0))

    def test_never_in_read_only_mode(self):
        self.run_folder()
        l = self.launcher()
        with mock.patch.dict("os.environ", {"DEMO_LAB_READONLY": "1"}):
            l.want = (SC, 2)
            self.assertIsNone(l.keep(None, {}))
            self.assertIsNone(l.keep(self.state(), self.RUNNING, ready_since=0.0, now=99_999.0))
            for call in (lambda: l.start(SC, 2, self.state(), self.RUNNING), lambda: LN.launch_prestarted(self.out / "live" / "run_2att_collusion_r1_20261107_150000_demo", False),
                         lambda: LN.prestart_detached(SC, 2, popen=None)):
                with self.assertRaises(LN.Refused):
                    call()
        self.assertEqual(self.calls, [])

    def test_lancer_demo_prestarts_in_the_background(self):
        got = []
        log = self.out / "lanceur.log"
        log.write_text("sortie du run avant\n", encoding="utf-8")
        with mock.patch.object(LN, "LOG_FILE", log):             # never the real log of the console
            p = LN.prestart_detached(SC, 2, popen=lambda argv, **k: got.append((argv, k)) or SimpleNamespace(pid=1))
        self.assertEqual((self.out / LN.PREVIOUS_LOG).read_text(encoding="utf-8"), "sortie du run avant\n", "the output before stays readable")
        self.assertEqual(got[0][0], LN.start_argv(SC, 2, prestart=True))
        self.assertTrue(got[0][1]["creationflags"] & LN.CREATE_NO_WINDOW)
        self.assertEqual(p.pid, 1)
        demo = (_lab.PROJECT_ROOT / "demo" / "lancer_demo.ps1").read_text(encoding="utf-8")
        self.assertIn("& $PyV2 -B -m demo_lab.core.live_launch $PreScenario $PreRounds", demo)
        self.assertIn("[string]$PreScenario = '2att_collusion_r1'", demo)
        self.assertIn("[int]$PreRounds = 10", demo)
        self.assertEqual(LN.DEFAULT_PRESTART, ("2att_collusion_r1", 10))
        self.assertLess(demo.index("Write-Host \"$pret"), demo.index("demo_lab.core.live_launch"), "after « Système prêt »")
        again = demo[demo.index("0. run pre-demarre (FIX 16)"):demo.index("# ------------------------------------------------------------------------------------------------ 1. conteneurs v2")]
        self.assertIn("-and (Test-Path (Join-Path $agg 'pre_demarrage')) -and -not (Test-Path (Join-Path $agg 'continuer_R01'))", again, "run again: the waiting run first")
        self.assertIn("& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'arreter_demo.ps1') -GarderDocker", again)
        self.assertLess(demo.index("0. run pre-demarre (FIX 16)"), demo.index("& $PyV2 -B demo_lab\\check_demo_lab.py --besu live --rapide |"), "before the quick check, which wants a page at rest")
        stop = (_lab.PROJECT_ROOT / "demo" / "arreter_demo.ps1").read_text(encoding="utf-8")
        part = stop[stop.index("Write-Host '2. Run pre-demarre (FIX 16)'"):stop.index("if (-not $GarderDocker)")]      # before the choice: both modes
        self.assertIn("& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'arreter_systeme_reel.ps1')", part)
        self.assertIn("(Test-Path (Join-Path $agg 'pre_demarrage')) -and -not (Test-Path (Join-Path $agg 'continuer_R01'))", part, "only a run waiting for its click")
        self.assertNotIn("validator", part)

    def test_page_with_a_prestarted_run_ready(self):
        """Every step done in the traces, R1 waiting: « Système prêt », its settings chosen, the 2 buttons on; the click writes continuer_R01 only."""
        name = "run_2att_collusion_r1_20261107_150000_demo"
        run = TL.FakeRun(self.out / "live" / name)
        agg = run.dir / LS.R.AGREGATEUR
        (agg / LN.PRESTART_FLAG).write_bytes(b"x")
        for p in LS.PROCESSES:
            run.append(p, "journal.log", [f"[14:29:00] {p} | agent SPADE {LS.R.DOSSIERS[p]}@prosody connecte (TLS verifie), FSM A -> B"])
        run.append(LS.R.AGREGATEUR, "journal.log", [f"[14:29:05] aggregateur | presence XMPP : {LS.R.DOSSIERS[a]}@prosody disponible (available)" for a in LS.R.NOMS]
                   + ["[14:29:06] aggregateur | R01 etat OUVERTURE_ROUND", "[14:29:06] aggregateur | R01 pause : attente de continuer_R01"])
        state = {**self.state(name), "run_id": TL.RUN_ID, "debut_epoch": 0}
        LS._default = TL.sources(state_reader=lambda: state)
        LS.read_state_file = lambda: state
        (self.out / "l.log").write_text("[4/8] Dossier neuf et contrat neuf\n", encoding="utf-8")
        l = self.launcher()
        with mock.patch.object(LS, "OUTPUT", self.out), mock.patch.object(LN, "launcher", l), mock.patch.object(LS.LD, "probe_tcp", lambda port: True), \
                mock.patch.object(LN, "RENEW_S", 10 ** 9):        # the journal of the fake run is dated by its identifier (09/10/2026): no renewal here
            at = self.open(None)
            t = _lab.visible(at.main)
            self.assertIn("Système prêt : le round 1 démarre dès le clic", t)
            self.assertIn("Prêt · R1 au clic", t)
            self.assertEqual(at.number_input(key="p3_rounds").value, 2, "the settings of the prestarted run")
            self.assertEqual(at.selectbox(key="p3_scenario").value, SC)
            self.assertFalse(at.button(key="p3_start").disabled)
            self.assertFalse(at.button(key="p3_step").disabled)
            self.assertFalse(at.button(key="p3_stop").disabled)
            self.assertFalse(at.get("warning"), "no warning of a widget set twice")
            at.button(key="p3_step").click().run()
            self.assertEqual(sorted(p.name for p in agg.iterdir() if p.suffix != ".log" and p.suffix != ".jsonl" and p.suffix != ".json"),
                             sorted([LN.PRESTART_FLAG, LN.OPEN_FIRST, LN.STEP_FLAG]))
            self.assertEqual(self.calls, [], "nothing started: the R1 of the prestarted run opens")
        src = (_lab.LAB / P3).read_text(encoding="utf-8")                # seen in Chrome: drawn with « Pilotage » only, the line stayed at « 5/7 »
        pilot = src[src.index("def control_panel"):src.index("def moved_cards")]
        self.assertIn("prestart_panel()", pilot)
        self.assertNotIn("prestart_line(", pilot, "the line is drawn by its own live zone, refreshed every few seconds")

    def test_redis_not_read_yet_is_never_red(self):
        """Seen in Chrome: the console just started, a run active, Redis not read yet: « arrêté » in red although it answers PONG a moment later."""
        system = {"containers": {"state": "ok", "value": {n: {"state": "running"} for n in V.RUN_CONTAINERS}}, "prosody": True,
                  "redis": LS.connecting("x", 0.0), "head": None, "llm": {"state": "off"}}
        redis = next(x for x in V.services(system, failing=True) if x["name"] == "Redis")
        self.assertEqual((redis["kind"], redis["value"]), ("wait", "connexion…"))
        system["redis"] = LS.unavailable("x", 0.0, "conteneur Redis arrêté")
        self.assertEqual(next(x for x in V.services(system, failing=True) if x["name"] == "Redis")["kind"], "bad", "a real failure stays red")

    def test_agents_done_before_the_aggregator_are_not_red(self):
        """Seen in Chrome at the end of each run: the 5 agents end (code 0) while the aggregator still anchors: « 1 / 6 en marche » in red."""
        def system(agent_state, code):
            c = {n: {"state": "running", "exit_code": None} for n in V.RUN_CONTAINERS}
            for n in c:
                if "-agent-" in n:
                    c[n] = {"state": agent_state, "exit_code": code}
            return {"containers": {"state": "ok", "value": c}, "prosody": True, "redis": LS.field({}, "x", 0.0), "head": None, "llm": {"state": "off"}}
        spade = next(x for x in V.services(system("exited", 0), failing=True) if x["name"] == "SPADE")
        self.assertEqual((spade["kind"], spade["value"]), ("wait", "1 / 6 en marche"))
        self.assertEqual(next(x for x in V.services(system("exited", 137), failing=True) if x["name"] == "SPADE")["kind"], "bad", "a crash stays red")
        self.assertEqual(next(x for x in V.services(system("running", None), failing=True) if x["name"] == "SPADE")["kind"], "ok")

    def test_renewal_below_the_bound_of_the_runtime(self):
        """Read in the source of the runtime (the console never imports fl_v2)."""
        src = (_lab.PROJECT_ROOT / "docker" / "fl_v2" / "runtime.py").read_text(encoding="utf-8")
        bound = float(re.search(r'^DRAPEAU_PAUSE, CONTINUER_TOUS, PAUSE_MAX_S, PAUSE_LECTURE_S = "round_par_round", "continuer_tous", ([\d.]+), [\d.]+$', src, re.M).group(1))
        self.assertLess(LN.RENEW_S, bound)
        self.assertLess(bound, 3600)
        self.assertIn(f'DRAPEAU_PRE_DEMARRAGE = "{LN.PRESTART_FLAG}"', src)
        self.assertIn('suite, tous = self.ctx.sortie / f"continuer_R{r:02d}"', src)
        self.assertEqual(LN.OPEN_FIRST, "continuer_R01")


class PrestartedRun(unittest.TestCase):
    """What the page reads of a prestarted run: its R1 waits for the click (not a pause round by round), it is ready when every step is done,
    a prestarted run never launched is not in « Historique »."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="fix16_run_"))
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.run = TL.FakeRun(self.d / "run_2att_collusion_r1_20261107_150000_demo")
        (self.run.dir / "aggregateur" / LN.PRESTART_FLAG).write_bytes(b"x")
        self.run.state(LS.R.AGREGATEUR, 1, "OUVERTURE_ROUND")
        self.run.append(LS.R.AGREGATEUR, "journal.log", ["[14:30:01] aggregateur | R01 pause : attente de continuer_R01"])

    def snapshot(self):
        state = {"statut": "en_cours", "run_id": TL.RUN_ID, "dossier_run": "x", "rounds": 2}
        return LS.snapshot(self.run.dir, TL.sources(state_reader=lambda: state), tail=5)

    def test_waiting_for_the_click_is_not_a_pause(self):
        s = self.snapshot()
        p = s["progress"]["value"]
        self.assertEqual((p["prestart"], p["launched_at"], p["paused_round"], p["waiting_click"]), (True, None, None, True))
        self.assertIsNotNone(p["ready_since"])
        self.assertEqual(V.prestart_of(s), {"ready": True, "since": p["ready_since"]})
        self.assertIsNone(V.waiting_next(s), "no « Lancer le round 1 »: the buttons of « Pilotage » open it")
        self.assertEqual(V.mode_line(s)["text"], "pré-démarré · automatique ou round par round au clic")
        self.assertEqual(p["phase_history"].get(1), [], "R1 has not started")

    def test_after_the_click_r1_counts_from_the_end_of_the_wait(self):
        (self.run.dir / "aggregateur" / LN.OPEN_FIRST).write_bytes(b"")
        self.run.append(LS.R.AGREGATEUR, "journal.log", ["[14:31:00] aggregateur | R01 pause levee apres 59 s"])
        s = self.snapshot()
        p = s["progress"]["value"]
        self.assertIsNone(V.prestart_of(s))
        self.assertIsNotNone(p["launched_at"])
        self.assertFalse(p["waiting_click"])
        self.assertEqual(p["phase_history"][1][0]["started_at"], s["progress"]["value"]["pauses"][1]["end"])

    def test_ready_line_and_steps(self):
        boot = {"steps": [{"label": "a", "done": True}, {"label": "b", "done": True}], "elapsed_s": 100.0, "ready": True, "ready_s": 75.0}
        h = H.boot_html(boot, None)
        self.assertIn("Système prêt : le round 1 démarre dès le clic", h)
        self.assertIn("prêt depuis 1 min 15 s", h)
        self.assertNotIn("…", h)
        self.assertIn('class="dot k-ok"', h)
        self.assertNotIn("Système prêt", H.boot_html({**boot, "ready": False}, None))
        s = self.snapshot()
        m = plain(H.mission_html(s, 2, boot, None))
        self.assertIn("Prêt · R1 au clic", m)
        self.assertIn("Système prêt : le round 1 démarre dès le clic", m)

    def test_never_launched_not_in_the_history(self):
        with mock.patch.object(LS, "LIVE", self.d), mock.patch.object(LS, "read_state_file", lambda: None):
            names = [x["name"] for x in LS.list_runs()]
            self.assertNotIn(self.run.dir.name, names, "ended without its click: no round has run")
            (self.run.dir / "aggregateur" / LN.OPEN_FIRST).write_bytes(b"")
            names = [x["name"] for x in LS.list_runs()]
            self.assertIn(self.run.dir.name, names)
            row = next(x for x in LS.list_runs() if x["name"] == self.run.dir.name)
            self.assertTrue(row["prestart"])
            self.assertEqual(LS.startup_history([{**row, "demo": True, "status": "termine"}])["n"], 0, "not a normal start")

    def test_a_finished_run_stays_shown_while_the_next_one_waits(self):
        session = {"p3_run": REF}
        with mock.patch.object(LS, "active_run", lambda: str(self.run.dir)):
            self.assertEqual(LS.shown_run(session), REF)
            self.assertEqual(LS.shown_run({}), str(self.run.dir), "at rest: the prestarted run and its steps")
            (self.run.dir / "aggregateur" / LN.OPEN_FIRST).write_bytes(b"")
            self.assertEqual(LS.shown_run(session), str(self.run.dir), "launched: the run in progress")


if __name__ == "__main__":
    unittest.main()
