"""SOC console, across the 2 pages: full render with every main button (no duplicate key, no exception),
no forbidden word on screen and provenance labels in the tooltips only, no emoji in a section title, no legend on a
title or an axis title (positions checked in the Plotly spec), « 🔄 Réinitialiser le système » = new session, 200 random
actions (fixed seed) without exception, guided demonstration end to end three times (<= 240 s each).

Fast stand-ins are used ONLY where the test is about the interface (random actions, full render): explanation computed once, chain
stubbed, LLM v2 absent. The guided demonstration runs the real code."""
import random
import time
import unittest

import _lab

from demo_lab.core import state as S
from demo_lab.ui import console as C
from src_fl import demo_v2

PAGES = (S.PAGE1, S.PAGE3)
GUIDE_BUDGET_S = 240.0
REF_RUN = str(_lab.PROJECT_ROOT / "docker" / "output" / "run_2att_collusion_r1")


class Numbers(unittest.TestCase):
    def test_decimal_comma_in_the_menu(self):
        at = _lab.app_test()
        self.assertRegex(_lab.visible(at.main), r"VAL 0,\d+ · TEST 0,\d+")
        from demo_lab.ui import style as S
        self.assertEqual((S.fr(0.1234, 3), S.score(0.5)), ("0,123", "0,500"))

    def test_one_design_system(self):
        css = (_lab.LAB / "assets" / "lab.css").read_text(encoding="utf-8")
        self.assertIn("prefers-reduced-motion", css)
        self.assertNotRegex(css, r"(?i)(https?:|@import|url\()")
        self.assertFalse((_lab.LAB / "assets" / "presentation.css").exists())
        fonts = (_lab.LAB / "assets" / "fonts.css").read_text(encoding="utf-8")
        for name in __import__("re").findall(r"url\(/app/static/fonts/([\w-]+\.woff2)\)", fonts):
            self.assertTrue((_lab.LAB / "static" / "fonts" / name).exists(), name)
        self.assertNotIn("http", fonts)
        self.assertRegex((_lab.LAB / ".streamlit" / "config.toml").read_text(encoding="utf-8"), r"(?m)^\[server\][^\[]*enableStaticServing = true")


class FastStandIns:
    """Interface tests only: explanation made instantaneous, chain stubbed, LLM v2 absent."""

    def __enter__(self):
        self.saved = C.explain
        real = self.saved
        first = {}

        def explain(window, test_index, true_class):
            if not first:
                first.update(real(window, test_index, true_class))
            return {**first, "window_sha": f"{int(test_index):064x}", "test_index": int(test_index)}
        C.explain = explain
        self.llm = _lab.LLMDown().__enter__()
        self.restore = _lab.install(_lab.StubReader(_lab.offline()))
        self.log_size = _lab.log_size()
        return self

    def __exit__(self, *a):
        C.explain = self.saved
        self.llm.__exit__()
        self.restore()
        if a[0] is None:
            assert _lab.log_size() == self.log_size, "an error was logged in demo_lab/logs/console.log"


def check_screen(tc, at, where):
    _lab.clean(at)
    for block in (at.main, at.sidebar):
        t = _lab.visible(block)
        tc.assertFalse(_lab.forbidden_in(t), (where, _lab.forbidden_in(t)))
        tc.assertNotIn("Action interrompue", t, where)
        tc.assertLessEqual(set(_lab.provenances(block)), set(_lab.LABELS), where)
    tc.assertFalse(_lab.raw_dumps(at), (where, _lab.raw_dumps(at)))           # no raw JSON / dict / repr
    tc.assertFalse(_lab.duplicates(at), (where, _lab.duplicates(at)))         # no card / chart shown twice
    tc.assertFalse(_lab.emoji_titles(at), (where, _lab.emoji_titles(at)))     # icons on buttons only
    tc.assertFalse(at.get("plotly_chart"), where)                             # the charts are drawn in HTML


def click(at, key):
    b = [x for x in at.button if x.key == key]
    if b and not b[0].disabled:
        b[0].click().run()


class PageList(unittest.TestCase):
    def test_two_pages_and_nothing_left_of_the_laboratory(self):
        src = (_lab.LAB / "app.py").read_text(encoding="utf-8")
        self.assertEqual(src.count("st.Page("), 2)
        self.assertNotIn("Laboratoire", src)
        self.assertEqual((S.PAGE1, S.PAGE3), ("views/p1_detection.py", "views/p3_preuve.py"))
        for gone in ("views/p2_federe.py", "core/fl_sim.py", "core/lab_runtime.py", "core/ledger_live.py", "core/secure_msgs.py", "core/chain_session.py"):
            self.assertFalse((_lab.LAB / gone).exists(), gone)


class GuideSteps(unittest.TestCase):
    def test_the_step_of_the_run_shows_the_page_and_is_done(self):
        at = _lab.app_test()
        at.session_state["guide"] = {"step": 4, "done": False}
        self.assertNotIn("p3_run", at.session_state)
        _lab.page(at, S.PAGE3)
        self.assertTrue(at.session_state["guide"]["done"])
        self.assertIn("Système en production : le run réel", _lab.visible(at.main))


