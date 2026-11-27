"""
Bridge to the Besu / blockchain / NB08b parts of the validated dashboard — READ-ONLY.

Dashboard functions used exactly as the dashboard uses them:
  utils.besu_reader     read_onchain_snapshot (the ONLY subprocess: env_besu -> besu_readonly_cli.py, .call() only),
                        compare_live, verify_round_hash, live_agent, snapshot_label, rpc_state
  utils.blockchain_utils verify_chain, _hash_payload (block hash of the ledgers), get_mitre_info, MITRE_PROVENANCE
  utils.pipeline        select_report (expert NB08b report of the EXACT class, no fallback)
  utils.data_loader     load_all_data (saved on-chain audit, Besu metrics, NB08b results)

Protocol code of the final run (decision D2, 29/09/2026). The expected SHA-256 are NOT written in demo_soc:
they are read, at run time, from the PINNED_SHA256 literal of the validated page dashboard/pages/2_Intelligence.py
(parsed with ast, never executed). Only two entries are used: the canonical Merkle module and aggregator.py.
  - canonical Merkle module: SHA-256 checked, AST checked (stdlib hashlib / json / typing only), then the SAME
    verified bytes are compiled and executed in a fresh namespace (as the dashboard does);
  - aggregator.py: SHA-256 checked, model_state_hash extracted by AST only (the file is never imported);
  - final_global_model.pth: loaded with torch.load(weights_only=True) and re-hashed (R10).
Any mismatch returns ok=False with the reason (NON CONFIRMÉ), never a fallback. The run-time environment file of
the Docker run is never opened. Nothing is written; no transaction; no key.
"""
import ast
import builtins
import hashlib
import re
from datetime import datetime
from pathlib import Path

import streamlit as st

from demo_soc.adapters import dashboard_bridge  # noqa: F401  (puts dashboard/ first on sys.path)
import utils.besu_reader as _br  # noqa: E402
import utils.blockchain_utils as _bu  # noqa: E402
import utils.data_loader as _dl  # noqa: E402
import utils.pipeline as _pl  # noqa: E402

PROJECT_ROOT = dashboard_bridge.PROJECT_ROOT
PINS_PAGE_REL = "dashboard/pages/2_Intelligence.py"
PINS_NAME = "PINNED_SHA256"
MERKLE_REL = "docker/shared/canonical_consensus_merkle.py"
AGGREGATOR_REL = "docker/aggregator/aggregator.py"
FINAL_MODEL_REL = "docker/output/aggregator/final_global_model.pth"
BESU_COMPOSE_REL = "docker/besu/docker-compose-besu.yml"
PROTOCOL_RELS = (MERKLE_REL, AGGREGATOR_REL)
MERKLE_IMPORTS = frozenset({"hashlib", "json", "typing"})
MERKLE_FN = "calculate_canonical_consensus_merkle_root"
_SAFE_DECORATORS = frozenset({"property", "staticmethod", "classmethod"})

# dashboard functions re-exported for the services / view (no re-implementation)
compare_live = _br.compare_live
verify_round_hash = _br.verify_round_hash
live_agent = _br.live_agent
snapshot_label = _br.snapshot_label
rpc_state = _br.rpc_state
verify_chain = _bu.verify_chain
hash_block = _bu._hash_payload
get_mitre_info = _bu.get_mitre_info
MITRE_PROVENANCE = _bu.MITRE_PROVENANCE
select_report = _pl.select_report


def _path(rel: str) -> Path:
    return PROJECT_ROOT / rel


