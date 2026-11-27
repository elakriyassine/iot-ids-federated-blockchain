r"""
check_demo_lab.py — read-only validation of demo_lab (style of the project checkers).

    C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu offline   (v2 chain stopped: NON CONFIRMÉ)
    C:\PFE_IOT\env_v2\Scripts\python.exe -B demo_lab\check_demo_lab.py --besu live      (v2 chain started: every
        comparison of the Docker v2 run of the demos ON-CHAIN VERIFIED, n/n with n computed from the run)
    ... --besu live --rapide   (demo\lancer_demo.ps1: sections A, B, E and the light checks of C; the long checks,
        marked [SKIP], are the federation page and the guided demonstration)

Sections: A integrity of the project · B static analysis of demo_lab · C pages (AppTest) · D presentation mode ·
E security (spies) and final state. Checks 4 to 9 scan every .py of demo_lab (Flux SOC and XAI LIVE files included);
SOC console in 2 pages with the design of the validated mock-up, dark and light themes, no forbidden
word on screen, provenance labels in the « ⓘ provenance » tooltips, system reset, guided demonstration (≤ 4 min).
STOPS AT THE FIRST FAILURE:  RESULT: FAIL at check n (k/N passed)
Success, last line:  RESULT: N/N PASS

READ-ONLY: writes nothing, creates no .pyc, starts or stops no service, sends no transaction (DEMO_LAB_READONLY=1,
the live anchoring of page 2 is disabled during the check). The only subprocesses
are `git status` / `git log` (run by the checker itself, before and after), the validated dashboard Besu reader
(env_v2 -> besu_readonly_cli.py --run <Docker v2 run>, .call() only, v2 chain) triggered by « Verify on Blockchain », and the
closed list of Docker reads of core/live_docker.py (inspect and stats with fixed templates, Redis metadata by
`docker exec` on v2-fix3-redis, password expanded in the container).
The v1 environment env_besu is never used. The v2 content (model of the demos, explanation of the
instance, report chosen by rapport_demo, multi-agent run, offline and on-chain verification) is checked in the pages.
"""
import argparse
import ast
import builtins
import hashlib
import html
import io
import json
import os
import re
import socket
import subprocess
import sys
import time
import traceback

sys.dont_write_bytecode = True
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
os.environ["DEMO_LAB_READONLY"] = "1"      # D3: the button of the console cannot start a run during the check
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ap = argparse.ArgumentParser()
ap.add_argument("--besu", required=True, choices=("live", "offline"))
ap.add_argument("--rapide", action="store_true", help="skip the long checks (guided demonstration)")
args = ap.parse_args()
LAB = os.path.dirname(os.path.abspath(__file__))
PRJ = os.path.dirname(LAB)
nc = os.path.normcase
STABLE = nc(os.path.realpath(os.path.join(os.path.dirname(PRJ), "pfe_iot")))
if nc(PRJ) == STABLE:
    sys.exit("REFUSED: stable project must never be used")
T0 = time.time()
LABELS = ["LIVE", "EMPIRICAL REPLAY", "PRECOMPUTED", "ON-CHAIN READ-ONLY", "ON-CHAIN VERIFIED", "NON CONFIRMÉ",
          "NON DISPONIBLE"]
FORBIDDEN_OPEN = re.compile(r"(?i)(docker[\\/]\.env$|llm-reporter|[\\/]report_[^\\/]*\.json$|attempt1|[\\/]validator\d[\\/]|"
                            r"runtime_keys|events_history|[\\/]09_[^\\/]*$|09_llm_reports|\.key$)")
FORBIDDEN_STR = re.compile(r"(?i)(\.env\b|llm-reporter|report_\*?[^ ]*\.json|attempt1|validator\d|runtime_keys|"
                           r"events_history|results/metrics/09_|09_llm_reports|\.key\b|C:\\PFE_IOT\\pfe_iot(?!_))")
ENV_V2_PY = nc(os.path.join(os.path.dirname(PRJ), "env_v2", "Scripts", "python.exe"))   # C:\PFE_IOT\env_v2
BESU_CLI = nc(os.path.join(PRJ, "dashboard", "utils", "besu_readonly_cli.py"))
SYSTEM_QUERIES = {("ver",), ("lscpu",), ("ldconfig", "-p")}


_GIT_POPEN = subprocess.Popen   # captured BEFORE the spies: git reads of the checker are never application processes


