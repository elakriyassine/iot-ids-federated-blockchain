"""demo\\lancer_systeme_reel.ps1 and demo\\arreter_systeme_reel.ps1. Static rules on the scripts, then the
scripts RUN in PowerShell against a fake project folder, with `docker`, the Python interpreter, Invoke-RestMethod and
Start-Sleep replaced by functions (no Docker call, no RPC, no file outside a temporary folder). Checked: -WhatIf executes
nothing; `up --force-recreate` lists the 8 services of the run and never a validator; no removal; a new folder and a new
contract for each run; the chain and the reference contract are checked before and after the launch."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import _lab

DEMO = _lab.PROJECT_ROOT / "demo"
DOCKER = _lab.PROJECT_ROOT / "docker"
LANCER, ARRETER = DEMO / "lancer_systeme_reel.ps1", DEMO / "arreter_systeme_reel.ps1"
COMPOSE = DOCKER / "docker-compose-fix3.yml"
COMPOSE_DEMO = DOCKER / "docker-compose-fix12-demo.yml"
EMPREINTES = _lab.LAB / "tests" / "empreintes_fix12.py"
MANIFEST = _lab.PROJECT_ROOT / "docs" / "EMPREINTES_FIX12.json"
POWERSHELL = shutil.which("powershell")
VALIDATORS = [f"v2-besu-validator-{i}" for i in range(1, 5)]
REMOVALS = (" down", "docker rm", "--remove-orphans", " -v ", "--volumes", "prune", "volume rm", "network rm",
            "compose config", "--renew-anon", "compose rm", "docker kill")
UP = re.compile(r"(?m)^compose --progress plain -p pfe-v2-fix3 -f docker-compose-fix3\.yml --env-file \S+ up -d --force-recreate --pull never (.+)$")

FAKES = r"""
$global:Appels = Join-Path $Tmp 'appels.txt'
$global:Etats = @{}
foreach ($v in 1..4) { $global:Etats["v2-besu-validator-$v"] = $Validateur }
foreach ($c in $Anciens) { $global:Etats[$c] = 'exited' }
$global:Bloc = 1000
$global:NCpu = 8
$global:Lectures = 2
function global:docker {
    $global:LASTEXITCODE = 0
    $l = $args -join ' '
    Add-Content -Path $global:Appels -Value $l
    switch ($args[0]) {
        'ps' {
            if ($l -match 'name=\^(.+)\$') {
                $n = $Matches[1]
                $e = $global:Etats[$n]
                if ($l -match '-a ') { if ($e) { if ($l -match '\.State') { $e } else { $n } } }
                elseif ($e -eq 'running') { $n }
            }
        }
        'inspect' {
            $n = $args[$args.Count - 1]
            if ($l -match '\.Config\.Labels') { '{"com.docker.compose.project":"pfe-v2-fix3"}' }
            elseif ($l -match 'Health') { 'healthy' }
            elseif ($l -match 'ExitCode') { $CodeAgregateur }
            elseif ($l -match 'StartedAt') { if ($ValidateurRecree -and $global:Etats['v2-prosody'] -eq 'running') { 'autre' } else { "id-$n t0" } }
            elseif ($l -match 'State\.Status') {
                $global:Lectures--
                if ($global:Lectures -le 0) { $global:Etats['v2-fix3-aggregator'] = 'exited'; 'exited' } else { 'running' }
            }
            else { 'sha256:image' }
        }
        'stats' { 'v2-fix3-redis;10MiB / 128MiB;1%' }
        'info' { "$global:NCpu 10429362176" }
        'start' { $global:Etats[$args[1]] = 'running'; $args[1] }
        'stop' { $global:Etats[$args[1]] = 'exited'; $args[1] }
        'compose' {
            if ($l -match ' up ') {
                foreach ($c in $Conteneurs) { $global:Etats[$c] = 'running' }
                'Container v2-fix3-redis  Recreate', 'Container v2-fix3-redis  Recreated', 'Container v2-fix3-redis  Starting', 'Container v2-fix3-redis  Waiting',
                'Container v2-fix3-redis  Healthy', 'Container v2-fix3-redis  Started', 'message inconnu de compose'
                if ($global:CodeUp) { $global:LASTEXITCODE = $global:CodeUp }
                Set-Content -Path (Join-Path $Tmp 'env.txt') -Value "$env:RUN_ID|$env:RUN_DIR|$env:CONTRAT_RUN|$env:N_ROUNDS_MAX|$env:PRESENCE_OBLIGATOIRE|$env:SCENARIO"
                if ($RegistreEcrit) { Set-Content -Path (Join-Path $Racine "docker\output\$env:RUN_DIR\aggregateur\registre.json") -Value '[]' }
            } elseif ($l -match ' logs ') { 'ligne de journal' }
        }
        default { throw "commande docker inattendue : $l" }
    }
}
function global:fakepy {
    $global:LASTEXITCODE = 0
    $l = $args -join ' '
    Add-Content -Path $global:Appels -Value "PY $l"
    if ($l -match 'besu_readonly_cli') {
        if ($ReferenceMuette -and $global:Etats['v2-prosody'] -eq 'running') { '{"ok": false, "reason": "muet", "current_round": null}' }
        else { '{"ok": true, "reason": null, "current_round": 10}' }
    } elseif ($l -match 'deploy_contract') {
        $s = $args[$args.Count - 1]
        Set-Content -Path $s -Value '{"contract_address": "0xNEUF"}'
    } elseif ($l -match '--scenario') {
        Set-Content -Path (Join-Path $args[$args.Count - 1] 'verification_onchain.json') -Value '{"ok": true}'
    }
}
function global:Invoke-RestMethod {
    param($Uri, $Method, $ContentType, $Body, $TimeoutSec)
    if ($global:ChaineCoupee) { throw 'connexion refusee' }
    if ($Body -match 'eth_blockNumber') {
        if (-not $BlocFige) { $global:Bloc++ }
        return [pscustomobject]@{ result = '0x{0:x}' -f $global:Bloc }
    }
    return [pscustomobject]@{ result = '0x60016002' }
}
function global:Start-Sleep { param($Seconds) }
"""


def code_lines(path: Path) -> str:
    return "\n".join(line.split("#", 1)[0] for line in path.read_text(encoding="ascii").splitlines())


def list_var(text: str, var: str) -> list:
    m = re.search(rf"\${var} = @\(([^)]*)\)", text, re.S)
    return re.findall(r"'([^']+)'", m.group(1)) if m else []


def compose_services() -> list:
    text = COMPOSE.read_text(encoding="utf-8")
    block = text[text.index("services:"):text.index("\nnetworks:")]
    return re.findall(r"(?m)^  ([a-z0-9-]+):\s*$", block)


def compose_containers() -> list:
    return re.findall(r"(?m)^\s+container_name:\s*(\S+)\s*$", COMPOSE.read_text(encoding="utf-8"))


class Static(unittest.TestCase):
    def test_ascii_crlf(self):
        for f in (LANCER, ARRETER):
            raw = f.read_bytes()
            raw.decode("ascii")                                       # read correctly by PowerShell 5.1
            self.assertEqual(raw.count(b"\n"), raw.count(b"\r\n"), f.name)

    def test_lists_match_the_compose_files(self):
        s = LANCER.read_text(encoding="ascii")
        self.assertEqual(sorted(list_var(s, "Services")), sorted(compose_services()))
        self.assertEqual(sorted(list_var(s, "ConteneursRun")), sorted(compose_containers()))
        self.assertEqual(sorted(list_var(ARRETER.read_text(encoding="ascii"), "Conteneurs")), sorted(compose_containers()))
        self.assertEqual(list_var(s, "Validateurs"), VALIDATORS)
        self.assertFalse(set(VALIDATORS) & set(compose_containers()))

    def test_demo_file_changes_only_what_is_declared(self):
        code = code_lines(COMPOSE_DEMO)
        services = re.findall(r"(?m)^  ([a-z0-9-]+):\s*$", code)
        agents = [s for s in compose_services() if s.startswith("agent-")]
        self.assertEqual(sorted(services), sorted(agents))
        keys = set(re.findall(r"(?m)^ +([A-Za-z_]+):", code)) - set(services)
        self.assertEqual(keys, {"environment", "VOTES_GROUPES", "OMP_WAIT_POLICY", "GOMP_SPINCOUNT", "KMP_BLOCKTIME",
                                "JOURNAL_PARALLELE", "deploy", "resources", "limits", "cpus"})
        self.assertNotIn("TORCH_THREADS", code)
        self.assertNotIn("memory", code)
        base = COMPOSE.read_text(encoding="utf-8")
        for name in ("VOTES_GROUPES", "OMP_WAIT_POLICY", "JOURNAL_PARALLELE"):
            self.assertEqual(base.count(name), 0, name)                                       # the default run stays the Docker v2 run
        self.assertEqual(set(re.findall(r'TORCH_THREADS: "(\d+)"', base)), {"4"})

    def test_demo_cpus_follow_the_measured_cpu_seconds(self):
        """Limit x time of the state ENTRAINEMENT in the normal run of 31/10/2026, shared out over 8 - 1,5 CPU."""
        limits, times = {"agent-esp32": 0.25, "agent-rpizero": 0.25, "agent-rpi3": 0.5, "agent-jetson": 1.0, "agent-gateway": 1.0}, \
            {"agent-esp32": 105.2, "agent-rpizero": 70.5, "agent-rpi3": 46.0, "agent-jetson": 16.9, "agent-gateway": 13.8}
        work = {k: limits[k] * times[k] for k in limits}
        code = code_lines(COMPOSE_DEMO)
        cpus = {name: float(value) for name, value in re.findall(r'(?ms)^  ([a-z0-9-]+):\s*\n(?:(?!^  [a-z]).)*?cpus: "([\d.]+)"', code)}
        self.assertEqual(sorted(cpus), sorted(limits))                                         # the aggregator keeps its limit
        self.assertLessEqual(round(sum(cpus.values()), 2), 8 - 1.5)
        for k in limits:
            self.assertAlmostEqual(cpus[k], work[k] * 6.5 / sum(work.values()), delta=0.01, msg=k)
        finish = [work[k] / cpus[k] for k in limits]
        self.assertLess(max(finish) - min(finish), 0.2)                                        # the 5 finish together

    def test_docker_info_uses_the_allowed_template_only(self):
        code = code_lines(LANCER)
        self.assertEqual(re.findall(r"docker info (.*?)\)", code), ["--format '{{.NCPU}} {{.MemTotal}}'"])

    def test_no_validator_in_the_recreate_command(self):
        s = LANCER.read_text(encoding="ascii")
        self.assertEqual(s.count("'--force-recreate'"), 1)
        line = next(l for l in s.splitlines() if "--force-recreate" in l and l.startswith("$ArgsUp"))
        self.assertTrue(line.rstrip().endswith("+ $Services"), line)
        self.assertNotIn("besu", line)
        self.assertFalse([x for x in list_var(s, "Services") if "besu" in x or "validator" in x])

    def test_no_removal_anywhere(self):
        for f in (LANCER, ARRETER):
            code = code_lines(f)
            for bad in REMOVALS:
                self.assertNotIn(bad, code, (f.name, bad))
            self.assertNotRegex(code, r"(?i)Remove-Item")

    def test_docker_verbs(self):
        for f, allowed in ((LANCER, {"ps", "inspect", "start", "stop", "stats", "info"}), (ARRETER, {"ps", "stop"})):
            used = set(re.findall(r"(?<![\w\\.-])docker (?!@)([a-z]+) (?:-|\$|'|\")", code_lines(f)))
            self.assertTrue(used and used <= allowed, (f.name, used))
        self.assertIn("docker @ArgsUp", code_lines(LANCER))
        self.assertIn("docker @ArgsLogs", code_lines(LANCER))

    def test_arreter_touches_only_the_run(self):
        code = code_lines(ARRETER)
        self.assertNotIn("v2-besu", code)
        self.assertEqual(set(re.findall(r"docker (\w+)", code)) - {"stop"}, {"ps"})

    def test_inspect_uses_fixed_templates_without_environment(self):
        templates = re.findall(r"docker inspect -f '([^']+)'", code_lines(LANCER))
        self.assertTrue(templates)
        self.assertEqual(code_lines(LANCER).count("docker inspect"), len(templates), "docker inspect without a fixed template")
        for t in templates:
            self.assertNotRegex(t, r"\.Config\.E[n]v")
            self.assertNotRegex(t, r"\{\{\s*json\s+\.\s*\}\}")

    def test_no_secret_file_is_read(self):
        """The environment file is only named for `docker compose`; a key file is only tested for presence."""
        for f in (LANCER, ARRETER):
            for line in code_lines(f).splitlines():
                if re.search(r"(?i)Get-Content|Select-String|ReadAll|\bgc\b|\btype\b", line):
                    self.assertNotRegex(line, r"(?i)\.e[n]v|runtime_k|\.k[e]y|secrets", (f.name, line))
            self.assertNotRegex(code_lines(f), r"(?i)PASSWORD")

    def test_rpc_list_is_closed(self):
        self.assertIn("@('eth_blockNumber', 'eth_getCode') -notcontains $Methode", code_lines(LANCER))


class Manifest(unittest.TestCase):
    """empreintes_fix12.py is a command-line tool: run as a subprocess, as the user runs it."""

    def tool(self, *args):
        return subprocess.run([sys.executable, "-B", str(EMPREINTES), *args], capture_output=True, text=True, timeout=120)

    def test_protected_results_unchanged(self):
        r = self.tool()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_changed_hash_is_reported(self):
        expected = json.loads(MANIFEST.read_text(encoding="utf-8"))
        name = next(iter(expected))
        with tempfile.TemporaryDirectory(prefix="fix12_") as d:
            altered = Path(d) / "manifeste.json"
            altered.write_text(json.dumps({**expected, name: "0" * 64}), encoding="utf-8")
            r = self.tool("--manifeste", str(altered))
        self.assertEqual(r.returncode, 1)
        self.assertIn(name, r.stdout)

    def test_never_overwritten(self):
        before = MANIFEST.read_bytes()
        r = self.tool("--ecrire")
        self.assertEqual(r.returncode, 1)
        self.assertIn("REFUSED", r.stdout)
        self.assertEqual(MANIFEST.read_bytes(), before)

    def test_no_forbidden_name_and_all_the_groups(self):
        names = json.loads(MANIFEST.read_text(encoding="utf-8"))
        self.assertFalse([k for k in names if re.search(r"(?i)(/report_|attempt\d|/events_hist|/09_|\.k[e]y$|/\.e[n]v|llm-rep)", k)])
        for needle in ("docker/output/run_2att_collusion_r1/contract_deployed.json",
                       "docker/output/run_2att_collusion_r1/aggregateur/registre.json",
                       "results/metrics/04_main_mscnn_test_metrics.json", "results/metrics/fix3_resume.json",
                       "results/metrics/fix4c_resume.json", "results/metrics/09v2_resume.json"):
            self.assertIn(needle, names)
        for prefix in ("results/byzantin_v2/", "results/byzantin_v2_linux/", "results/xai_1000/"):
            self.assertTrue([k for k in names if k.startswith(prefix)], prefix)


@unittest.skipUnless(POWERSHELL, "PowerShell absent")
class Behaviour(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "projet"
        docker = self.root / "docker"
        docker.mkdir(parents=True)
        shutil.copy(COMPOSE, docker / COMPOSE.name)
        shutil.copy(COMPOSE_DEMO, docker / COMPOSE_DEMO.name)
        for rel in list_var(LANCER.read_text(encoding="ascii"), "FichiersRequis"):
            p = docker / rel.replace("\\", "/")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("", encoding="ascii")
        ref = docker / "output" / "run_2att_collusion_r1"
        ref.mkdir(parents=True)
        (ref / "contract_deployed.json").write_text('{"contract_address": "0xREFERENCE"}', encoding="ascii")
        cli = self.root / "dashboard" / "utils"
        cli.mkdir(parents=True)
        (cli / "besu_readonly_cli.py").write_text("", encoding="ascii")

    def run_script(self, call: str, validateur="running", anciens=(), code="0 oom=false", registre=True, bloc_fige=False,
                   reference_muette=False, validateur_recree=False, chaine_coupee=False, avant=""):
        names = ",".join(f"'{c}'" for c in compose_containers())
        old = ",".join(f"'{c}'" for c in anciens) or "@()"
        wrapper = (f"$Tmp = '{self.tmp}'\n$Racine = '{self.root}'\n$Validateur = '{validateur}'\n$Anciens = @({old})\n"
                   f"$Conteneurs = @({names})\n$CodeAgregateur = '{code}'\n$RegistreEcrit = ${registre}\n"
                   f"$BlocFige = ${bloc_fige}\n$ReferenceMuette = ${reference_muette}\n$ValidateurRecree = ${validateur_recree}\n"
                   f"$global:ChaineCoupee = ${chaine_coupee}\n{FAKES}\n{avant}\n"
                   f"try {{ & {call}; 'CODE=' + $LASTEXITCODE }} catch {{ 'THROW=' + $_.Exception.Message }}\n")
        script = self.tmp / "wrapper.ps1"
        script.write_text(wrapper, encoding="ascii")
        r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script)],
                           capture_output=True, text=True, timeout=120)
        calls = self.tmp / "appels.txt"
        return r.stdout + r.stderr, calls.read_text(encoding="utf-8", errors="replace").splitlines() if calls.exists() else []

    def lancer(self, *extra, **k):
        args = " ".join(("-Scenario 2att_collusion_r1 -Rounds 2 -SuiviS 0", *extra, f"-RacineProjet '{self.root}'", "-Python fakepy"))
        return self.run_script(f"'{LANCER}' {args}", **k)

    def arreter(self, *extra, **k):
        return self.run_script(f"'{ARRETER}' {' '.join(extra)} -RacineProjet '{self.root}'", **k)

    @property
    def live(self) -> Path:
        return self.root / "docker" / "output" / "live"

    def etat(self) -> dict:
        return json.loads((self.live / "en_cours.json").read_bytes().decode("utf-8"))         # no BOM accepted

    def test_parse(self):
        for f in (LANCER, ARRETER):
            r = subprocess.run([POWERSHELL, "-NoProfile", "-NonInteractive", "-Command",
                                f"$t=$null; $e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
                                f"'{f}', [ref]$t, [ref]$e); $e.Count"], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.stdout.strip(), "0", f.name)

    def test_whatif_shows_everything_and_executes_nothing(self):
        out, calls = self.lancer("-WhatIf", anciens=["v2-prosody"])
        self.assertIn("CODE=0", out)
        self.assertFalse([c for c in calls if not c.startswith(("ps ", "inspect ", "PY "))], calls)
        self.assertFalse([c for c in calls if c.startswith("PY ") and "besu_readonly_cli" not in c], calls)
        self.assertFalse(self.live.exists())
        self.assertIn("commande exacte : docker compose --progress plain -p pfe-v2-fix3", out)
        self.assertIn("--force-recreate --pull never redis prosody aggregator", out)
        self.assertRegex(out, r"dernier bloc : \d+")
        self.assertIn("contrat de reference : 0xREFERENCE", out)
        self.assertRegex(out, r"code du contrat : 4 octets, SHA-256 [0-9a-f]{64}")
        self.assertIn("repond=True, currentRound=10", out)
        self.assertIn("remplaces : v2-prosody (exited)", out)
        self.assertIn("rien n'a ete execute", out)

    def test_default_project_folder_is_the_parent_of_demo(self):
        """Called as the user calls them, without -RacineProjet: $PSScriptRoot is empty in a parameter default (5.1)."""
        demo = self.root / "demo"
        demo.mkdir()
        for f in (LANCER, ARRETER):
            shutil.copy(f, demo / f.name)
        out, _ = self.run_script(f"'{demo / LANCER.name}' -Scenario 2att_collusion_r1 -Rounds 1 -WhatIf -Python fakepy")
        self.assertIn("CODE=0", out)
        self.assertIn(f"dossier du run : {self.root}", out)
        out, _ = self.run_script(f"'{demo / ARRETER.name}' -WhatIf")
        self.assertIn("CODE=0", out)

    def test_whatif_with_the_chain_stopped(self):
        out, calls = self.lancer("-WhatIf", validateur="exited", chaine_coupee=True)
        self.assertIn("CODE=0", out)
        self.assertIn("dernier bloc : indisponible", out)
        self.assertIn("validateurs a demarrer : docker start v2-besu-validator-1", out)
        self.assertFalse([c for c in calls if c.startswith("start ")], calls)

    def test_full_run(self):
        out, calls = self.lancer(anciens=["v2-prosody", "v2-fix3-aggregator"])
        self.assertIn("OK - run termine", out)
        self.assertIn("CODE=0", out)
        up = [m.group(1) for c in calls for m in [UP.match(c)] if m]
        self.assertEqual(len(up), 1, calls)
        self.assertEqual(up[0].split(), compose_services())
        self.assertFalse([c for c in calls if "validator" in c and c.startswith(("stop", "start", "compose"))], calls)
        for c in calls:
            for bad in REMOVALS:
                self.assertNotIn(bad, f" {c} ", c)
        order = [next(i for i, c in enumerate(calls) if needle in c)
                 for needle in ("besu_readonly_cli", "--sante", "deploy_contract", " up -d ", "v2_controle_presence", "--scenario")]
        self.assertEqual(order, sorted(order))
        # new folder, new contract, variables given to compose
        runs = [p for p in self.live.iterdir() if p.is_dir()]
        self.assertEqual(len(runs), 1)
        self.assertRegex(runs[0].name, r"^run_2att_collusion_r1_\d{8}_\d{6}$")
        for sub in list_var(LANCER.read_text(encoding="ascii"), "DossiersRun"):
            self.assertTrue((runs[0] / sub).is_dir(), sub)
        run_id, run_dir, contract, rounds, presence, scenario = (self.tmp / "env.txt").read_text().strip().split("|")
        self.assertEqual(run_dir, f"live/{runs[0].name}")
        self.assertEqual(contract, f"./output/live/{runs[0].name}/contract_deployed.json")
        self.assertEqual((rounds, presence, scenario), ("2", "1", "2att_collusion_r1"))
        self.assertEqual((runs[0] / "run_id.txt").read_text().strip(), run_id)
        e = self.etat()
        self.assertEqual((e["statut"], e["dossier_run"], e["run_id"], e["contrat"]), ("termine", run_dir, run_id, "0xNEUF"))
        self.assertEqual(sorted(e["conteneurs"]), sorted(compose_containers()))
        self.assertFalse(list(self.live.glob("*.tmp")))
        self.assertEqual((runs[0] / "codes_sortie.json").read_bytes()[:1], b"{")
        stopped = {c.split()[1] for c in calls if c.startswith("stop ")}
        self.assertTrue(stopped <= set(compose_containers()) and {"v2-fix3-redis", "v2-prosody"} <= stopped, stopped)
        self.assertTrue((self.root / "docker" / "output" / "run_2att_collusion_r1" / "contract_deployed.json").exists())

    def test_ten_rounds_presence_not_mandatory(self):
        args = f"-Scenario 1att_sign_flip_r1 -Rounds 10 -SuiviS 0 -RacineProjet '{self.root}' -Python fakepy"
        out, _ = self.run_script(f"'{LANCER}' {args}")
        self.assertIn("CODE=0", out)
        self.assertEqual((self.tmp / "env.txt").read_text().strip().split("|")[3:5], ["10", "0"])

    def test_validators_stopped_are_started_first(self):
        out, calls = self.lancer(validateur="exited")
        self.assertIn("CODE=0", out)
        self.assertEqual(sorted(c for c in calls if c.startswith("start ")), [f"start {v}" for v in VALIDATORS])
        self.assertLess(next(i for i, c in enumerate(calls) if c.startswith("start ")),
                        next(i for i, c in enumerate(calls) if " up -d " in c))

    GROWING = (r"$global:Numero = 0" "\n"
               r"function global:Start-Sleep { param($Seconds); $global:Numero++; "
               r"$j = Get-ChildItem (Join-Path $Racine 'docker\output\live') -Directory | ForEach-Object { Join-Path $_.FullName 'aggregateur\journal.log' }; "
               r"if ($global:Numero -eq 2) { Add-Content -Path $j -Value '[10:00:01] aggregateur | R01 etat OUVERTURE_ROUND','[10:00:02] aggregateur | R01 etat COLLECTE','','[10:00:03] aggregateur | R01 registre.json ecrit : 1 bloc(s), sha256 ab' } }" "\n"
               r"$global:Lectures = 6")

    def test_follow_prints_one_line_per_change_and_no_empty_line(self):
        out, _ = self.lancer("-BattementS 100000", avant=self.GROWING)
        self.assertIn("CODE=0", out)
        follow = [x for x in out.splitlines() if re.match(r"\s+\[\d+ min\]", x)]
        self.assertEqual([x.split("] ", 1)[1] for x in follow],
                         ["[10:00:01] aggregateur | R01 etat OUVERTURE_ROUND", "[10:00:02] aggregateur | R01 etat COLLECTE"])
        self.assertNotRegex(out, r"\[\d+ min\]\s*(\r?\n|$)")

    def test_follow_prints_a_beat_when_nothing_changes(self):
        out, _ = self.lancer("-BattementS 0", avant="$global:Lectures = 4")
        beats = [x for x in out.splitlines() if "en cours, bloc" in x]
        self.assertEqual(len(beats), 3, out)
        self.assertIn("dernier etat : demarrage des agents", beats[0])
        self.assertNotRegex(out, r"\[\d+ min\]\s*(\r?\n|$)")

    def test_compose_prints_one_line_per_container_and_keeps_the_unknown(self):
        out, _ = self.lancer()
        self.assertIn("Container v2-fix3-redis  Started", out)
        self.assertIn("message inconnu de compose", out)
        for hidden in ("Recreate", "Waiting", "Healthy", "  Starting"):
            self.assertNotIn(f"v2-fix3-redis  {hidden.strip()}", out, hidden)

    def test_compose_failure_still_stops_the_run(self):
        out, calls = self.lancer(avant="$global:CodeUp = 1")
        self.assertIn("THROW=docker compose up en echec", out)
        self.assertEqual(self.etat()["statut"], "echec")

    def test_refused_when_a_run_is_running(self):
        out, calls = self.lancer(avant="$global:Etats['v2-fix3-aggregator'] = 'running'")
        self.assertIn("THROW=lancement refuse : un run tourne deja : v2-fix3-aggregator", out)
        self.assertFalse([c for c in calls if " up " in c or "deploy_contract" in c], calls)
        self.assertFalse(self.live.exists())

    def test_default_run_has_no_demo_at_all(self):
        out, calls = self.lancer()
        self.assertNotIn("DEMONSTRATION", out)
        self.assertFalse([c for c in calls if "fix12-demo" in c or "NanoCpus" in c or c.startswith("info ")])
        run = next(p for p in self.live.iterdir() if p.is_dir())
        self.assertRegex(run.name, r"_\d{8}_\d{6}$")
        self.assertFalse((run / "run_demo.json").exists())
        self.assertIs(self.etat()["demo"], False)

    def test_demo_run_is_marked_everywhere(self):
        out, calls = self.lancer("-Demo")
        self.assertIn("CODE=0", out)
        self.assertIn("MODE DEMONSTRATION", out)
        up = [c for c in calls if " up -d " in c]
        self.assertEqual(len(up), 1)
        self.assertIn("-f docker-compose-fix3.yml -f docker-compose-fix12-demo.yml --env-file", up[0])
        self.assertEqual(up[0].split("never ")[1].split(), compose_services())
        run = next(p for p in self.live.iterdir() if p.is_dir())
        self.assertRegex(run.name, r"^run_2att_collusion_r1_\d{8}_\d{6}_demo$")
        self.assertEqual(json.loads((run / "run_demo.json").read_bytes().decode("utf-8")),
                         {"mode": "demonstration_acceleree", "reference": "run_2att_collusion_r1", "compose": COMPOSE_DEMO.name})
        self.assertIs(self.etat()["demo"], True)
        self.assertEqual(len([c for c in calls if "NanoCpus" in c]), 6)

    def test_whatif_demo_executes_nothing(self):
        out, calls = self.lancer("-Demo", "-WhatIf")
        self.assertIn("CODE=0", out)
        self.assertIn("-f docker-compose-fix12-demo.yml", out)
        self.assertIn("somme des limites des agents 6.5, VM Docker 8 CPU", out)
        self.assertFalse(self.live.exists())
        self.assertFalse([c for c in calls if not c.startswith(("ps ", "inspect ", "info ", "PY "))], calls)

    def test_demo_file_changing_something_else_is_refused(self):
        path = self.root / "docker" / COMPOSE_DEMO.name
        path.write_text(path.read_text(encoding="utf-8") + '\n  agent-esp32x:\n    environment:\n      TORCH_THREADS: "1"\n', encoding="utf-8")
        out, calls = self.lancer("-Demo")
        self.assertIn("THROW=", out)
        self.assertIn("seuls les reglages du mode de demonstration", out)
        self.assertFalse([c for c in calls if " up " in c])

    def test_demo_on_a_smaller_vm_is_refused(self):
        out, calls = self.lancer("-Demo", avant="$global:NCpu = 6")
        self.assertIn("THROW=lancement refuse", out)
        self.assertIn("somme des limites 6.5, au plus 4.5 pour 6 CPU", out)
        self.assertFalse([c for c in calls if " up " in c])

    def test_demo_file_with_a_validator_or_another_service_is_refused(self):
        path = self.root / "docker" / COMPOSE_DEMO.name
        original = path.read_text(encoding="utf-8")
        for service in ("besu-node1", "redis", "aggregator"):
            with self.subTest(service):
                path.write_text(original + f'\n  {service}:\n    environment:\n      X: "1"\n', encoding="utf-8")
                out, calls = self.lancer("-Demo")
                self.assertIn("seuls les reglages du mode de demonstration", out)
                self.assertFalse([c for c in calls if " up " in c])

    def test_redis_and_prosody_alone_do_not_block_a_run(self):
        """demo\\lancer_demo.ps1 restarts them when they exist: they are replaced, listed before any action."""
        out, calls = self.lancer(avant="$global:Etats['v2-fix3-redis'] = 'running'; $global:Etats['v2-prosody'] = 'running'")
        self.assertIn("CODE=0", out)
        self.assertIn("remplaces : v2-fix3-redis (running), v2-prosody (running)", out)
        self.assertTrue([c for c in calls if " up -d " in c])

    def test_missing_file_refused(self):
        name = list_var(LANCER.read_text(encoding="ascii"), "FichiersRequis")[0]
        (self.root / "docker" / name).unlink()
        out, calls = self.lancer()
        self.assertIn("THROW=lancement refuse", out)
        self.assertFalse([c for c in calls if " up " in c], calls)

    def test_stopped_if_the_block_does_not_rise(self):
        out, calls = self.lancer(bloc_fige=True)
        self.assertIn("le bloc n'augmente plus", out)
        self.assertIn("THROW=", out)
        self.assertEqual(self.etat()["statut"], "echec")
        self.assertTrue([c for c in calls if c.startswith("stop ")])
        self.assertFalse([c for c in calls if c.startswith("stop ") and "validator" in c])

    def test_stopped_if_the_reference_contract_goes_silent(self):
        out, _ = self.lancer(reference_muette=True)
        self.assertIn("contrat de reference different ou sans reponse", out)
        self.assertEqual(self.etat()["statut"], "echec")

    def test_stopped_if_a_validator_was_recreated(self):
        out, _ = self.lancer(validateur_recree=True)
        self.assertIn("un validateur a ete recree ou redemarre", out)
        self.assertEqual(self.etat()["statut"], "echec")

    def test_interrupted_run_has_no_onchain_verification(self):
        out, calls = self.lancer(code="137 oom=false", registre=False)
        self.assertIn("CODE=1", out)
        self.assertEqual(self.etat()["statut"], "interrompu")
        self.assertFalse([c for c in calls if "--scenario" in c or "v2_controle_presence" in c], calls)

    def test_arreter_whatif(self):
        out, calls = self.arreter("-WhatIf", avant="foreach ($c in $Conteneurs) { $global:Etats[$c] = 'running' }")
        self.assertIn("CODE=0", out)
        self.assertIn("commande : docker stop v2-fix3-aggregator", out)
        self.assertFalse([c for c in calls if not c.startswith("ps ")], calls)

    def test_arreter_stops_only_the_run_and_marks_it(self):
        self.live.mkdir(parents=True)
        (self.live / "en_cours.json").write_text(json.dumps({"statut": "en_cours", "detail": "", "maj": "", "run_id": "x"}),
                                                 encoding="utf-8")
        out, calls = self.arreter(avant="foreach ($c in $Conteneurs) { $global:Etats[$c] = 'running' }")
        self.assertIn("CODE=0", out)
        self.assertEqual(sorted(c.split()[1] for c in calls if c.startswith("stop ")), sorted(compose_containers()))
        self.assertFalse([c for c in calls if "validator" in c])
        self.assertEqual(self.etat()["statut"], "interrompu")

    def test_arreter_keeps_a_finished_state(self):
        self.live.mkdir(parents=True)
        (self.live / "en_cours.json").write_text(json.dumps({"statut": "termine", "detail": "", "maj": "", "run_id": "x"}),
                                                 encoding="utf-8")
        self.arreter()
        self.assertEqual(self.etat()["statut"], "termine")


if __name__ == "__main__":
    unittest.main()