def read_dashboard_pins() -> dict:
    """{ok, error, pins}: expected SHA-256 of the 2 protocol sources, taken from the validated page (ast only)."""
    try:
        tree = ast.parse(_path(PINS_PAGE_REL).read_text(encoding="utf-8"))
    except Exception as e:
        return {"ok": False, "error": f"page des empreintes illisible : {type(e).__name__}: {e}", "pins": {}}
    values = [n.value for n in tree.body if isinstance(n, ast.Assign) and len(n.targets) == 1
              and isinstance(n.targets[0], ast.Name) and n.targets[0].id == PINS_NAME]
    if len(values) != 1:
        return {"ok": False, "error": f"{len(values)} définition(s) de {PINS_NAME} dans {PINS_PAGE_REL}", "pins": {}}
    try:
        literal = ast.literal_eval(values[0])
    except ValueError as e:
        return {"ok": False, "error": f"{PINS_NAME} n'est pas un littéral : {e}", "pins": {}}
    pins = {rel: literal.get(rel) for rel in PROTOCOL_RELS}
    missing = [rel for rel, v in pins.items() if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{64}", v)]
    if missing:
        return {"ok": False, "error": f"empreinte absente ou invalide dans {PINS_NAME} : {missing}", "pins": {}}
    return {"ok": True, "error": None, "pins": pins}


def _read_verified(rel: str, pins: dict):
    raw = _path(rel).read_bytes()
    got = hashlib.sha256(raw).hexdigest()
    if got != pins.get(rel):
        return None, got, f"{rel} : SHA-256 {got[:16]}… différent de l'empreinte du dashboard {str(pins.get(rel))[:16]}…"
    return raw, got, None


def _pure_module_errors(tree: ast.Module) -> list:
    errs = []

    def defaults_ok(fn):
        return all(isinstance(d, ast.Constant) for d in fn.args.defaults + [d for d in fn.args.kw_defaults if d])

    for i, node in enumerate(tree.body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, ast.Import):
            bad = [a.name for a in node.names if a.name.split(".")[0] not in MERKLE_IMPORTS]
            if bad:
                errs.append(f"ligne {node.lineno} : import refusé {bad}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in MERKLE_IMPORTS or node.level:
                errs.append(f"ligne {node.lineno} : import refusé ({node.module})")
        elif isinstance(node, ast.FunctionDef):
            if node.decorator_list or not defaults_ok(node):
                errs.append(f"ligne {node.lineno} : fonction {node.name} refusée")
        elif isinstance(node, ast.ClassDef):
            if node.decorator_list or node.keywords or not all(isinstance(b, ast.Name) for b in node.bases):
                errs.append(f"ligne {node.lineno} : classe {node.name} refusée")
            for j, sub in enumerate(node.body):
                if j == 0 and isinstance(sub, ast.Expr) and isinstance(sub.value, ast.Constant):
                    continue
                if not isinstance(sub, ast.FunctionDef) or not defaults_ok(sub) or not all(
                        isinstance(d, ast.Name) and d.id in _SAFE_DECORATORS for d in sub.decorator_list):
                    errs.append(f"ligne {sub.lineno} : instruction refusée dans {node.name}")
        else:
            errs.append(f"ligne {node.lineno} : instruction de niveau module refusée ({type(node).__name__})")
    return errs


def _load_merkle(pins: dict):
    raw, got, err = _read_verified(MERKLE_REL, pins)
    if raw is None:
        return None, got, err
    src = raw.decode("utf-8-sig")
    errs = _pure_module_errors(ast.parse(src, filename=MERKLE_REL))
    if errs:
        return None, got, f"{MERKLE_REL} refusé par le contrôle AST : {errs[:3]}"
    namespace = {"__name__": "_demo_soc_canonical_merkle", "__builtins__": builtins}
    exec(compile(src, str(_path(MERKLE_REL)), "exec"), namespace)
    fn = namespace.get(MERKLE_FN)
    if not callable(fn):
        return None, got, f"{MERKLE_FN} absent de {MERKLE_REL}"
    return fn, got, None


def _load_model_state_hash(pins: dict):
    raw, got, err = _read_verified(AGGREGATOR_REL, pins)
    if raw is None:
        return None, got, err
    tree = ast.parse(raw.decode("utf-8-sig"), filename=AGGREGATOR_REL)
    defs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "model_state_hash"]
    if len(defs) != 1:
        return None, got, f"{len(defs)} définition(s) de model_state_hash dans {AGGREGATOR_REL}"
    fn = defs[0]
    loaded, bound = set(), {a.arg for a in fn.args.args}
    for n in ast.walk(fn):
        if isinstance(n, (ast.Import, ast.ImportFrom)) or fn.decorator_list:
            return None, got, "import ou décorateur dans model_state_hash"
        if isinstance(n, ast.Name):
            (loaded if isinstance(n.ctx, ast.Load) else bound).add(n.id)
    free = sorted(loaded - bound - set(dir(builtins)))
    if free != ["hashlib"]:
        return None, got, f"noms libres inattendus dans model_state_hash : {free}"
    namespace = {"__builtins__": builtins, "hashlib": hashlib}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), f"<{AGGREGATOR_REL}:model_state_hash>", "exec"), namespace)
    return namespace["model_state_hash"], got, None