def _git_run(*a):
    p = _GIT_POPEN(["git", *a], cwd=PRJ, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
    out, _ = p.communicate()
    return out, p.returncode


def git(*a):
    return _git_run(*a)[0]


def git_rc(*a):
    return _git_run(*a)[1]


OTHERS = ("dashboard", "demo_soc", "data", "docker", "models", "results", "notebooks")


def git_reads() -> dict:
    """The git reads of check 1 and of the final check (same commands at the start and at the end)."""
    return {"status": git("status", "--porcelain", "--untracked-files=normal"), "ls_lab": git("ls-files", "--", "demo_lab"),
            "diff_lab_rc": git_rc("diff", "--quiet", "HEAD", "--", "demo_lab"),
            "diff_others_rc": git_rc("diff", "--quiet", "HEAD", "--", *OTHERS)}


GIT_START = git_reads()
GIT_STATUS_START = GIT_START["status"]
GIT_HEAD = git("log", "-1", "--format=%h %s").strip()
GIT_LS_LAB, GIT_DIFF_LAB_RC, GIT_DIFF_OTHERS_RC = GIT_START["ls_lab"], GIT_START["diff_lab_rc"], GIT_START["diff_others_rc"]


def git_state(status_out: str, ls_lab_out: str, diff_lab_rc: int, diff_others_rc: int) -> str:
    """Accepted git states of check 1 (pure function, tested by tests/test_checker.py):
    « avant commit »     : status = ?? PROJECT_DEEP_AUDIT.md + ?? demo_lab/ ;
    « commité, propre »  : status = ?? PROJECT_DEEP_AUDIT.md only, demo_lab tracked, git diff --quiet HEAD -- demo_lab = 0.
    The line « ?? PROJECT_DEEP_AUDIT.md » is optional: a clone without that local file is accepted the same way.
    In both states dashboard/, demo_soc/, data/… must be identical to HEAD (git diff --quiet HEAD -- … = 0).
    Anything else raises AssertionError with the reason."""
    lines = sorted(x for x in status_out.splitlines() if x.strip() and x != "?? PROJECT_DEEP_AUDIT.md")
    assert diff_others_rc == 0, f"dashboard / demo_soc / data… differ from HEAD (git diff rc={diff_others_rc})"
    if lines == ["?? demo_lab/"]:
        return "avant commit"
    assert lines == [], f"unexpected git status: {lines}"
    assert ls_lab_out.strip(), "demo_lab/ is not tracked by git"
    assert diff_lab_rc == 0, f"demo_lab/ differs from HEAD (git diff rc={diff_lab_rc})"
    return "commité, propre"


def final_git_check(start_status: str, end: dict) -> str:
    """Final check (pure function, tested by tests/test_checker.py): the end git status is IDENTICAL to the start one,
    and git_state recomputed with the end reads is an accepted state. Returns that state, else AssertionError."""
    assert end["status"] == start_status, f"git status changed during the check: {start_status!r} -> {end['status']!r}"
    return git_state(end["status"], end["ls_lab"], end["diff_lab_rc"], end["diff_others_rc"])

# ------------------------------------------------------------------ spies installed BEFORE demo_lab is imported
OPENED, WRITES, SUBPROCS, SOCKETS = [], [], [], []
LIVE_SOCKETS = []       # ports reached by the observer of the real runs (core/live_docker.py, core/live_chain.py)
_real_open, _real_cc, _RealPopen = builtins.open, socket.create_connection, subprocess.Popen
_SUBPROCESS_PY, _SELF_PY = nc(os.path.abspath(subprocess.__file__)), nc(os.path.abspath(__file__))


def _spy_open(file, mode="r", *a, **k):
    if isinstance(file, (str, bytes, os.PathLike)):
        p = os.fsdecode(file)
        OPENED.append(p)
        if any(c in str(mode) for c in "wax+"):
            WRITES.append(p)
    return _real_open(file, mode, *a, **k)


def _spy_cc(address, *a, **k):
    SOCKETS.append(tuple(address))
    if any(os.path.basename(fr.filename) in ("live_docker.py", "live_chain.py") for fr in traceback.extract_stack()):
        LIVE_SOCKETS.append(int(address[1]))
    return _real_cc(address, *a, **k)


def _origin():
    for fr in reversed(traceback.extract_stack()[:-2]):
        f = nc(os.path.abspath(fr.filename))
        if f not in (_SUBPROCESS_PY, _SELF_PY):
            return f
    return "?"


class _SpyPopen(_RealPopen):
    def __init__(self, args_, *a, **k):
        SUBPROCS.append(([str(x) for x in (args_ if isinstance(args_, (list, tuple)) else [args_])], _origin()))
        super().__init__(args_, *a, **k)


builtins.open = io.open = _spy_open
socket.create_connection = _spy_cc
subprocess.Popen = _SpyPopen


# ------------------------------------------------------------------ fail-fast framework
def _count_checks():
    t = ast.parse(_real_open(os.path.abspath(__file__), encoding="utf-8").read())
    return sum(1 for n in t.body if isinstance(n, ast.FunctionDef) and any(
        isinstance(d, ast.Call) and getattr(d.func, "id", "") == "check" for d in n.decorator_list))


N_CHECKS = _count_checks()
PASSED, SKIPPED, M = [], [], {}


def sha(p):
    with _real_open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def tree_sha(root, exts=None):
    out = {}
    for dp, dn, fn in os.walk(root):
        dn[:] = [d for d in dn if d != "__pycache__"]
        for f in fn:
            if exts is None or f.endswith(exts):
                out[os.path.relpath(os.path.join(dp, f), PRJ)] = sha(os.path.join(dp, f))
    return out


def pyc_state():
    out = {}
    for dp, dn, fn in os.walk(PRJ):
        dn[:] = [d for d in dn if d not in (".git", "node_modules", "site-packages") and not d.startswith(("env_", ".venv"))]
        for f in fn:
            if f.endswith((".pyc", ".pyo")):
                s = os.stat(os.path.join(dp, f))
                out[os.path.relpath(os.path.join(dp, f), PRJ)] = (s.st_size, s.st_mtime_ns)
    return out


PDA = os.path.join(PRJ, "PROJECT_DEEP_AUDIT.md")      # fichier local du poste de developpement, absent d'un clone


def state():
    return {"dashboard": tree_sha(os.path.join(PRJ, "dashboard")), "demo_soc": tree_sha(os.path.join(PRJ, "demo_soc")),
            "demo_lab": tree_sha(LAB), "pda": sha(PDA) if os.path.isfile(PDA) else None,    # None : fichier absent
            "data": {r: sha(os.path.join(PRJ, r)) for r in DATA_WATCH}}


DATA_WATCH = ["data/processed/X_train.pkl", "data/processed/y_train.pkl", "data/processed/X_val.pkl",
              "data/processed/y_val.pkl", "data/processed/X_test.pkl", "data/processed/y_test.pkl",
              "models/mscnn_bilstm_attention_seed42.pth", "models/main_model.pth",
              "models/08a_explainability_artifacts.pkl", "models/08b_colab_results_v2.json",
              "models/class_weights_normalized.pkl", "results/metrics/08v2_artefacts.npz",
              "results/metrics/08v2_shap_config.json", "results/metrics/04_main_mscnn_test_metrics.json",
              "docker/besu/contracts/FLTrustRegistry.sol", "docker/agent/contracts.py",
              "docker/docker-compose-fix3.yml", "docker/besu/docker-compose-besu.yml",
              "docker/output/run_1att_bruit_gaussien_r1/aggregateur/registre.json",
              "docker/output/run_2att_collusion_r1/gateway/registre.json", "docker/fl_v2/transport.py",
              "docker/fl_v2/securite.py", "docker/besu/genesis.json", "results/metrics/fix3_cout_blockchain.csv",
              "results/metrics/fix3_cout_rounds.csv", "results/xai_1000/xai_1000_config.json",
              "results/xai_1000/xai_1000_ecs.json", "results/xai_1000/xai_1000_ecs_groupes.csv",
              "docker/shared/canonical_consensus_merkle.py", "docker/aggregator/aggregator.py", "docker/docker-compose.yml",
              "results/metrics/04_all_results.csv", "config/modele_demo.json", "config/llm_v2_provenance.json",
              "results/metrics/fix4c_resume.json", "src_fl/config_byzantin.json",
              "docker/output/run_2att_collusion_r1/aggregateur/registre.json",
              "docker/output/run_2att_collusion_r1/verification_onchain.json"] + \
             [f"docker/output/{a}/blockchain_{a}.json" for a in ("esp32", "rpizero", "rpi3", "jetson", "gateway")]
START, PYC_START = state(), pyc_state()
if START["pda"] is None:
    print("[INFO] PROJECT_DEEP_AUDIT.md absent : le contrôle de son empreinte est ignoré.", flush=True)


def untouched():
    now = state()
    probs = [k for k in START if now[k] != START[k]]
    if pyc_state() != PYC_START:
        probs.append(".pyc created or rewritten")
    return probs


def check(title, heavy=False):
    def deco(fn):
        n = len(PASSED) + len(SKIPPED) + 1
        if heavy and args.rapide:
            SKIPPED.append(n)
            print(f"[SKIP] {n:2d}. {title} — mode rapide", flush=True)
            return fn
        t0 = time.time()
        try:
            detail = fn()
        except Exception as e:
            print(f"[FAIL] {n:2d}. {title} — {type(e).__name__}: {e}", flush=True)
            traceback.print_exc(limit=4)
            print(f"project untouched by the check: {not untouched()} {untouched() or ''}")
            print(f"RESULT: FAIL at check {n} ({len(PASSED)}/{N_CHECKS} passed)", flush=True)
            sys.exit(1)
        PASSED.append(n)
        print(f"[PASS] {n:2d}. {title}" + (f" — {detail}" if detail else "") + f"  ({time.time() - t0:.1f}s)", flush=True)
        return fn
    return deco


def section(t):
    print("\n" + "=" * 100 + f"\n{t}\n" + "=" * 100, flush=True)


def py_files():
    return sorted(k for k in START["demo_lab"] if k.endswith(".py"))


def parse(rel):
    with _real_open(os.path.join(PRJ, rel), encoding="utf-8") as f:
        return ast.parse(f.read(), filename=rel)


sys.path.insert(0, PRJ)

# ================================================================================================ A
section(f"A. INTÉGRITÉ DU PROJET — HEAD {GIT_HEAD} — Besu attendu : {args.besu.upper()}")


@check("git state: « avant commit » (?? PROJECT_DEEP_AUDIT.md + ?? demo_lab/) or « commité, propre » (demo_lab tracked, no diff vs HEAD); dashboard, demo_soc, data… identical to HEAD")
def a_git():
    st_ = git_state(GIT_STATUS_START, GIT_LS_LAB, GIT_DIFF_LAB_RC, GIT_DIFF_OTHERS_RC)
    return f"état détecté : {st_} · HEAD {GIT_HEAD[:7]}"


@check("dashboard/ and demo_soc/ files hashed (reference for the final comparison); no .pyc / __pycache__ in demo_lab")
def a_hash():
    bad = [p for p in os.listdir(LAB) if p == "__pycache__"] + [dp for dp, dn, fn in os.walk(LAB) if "__pycache__" in dn] \
        + [os.path.join(dp, f) for dp, dn, fn in os.walk(LAB) for f in fn if f.endswith((".pyc", ".pyo"))]
    assert not bad, bad
    return f"dashboard {len(START['dashboard'])} files, demo_soc {len(START['demo_soc'])} files, demo_lab {len(START['demo_lab'])} files"


@check("data / model / contract / ledger artefacts present (hashed before / after)")
def a_data():
    return f"{len(DATA_WATCH)} artefacts"


# ================================================================================================ B
section("B. ANALYSE STATIQUE DE demo_lab")


LLM_SERVER_DIR = "demo_lab/llm_server/"
LLM_RUNTIME_FILES = {"demo_lab/llm_server/gguf_engine.py", "demo_lab/llm_server/selftest_env_llm.py",
                     "demo_lab/llm_server/engine_v2.py"}   # env_llm only
# src_fl: exact (file, module) -> imported names allowed in demo_lab (attacks; single MITRE table in the
# NB08b prompt; LLM v2 engine of the server, env_llm only). Anything else is refused.
SRC_FL_ALLOWED = {("demo_lab/core/traffic.py", "src_fl"): {"rapports_v2"},      # families of config/playbooks.json
                  ("demo_lab/core/llm_stream.py", "src_fl"): {"demo_v2"},
                  ("demo_lab/core/report_v2.py", "src_fl"): {"rapports_v2"},    # DETECT read in the final text
                  ("demo_lab/core/tamper_v2.py", "src_fl"): {"runs_v2"},
                  ("demo_lab/core/live_system.py", "src_fl"): {"demo_v2", "runs_v2"},   # observer of the real runs
                  ("demo_lab/core/live_launch.py", "src_fl"): {"runs_v2"},              # D3: scenarios of the button
                  ("demo_lab/tests/test_live_system.py", "src_fl"): {"runs_v2"},
                  ("demo_lab/ui/console.py", "src_fl"): {"demo_v2", "xai"},
                  ("demo_lab/ui/shell.py", "src_fl"): {"demo_v2"},
                  ("demo_lab/views/p1_detection.py", "src_fl"): {"demo_v2", "rapports_v2"},
                  ("demo_lab/tests/test_p1.py", "src_fl"): {"demo_v2", "rapports_v2"},
                  ("demo_lab/tests/test_p3.py", "src_fl"): {"demo_v2", "runs_v2", "simulation"},
                  ("demo_lab/tests/test_console.py", "src_fl"): {"demo_v2"},
                  ("demo_lab/tests/_lab.py", "src_fl"): {"demo_v2"},
                  ("demo_lab/llm_server/nb08b_prompt.py", "src_fl.mitre"): {"tactiques_de"},
                  ("demo_lab/llm_server/engine_v2.py", "src_fl"): {"llm_rapports", "rapports", "rapports_v2"},
                  ("demo_lab/llm_server/selftest_env_llm.py", "src_fl.mitre"): {"technique"},
                  ("demo_lab/tests/test_llm.py", "src_fl"): {"mitre"},
                  ("demo_lab/check_demo_lab.py", "src_fl"): {"demo_v2"},
                  ("demo_lab/tests/test_v2.py", "src_fl"): {"demo_v2", "runs_v2"}}
FL_V2_ALLOWED = {}          # the console no longer imports the runtime: it reads the files of its runs
# live_chain.py uses web3 for keccak only (selectors, topics), never a provider or an account; the test anchors on a local EVM
CHAIN_FILES = {"demo_lab/core/live_chain.py", "demo_lab/tests/test_live_system.py"}
LLM_PORT = 18504


def _host_port(rel):
    """Value of the module-level assignment `HOST, PORT = "...", n` of a demo_lab file."""
    for n in parse(rel).body:
        if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Tuple) and \
                [getattr(x, "id", "") for x in n.targets[0].elts] == ["HOST", "PORT"]:
            return tuple(ast.literal_eval(n.value))
    return None


