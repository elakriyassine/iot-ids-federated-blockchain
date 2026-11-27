"""demo\\lancer_demo.ps1 and demo\\arreter_demo.ps1: the 4 v2 Besu validators are required; Redis and Prosody
are optional (the console shows the Docker deployment from the files of the run and never connects to them); only v2
containers, only `docker ps / inspect / start / stop`; « Système prêt » depends on the chain, the LLM v2, the SHA of
the model and the quick check only. The container step is RUN in PowerShell with a fake `docker` function (no Docker
call): validators present, Redis and Prosody absent -> no failure, grey lines."""
import re
import shutil
import subprocess
import unittest

import _lab

DEMO = _lab.PROJECT_ROOT / "demo"
LANCER, ARRETER = DEMO / "lancer_demo.ps1", DEMO / "arreter_demo.ps1"
VALIDATORS = [f"v2-besu-validator-{i}" for i in range(1, 5)]
OPTIONAL = ["v2-fix3-redis", "v2-prosody"]
POWERSHELL = shutil.which("powershell")


def names(text: str, var: str) -> list:
    m = re.search(rf"\${var} = (?:\$\w+ \+ )?@\(([^)]*)\)", text, re.S)
    return re.findall(r"'([^']+)'", m.group(1)) if m else []


def run_ps(script: str) -> str:
    r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return r.stdout


class Static(unittest.TestCase):
    def test_required_and_optional(self):
        s = LANCER.read_text(encoding="ascii")
        self.assertEqual(names(s, "Requis"), VALIDATORS)
        self.assertEqual(names(s, "Optionnels"), OPTIONAL)
        a = ARRETER.read_text(encoding="ascii")
        self.assertEqual(sorted(names(a, "Optionnels")), sorted(OPTIONAL))
        self.assertEqual(sorted(names(a, "Conteneurs")), sorted(VALIDATORS))     # + $Optionnels

    def test_v2_only_and_safe_docker_commands(self):
        for f, allowed in ((LANCER, {"ps", "inspect", "start"}), (ARRETER, {"ps", "stop"})):
            s = f.read_text(encoding="ascii")                       # ASCII: read correctly by PowerShell 5.1
            used = set(re.findall(r"(?m)^\s*(?:\$\w+ = @\()?docker (\w+)", s)) | \
                set(re.findall(r"[=(]\s*docker (\w+)", s))
            self.assertTrue(used and used <= allowed, (f.name, used))
            code = "\n".join(l.split("#", 1)[0] for l in s.splitlines())      # comments removed
            for bad in ("docker compose", "docker up", " up -d", "docker rm", " down", "system prune"):
                self.assertNotIn(bad, code, (f.name, bad))
            quoted = re.findall(r"'((?:v2-)?besu-validator-\d|v2-[\w-]+)'", s)
            self.assertTrue(quoted and all(q.startswith("v2-") for q in quoted), (f.name, quoted))
            self.assertIn("-notmatch '^v2-'", s)

    def test_ready_depends_on_four_checks_only(self):
        s = LANCER.read_text(encoding="ascii")
        failures = re.findall(r"\$Echecs \+= \"([^\"]+)\"", s)
        kinds = {f.split(" ")[0] for f in failures}
        self.assertEqual(kinds, {"conteneur", "docker", "chaine", "un", "serveur", "modele", "controle"}, failures)
        optional_block = s[s.index("$optionnel = $Optionnels -contains $c"):s.index("# ---", s.index("$optionnel ="))]
        self.assertIn("non requis pour la console", optional_block)
        self.assertRegex(optional_block, r"if \(\$optionnel\) \{ Write-Host .*DarkGray")
        self.assertLess(s.index("if ($Echecs.Count -gt 0)"), s.index("Start-Process $UrlDemo"))
        self.assertLess(s.index("check_demo_lab.py --besu live --rapide"), s.index("if ($Echecs.Count -gt 0)"))


@unittest.skipUnless(POWERSHELL, "PowerShell absent")
class Behaviour(unittest.TestCase):
    def test_parse(self):
        for f in (LANCER, ARRETER):
            out = run_ps(f"$t=$null; $e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
                         f"'{f}', [ref]$t, [ref]$e); $e.Count")
            self.assertEqual(out.strip(), "0", f.name)

    def test_container_step_with_redis_and_prosody_absent(self):
        """Step 1 of lancer_demo.ps1 run as is, `docker` replaced by a PowerShell function: the 4 validators exist and
        run; v2-fix3-redis and v2-prosody do not exist (state reported on 13/10/2026). Nothing is blocking."""
        s = LANCER.read_text(encoding="ascii")
        decl = "\n".join(l for l in s.splitlines() if l.startswith(("$Requis", "$Optionnels")))
        step = s[s.index("Write-Host '1. Conteneurs v2"):s.index("# ---", s.index("Write-Host '1. Conteneurs v2"))]
        fake = ("$global:Existants = @('v2-besu-validator-1','v2-besu-validator-2','v2-besu-validator-3',"
                "'v2-besu-validator-4')\n"
                "function docker { $global:LASTEXITCODE = 0\n"
                "  if ($args[0] -eq 'ps') { $n = ($args -join ' ') -replace '.*name=\\^','' -replace '\\$.*',''; "
                "if ($global:Existants -contains $n) { $n } }\n"
                "  elseif ($args[0] -eq 'inspect') { 'true' }\n"
                "  else { throw ('commande docker inattendue : ' + ($args -join ' ')) } }\n")
        out = run_ps(f"$Echecs = @()\n{decl}\n{fake}{step}\n'ECHECS=' + $Echecs.Count")
        self.assertIn("ECHECS=0", out)
        for v in VALIDATORS:
            self.assertIn(f"{v} en marche", out)
        for o in OPTIONAL:
            self.assertIn(f"{o} absent : non requis pour la console", out)
        # a missing validator is still blocking
        out = run_ps(f"$Echecs = @()\n{decl}\n{fake.replace(chr(39) + 'v2-besu-validator-4' + chr(39), chr(39) + 'x' + chr(39))}"
                     f"{step}\n'ECHECS=' + $Echecs.Count")
        self.assertIn("ECHECS=1", out)


if __name__ == "__main__":
    unittest.main()
