"""
Buttons of the page of the real system: the console can start exactly one script, and
stop exactly one script, with a closed list of arguments; during a run round by round it can write only the files that end the pause, and for a
prestarted run only the files that open its first round. Everything that creates, starts or stops a container stays in those scripts, which keep
their own checks. The validators are in neither of them. This module reads no environment file.

Prestarted run: demo/lancer_demo.ps1 starts in the background `lancer_systeme_reel.ps1 -Demo -PreDemarrage` (python -B -m
demo_lab.core.live_launch <scenario> <rounds>): the whole start is done, then the aggregator waits for continuer_R01 before openRound of R1. A click
on « Lancer » with the settings of that run writes continuer_R01 (and round_par_round first, round by round): R1 opens at once. Other settings: the
prestarted run is stopped (stop script) and the run asked starts normally. Launcher.keep(), at each refresh of page 2, keeps a run prestarted: after
the end of a run, the next one with the same settings; a prestarted run that waited RENEW_S is replaced, below the bound of the runtime.

Refused: DEMO_LAB_READONLY=1 (tests, checker), a second run, any other command.
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src_fl import runs_v2 as R  # noqa: E402

START_SCRIPT = ROOT / "demo" / "lancer_systeme_reel.ps1"
STOP_SCRIPT = ROOT / "demo" / "arreter_systeme_reel.ps1"
LOG_FILE = ROOT / "demo_lab" / "logs" / "lanceur.log"
PREVIOUS_LOG = "lanceur.precedent.log"          # output of the start before, kept when a new start writes LOG_FILE
OUTPUT = ROOT / "docker" / "output"
READONLY_ENV = "DEMO_LAB_READONLY"
MAX_ROUNDS = 10
STEP_SWITCH, PRESTART_SWITCH = "-RoundParRound", "-PreDemarrage"
STEP_FLAG, CONTINUE_ALL = "round_par_round", "continuer_tous"       # fl_v2/runtime.py
PRESTART_FLAG, OPEN_FIRST = "pre_demarrage", "continuer_R01"        # fl_v2/runtime.py
POWERSHELL = ("powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File")
ACTIVE = ("demarrage", "en_cours")
AGGREGATOR = "v2-fix3-aggregator"
SCENARIOS = tuple(R.SCENARIOS)
SCENARIO_LABELS = {"1att_bruit_gaussien_r1": "Bruit gaussien (Gateway)", "2att_collusion_r1": "Collusion (RPi_Zero, Gateway)",
                   "1att_sign_flip_r1": "Sign-flip (Gateway)"}
MODE_LABEL = "Démo accélérée"
MODE_HELP = "La console lance le mode de démonstration, -Demo : même protocole, limites de CPU des objets IoT non simulées."
REDRAW_S = 1.0             # the live part asks a full redraw of the buttons at most once a second
DEFAULT_PRESTART = ("2att_collusion_r1", 10)       # scenario and rounds of the console by default (demo/lancer_demo.ps1)
RENEW_S = 2700.0           # a prestarted run whose R1 waits longer is replaced: runtime bound PAUSE_MAX_S = 3000 s, agents DELAI_S = 3600 s
RETRY_S = 120.0            # an automatic prestart is tried at most this often
MAX_FAILURES = 2           # prestarts ended in failure in a row: the console stops prestarting and says so
ALIVE_S = 3.0              # a process read alive or ended is read again after this long
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Refused(RuntimeError):
    """Sober reason, shown on the page."""


def start_argv(scenario: str, rounds: int, step: bool = False, prestart: bool = False) -> list:
    return [*POWERSHELL, str(START_SCRIPT), "-Scenario", str(scenario), "-Rounds", str(rounds), "-Demo", *([STEP_SWITCH] if step else []),
            *([PRESTART_SWITCH] if prestart else [])]


def stop_argv() -> list:
    return [*POWERSHELL, str(STOP_SCRIPT)]


def allowed_argv(argv: list) -> bool:
    """The closed list: one of the two scripts, the known scenarios, 1 to MAX_ROUNDS rounds, always -Demo, with or without the pause, or
    prestarted (never both: the mode is chosen at the click)."""
    argv = list(argv)
    if argv == stop_argv():
        return True
    return any(argv == start_argv(s, n, step, pre) for s in SCENARIOS for n in range(1, MAX_ROUNDS + 1) for step, pre in ((False, False), (True, False), (False, True)))


def readonly() -> bool:
    return os.environ.get(READONLY_ENV) == "1"


def continue_round(run_dir, r: int) -> None:
    """« Lancer le round r »: the file the aggregator of a run in pause is waiting for. Only for a run started round by round."""
    if readonly():
        raise Refused(f"reprise désactivée ({READONLY_ENV}=1)")
    folder = Path(run_dir) / R.AGREGATEUR
    if not (folder / STEP_FLAG).exists() or int(r) not in range(2, MAX_ROUNDS + 1):
        raise Refused("ce run n'attend pas ce round")
    (folder / f"continuer_R{int(r):02d}").write_bytes(b"")


def continue_all(run_dir) -> None:
    """« Lancer en automatique » during a pause: the remaining rounds follow one another."""
    if readonly():
        raise Refused(f"reprise désactivée ({READONLY_ENV}=1)")
    folder = Path(run_dir) / R.AGREGATEUR
    if not (folder / STEP_FLAG).exists():
        raise Refused("ce run n'est pas en mode round par round")
    (folder / CONTINUE_ALL).write_bytes(b"")


def prestarted(state):
    """The run named by en_cours.json if it is prestarted and still active: {dir, scenario, rounds, launched, launched_at}, else None. launched:
    continuer_R01 is written (its time = the click)."""
    if not state or state.get("statut") not in ACTIVE or not state.get("dossier_run"):
        return None
    folder = OUTPUT / state["dossier_run"]
    agg = folder / R.AGREGATEUR
    if not (agg / PRESTART_FLAG).exists():
        return None
    go = agg / OPEN_FIRST
    launched_at = go.stat().st_mtime if go.exists() else None
    return {"dir": str(folder), "scenario": state.get("scenario"), "rounds": int(state.get("rounds") or 0), "launched": launched_at is not None,
            "launched_at": launched_at}


def launch_prestarted(run_dir, step: bool) -> None:
    """Click on « Lancer » with the settings of the prestarted run: its R1 opens now. Round by round: round_par_round first, then continuer_R01."""
    if readonly():
        raise Refused(f"lancement désactivé ({READONLY_ENV}=1)")
    folder = Path(run_dir) / R.AGREGATEUR
    if not (folder / PRESTART_FLAG).exists() or (folder / OPEN_FIRST).exists():
        raise Refused("ce run n'attend pas son lancement")
    if step:
        (folder / STEP_FLAG).write_bytes(b"")
    (folder / OPEN_FIRST).write_bytes(b"")


def keep_previous(log_file: Path) -> None:
    """The output of the start before becomes PREVIOUS_LOG. A file still held by Windows stays where it is: it is then written over, as before."""
    try:
        if log_file.exists():
            os.replace(log_file, log_file.with_name(PREVIOUS_LOG))
    except OSError:
        pass


_alive = {}


def alive(pid, clock=time.monotonic) -> bool:
    """A PowerShell process of this machine (the launcher named by en_cours.json), read with tasklist, kept ALIVE_S. Unknown: alive (nothing is
    started over a launcher that may still stop containers)."""
    if not pid:
        return False
    pid = int(pid)
    t, value = _alive.get(pid, (None, None))
    if t is not None and clock() - t < ALIVE_S:
        return value
    try:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True, timeout=10,
                             creationflags=CREATE_NO_WINDOW).stdout
        value = f'"{pid}"' in out and "powershell" in out.lower()
    except (OSError, subprocess.SubprocessError):
        value = True
    _alive[pid] = (clock(), value)
    return value


class Launcher:
    """At most one start script per console. `popen`: replaced in the tests, nothing is started there."""

    def __init__(self, popen=subprocess.Popen, log_file=LOG_FILE, is_alive=alive):
        self.popen, self.log_file, self.is_alive = popen, Path(log_file), is_alive
        self.process, self.started_at = None, None
        self.want = None          # (scenario, rounds) kept prestarted
        self.pending = None       # (scenario, rounds, step): asked while the prestarted run of other settings stops
        self.stopper = None       # stop script started by the console
        self.failures, self.last_try, self.counted = 0, 0.0, None
        self.watched = None       # run_id of the last run this console saw active

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def stopping(self) -> bool:
        return self.stopper is not None and self.stopper.poll() is None

    def _other(self, state) -> bool:
        """en_cours.json names a launcher of another process (demo/lancer_demo.ps1) that is still running. Never read in read-only mode."""
        pid = (state or {}).get("pid")
        return bool(pid) and pid != getattr(self.process, "pid", None) and not readonly() and self.is_alive(pid)

    def busy(self, state, containers) -> bool:
        """This console started a script still running, or en_cours.json announces a run whose aggregator is not known to be stopped."""
        if self.running():
            return True
        if not state or state.get("statut") not in ACTIVE:
            return False
        return containers is None or (AGGREGATOR in containers and containers[AGGREGATOR]["state"] == "running")

    def finishing(self, state, containers) -> bool:
        """The launcher still checks a run whose aggregator has stopped (journals, docker stop, XMPP presence, on-chain verification, about a
        minute): the run is over and nothing is left to stop. en_cours.json names the process that wrote it: started here, or the launcher
        of a prestarted run started by demo/lancer_demo.ps1."""
        if not state:
            return False
        mine = self.running() and state.get("pid") == getattr(self.process, "pid", None)
        if not mine and not (state.get("pre_demarrage") and self._other(state)):
            return False
        if state.get("statut") not in ACTIVE:
            return True
        aggregator = (containers or {}).get(AGGREGATOR)
        return state.get("statut") == "en_cours" and aggregator is not None and aggregator["state"] != "running"

    def idle(self, state, containers) -> bool:
        """Nothing runs or ends: no script of this console, no aggregator of an active run, and the launcher en_cours.json names has ended (a
        state file left by a launcher that has ended does not block)."""
        if self.running() or self.stopping() or self.busy(state, containers):
            return False
        return not self._other(state)

    def controls(self, state, containers, waiting) -> tuple:
        """(busy, finishing, waiting, prestarted and not launched): what the buttons of « Pilotage » show. The live part of the page compares it
        with what was drawn at each refresh: the buttons follow the run even if a redraw of the page was lost."""
        busy = self.busy(state, containers)
        pre = prestarted(state)
        return busy, self.finishing(state, containers), bool(busy and waiting), bool(pre and not pre["launched"])

    def _spawn(self, argv: list, mode: str):
        if not allowed_argv(argv):
            raise Refused("commande refusée")
        self.log_file.parent.mkdir(parents=True, exist_ok=True)
        if mode == "w":                                         # the output of the start before stays readable (a prestart tried again)
            keep_previous(self.log_file)
        with open(self.log_file, mode, encoding="utf-8") as out:
            return self.popen(argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=str(ROOT))

    def _start(self, scenario: str, rounds: int, step: bool = False, prestart: bool = False):
        self.process = self._spawn(start_argv(scenario, int(rounds), step, prestart), "w")
        self.started_at = time.time()                 # the click: the start of the run is counted from here

    def start(self, scenario: str, rounds: int, state, containers, step: bool = False) -> str:
        """The click on « Lancer en automatique » / « Lancer round par round ». « prestarted »: the prestarted run with these settings opens its
        R1 now; « replaced »: the prestarted run of other settings stops, the run asked starts when it has ended; « started »: a normal start."""
        if readonly():
            raise Refused(f"lancement désactivé ({READONLY_ENV}=1)")
        pre = prestarted(state)
        if pre and not pre["launched"]:
            self.want = (scenario, int(rounds))
            if (scenario, int(rounds)) == (pre["scenario"], pre["rounds"]):
                launch_prestarted(pre["dir"], step)
                self.failures = 0
                return "prestarted"
            self.pending = (scenario, int(rounds), bool(step))
            if not self.stopping():
                self.stopper = self._spawn(stop_argv(), "a")
            return "replaced"
        if self.busy(state, containers):
            raise Refused("un run est déjà en cours : un seul à la fois")
        if not self.idle(state, containers):
            raise Refused("le run précédent finit ses contrôles : un instant")
        self._start(scenario, rounds, step)
        self.want = (scenario, int(rounds))
        return "started"

    def stop(self):
        """« Arrêter »: the run in progress, prestarted or not. The console stops prestarting until the next « Lancer »."""
        if readonly():
            raise Refused(f"arrêt désactivé ({READONLY_ENV}=1)")
        self.want, self.pending = None, None
        self.stopper = self._spawn(stop_argv(), "a")
        return self.stopper

    def _count(self, state) -> None:
        """Once per run of en_cours.json: a prestarted run that ended in failure before its click counts as a failure; a run clicked resets it."""
        if not state or state.get("statut") in ACTIVE or state.get("run_id") == self.counted:
            return
        self.counted = state.get("run_id")
        agg = OUTPUT / str(state.get("dossier_run")) / R.AGREGATEUR
        launched = (agg / OPEN_FIRST).exists()
        if launched or not state.get("pre_demarrage"):
            self.failures = 0
        elif state.get("statut") == "echec":
            self.failures += 1
        if self.want is None and launched and state.get("run_id") == self.watched and state.get("statut") in ("termine", "termine_avec_ecarts"):
            self.want = (state.get("scenario"), int(state.get("rounds") or 0))   # a prestarted run clicked, seen running here, has ended: the same next

    def keep(self, state, containers, ready_since=None, now=None):
        """At each refresh of page 2, never in read-only mode. A prestarted run waiting for its click: adopted (its settings are kept), replaced
        after RENEW_S. Nothing active and every launcher ended: the run asked while another one stopped, else a prestarted run with the settings
        kept, at most every RETRY_S, at most MAX_FAILURES failures in a row. Returns what was done, or None."""
        if readonly():
            return None
        now = time.time() if now is None else now
        if state and state.get("statut") in ACTIVE:
            self.watched = state.get("run_id")
        pre = prestarted(state)
        if pre and not pre["launched"]:
            if self.want is None and not self.pending:
                self.want = (pre["scenario"], pre["rounds"])
            if ready_since is not None and now - ready_since > RENEW_S and not self.stopping():
                self.stopper = self._spawn(stop_argv(), "a")
                return "renew"
            return None
        if not self.idle(state, containers):
            return None
        self._count(state)
        if self.pending:
            scenario, rounds, step = self.pending
            self.pending = None
            self._start(scenario, rounds, step)
            self.want = (scenario, rounds)
            return "start"
        if self.want and now - self.last_try >= RETRY_S and self.failures < MAX_FAILURES:
            self.last_try = now
            self._start(*self.want, prestart=True)
            return "prestart"
        return None

    def tail(self, n: int = 40) -> list:
        """Last lines of the output of the script: read from its file, as it is written."""
        try:
            raw = self.log_file.read_bytes()
        except OSError:
            return []
        return raw.decode("utf-8", errors="replace").splitlines()[-n:]


def stale(drawn, now, drawn_at: float, t: float) -> bool:
    """The buttons drawn are not those of now, and the last drawing is older than REDRAW_S."""
    return drawn != now and t - drawn_at > REDRAW_S


def prestart_detached(scenario: str, rounds: int, popen=subprocess.Popen):
    """demo/lancer_demo.ps1, after « Système prêt »: the prestarted run, in the background, its output in LOG_FILE. Nothing if a run is active."""
    if readonly():
        raise Refused(f"lancement désactivé ({READONLY_ENV}=1)")
    state = None
    try:
        state = json.loads((OUTPUT / "live" / "en_cours.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if state and state.get("statut") in ACTIVE:
        raise Refused(f"un run est déjà actif : {state.get('dossier_run')}")
    argv = start_argv(scenario, int(rounds), prestart=True)
    if not allowed_argv(argv):
        raise Refused("commande refusée")
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    keep_previous(LOG_FILE)
    with open(LOG_FILE, "w", encoding="utf-8") as out:
        flags = CREATE_NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        return popen(argv, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=str(ROOT), creationflags=flags)


launcher = Launcher()


if __name__ == "__main__":                       # python -B -m demo_lab.core.live_launch <scenario> <rounds>  (demo/lancer_demo.ps1)
    try:
        p = prestart_detached(sys.argv[1], int(sys.argv[2]))
        print(f"   pre-demarrage lance en arriere-plan : {sys.argv[1]}, {sys.argv[2]} round(s), processus {p.pid}, sortie {LOG_FILE.relative_to(ROOT)}")
    except Refused as ex:
        print(f"   pre-demarrage non lance : {ex}")