@check("every .py of demo_lab parses; imports limited to stdlib subset, streamlit, numpy, torch, plotly, sklearn, scipy, demo_soc, demo_lab, pandas in views/p1_detection.py only (utils.model_loader only in core/resources.py; src_fl only by the exact allow-list: rapports_v2 in core/traffic.py and core/report_v2.py, demo_v2 / runs_v2 / xai in the v2 panels, mitre.tactiques_de in the NB08b prompt, llm_rapports / rapports / rapports_v2 in llm_server/engine_v2.py); LLM runtime (llama_cpp, transformers) only in llm_server/gguf_engine.py + engine_v2.py + selftest_env_llm.py (env_llm), the app imports only llm_server.nb08b_prompt; LLM server and client on 127.0.0.1:18504")
def b_imports():
    allowed = {"argparse", "ast", "builtins", "codecs", "collections", "contextlib", "copy", "csv", "dataclasses",
               "datetime", "functools", "hashlib", "html", "http", "io", "random", "statistics",
               "json", "os", "pathlib", "pickle", "re", "shutil", "socket", "subprocess", "sys", "tempfile", "threading",
               "time", "traceback", "unittest", "tomllib", "streamlit", "numpy", "torch", "plotly", "sklearn", "scipy",
               "demo_soc", "demo_lab", "_lab", "test_lab3", "llama_cpp", "transformers", "pandas", "inspect", "types",
               "queue", "secrets", "web3", "eth_account", "eth_tester", "psutil", "preuve_registre_fix12", "test_live_system"}
    only_checker = {"argparse", "socket", "subprocess", "traceback", "builtins", "io", "tomllib"}
    n_llm = 0
    for rel in py_files():
        t = parse(rel)
        r = rel.replace("\\", "/")
        in_server, in_tests = r.startswith(LLM_SERVER_DIR), r.startswith("demo_lab/tests/")
        for n in ast.walk(t):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module] if isinstance(n, ast.ImportFrom) else []
            for m in mods:
                top = (m or "").split(".")[0]
                if top == "utils":   # dashboard/utils: model loader for the app, Besu reader stub for the tests only
                    assert (r == "demo_lab/core/resources.py" and m == "utils.model_loader") or                         (r.startswith("demo_lab/tests/") and m == "utils.besu_reader"), (rel, m)
                    continue
                if top == "fl_v2":   # runtime of docker/fl_v2: nowhere in the console
                    names = {a.name for a in n.names} if isinstance(n, ast.ImportFrom) else set()
                    assert r in FL_V2_ALLOWED and m == "fl_v2" and names <= FL_V2_ALLOWED[r], (rel, m, names)
                    continue
                if top == "src_fl":  # exact allow-list SRC_FL_ALLOWED (file, module) -> names
                    names = {a.name for a in n.names} if isinstance(n, ast.ImportFrom) else set()
                    allowed_names = SRC_FL_ALLOWED.get((r, m))
                    assert isinstance(n, ast.ImportFrom) and allowed_names is not None and names <= allowed_names, \
                        (rel, m, names)
                    continue
                assert top in allowed, (rel, m)
                if top in ("llama_cpp", "transformers"):
                    assert r in LLM_RUNTIME_FILES, ("LLM runtime imported outside the env_llm server files", rel, m)
                    n_llm += 1
                if m == "http.server" or top == "threading":
                    # live_system.py reads in the background so that a click never waits for `docker stats`
                    assert in_server or in_tests or (top == "threading" and r == "demo_lab/core/live_system.py"), (rel, m)
                if top in ("web3", "eth_account", "eth_tester", "queue", "secrets"):    # keccak of the reader, local EVM of a test
                    assert r in CHAIN_FILES and (top != "eth_tester" or in_tests), (rel, m)
                if top == "pandas":       # styled tables of page 1 only
                    assert r == "demo_lab/views/p1_detection.py", (rel, m)
                # psutil (memory of the host) and the proof tool: measure tools and their tests only
                if top in ("inspect", "types", "psutil", "preuve_registre_fix12", "test_live_system"):
                    assert in_tests, (rel, m)
                if (m or "").startswith("demo_lab.llm_server") and not in_server:
                    names = {a.name for a in n.names} if isinstance(n, ast.ImportFrom) and m == "demo_lab.llm_server" \
                        else {m.rsplit(".", 1)[-1]}
                    ok = {"nb08b_prompt", "server"} if in_tests else {"nb08b_prompt"}
                    assert names <= ok, ("demo_lab may import only llm_server.nb08b_prompt", rel, names)
                if top in only_checker - {"builtins", "io"}:
                    assert "check_demo_lab" in rel or in_tests or (r == "demo_lab/llm_server/server.py" and top == "argparse") \
                        or (r == "demo_lab/core/safe.py" and top == "traceback") \
                        or (r == "demo_lab/core/chain_live.py" and top == "socket") \
                        or (r == "demo_lab/core/live_docker.py" and top in ("socket", "subprocess"))                         or (r == "demo_lab/core/live_launch.py" and top == "subprocess"), (rel, m)
    for rel in ("demo_lab/llm_server/server.py", "demo_lab/core/llm_client.py"):
        assert _host_port(rel.replace("/", os.sep)) == ("127.0.0.1", LLM_PORT), (rel, _host_port(rel.replace("/", os.sep)))
    return f"{len(py_files())} files · {n_llm} LLM-runtime import(s), all in llm_server (env_llm) · LLM on 127.0.0.1:{LLM_PORT}"


@check("no suspicious hard-coded fallback: no `.get(..., <number>)` / `.setdefault(..., <number>)` / `.pop(..., <number>)` in demo_lab (AST)")
def b_get():
    bad = []
    for rel in py_files():
        for n in ast.walk(parse(rel)):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in ("get", "setdefault", "pop")                     and len(n.args) >= 2 and isinstance(n.args[1], ast.Constant)                     and isinstance(n.args[1].value, (int, float)) and not isinstance(n.args[1].value, bool):
                bad.append(f"{rel}:{n.lineno}")
    assert not bad, bad
    return "0 occurrence"


@check("trust rules never written in the code: no PENALTY / REWARD / THRESHOLD / TRUST_SCALE literal in core/")
def b_constants():
    from demo_lab.core import resources as res
    raw = res.contract_constants()["raw"]
    vals = {raw[k] for k in ("PENALTY", "REWARD", "THRESHOLD", "TRUST_SCALE")}
    hits = []
    for rel in py_files():
        if "/core/" not in rel.replace("\\", "/"):
            continue
        for n in ast.walk(parse(rel)):
            if isinstance(n, ast.Constant) and type(n.value) in (int, float) and n.value in vals:
                hits.append(f"{rel}:{n.lineno}={n.value}")
    assert not hits, hits
    return f"constants read from {res.contract_constants()['source']}: {raw}"


@check("official metrics, NB08a values and Docker-run facts are read, not written (no 0.954 / 0.824 / 0.79 / 0.40 / 0.59 / 23136 / 80185 literal)")
def b_values():
    banned = {0.954, 0.9544, 0.824, 0.8245, 0.79, 0.7901, 0.40, 0.4002, 0.59, 0.5929, 0.875, 0.8749, 23136, 80185, 111}
    hits = []
    for rel in py_files():
        if "/tests/" in rel.replace("\\", "/") or "check_demo_lab" in rel:
            continue
        for n in ast.walk(parse(rel)):
            if isinstance(n, ast.Constant) and type(n.value) in (int, float) and n.value in banned:
                hits.append(f"{rel}:{n.lineno}={n.value}")
    assert not hits, hits
    return "none"


@check("labels: every provenance label literal passed to badge_html, or as the first item of a (label, why) pair given to title / section / prov / src (FIX 8), is one of the 7 of demo_soc/components/badges.py")
def b_labels():
    from demo_soc.components.badges import MODES
    assert list(MODES) == LABELS
    used, bad = set(), []
    for rel in py_files():
        if "/tests/" in rel.replace("\\", "/") or "check_demo_lab" in rel:
            continue
        for n in ast.walk(parse(rel)):
            if isinstance(n, ast.Call):
                name = n.func.attr if isinstance(n.func, ast.Attribute) else getattr(n.func, "id", "")
                args_ = n.args[:1] if name == "badge_html" else n.args[1:] if name == "title" else []
                for a in args_:
                    if isinstance(a, ast.Constant) and isinstance(a.value, str):
                        (used.add(a.value) if a.value in LABELS else bad.append(f"{rel}:{n.lineno}:{a.value}"))
                if name in ("title", "section", "prov", "src"):
                    for a in n.args:
                        if isinstance(a, ast.Tuple) and a.elts and isinstance(a.elts[0], ast.Constant) \
                                and isinstance(a.elts[0].value, str):
                            v = a.elts[0].value
                            (used.add(v) if v in LABELS else bad.append(f"{rel}:{n.lineno}:{v}"))
    assert not bad, bad
    assert {"LIVE", "PRECOMPUTED", "EMPIRICAL REPLAY"} <= used, used     # the (label, why) pairs are really scanned
    return f"labels used: {sorted(used)}"


@check("no forbidden source named in demo_lab code (.env, llm-reporter, report_*.json, attempt1, validators, keys, events_history, 09_*, stable project)")
def b_strings():
    hits = []
    for rel in py_files():
        if "check_demo_lab" in rel:
            continue
        for n in ast.walk(parse(rel)):
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and FORBIDDEN_STR.search(n.value):
                hits.append(f"{rel}:{n.lineno}:{n.value[:60]}")
    assert not hits, hits
    return "none"


@check("README, journal, phase-0 and G0 audits present; .streamlit/config.toml dark, gatherUsageStats = false, headless = true; no external resource in lab.css")
def b_docs():
    import tomllib
    for f in ("README.md", "JOURNAL_DEMO_LAB.md", "AUDIT_PHASE0.md", "AUDIT_GLOBAL_G0.md"):
        assert os.path.isfile(os.path.join(LAB, f)), f
    with _real_open(os.path.join(LAB, ".streamlit", "config.toml"), "rb") as f:
        cfg = tomllib.load(f)
    assert cfg["theme"]["base"] == "dark" and cfg["browser"]["gatherUsageStats"] is False and cfg["server"]["headless"] is True
    with _real_open(os.path.join(LAB, "assets", "lab.css"), encoding="utf-8") as f:
        css = f.read()
    assert not re.search(r"(?i)(https?:|@import|url\()", css)
    return "ok"