@st.cache_resource(show_spinner=False)
def load_protocol() -> dict:
    """{ok, error, merkle_fn, model_state_hash, pins, sha}. Pins come from the validated dashboard page."""
    p = read_dashboard_pins()
    out = {"ok": False, "error": p["error"], "merkle_fn": None, "model_state_hash": None, "pins": p["pins"], "sha": {}}
    if not p["ok"]:
        return out
    merkle, s1, e1 = _load_merkle(p["pins"])
    msh, s2, e2 = _load_model_state_hash(p["pins"])
    out.update(merkle_fn=merkle, model_state_hash=msh, sha={MERKLE_REL: s1, AGGREGATOR_REL: s2},
               ok=merkle is not None and msh is not None, error=e1 or e2)
    return out


@st.cache_resource(show_spinner=False)
def final_model_rehash() -> dict:
    """{ok, error, value}: model_state_hash(final_global_model.pth), R10 of the final run (LIVE recomputation)."""
    proto = load_protocol()
    if not proto["ok"]:
        return {"ok": False, "error": f"protocole non chargé : {proto['error']}", "value": None}
    try:
        import torch
        sd = torch.load(str(_path(FINAL_MODEL_REL)), map_location="cpu", weights_only=True)
    except Exception as e:
        return {"ok": False, "error": f"{FINAL_MODEL_REL} illisible : {type(e).__name__}: {e}", "value": None}
    if not isinstance(sd, dict) or not all(torch.is_tensor(v) for v in sd.values()):
        return {"ok": False, "error": "le fichier n'est pas un state_dict de tenseurs", "value": None}
    return {"ok": True, "error": None, "value": proto["model_state_hash"](sd)}


@st.cache_resource(show_spinner=False)
def load_chain_artefacts() -> dict:
    """Saved on-chain audit, Besu metrics and NB08b results (PRECOMPUTED), through the dashboard loader."""
    data = _dl.load_all_data()
    errors = data.get("_errors") or {}
    return {k: data.get(k) for k in ("besu_audit", "besu_metrics", "llm_results")} | \
        {"errors": {k: errors.get(k) for k in ("besu_audit", "besu_metrics", "llm_results")}}


@st.cache_resource(show_spinner=False)
def load_run_v2(scenario: str = None) -> dict:
    """References of a Docker v2 run of the v2 (src_fl.demo_v2.references_onchain: Merkle roots RECOMPUTED now,
    registry values, agent addresses, re-hash of modele_final.safetensors) and the offline verification of the run
    (src_fl.runs_v2.comparer_hors_ligne). {ok, error, refs, offline}. Read-only."""
    try:
        from src_fl import demo_v2
        sc = scenario or demo_v2.SCENARIO_DEMO
        return {"ok": True, "error": None, "refs": demo_v2.references_onchain(sc),
                "offline": demo_v2.verification_hors_ligne(sc)}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}", "refs": None, "offline": None}


def verify_v2(state, run_v2: dict, fns=None):
    """chain_service.verify of the v2 run for a Besu read state (None if Besu was not read or the run is unreadable)."""
    from demo_soc.services import chain_service as cs
    if not state or not run_v2.get("ok"):
        return None
    refs = run_v2["refs"]
    return cs.verify(state["snapshot"], refs["rounds"], refs["rehash_final"], None, fns or _module(),
                     names=refs["adresses"], rehash_label=cs.REHASH_LABEL_V2)


def _module():
    import sys
    return sys.modules[__name__]


def declared_validators() -> list:
    """Validator containers declared in the Besu compose file (configuration, not a live state)."""
    text = _path(BESU_COMPOSE_REL).read_text(encoding="utf-8")
    return re.findall(r"container_name:\s*(besu-validator-\d+)", text)


def file_sha(rel: str) -> str:
    """SHA-256 of a project file (used to prove that a ledger file is unchanged by the tamper demonstration)."""
    return hashlib.sha256(_path(rel).read_bytes()).hexdigest()


def read_snapshot(run: str = None) -> dict:
    """One NEW read of Besu (decision D1: only on the Verify on Blockchain click). The dashboard reader caches for
    30 s; its cache is cleared first so that each click is a real read. v2 chain, contract of the Docker v2 run
    (default: the run of the demos). Returns {snapshot, read_at}."""
    _br.read_onchain_snapshot.clear()
    snap = _br.read_onchain_snapshot(run or _br.DEFAULT_RUN)
    return {"snapshot": snap, "read_at": datetime.now().strftime("%H:%M:%S")}
