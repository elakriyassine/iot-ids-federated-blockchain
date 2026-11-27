"""Check 1 of check_demo_lab.py: the two accepted git states (pure function git_state, extracted by AST)."""
import ast
import os
import unittest
from unittest import mock

import _lab

SRC = (_lab.LAB / "check_demo_lab.py").read_text(encoding="utf-8")
TREE = ast.parse(SRC)
_fns = [n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name in ("git_state", "final_git_check")]
NS = {}
exec(compile(ast.Module(body=_fns, type_ignores=[]), "check_demo_lab.py:git_state", "exec"), NS)
git_state, final_git_check = NS["git_state"], NS["final_git_check"]
BEFORE = "?? PROJECT_DEEP_AUDIT.md\n?? demo_lab/\n"
AFTER = "?? PROJECT_DEEP_AUDIT.md\n"
LS = "demo_lab/app.py\ndemo_lab/core/fl_sim.py\n"


class GitState(unittest.TestCase):
    def test_before_commit(self):
        self.assertEqual(git_state(BEFORE, "", 0, 0), "avant commit")
        with self.assertRaises(AssertionError):                       # dashboard / demo_soc / data modified
            git_state(BEFORE, "", 0, 1)
        with self.assertRaises(AssertionError):                       # another untracked file
            git_state(BEFORE + "?? other.txt\n", "", 0, 0)

    def test_committed_clean(self):
        self.assertEqual(git_state(AFTER, LS, 0, 0), "commité, propre")
        with self.assertRaises(AssertionError):                       # demo_lab not tracked
            git_state(AFTER, "", 0, 0)
        with self.assertRaises(AssertionError):                       # demo_lab modified after the commit
            git_state(AFTER + " M demo_lab/app.py\n", LS, 1, 0)
        with self.assertRaises(AssertionError):                       # diff vs HEAD even if the status looks clean
            git_state(AFTER, LS, 1, 0)
        with self.assertRaises(AssertionError):                       # dashboard / demo_soc / data modified
            git_state(AFTER, LS, 0, 1)


def reads(status, ls="", diff_lab=0, diff_others=0):
    return {"status": status, "ls_lab": ls, "diff_lab_rc": diff_lab, "diff_others_rc": diff_others}


class FinalCheck(unittest.TestCase):
    def test_end_status_identical_and_accepted(self):
        self.assertEqual(final_git_check(BEFORE, reads(BEFORE)), "avant commit")
        self.assertEqual(final_git_check(AFTER, reads(AFTER, LS)), "commité, propre")
        with self.assertRaises(AssertionError):                       # status changed during the check
            final_git_check(BEFORE, reads(AFTER, LS))
        with self.assertRaises(AssertionError):                       # a file appeared during the check
            final_git_check(AFTER, reads(AFTER + "?? demo_lab/new.py\n", LS))
        with self.assertRaises(AssertionError):                       # same status, but no longer an accepted state
            final_git_check(AFTER, reads(AFTER, LS, diff_lab=1))
        with self.assertRaises(AssertionError):                       # identical but never accepted
            final_git_check(" M dashboard/app.py\n", reads(" M dashboard/app.py\n", diff_others=1))

    def test_git_reads_bypass_the_spies(self):
        """git / git_rc / git_reads use _GIT_POPEN, assigned from subprocess.Popen BEFORE the spy is installed;
        and the final check passes every spied process through the rule of check 17: a git read counted would fail it."""
        body = TREE.body
        pos_capture = next(i for i, n in enumerate(body) if isinstance(n, ast.Assign)
                           and any(getattr(t, "id", "") == "_GIT_POPEN" for t in n.targets))
        pos_spy = next(i for i, n in enumerate(body) if isinstance(n, ast.Assign)
                       and any(isinstance(t, ast.Attribute) and t.attr == "Popen" for t in n.targets)
                       and getattr(n.value, "id", "") == "_SpyPopen")
        self.assertLess(pos_capture, pos_spy)
        run = next(n for n in body if isinstance(n, ast.FunctionDef) and n.name == "_git_run")
        self.assertIn("_GIT_POPEN", {x.id for x in ast.walk(run) if isinstance(x, ast.Name)})
        self.assertNotIn("subprocess.run", ast.unparse(run))
        final = next(n for n in body if isinstance(n, ast.FunctionDef) and n.name == "e_final")
        src = ast.unparse(final)
        self.assertIn("git_reads()", src)
        self.assertIn("final_git_check(GIT_STATUS_START, end)", src)
        self.assertLess(src.index("git_reads()"), src.index("spied_processes()"))
        self.assertRegex(src, r"assert \(?not other")

    def test_rule_of_the_processes(self):
        """A background Docker read of the closed list is allowed at any time; a git read counted, or Docker from elsewhere, is not."""
        fn = next(n for n in TREE.body if isinstance(n, ast.FunctionDef) and n.name == "spied_processes")
        reader = str(_lab.PROJECT_ROOT / "demo_lab" / "core" / "live_docker.py").lower()
        rows = [(["docker", "ps"], reader), (["docker", "ps"], str(_lab.PROJECT_ROOT / "demo_lab" / "core" / "other.py").lower()), (["git", "status"], str(_lab.PROJECT_ROOT / "demo_lab" / "x.py").lower())]
        ns = {"os": os, "nc": str.lower, "ENV_V2_PY": "none", "BESU_CLI": "none", "SYSTEM_QUERIES": set(), "PRJ": str(_lab.PROJECT_ROOT), "SUBPROCS": rows}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "check_demo_lab.py:spied_processes", "exec"), ns)
        with mock.patch("demo_lab.core.live_docker.allowed_argv", lambda key: True):
            ok, n_docker, other = ns["spied_processes"]()
        self.assertEqual((ok, n_docker), (0, 1))
        self.assertEqual(other, rows[1:])


if __name__ == "__main__":
    unittest.main()