# ================================================================================================ C
section("C. CONSOLE (AppTest) — 2 pages")
from streamlit.testing.v1 import AppTest  # noqa: E402

PAGE1, PAGE3 = "views/p1_detection.py", "views/p3_preuve.py"
# « sign-flip » and « non exclu » are shown (the six attacks with their real outcome)
FORBIDDEN_VISIBLE = ("simulation", "simulé", "rejoué", "illustratif", "pas un trafic réel",
                     "classe rare", "hors ligne", "perspective", "erreur", "traceback", "exception",
                     "action interrompue", "nb07", "laboratoire")
# the only allowed use of « simulé » on screen, the sentence of a demonstration run (core/live_system.DEMO_TEXT)
ALLOWED_VISIBLE = ("limites de cpu des objets iot non simulées", "benign rejoué", "le trafic rejoué est normal")   # exact sentences (journal)
FORBIDDEN_LABELS = ("EMPIRICAL REPLAY", "NON DISPONIBLE", "NON CONFIRMÉ", "PORT FERMÉ", "SIMULATION")
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")    # icons on buttons only


def new_at():
    at = AppTest.from_file(os.path.join(LAB, "app.py"), default_timeout=900)
    at.run()
    clean(at)
    return at


def clean(at):
    assert not at.exception, [x.value for x in at.exception]
    assert not at.error, [x.value for x in at.error]


def md(block):
    return " ".join(m.value for m in block.markdown)


def visible(block) -> str:
    """Text a viewer reads: styles, tags, tooltip attributes and the sidebar legend removed."""
    h = " ".join(m.value for m in block.markdown if not m.value.startswith('<div class="ds-legend">'))
    h = re.sub(r"<[^>]+>", " ", re.sub(r"<style.*?</style>", " ", h, flags=re.S))
    return " ".join(html.unescape(h).split())


def provenances(block) -> set:
    return {x for p in re.findall(r'class="cs-prov" data-prov="([^"]+)"', md(block)) for x in html.unescape(p).split("|")}


def screen(at, where):
    """No exception, no forbidden word on screen, provenance labels in tooltips only and among the 7, the 7 labels in the legend of the menu « ⋯ »."""
    clean(at)
    for block in (at.main, at.sidebar):
        t = visible(block)
        low = t.lower()
        for phrase in ALLOWED_VISIBLE:
            low = low.replace(phrase, "")
        bad = [w for w in FORBIDDEN_VISIBLE if w in low] + [w for w in FORBIDDEN_LABELS if w in t]
        assert not bad, (where, bad)
        assert provenances(block) <= set(LABELS), (where, provenances(block) - set(LABELS))
        assert 'class="ds-badge"' not in " ".join(m.value for m in block.markdown
                                                   if not m.value.startswith('<div class="ds-legend">')), where
    assert all(f"<b>{html.escape(m)}</b>" in md(at.main) for m in LABELS), where
    raw = [m.value[:60] for b in (at.main, at.sidebar) for m in list(b.markdown) + list(b.get("text"))
           if any(t in str(m.value) for t in ('"ok":', "Conv1d(", "LSTM(", "array(", "MSCNN_BiLSTM_Attention("))]
    assert not at.get("json") and not raw, (where, "raw object on screen", raw)
    import json as _json
    from collections import Counter
    titles = [html.unescape(t).strip() for p_ in (r'class="dl-title">([^<]*)', r'class="v2-t">([^<]*)',
                                                  r'class="ds-p3-banner-t">([^<]*)', r'class="cx-sec"><span>([^<]*)',
                                                  r'class="cx-h1">([^<]*)')
              for t in re.findall(p_, md(at.main)) if t.strip()]
    for x in at.get("plotly_chart"):
        fig = _json.loads(x.proto.spec)
        lay = fig.get("layout", {})
        t_ = lay.get("title", {})
        t_ = t_.get("text", "") if isinstance(t_, dict) else str(t_)
        titles += [t_] if t_ else []
        shown = [d for d in fig.get("data", []) if d.get("showlegend", True) and d.get("name")]
        if lay.get("showlegend") is not False and len(shown) > 1:                            # legend placement
            lg = lay.get("legend") or {}
            assert lg.get("x") is not None and lg["x"] >= 1 and lg.get("xanchor") == "left" and lg.get("y") is not None and lg["y"] <= 1 \
                and lg.get("yanchor") == "top", (where, "legend on the title or an axis title", t_, lg)
    dup = [k for k, n_ in Counter(titles).items() if n_ > 1]
    assert not dup, (where, "shown twice", dup)
    heads = titles + [t.label for t in at.get("tab")] + [x.label for x in at.get("expander")]
    emo = [t for t in heads if EMOJI.search(t)]
    assert not emo, (where, "emoji in a section title", emo)


def page(at, rel):
    at.switch_page(rel).run()
    screen(at, rel)
    return at


def click(at, key):
    b = [x for x in at.button if x.key == key]
    assert b, f"button {key} absent"
    b[0].click().run()


def expected_onchain_comparisons() -> int:
    """Comparisons of Verify on Blockchain for the v2 run of the demos, computed from the run files: per round 5 + one
    wasActiveInRound per agent, + the R10 re-hash, + trust and exclusion of each agent."""
    from src_fl import demo_v2
    refs = demo_v2.references_onchain()
    return len(refs["rounds"]) * (5 + len(refs["adresses"])) + 1 + 2 * len(refs["adresses"])