class RawOutput(unittest.TestCase):
    def test_initialisation_and_first_render(self):
        """The return value of the loading functions was written to the page by the Streamlit « magic »."""
        at = _lab.app_test()                                             # initialisation + first render of page 1
        self.assertFalse(_lab.raw_dumps(at), _lab.raw_dumps(at))
        cfg = (_lab.LAB / ".streamlit" / "config.toml").read_text(encoding="utf-8")
        self.assertRegex(cfg, r"(?m)^\[runner\]\s+magicEnabled = false")
        import ast
        tree = ast.parse((_lab.LAB / "app.py").read_text(encoding="utf-8"))
        bare = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, (ast.Tuple, ast.Name,
                                                                                                    ast.Dict, ast.List))]
        self.assertFalse(bare, bare)


class FullRender(unittest.TestCase):
    def test_every_page_every_button(self):
        with FastStandIns():
            at = _lab.app_test()
            check_screen(self, at, "p1 start")
            click(at, "p1_play")
            for _ in range(3):
                at.run()
            click(at, "p1_inject")
            for _ in range(10):
                at.run()
            check_screen(self, at, "p1 traffic")
            self.assertIsNotNone(at.session_state["p1"]["selected"], "the first alert pinned itself")
            for key in ("p1_tab_1", "p1_tab_2", "p1_report_go", "p1_play"):
                click(at, key)
                check_screen(self, at, key)
            _lab.page(at, S.PAGE3)
            check_screen(self, at, "p3 at rest")
            _lab.open_run(at, REF_RUN)
            for key in ("p3_verify", "p3_tamper"):
                click(at, key)
                check_screen(self, at, key)
            _lab.page(at, S.PAGE1)
            check_screen(self, at, "back to p1")
            self.assertTrue(at.session_state["p1"]["stream"].events)          # state kept across pages


class Reset(unittest.TestCase):
    def test_reset_equals_new_session(self):
        with FastStandIns():
            fresh = _lab.app_test()
            ref = S.fingerprint(fresh.session_state)
            keys = {k for k in ("p1", "p3", "guide", "p1_report", "cs_expl") if k in fresh.session_state}
            at = _lab.app_test()
            click(at, "p1_play")
            at.run()
            click(at, "p1_inject")
            for _ in range(6):
                at.run()
            _lab.page(at, S.PAGE3)
            _lab.open_run(at, REF_RUN)
            click(at, "p3_tamper")
            self.assertNotEqual(S.fingerprint(at.session_state), ref)
            click(at, "cs_reset_ok")
            check_screen(self, at, "after reset")
            self.assertEqual(S.fingerprint(at.session_state), ref)
            self.assertEqual({k for k in ("p1", "p3", "guide", "p1_report", "cs_expl")
                              if k in at.session_state}, keys)


class Selectors(unittest.TestCase):
    """Options = stable internal identifiers; format_func also accepts a label (AppTest select_index passes the
    formatted option) and never raises; the page always receives the identifier."""

    def test_option_labels(self):
        names = {"a1": "première", "a2": "seconde"}
        f = C.option_labels(names.get, names)
        for sc in names:
            self.assertEqual(f(sc), names[sc])
            self.assertEqual(f(f(sc)), names[sc])                        # a label stays a label
        self.assertEqual(f("inconnu"), "inconnu")
        self.assertEqual(C.option_labels(lambda x: 1 / 0, ["a"])("a"), "a")

    def test_select_index_gives_the_identifier(self):
        from demo_lab.core import tamper_v2 as T
        with FastStandIns():
            at = _lab.open_run(_lab.page(_lab.app_test(), S.PAGE3), REF_RUN)
            kinds = list(T.KINDS)
            at.selectbox(key="p3_kind").select_index(len(kinds) - 1).run()
            click(at, "p3_tamper")
            check_screen(self, at, "p3 select_index")
            self.assertEqual(at.session_state["p3"]["tamper"]["kind"], kinds[-1])
            click(at, "cs_reset_ok")                                       # after a reset: same identifiers
            at = _lab.open_run(_lab.page(at, S.PAGE3), REF_RUN)
            at.selectbox(key="p3_kind").select_index(0).run()
            check_screen(self, at, "p3 after reset")