@check("page 1 Centre de détection: opens at rest; families of config/playbooks.json, family injection = rule (NB04 TEST F1 >= F1_MIN, >= MIN_WINDOWS windows) + the attack classes with >= RIGHT_MIN windows well classified (FIX 16, the others listed out); size of the attack 1 to 30, 10 by default, same draw; only BENIGN windows without an injection; FIX 16: every window of the stream is a TEST window, its class on screen is the output of the model now, the cache of the windows well / badly classified is the model's (SHA-256, live check), the composition of demo_lab/config/trafic_demo.json holds exactly in every block (one in FP_EVERY BENIGN draws, one in MISS_EVERY injected draws when the target has errors); first alert of the injection pinned by itself, never one of the background; all the alerts; 5 live numbers; no class of a window on screen; alert investigated (xai.expliquer_instance top 5 SHAP + occlusion of the window recomputed, MITRE); no « Tester le modèle », no global analysis, no attention chart; single report = analyst SOC with the facts of the window (class, score, MITRE, the 5 SHAP features), LLM v2 (sections as generated) if its server answers, else template v2; DETECT card not empty (every line of DETECT of the final text, display rule of FIX 11 applied), every line of a section as a bullet, one line of HTML, no raw-text copy, download = the report as displayed; no forbidden word, no emoji in titles, provenance in tooltips only")
def c_p1():
    import numpy as np
    from demo_lab.core import occlusion as oc
    from demo_lab.core import report_v2 as rv
    from demo_lab.core import resources as res
    from demo_lab.core import traffic as tf
    from demo_lab.ui import detect_html as DH
    from src_fl import demo_v2
    choix, sante = demo_v2.rapport_demo(), demo_v2.sante_llm()
    at = new_at()
    screen(at, "p1")
    b = res.ids_bundle()
    y = np.asarray(b["y"]).astype(int)
    cw = res.classified_windows()                                     # refused if its model or its data are not those loaded now
    right, wrong = cw["right"], cw["wrong"]
    el = tf.eligible_classes(res.class_f1()["f1"], {c: int((y == i).sum()) for i, c in enumerate(b["classes"])}, right)
    labels = list(at.selectbox(key="p1_target").options)
    kept_classes, removed_classes = tf.injectable(right), tf.removed(right)
    assert len(kept_classes) + len(removed_classes) == 33 and all(right[c] < tf.RIGHT_MIN for c in removed_classes) \
        and all(right[c] >= tf.RIGHT_MIN for c in kept_classes), removed_classes
    assert len(labels) == len(tf.targets(el, right)) == len(el) + len(kept_classes), len(labels)
    sample = [int(i) for i in wrong["BENIGN"]] + [int(i) for i in np.random.default_rng(16).choice(len(y), 30, replace=False)]
    for i in sample:                                                   # the cache says what the model says now
        d_ = res.predict_window(b, i)
        assert (d_["class_name"] == b["classes"][int(y[i])]) == (i not in cw["predicted"]), i
    bad_bg, bad_all = set(int(i) for i in wrong["BENIGN"]), set(int(i) for v in wrong.values() for i in v)
    s_ = tf.Stream(y, b["classes"], el, wrong=wrong)
    draws = [s_.next_index() for _ in range(tf.FP_EVERY * 10)]
    assert {b["classes"][int(y[i])] for i in draws} == {"BENIGN"} and all(0 <= i < len(y) for i in draws), "BENIGN windows of TEST"
    assert [sum(i in bad_bg for i in draws[k * tf.FP_EVERY:(k + 1) * tf.FP_EVERY]) for k in range(10)] == [1] * 10, "one false positive per block"
    s_ = tf.Stream(y, b["classes"], el, wrong=wrong)
    inj = []
    for _ in range(10):
        s_.inject(next(iter(el)), n=20)
        while s_.burst:
            i = s_.next_index()
            if s_._from is not None:
                inj.append(i)
    assert len(inj) == 200 and sum(i in bad_all for i in inj) == 200 // tf.MISS_EVERY, sum(i in bad_all for i in inj)
    assert labels[0].startswith(f"{next(iter(el))} — famille"), labels[0]
    t_ = visible(at.main)
    assert "Flux arrêté — prêt" in t_ and at.button(key="p1_inject").disabled and at.session_state["p1"]["subject"] is None, "opens at rest"
    assert "Tester le modèle" not in t_ and not os.path.exists(os.path.join(LAB, "core", "model_test.py")), "« Tester le modèle » removed"
    assert not at.get("plotly_chart") and not at.get("arrow_data_frame"), "charts and table in HTML"
    sl = at.slider(key="p1_size")
    assert (sl.min, sl.max, sl.value) == (1, 30, 10) and tf.BURST == 10, "size of the attack"
    for n in (0, 31):
        try:
            tf.Stream(y, b["classes"], el).inject(next(iter(el)), n=n)
        except ValueError:
            continue
        raise AssertionError(f"injection of {n} windows accepted")
    for n in (1, 30):
        s_ = tf.Stream(y, b["classes"], el, wrong=wrong)
        s_.inject(next(iter(el)), n=n)
        drawn = [b["classes"][int(y[s_.next_index()])] for _ in range(200) if s_.burst]
        assert s_.burst == 0 and sum(c != "BENIGN" for c in drawn) == n, n
    a_, c_ = tf.Stream(y, b["classes"], el, wrong=wrong), tf.Stream(y, b["classes"], el, wrong=wrong)
    a_.inject(next(iter(el)))
    c_.inject(next(iter(el)), n=10)
    assert [a_.next_index() for _ in range(40)] == [c_.next_index() for _ in range(40)], "same draw with the default size"
    s_ = tf.Stream(y, b["classes"], el, wrong=wrong)
    assert {b["classes"][int(y[s_.next_index()])] for _ in range(50)} == {"BENIGN"}, "only BENIGN windows without an injection"
    for c in removed_classes:
        try:
            tf.Stream(y, b["classes"], el, wrong=wrong).inject(c)
        except ValueError:
            continue
        raise AssertionError(f"class out of the menu accepted: {c}")
    click(at, "p1_play")
    at.run()
    at.slider(key="p1_size").set_value(3).run()
    assert at.button(key="p1_inject").label == "☣ Injecter (3 fenêtres)", at.button(key="p1_inject").label
    at.slider(key="p1_size").set_value(10).run()
    click(at, "p1_inject")
    for _ in range(12):
        at.run()
    screen(at, "p1 traffic")
    P = at.session_state["p1"]
    s = P["stream"]
    t_ = visible(at.main)
    band = [m_.value for m_ in at.main.markdown if '<div class="kpis">' in m_.value and "Fenêtres analysées" in m_.value]
    assert all(x in t_ for x in ("Fenêtres analysées", "Débit", "Alertes", "Latence moyenne", "Famille dominante", "Alertes par famille")), "band of numbers"
    assert len(band) == 1 and band[0].count('class="kpi kc-') == 5, "the 5 numbers of the band"
    assert "fausse" not in (t_ + md(at.main)).lower(), "FIX 15: no false alert anywhere on page 1"
    zone = s.injection_zones(DH.CHART_S)[-1]
    mine = [e_ for e_ in s.events if e_["injection"] == len(s.injections) - 1]
    count = f"{zone['windows']}" if zone["done"] else f"{zone['windows']}/10"
    assert f"☣ {count} fenêtres · {tf.target_label(s.injections[-1]['target'])}" in md(at.main) and zone["planned"] == 10, "zone of the injection: its real target"
    assert zone["windows"] == len(mine) and int(mine[-1]["t"]) - int(mine[0]["t"]) == zone["end"] - zone["start"] - 1, "zone = the seconds of its windows"
    assert s.alerts() and "classe réelle" not in t_.lower()
    assert [x for x in at.button if str(x.key).startswith("p1_pin_")][0].key == f"p1_pin_{s.alerts()[-1]['n']}", "newest first"
    assert len([x for x in at.button if str(x.key).startswith("p1_pin_")]) == len(s.alerts()), "all the alerts"
    sub = P["subject"]
    assert sub and sub["n"] == min(x["n"] for x in s.alerts() if x["injection"] == len(s.injections) - 1), "first alert of the injection pinned by itself"
    assert all(e_["class_name"] == res.predict_window(b, e_["test_index"])["class_name"] and 0 <= e_["test_index"] < len(y) for e_ in s.events), \
        "FIX 16: every window is a TEST window and its class is the output of the model"
    h_ = md(at.main)
    assert 'title="LIVE : Trafic de démonstration tiré du jeu de test, classé en direct par le modèle."' in h_, "the ⓘ of « Flux »"
    assert not [w for w in ("0,5 %", "99,5", "graine", "part_mal") if w in h_], "no number of the composition on screen"
    assert f"Injection famille {s.injections[-1]['target']} : " in h_, "summary of the injection"
    t0 = time.time()
    click(at, "p1_tab_1")
    t_expl = time.time() - t0
    screen(at, "p1 investigation")
    assert f"Enquête — alerte n° {sub['n']}" in visible(at.main) and "épinglée" in visible(at.main), "alert pinned"
    assert at.session_state["p1"]["running"] is True, "choosing an alert does not stop the traffic"
    ex = next(x for x in at.session_state["cs_expl"].values() if x["test_index"] == sub["test_index"])
    entree = ex["entree"]
    h_ = md(at.main)
    top5 = [x["feature"] for x in entree["top_features"]]
    assert len(top5) == 5 and all(f'<span class="mono">{html.escape(f_)}</span>' in h_ for f_ in top5), top5
    d_ = res.predict_window(b, sub["test_index"])
    occ = oc.top(oc.occlusion(b["model"], b["X"][sub["test_index"]], d_["class_id"])["drops"], res.feature_names())
    p1_tree = ast.parse(open(os.path.join(LAB, PAGE1), encoding="utf-8").read())
    show_occ = next(ast.literal_eval(n.value) for n in p1_tree.body
                    if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "SHOW_OCCLUSION" for t in n.targets))
    if show_occ:                                                                  # SHOW_OCCLUSION of page 1, read from its source
        assert DH.occlusion_html(occ) in h_, "occlusion recomputed"
    click(at, "p1_tab_0")
    t = visible(at.main)
    assert entree["mitre"]["technique_id"] in t and "MITRE ATT&CK" in t, entree["mitre"]   # single MITRE table
    for gone in ("Attention temporelle", "poids d'attention", "Importance par permutation", "Fidélité des explications", "Cohérence SHAP / PFI", "Tester le modèle"):       # the name of the model has the word « Attention »
        assert gone not in t, gone
    for truth in ("classe réelle", "vraie classe", "verdict", "précision du flux", sub["true_class"] + " (réelle)"):
        assert truth.lower() not in t.lower(), truth                      # the class of a window is never shown
    click(at, "p1_tab_2")
    click(at, "p1_report_go")
    screen(at, "p1 report")
    cur = next(iter(at.session_state["p1_report"].values()))
    rep = cur["rapport"]
    assert set(cur) == {"rapport", "seconds"}, set(cur)                  # analyst SOC report only
    txt, feats = rep["texte"], [f_["feature"] for f_ in entree["top_features"]]
    assert entree["classe_predite"] in txt and f"{float(entree['score']) * 100:.1f}" in txt, entree["classe_predite"]
    assert entree["mitre"]["technique_id"] and entree["mitre"]["technique_id"] in txt, entree["mitre"]
    assert len(feats) == 5 and all(f_ in txt for f_ in feats), feats
    t = visible(at.main)
    for gone in ("Responsable / manager", "Non-spécialiste", "Synthèse décisionnelle", "Explication en langage simple"):
        assert gone not in t, gone
    for gone in (("core", "audiences.py"), ("assets", "rapports_fr.json")):       # code-written versions removed
        assert not os.path.exists(os.path.join(LAB, *gone)), gone
    assert rep["origine"]["DETECT"] == "code" and rep["controle"]["conforme_mitre"], rep["controle"]
    if choix["rapport"] == "llm_v2" and demo_v2.llm_v2_disponible(sante):
        assert rep["type"] == "llm_v2", rep["raison"]
        how = f"rapport LLM v2 ({rep['duree_s']:.0f}s)"
    else:
        assert rep["type"] == "gabarit" and "gabarit v2" in visible(at.main)
        how = "rapport gabarit v2 (serveur LLM v2 non joint)"
    assert rep["texte"] not in [c.value for c in at.code], "FIX 11: one report card only"
    plain = rv.plain_text(rep)                                            # download = the report as displayed
    assert not [x for x in plain.split("\n") if rv.about_attention(x)] and "(not an attribution)" not in plain, plain[:300]
    cards = [m.value for m in at.main.markdown if 'class="v2-card"' in m.value]
    assert len(cards) == 1 and "\n" not in cards[0], "report card: one line of HTML"     # no Markdown re-parse
    secs = re.findall(r'<div class="v2-sec"><b>([A-Z]+)</b><span class="v2-o [^"]+">[^<]*</span>'
                      r'<ul class="v2-list">((?:<li>[^<]*</li>)*)</ul></div>', cards[0])
    assert [n_ for n_, _ in secs] == list(rep["origine"]), (secs, rep["origine"])
    lis = {n_: [html.unescape(x) for x in re.findall(r"<li>([^<]*)</li>", b_)] for n_, b_ in secs}
    det = txt.split("\n\n")[0].split("\n")                               # DETECT block of the final text
    shown = [rv.shown_line(x[2:] if x.startswith("- ") else x) for x in det[1:] if x.strip()]
    shown = [y for x in shown if x is not None for y in rv.trace_lines(x)]                  # the traceability on separate lines
    assert det[0] == "DETECT" and lis["DETECT"] == shown, (lis["DETECT"], det)
    trace = next((x for x in det if "FIX3 traceability: " in x), "")
    for item in lis["DETECT"]:                                            # each line of the traceability comes from the line of the report
        if item.startswith("Model: "):
            assert "FIX3 traceability: " + item[len("Model: "):] in trace, item
        elif item == rv.NOT_ANCHORED:
            assert "Besu anchoring: not available" in trace, trace
        elif item.startswith(("Round: ", "Global model hash", "Ledger block hash", "Besu transaction")):
            assert item in trace, item
    assert not [x for x in lis["DETECT"] if "not available" in x and not x.startswith("FIX3 traceability: not available")], lis["DETECT"]
    assert not [x for v in lis.values() for x in v if rv.about_attention(x) or "(not an attribution)" in x], lis
    assert len(lis["DETECT"]) >= 3 and all(lis.values()), lis            # DETECT and every section not empty
    assert not any(x.startswith("- ") for v in lis.values() for x in v), lis
    M["at"] = at
    return (f"familles {', '.join(el)} + {len(kept_classes)} classes ({len(removed_classes)} retirées : moins de {tf.RIGHT_MIN} fenêtres bien classées) ; composition exacte par bloc ; injection de 1 à 30 ; {len(s.events)} fenêtres, {len(s.alerts())} alertes ; explication {t_expl:.1f}s ; rapport analyste SOC ; {how}")


REF_RUN = os.path.join(PRJ, "docker", "output", "run_2att_collusion_r1")


def open_run(at, folder):
    at.session_state["p3_run"] = folder
    at.run()
    screen(at, "run opened")
    return at


@check("page Système fédéré en production at rest: nothing old, the runs that have ended only behind « Historique »; 2 buttons of start; the laboratory is gone")
def c_rest():
    from demo_lab.core import guide
    assert PAGE3 in guide.PAGES.values() and len(guide.PAGES) == 2, guide.PAGES
    for gone in ("views/p2_federe.py", "core/fl_sim.py", "core/lab_runtime.py", "core/chain_session.py", "ui/figures.py", "ui/cards.py", "assets/presentation.css"):
        assert not os.path.exists(os.path.join(LAB, gone)), gone
    at = page(M["at"] if "at" in M else new_at(), PAGE3)
    t, h = visible(at.main), md(at.main)
    assert "Système prêt — aucun run en cours" in t and "Bloc sélectionné" not in t and "ON-CHAIN VERIFIED" not in h.replace("<b>ON-CHAIN VERIFIED</b>", ""), "opens at rest"
    assert not [x for x in at.button if str(x.key).startswith(("p3_block_", "p3_open_"))], "no run shown, no history"
    for key in ("p3_start", "p3_step", "p3_stop"):
        assert at.button(key=key).disabled, f"{key} is off during the check"
    click(at, "p3_hist")
    screen(at, "history")
    shown = [x for x in at.button if str(x.key).startswith("p3_open_run")]
    assert "Runs terminés" in visible(at.main) and 0 < len(shown) <= 10, f"history on demand, the 10 newest first ({len(shown)})"
    if [x for x in at.button if x.key == "p3_hist_all"]:
        click(at, "p3_hist_all")
        screen(at, "history, everything")
    assert [x for x in at.button if x.key == "p3_open_run_2att_collusion_r1"], "every run behind « Tout afficher »"
    click(at, "p3_hist")
    M["at"] = at
    return "repos, historique à la demande, 2 boutons de lancement"


@check("page Système fédéré en production, real values: the 2 scores of each round read in historique.json, no weighted F1 (not computed by the runtime); background of each column from the decisions of the block; heat map = trust of each block = trust of the contract (--besu live); events of the band deduced from the decisions; cards = last block; matrix and consensus of R10 and R7 = blocks, the rule of the contract giving each decision")
def c_values():
    from demo_lab.core import live_system as LS
    from demo_lab.core import run_view as V
    from demo_lab.ui import run_html as H
    from demo_lab.ui import style as ST
    at = open_run(M["at"], REF_RUN)
    with _real_open(os.path.join(REF_RUN, "aggregateur", "registre.json"), encoding="utf-8") as f:
        blocks = json.load(f)
    with _real_open(os.path.join(REF_RUN, "aggregateur", "historique.json"), encoding="utf-8") as f:
        history = json.load(f)
    t, h = visible(at.main), md(at.main)
    assert V.AGENTS == tuple(LS.R.NOMS), V.AGENTS
    for x, b in zip(history, blocks):                                      # scores
        assert f'<div class="bar f1" style="height:{100 * x["val_f1"]:.1f}%"><b>{V.frc(x["val_f1"])}</b></div>' in h, x["round"]
        assert f'<div class="bar acc" style="height:{x["val_acc"]:.1f}%"><b>{V.frc(x["val_acc"] / 100)}</b></div>' in h, x["round"]
    assert h.count('class="bar f1"') == 10 and h.count('class="bar acc"') == 10, "2 bars per round"
    assert "pondéré" not in t and "pondéré" not in h, "no weighted F1: the runtime does not compute it"
    with _real_open(os.path.join(PRJ, "src_fl", "simulation.py"), encoding="utf-8") as f:
        src = f.read()
    assert '"F1_macro"' in src and "weighted" not in src[src.index("def metriques"):src.index("def f1_vote")], "src_fl/simulation.metriques"
    kinds = []
    for x, b in zip(history, blocks):
        kinds.append("bad" if [a for a in b["contenu"]["acceptes"] if a in x["malveillants"]] or b["contenu"]["aucun_accepte"] else "good")
    assert re.findall(r'class="slot slot-(bad|good)', h) == kinds, "background of the columns"
    heat = V.heat_rows(blocks, 10, 0.2)                                    # heat map
    src_chain = None
    n_contract = 0
    if args.besu == "live":
        src_chain = LS.Sources(background=False)
        s = LS.snapshot(REF_RUN, src_chain, tail=1)
        reader = src_chain.chains[REF_RUN]
        for b in blocks:
            on_chain = reader.trust_after(b["index"])
            for a in V.AGENTS:
                assert abs(on_chain[a] / reader.scale - b["contenu"]["confiance"][a]) < 1e-9, (b["index"], a)
                n_contract += 1
        ex = s["chain"]["value"]["exclusions"]
    else:
        ex = None
    for x in heat:
        for c, b in zip(x["cells"], blocks):
            assert c["trust"] == b["contenu"]["confiance"][x["agent"]], (x["agent"], c["round"])
            if not c["gone"]:
                assert f'>{V.frc(c["trust"], 2)}' in h, c
    assert h.count("hc thr") == sum(c["below"] and not c["gone"] for x in heat for c in x["cells"]), "outline under the threshold"
    rows = LS.round_rows(history, blocks)                                 # events of the band
    events = V.key_events(rows, ex)
    words = [x["text"] for x in events]
    acc = next([a for a in x["consensus"] if x["consensus"][a] == "ACCEPTED" and a in x["malveillants"]] + [x["round"]] for x in history if [a for a in x["consensus"] if x["consensus"][a] == "ACCEPTED" and a in x["malveillants"]])
    rej = next([a for a in x["malveillants"] if x["consensus"][a] == "REJECTED"] + [x["round"]] for x in history if [a for a in x["malveillants"] if x["consensus"][a] == "REJECTED"])
    r_exc = next(x["round"] for x in history if x["nouveaux_exclus"])
    named = lambda found, word: f"R{found[-1]} · {', '.join(V.AGENTS[i] for i in sorted(V.AGENTS.index(a) for a in found[:-1]))} {word}{'s' if len(found) > 2 else ''}"
    assert named(acc, "accepté") in words and named(rej, "rejeté") in words and any(w.startswith(f"R{r_exc} · exclusion") for w in words), words
    assert "tricheurs" not in " ".join(words) and "*" not in " ".join(words), words
    assert all(x["text"] in t or x["text"].replace(" on-chain", "") in t for x in events), words
    last = blocks[-1]["contenu"]                                           # cards = last block
    cards = LS.agent_rows(blocks, history)
    assert h.count('class="agc') == 5, "one card per agent"
    for a in V.AGENTS:
        c = cards[a]
        assert c["trust"] == last["confiance"][a] and (a in last["consensus"] or c["status"] == "EXCLU"), a
        assert c["own_f1"] is None or ST.fr(c["own_f1"], 3) in t, a
    assert t.count("malveillant") >= len(history[0]["malveillants"]), "role read in historique.json"
    for r in (len(blocks), 7):                                             # the last block by default, then the exclusion
        if r != len(blocks):
            click(at, f"p3_r_{r}")
            screen(at, "round chosen")
        c = blocks[r - 1]["contenu"]
        h = md(at.main)
        assert f"Décision du round R{r}" in visible(at.main), r
        cheaters = history[r - 1]["malveillants"]
        for i in c["actifs"]:
            for j in c["actifs"]:
                if i == j:
                    want = f'<td class="c-self">{V.frc(c["f1_propres"][i])}<small>propre</small></td>'
                else:
                    want = f'<td class="c-{"ok" if c["votes"][i][j] == "ACCEPT" else "no"}">{V.frc(c["scores"][i][j])}<small>{c["votes"][i][j]}{"*" if i in cheaters and len(cheaters) >= 2 else ""}</small></td>'
                assert want in h, (r, want)
        assert ("vote concerté" in h) == (len(cheaters) >= 2), (r, "a concerted vote needs 2 cheaters")
        view = LS.round_view(blocks[r - 1])
        for x in view["consensus"]:
            decided = "ACCEPTED" if x["accept"] >= x["majority"] else "REJECTED" if x["reject"] >= x["majority"] else "ABSTAIN"
            assert x["decision"] == decided == c["consensus"][x["agent"]], (r, x)
            assert x["trust"] == c["confiance"][x["agent"]] and x["weight"] == c["poids"].get(x["agent"]), (r, x)
            assert f'{x["accept"]}<small>sur {len(c["actifs"]) - 1}</small>' in h, (r, x)
        assert f'{LS.majority_of(len(c["actifs"]) - 1)} ACCEPT sur {len(c["actifs"]) - 1}' in h, r
    assert H.network_html(None)[0].count('class="pk') == 0, "no packet without a phase"
    M["at"] = at
    return f"10 × 2 scores, {sum(1 for x in heat for _ in x['cells'])} cases" + (f" dont {n_contract} comparées au contrat" if n_contract else "") + f", événements {words}, matrices R10 et R7 = blocs"