class RandomClicks(unittest.TestCase):
    N, SEED = 200, 2026

    def test_random_actions(self):
        rng = random.Random(self.SEED)
        with FastStandIns():
            at = _lab.app_test()
            ref = S.fingerprint(at.session_state)
            for i in range(self.N):
                r = rng.random()
                if r < 0.12:
                    _lab.page(at, rng.choice(PAGES))
                elif r < 0.2:
                    at.run()                                             # a refresh of the live zones
                elif r < 0.25:
                    sbs = list(at.selectbox)
                    if sbs:
                        sb = rng.choice(sbs)
                        sb.select_index(rng.randrange(len(sb.options))).run()
                elif r < 0.28:
                    sls = list(at.slider)
                    if sls:
                        sl = rng.choice(sls)
                        sl.set_value(rng.randint(int(sl.min), int(sl.max))).run()
                else:
                    btns = [b for b in at.button if not b.disabled]
                    if btns:
                        rng.choice(btns).click().run()
                _lab.clean(at)
                self.assertFalse(_lab.forbidden_in(_lab.visible(at.main)), i)
                self.assertFalse(_lab.raw_dumps(at), (i, _lab.raw_dumps(at)))     # no raw object, ever
            click(at, "cs_reset_ok")                                     # « 🔄 Réinitialiser le système »
            _lab.clean(at)
            self.assertEqual(S.fingerprint(at.session_state), ref)


class Fluidity(unittest.TestCase):
    RENDER_S = 1.0

    def test_render_time_and_fragments(self):
        import ast
        import statistics
        with FastStandIns():
            at = _lab.app_test()
            for p in PAGES:
                _lab.page(at, p)
                times = []
                for _ in range(3):
                    t0 = time.perf_counter()
                    at.run()
                    times.append(time.perf_counter() - t0)
                self.assertLess(statistics.median(times), self.RENDER_S, (p, times))
        # live zones are fragments; no global rerun inside an animation loop
        for rel, needle in ((S.PAGE1, "@st.fragment(run_every="), (S.PAGE3, "@st.fragment(run_every=LIVE_S if live_now else REST_S)")):
            src = (_lab.LAB / rel).read_text(encoding="utf-8")
            self.assertIn(needle, src, rel)
            for node in ast.walk(ast.parse(src)):
                if isinstance(node, (ast.For, ast.While)):
                    calls = [n for n in ast.walk(node) if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "rerun"]
                    self.assertFalse(calls, (rel, node.lineno))


class BannerKeepsThePositions(unittest.TestCase):
    """Seen in the browser: « Terminer » during the rounds left the former page under the new one until their end."""

    def test_the_page_does_not_move_when_the_banner_goes(self):
        def title_position(at):
            return next(k for k, v in at.main.children.items() if "Centre de détection" in str(getattr(v, "value", "")))
        at = _lab.app_test()
        at.run()
        without = title_position(at)
        click(at, "cs_guide")
        self.assertIn("guide", at.session_state)
        self.assertEqual(title_position(at), without)
        click(at, "cs_guide_stop")
        self.assertNotIn("guide", at.session_state)
        self.assertEqual(title_position(at), without)


class GuidedDemo(unittest.TestCase):
    def run_guide(self):
        from demo_lab.core import guide
        at = _lab.app_test()
        t0 = time.time()
        click(at, "cs_guide")
        check_screen(self, at, "guide 1")
        verified = None
        for i in range(len(guide.STEPS) - 1):
            click(at, "cs_guide_next")
            check_screen(self, at, f"guide {i + 2}")
            if guide.STEPS[i + 1][1] == "tamper":
                verified = _lab.visible(at.main)
        elapsed = time.time() - t0
        rep = next(iter(at.session_state["p1_report"].values()))
        self.assertTrue(rep["rapport"]["texte"])                                  # analyst SOC report
        self.assertEqual(set(rep), {"rapport", "seconds"})                        # no other audience
        self.assertTrue(at.session_state["p3"]["tamper"]["detected"])
        self.assertIn("ON-CHAIN VERIFIED", verified)
        self.assertEqual([x[0] for x in guide.STEPS], ["p1"] * 4 + ["p3"] * 6)     # page 1, then the real system
        self.assertEqual([x[1] for x in guide.STEPS], ["start", "inject", "analyze", "report", "run", "scores", "decision", "network", "block", "tamper"])
        self.assertEqual(len(guide.BRICK_OF_STEP), len(guide.STEPS))
        self.assertTrue(set(guide.BRICK_OF_STEP) == set(range(len(guide.BRICKS))))
        for needle in ("Confiance de chaque agent", "Évaluation croisée", "Frise des rounds", "FALSIFICATION DÉTECTÉE", "Bloc sélectionné"):
            self.assertIn(needle, _lab.visible(at.main))
        click(at, "cs_guide_next")                                        # « Terminer ✓ »
        self.assertNotIn("guide", at.session_state)
        return elapsed

    def test_three_times(self):
        stub = _lab.StubReader(_lab.simulated_live_v2(demo_v2.references_onchain("2att_collusion_r1")))
        restore = _lab.install(stub)
        try:
            with _lab.LLMDown():
                times = [self.run_guide() for _ in range(3)]
        finally:
            restore()
        self.assertLessEqual(max(times), GUIDE_BUDGET_S, times)
        print(f"\n[guide] {', '.join(f'{t:.0f} s' for t in times)}")


if __name__ == "__main__":
    unittest.main()