@check("page Système fédéré en production, proof: every section of the reference run; the observer's automatic verification and the validated reader match --besu (live: rounds and n/n ON-CHAIN VERIFIED, without a chain: said unavailable, never VERIFIED); the 7 falsifications detected on a copy, registries intact, verdict FALSIFICATION DÉTECTÉE — k / 5 contrôles, on-chain control compared when the chain answers")
def c_p3():
    from demo_lab.core import tamper_v2 as T
    at = page(M["at"] if "at" in M else new_at(), PAGE3)
    at = open_run(at, REF_RUN)
    click(at, "p3_verify")
    screen(at, "p3 verify")
    t = visible(at.main)
    assert at.button(key="p3_start").disabled and at.button(key="p3_stop").disabled, "the buttons of D3 are off during the check"
    assert md(at.main).count('class="blk') == 10 and len([x for x in at.button if str(x.key).startswith("p3_block_")]) == 10, "one card and one button per block"
    assert "prefers-reduced-motion" in _real_open(os.path.join(PRJ, "demo_lab", "assets", "lab.css"), encoding="utf-8").read(), "animations respect the setting"
    for needle in ("Pilotage", "Round en cours", "Frise des rounds", "Apprentissage", "Scores VAL du modèle global", "Confiance de chaque agent", "Décision du round", "Évaluation croisée", "Consensus calculé par le contrat",
                   "Réseau", "Preuve blockchain", "Bloc sélectionné", "Journaux", "racine de Merkle"):
        assert needle in t, (needle, t[:300])
    assert at.selectbox(key="p3_kind").label == "Tenter une falsification sur une copie du registre", "falsification on a copy"
    if args.besu == "live":
        n = expected_onchain_comparisons()
        assert "ON-CHAIN VERIFIED" in t and f"{n}/{n}" in t and "10 / 10 blocs vérifiés" in t, (n, t[:300])
        how = f"10 / 10 rounds, {n}/{n} ON-CHAIN VERIFIED"
    else:
        assert "ON-CHAIN VERIFIED " not in t and "sans réponse" in t, t[:300]
        how = "chaîne dite sans réponse, jamais VERIFIED"
    for kind in T.KINDS:
        at.selectbox(key="p3_kind").set_value(kind).run()
        click(at, "p3_tamper")
        r = at.session_state["p3"]["tamper"]
        assert r["detected"] and r["original_intact"], kind
        assert r["selected"] == 10 and (10 in r["rounds"] or r["moved"]), (kind, "the block selected, else the block next to it, said")
        assert f"Copie du registre de Gateway, bloc{'s' if len(r['rounds']) > 1 else ''} R{r['rounds'][0]}" in visible(at.main), kind
        assert "DÉTECTÉ" in visible(at.main) and "registre d'origine intact" in visible(at.main), kind
        k_ = sum(1 for ch in T.CHANNELS if r["detections"][ch][0] is True)
        assert f"FALSIFICATION DÉTECTÉE — {k_} / 5 contrôles" in visible(at.main), kind
        assert (r["detections"]["valeur on-chain"][0] is not None) == (args.besu == "live"), kind
    screen(at, "p3 tamper")
    M["at"] = at
    return f"{how} ; 7/7 falsifications détectées"


@check("automatic mode unchanged: the command of the automatic button is the former one; without the flags the pause of the aggregator only tests files (FIX 16: the prestart flag, R1 only, then the former test of the pause); only the files of the pause and of the first round of a prestarted run can be written by the console; prestart never with the pause flag")
def c_auto():
    from demo_lab.core import live_launch as LN
    argv = LN.start_argv("2att_collusion_r1", 10)
    assert argv[-5:] == ["-Scenario", "2att_collusion_r1", "-Rounds", "10", "-Demo"], argv
    assert LN.start_argv("2att_collusion_r1", 10, True)[-1] == "-RoundParRound" and LN.allowed_argv(LN.start_argv("2att_collusion_r1", 10, True))
    assert LN.start_argv("2att_collusion_r1", 10, prestart=True)[-1] == "-PreDemarrage" and LN.allowed_argv(LN.start_argv("2att_collusion_r1", 10, prestart=True))
    assert not LN.allowed_argv(LN.start_argv("2att_collusion_r1", 10, True, True)), "prestart and round by round together"
    with _real_open(os.path.join(PRJ, "docker", "fl_v2", "runtime.py"), encoding="utf-8") as f:
        src = f.read()
    fn = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "pause_avant_ouverture")
    assert ast.unparse(fn.body[1]) == "pre = r == 1 and (self.ctx.sortie / DRAPEAU_PRE_DEMARRAGE).exists()", ast.unparse(fn.body[1])
    first = next(n for n in fn.body if isinstance(n, ast.If))
    assert first is fn.body[2] and ast.unparse(first.test) == "not pre and (r < 2 or not (self.ctx.sortie / DRAPEAU_PAUSE).exists())" \
        and isinstance(first.body[0], ast.Return), ast.unparse(first.test)
    assert not {"chaine", "canal", "global_state", "historique", "registre"} & {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}, "no computation in the pause"
    ouverture = next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.FunctionDef) and n.name == "etape_ouverture_round")
    assert ast.unparse(ouverture.body[1]) == "self.pause_avant_ouverture(r)", "first action of the opening"
    assert LN.readonly(), "the check must run with the launch disabled"
    for call in (lambda: LN.continue_round(REF_RUN, 2), lambda: LN.continue_all(REF_RUN), lambda: LN.launch_prestarted(REF_RUN, False),
                 lambda: LN.prestart_detached("2att_collusion_r1", 2, popen=None)):
        try:
            call()
        except LN.Refused:
            continue
        raise AssertionError("a file of pause or of a prestarted run written during the check")
    return "commande automatique inchangée, pause et pré-démarrage derrière leurs drapeaux, reprise et lancement refusés pendant le contrôle"


@check("theme: dark palette = the mock-up, light palette = a real one (no inversion), contrast of every text token >= 4.5:1 on every card token in both; the button changes it and the choice is kept across the pages; every CSS variable exists; no external resource")
def c_theme():
    from demo_lab.ui import theme as TH
    for name in (TH.DARK, TH.LIGHT):
        ratio, text, surface = TH.worst_contrast(name)
        assert ratio >= 4.5, (name, ratio, text, surface)
    with _real_open(os.path.join(LAB, "assets", "lab.css"), encoding="utf-8") as f:
        css = f.read()
    assert "invert(" not in css, "not an inversion"
    known = set(TH.TOKENS[TH.DARK]) | {f"ph{i}" for i in range(7)} | {f"f-{k}" for k in TH.FLOWS}
    missing = set(re.findall(r"var\(--([\w-]+)", css)) - known - set(re.findall(r"--([\w-]+):", css))
    assert not missing, missing
    with _real_open(os.path.join(LAB, "assets", "fonts.css"), encoding="utf-8") as f:
        fonts = f.read()
    assert "http" not in fonts and all(os.path.isfile(os.path.join(LAB, "static", "fonts", x)) for x in re.findall(r"/app/static/fonts/([\w-]+\.woff2)", fonts)), "local fonts"
    at = M["at"]
    bg = {name: f"--bg:{TH.TOKENS[name]['bg']}" for name in (TH.DARK, TH.LIGHT)}
    assert bg[TH.DARK] in md(at.main)
    click(at, "cs_theme")
    screen(at, "light")
    assert bg[TH.LIGHT] in md(at.main) and at.button(key="cs_theme").label == "☾ Mode sombre", "light"
    page(at, PAGE1)
    assert bg[TH.LIGHT] in md(at.main), "kept on page 1"
    page(at, PAGE3)
    assert bg[TH.LIGHT] in md(at.main), "kept on page 2"
    click(at, "cs_theme")
    assert bg[TH.DARK] in md(at.main), "dark again"
    return f"contraste minimal {TH.worst_contrast(TH.DARK)[0]:.2f} (sombre), {TH.worst_contrast(TH.LIGHT)[0]:.2f} (clair)"


@check("no value of the mock-up in the code of the console: its invented numbers, hashes, blocks and classes are written nowhere (AST of core/, ui/, views/, app.py)")
def c_mockup():
    values = {0.537, 0.75, 0.749, 0.912, 0.948, 0.947, 0.905, 0.941, 0.94, 92.5, 121086, 109400, 109390, 91692, 3013639, 1377124, 38, 14.5, 6.5, 2654435761, 1103515245, 193}
    texts = ("3 013 639", "1 377 124", "47/47", "29/29", "5,7 ms", "T1499.002", "DDOS-HTTP_FLOOD", "ack_count", "≈ 92", "≈ 193", "0,537", "0,750", "01/11 16:03")
    hits, n = [], 0
    for rel in py_files():
        r = rel.replace("\\", "/")
        if not r.startswith(("demo_lab/core/", "demo_lab/ui/", "demo_lab/views/")) and r != "demo_lab/app.py":
            continue
        n += 1
        for node in ast.walk(parse(rel)):
            if isinstance(node, ast.Constant):
                if type(node.value) in (int, float) and node.value in values:
                    hits.append(f"{rel}:{node.lineno}={node.value}")
                if isinstance(node.value, str) and any(x in node.value for x in texts):
                    hits.append(f"{rel}:{node.lineno}={node.value[:30]}")
    assert not hits, hits
    return f"{n} fichiers, aucune valeur"


@check("« 🔄 Réinitialiser le système »: the state equals a new session (traffic, alerts, investigation, report, falsification, run opened, guide)")
def c_reset():
    from demo_lab.core import state as S
    ref = S.fingerprint(new_at().session_state)
    at = M["at"]
    assert S.fingerprint(at.session_state) != ref
    click(at, "cs_reset_ok")
    screen(at, "after reset")
    assert S.fingerprint(at.session_state) == ref, (S.fingerprint(at.session_state), ref)
    return "état identique à une session neuve"


# ================================================================================================ D
section("D. DÉMONSTRATION GUIDÉE (flux → injection → alerte épinglée → explication → rapport → run → scores et confiance → décision → réseau → bloc → falsification)")


@check("guided demonstration end to end (10 steps), <= 240 s: alert explained, analyst SOC report written (no other audience), the run of the real system with its scores, its trust, its decision, its network and a block opened, verification matching --besu, falsification detected", heavy=True)
def d_guide():
    from demo_lab.core import guide
    at = new_at()
    t0 = time.time()
    click(at, "cs_guide")
    screen(at, "guide 1")
    verified = None
    for i in range(len(guide.STEPS) - 1):
        click(at, "cs_guide_next")
        screen(at, f"guide {i + 2}")
        if guide.STEPS[i + 1][1] == "tamper":
            verified = visible(at.main)
    elapsed = time.time() - t0
    assert [x[0] for x in guide.STEPS] == ["p1"] * 4 + ["p3"] * 6, guide.STEPS
    for needle in ("Confiance de chaque agent", "Évaluation croisée", "Frise des rounds", "Bloc sélectionné"):
        assert needle in verified, needle
    cur = next(iter(at.session_state["p1_report"].values()))
    assert cur["rapport"]["texte"] and set(cur) == {"rapport", "seconds"} and at.session_state["p3"]["tamper"]["detected"]
    assert ("ON-CHAIN VERIFIED" in verified) == (args.besu == "live"), verified[:300]
    assert elapsed <= 240.0, f"guided demonstration {elapsed:.0f}s > 240s"
    return f"{len(guide.STEPS)} étapes en {elapsed:.0f}s"


# ================================================================================================ E
section("E. SÉCURITÉ ET ÉTAT FINAL")


@check("no forbidden file opened, nothing opened in the stable project, no file opened for writing during the check")
def e_open():
    bad = [p for p in OPENED if FORBIDDEN_OPEN.search(p.replace("/", os.sep))]
    stable = [p for p in OPENED if nc(os.path.realpath(p)).startswith(STABLE + os.sep) or nc(os.path.realpath(p)) == STABLE]
    assert not bad, bad[:5]
    assert not stable, stable[:5]
    writes = [p for p in WRITES if not nc(os.path.realpath(p)).startswith(nc(os.path.realpath(os.environ.get("TEMP", "?"))))]
    assert not writes, writes[:5]
    return f"{len(OPENED)} opens checked, {len(WRITES)} write(s)"


def spied_processes() -> tuple:
    """(validated reader runs, Docker reads of the closed list, anything else) among all the processes started so far."""
    from demo_lab.core import live_docker as LD
    ok, n_docker, other = 0, 0, []
    for argv, origin in list(SUBPROCS):                 # copied: a background reader of the observer may start one meanwhile
        a0 = nc(os.path.abspath(argv[0])) if argv else ""
        if a0 == ENV_V2_PY and len(argv) > 2 and argv[1] == "-B" and nc(os.path.abspath(argv[2])) == BESU_CLI:
            ok += 1
            continue
        key = tuple([os.path.basename(argv[0]).lower().removesuffix(".exe")] + argv[1:]) if argv else ()
        if key and key[0] == "docker" and origin.endswith(nc(os.path.join("core", "live_docker.py"))) and LD.allowed_argv(key):
            n_docker += 1
            continue
        lib = not any(origin.startswith(nc(os.path.join(PRJ, d)) + os.sep) for d in ("demo_lab", "demo_soc", "dashboard"))
        if key in SYSTEM_QUERIES and lib:
            continue
        other.append((argv, origin))
    return ok, n_docker, other


@check("subprocesses: the validated Besu reader (env_v2 -> besu_readonly_cli.py, -B, never env_besu), OS queries from library code, and FIX 12: only core/live_docker.py runs docker, only the closed list (inspect and stats with fixed templates; exec on v2-fix3-redis only: PING, INFO memory, INFO stats, DBSIZE, count by SCAN with a prefix; never KEYS, GET or any value; the password is expanded in the container, never an argument); the observer run once on the reference run opens no forbidden file and matches --besu; no LLM subprocess (the LLM server is started by demo/lancer_demo.ps1 or by hand, never by the application)")
def e_subprocess():
    from demo_lab.core import live_docker as LD
    from demo_lab.core import live_system as LS
    n_open = len(OPENED)
    s = LS.snapshot(os.path.join(PRJ, "docker", "output", "run_2att_collusion_r1"), LS.Sources(background=False), tail=1)
    bad = [p for p in OPENED[n_open:] if FORBIDDEN_OPEN.search(p.replace("/", os.sep))]
    assert not bad, bad[:5]
    nb07 = [p for p in OPENED[n_open:] if "byzantin_v2" in p.replace("\\", "/")]
    assert not nb07, ("FIX 13: the observer reads the files of the run, no result of NB07 v2", nb07[:3])
    assert s["rounds"]["state"] == "ok" and s["registry"]["value"]["copies_identical"], s["rounds"]["reason"]
    v = s["verification"]
    if args.besu == "live":
        assert v["state"] == "ok" and v["value"]["n_verified"] == v["value"]["n_rounds"] == len(s["rounds"]["value"]), v
    else:
        assert s["chain"]["state"] == "indisponible", s["chain"]["reason"]
    n = next(x for x in LD.containers() if x != LD.REDIS_CONTAINER)
    env = 'export REDISCLI_AUTH="$REDIS_PASSWORD"; '
    refused = [["docker", "ps"], ["docker", "rm", n], ["docker", "logs", n], ["docker", "inspect", n], ["docker", "compose", "config"],
               ["docker", "inspect", "-f", "{{json .}}", n], ["docker", "inspect", "-f", "{{.Config.Env}}", n],
               ["docker", "inspect", "-f", LD.INSPECT_TEMPLATE, "besu-validator-1"], ["docker", "exec", n, "sh", "-c", LD.redis_script(("ping",))]]
    refused += [["docker", "exec", LD.REDIS_CONTAINER, "sh", "-c", env + c]
                for c in ("redis-cli GET x", "redis-cli KEYS *", "redis-cli MONITOR", "redis-cli CONFIG GET requirepass", "env")]
    assert not [x for x in refused if LD.allowed_argv(x)], "a command outside the closed list is accepted"
    from demo_lab.core import live_launch as LN                     # D3: the button of the console, closed list, off during the check
    assert LN.readonly(), "the check must run with the launch disabled"
    for bad in (["docker", "compose", "up"], ["powershell", "-c", "docker ps"], [*LN.POWERSHELL, str(LN.START_SCRIPT), "-Scenario", "autre", "-Rounds", "3", "-Demo"],
                [*LN.POWERSHELL, str(LN.START_SCRIPT), "-Scenario", LN.SCENARIOS[0], "-Rounds", "11", "-Demo"], [*LN.POWERSHELL, str(LN.START_SCRIPT), "-Scenario", LN.SCENARIOS[0], "-Rounds", "3"],
                [*LN.POWERSHELL, "demo\\autre.ps1"]):
        assert not LN.allowed_argv(bad), bad
    assert LN.allowed_argv(LN.start_argv(LN.SCENARIOS[0], 3)) and LN.allowed_argv(LN.start_argv(LN.SCENARIOS[0], 3, True)) and LN.allowed_argv(LN.stop_argv())
    ok, n_docker, other = spied_processes()
    assert not other, other[:3]
    assert ok >= 1, "Verify on Blockchain (page 3) must have used the validated reader"
    return f"{ok} validated reader run(s), {n_docker} Docker read(s) of the closed list, {len(refused)} commands refused"


@check("network: TCP connections to 127.0.0.1 only, on the ports probed by the demo_soc status bar or the LLM server port 18504; FIX 12: the observer of the real runs reaches only the Besu RPC and the Prosody port (TCP probe), never Redis directly (its metadata go through docker exec, decision D1)")
def e_net():
    from demo_lab.core import live_docker as LD
    from demo_lab.core import chain_live
    from demo_soc.services import status_service
    ports = {int(s["port"]) for s in status_service.SERVICES if s["kind"] == "tcp"} | {LLM_PORT}
    hosts = {s[0] for s in SOCKETS}
    assert hosts <= {"127.0.0.1"}, hosts
    used = {int(s[1]) for s in SOCKETS}
    assert used <= ports, used - ports
    live = set(LIVE_SOCKETS)
    assert live <= {chain_live.PORT, LD.PROSODY_PORT}, live
    return (f"{len(SOCKETS)} connection(s) to {sorted(hosts) or '—'}, ports {sorted(used) or '—'} (allowed {sorted(ports)}) ; "
            f"observer : ports {sorted(live) or '—'}")


@check("final state: dashboard / demo_soc / demo_lab / data / PROJECT_DEEP_AUDIT.md unchanged during the check, no .pyc, git status identical to the start and still an accepted state")
def e_final():
    probs = untouched()
    assert not probs, probs
    end = git_reads()                                   # real Popen captured before the spies: not counted
    other = spied_processes()[2]                        # every process of the whole check, the rule of check 17: a git read counted fails here
    assert not other, f"the final git reads were counted, or a process outside the rule ran after check 17: {other[:3]}"
    st_ = final_git_check(GIT_STATUS_START, end)
    builtins.open = io.open = _real_open
    subprocess.Popen = _RealPopen
    return f"état final : {st_} (identique au début) · total {time.time() - T0:.0f}s"


print(f"\nRESULT: {len(PASSED)}/{N_CHECKS - len(SKIPPED)} PASS"
      + (f" (mode rapide : {len(SKIPPED)} contrôle(s) long(s) ignoré(s) sur {N_CHECKS})" if SKIPPED else ""), flush=True)
