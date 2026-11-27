"""
Protocol adapter (I/O only) — shared by the FL Security page.

Verbatim copy of the adapter functions/constants of dashboard/pages/2_Intelligence.py
(step 4, validated 32/32). NO new protocol logic here: only verified file access
(SHA-256 pinning + AST checks), parameter reading and the R10 model re-hash.
check_etape5.py verifies by AST that every shared definition is IDENTICAL to the
one in 2_Intelligence.py, so the two copies cannot drift apart.

Additional I/O-only helper (not in 2_Intelligence.py): file_meta().
Never: a write, a transaction, Docker/Redis access, a fallback value.
"""

import ast
import builtins
import hashlib
import json
import importlib.util
import os
import re
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

import streamlit as st

from utils.data_loader import BASE_DIR

PINNED_SHA256 = {
    "docker/agent/contracts.py": "6cb00429cc878e097b7e6f75ee69012283936414faeb06dada5c9595a625bbcd",
    "docker/shared/canonical_consensus_merkle.py": "03d958072c6836baaf5d0cd98357bc5caa29049559d2f8f696c3c6d179e09f23",
    "docker/aggregator/aggregator.py": "60b96d50ee5c53f630381d6673f918dd5aad11b34bb04848ed945da861f36e7c",
    "src_fl/config_byzantin.json": "94215a1f79730c582aef1e4a0642586888356168cd7326beceafffd5aa7d57c5",
    "docker/besu/contracts/FLTrustRegistry.sol": "6a3ad0e7bf8f0736883c3bf8e3f7da2bd81a7d8f1b54c7f58fda5e276aee4484",
}
CONTRACTS_REL = "docker/agent/contracts.py"
MERKLE_REL = "docker/shared/canonical_consensus_merkle.py"
AGGREGATOR_REL = "docker/aggregator/aggregator.py"
PARAMS_REL = "src_fl/config_byzantin.json"
SOL_REL = "docker/besu/contracts/FLTrustRegistry.sol"
FINAL_MODEL_REL = "docker/output/aggregator/final_global_model.pth"

ALLOWED_IMPORTS = {
    "docker/agent/contracts.py": {"hashlib", "json", "datetime", "typing"},
    "docker/shared/canonical_consensus_merkle.py": {"hashlib", "json", "typing"},
}
# agent protocol of the v2, src_fl/config_byzantin.json (protocole_agents); ONLY these keys are read.
# docker/.env is never opened (same 6 values, confirmed by NB07 v2, ecart 3).
PARAM_KEYS = {
    "accept_ratio": ("accept_ratio", float),
    "reject_ratio": ("reject_ratio", float),
    "recompense": ("reward", float),
    "penalite": ("penalty", float),
    "seuil_exclusion": ("threshold", float),
    "majorite": ("majority_offchain", int),
}
SOL_CONSTANTS = ("TRUST_SCALE", "REWARD", "PENALTY", "THRESHOLD")
_SAFE_DECORATORS = {"property", "staticmethod", "classmethod"}


def _full(rel: str) -> str:
    return os.path.join(BASE_DIR, rel.replace("/", os.sep))


def _canon(p: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _inside_project(p: str) -> bool:
    try:
        return os.path.commonpath([_canon(p), _canon(BASE_DIR)]) == _canon(BASE_DIR)
    except ValueError:
        return False


def _read_verified(rel: str) -> Tuple[Optional[bytes], Dict[str, Any]]:
    """Read a pinned file ONCE; the same bytes are hashed and then used."""
    info = {"rel": rel, "expected": PINNED_SHA256.get(rel), "sha256": None, "ok": False, "error": None}
    path = _full(rel)
    if not _inside_project(path):
        info["error"] = "path outside project refused"
        return None, info
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except Exception as e:
        info["error"] = f"{type(e).__name__}: {e}"
        return None, info
    info["sha256"] = hashlib.sha256(raw).hexdigest()
    if info["expected"] is None or info["sha256"] != info["expected"]:
        info["error"] = f"SHA-256 mismatch (got {info['sha256'][:16]}…, pinned {str(info['expected'])[:16]}…)"
        return None, info
    info["ok"] = True
    return raw, info


def _ast_pure_module_errors(tree: ast.Module, allowed_imports: set) -> list:
    """Top level may only contain: docstring, allowed stdlib imports, class/def
    definitions with constant defaults and harmless decorators."""
    errs = []

    def defaults_ok(fn):
        return all(isinstance(d, ast.Constant) for d in fn.args.defaults + [d for d in fn.args.kw_defaults if d])

    def decorators_ok(node):
        return all(isinstance(d, ast.Name) and d.id in _SAFE_DECORATORS for d in node.decorator_list)

    for i, node in enumerate(tree.body):
        if i == 0 and isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, ast.Import):
            bad = [a.name for a in node.names if a.name.split(".")[0] not in allowed_imports]
            if bad:
                errs.append(f"line {node.lineno}: import not allowed {bad}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in allowed_imports or node.level:
                errs.append(f"line {node.lineno}: from-import not allowed ({node.module})")
        elif isinstance(node, ast.FunctionDef):
            if node.decorator_list or not defaults_ok(node):
                errs.append(f"line {node.lineno}: function {node.name} has decorators/non-constant defaults")
        elif isinstance(node, ast.ClassDef):
            if node.decorator_list or node.keywords or not all(isinstance(b, ast.Name) for b in node.bases):
                errs.append(f"line {node.lineno}: class {node.name} header not allowed")
            for j, sub in enumerate(node.body):
                if j == 0 and isinstance(sub, ast.Expr) and isinstance(sub.value, ast.Constant):
                    continue
                if not isinstance(sub, ast.FunctionDef) or not decorators_ok(sub) or not defaults_ok(sub):
                    errs.append(f"line {sub.lineno}: class body statement not allowed in {node.name}")
        else:
            errs.append(f"line {node.lineno}: top-level statement not allowed ({type(node).__name__})")
    return errs


def _load_pure_module(rel: str):
    """SHA-verified, AST-verified load of a pure project module.
    The verified bytes are compiled and executed in a fresh module object
    (spec_from_file_location only names it); nothing is added to sys.path or sys.modules."""
    raw, info = _read_verified(rel)
    if raw is None:
        return None, info
    try:
        src = raw.decode("utf-8-sig")
        tree = ast.parse(src, filename=rel)
    except Exception as e:
        info.update(ok=False, error=f"parse failed: {type(e).__name__}: {e}")
        return None, info
    errs = _ast_pure_module_errors(tree, ALLOWED_IMPORTS[rel])
    if errs:
        info.update(ok=False, error="AST refused: " + "; ".join(errs[:3]))
        return None, info
    name = f"_pfe_protocol_{os.path.basename(rel).replace('.', '_')}_{info['sha256'][:8]}"
    spec = importlib.util.spec_from_file_location(name, _full(rel))
    module = importlib.util.module_from_spec(spec)
    exec(compile(src, _full(rel), "exec"), module.__dict__)
    return module, info


def _extract_model_state_hash():
    """model_state_hash from aggregator.py by AST only (file never imported).
    Namespace supplied manually: hashlib + builtins."""
    raw, info = _read_verified(AGGREGATOR_REL)
    if raw is None:
        return None, info
    tree = ast.parse(raw.decode("utf-8-sig"), filename=AGGREGATOR_REL)
    defs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "model_state_hash"]
    if len(defs) != 1:
        info.update(ok=False, error=f"{len(defs)} top-level model_state_hash definitions")
        return None, info
    fn = defs[0]
    loaded, bound = set(), {a.arg for a in fn.args.args}
    for n in ast.walk(fn):
        if isinstance(n, (ast.Import, ast.ImportFrom)) or fn.decorator_list:
            info.update(ok=False, error="import/decorator inside model_state_hash")
            return None, info
        if isinstance(n, ast.Name):
            (loaded if isinstance(n.ctx, ast.Load) else bound).add(n.id)
    free = sorted(loaded - bound - set(dir(builtins)))
    if free != ["hashlib"]:
        info.update(ok=False, error=f"unexpected free names {free}")
        return None, info
    ns = {"__builtins__": builtins, "hashlib": hashlib}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), f"<{AGGREGATOR_REL}:model_state_hash>", "exec"), ns)
    return ns["model_state_hash"], info


def _read_protocol_params() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    raw, info = _read_verified(PARAMS_REL)
    params = {}
    for key, (name, _) in PARAM_KEYS.items():
        params[name] = {"value": None, "source": f"{PARAMS_REL} :: protocole_agents.{key} — {info['error']}"}
    if raw is None:
        return params, info
    try:
        found = json.loads(raw.decode("utf-8-sig"))["protocole_agents"]
    except (ValueError, KeyError, TypeError) as e:
        for key, (name, _) in PARAM_KEYS.items():
            params[name] = {"value": None, "source": f"{PARAMS_REL} :: protocole_agents unreadable ({type(e).__name__})"}
        return params, info
    for key, (name, cast) in PARAM_KEYS.items():
        if key in found:
            try:
                params[name] = {"value": cast(found[key]),
                                "source": f"{PARAMS_REL} :: protocole_agents.{key} (src_fl/defenses.py, simulation "
                                          f"and Docker runtime of the v2)"}
            except (TypeError, ValueError):
                params[name] = {"value": None, "source": f"{PARAMS_REL} :: protocole_agents.{key} not parseable"}
        else:
            params[name] = {"value": None, "source": f"{PARAMS_REL} :: protocole_agents.{key} absent"}
    return params, info


def _read_sol_constants() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    raw, info = _read_verified(SOL_REL)
    out = {c: None for c in SOL_CONSTANTS}
    if raw is None:
        return out, info
    for c in SOL_CONSTANTS:
        m = re.search(rf"uint256\s+public\s+constant\s+{c}\s*=\s*(\d+)\s*;", raw.decode("utf-8-sig"))
        out[c] = int(m.group(1)) if m else None
    return out, info


@st.cache_resource(show_spinner=False)
def build_protocol() -> Dict[str, Any]:
    contracts, i1 = _load_pure_module(CONTRACTS_REL)
    merkle, i2 = _load_pure_module(MERKLE_REL)
    msh, i3 = _extract_model_state_hash()
    params, i4 = _read_protocol_params()
    sol, i5 = _read_sol_constants()
    params["trust_scale"] = {
        "value": sol.get("TRUST_SCALE"),
        "source": (f"{SOL_REL} :: TRUST_SCALE (repository source; deployed value not read live — sub-lot 3c)"
                   if sol.get("TRUST_SCALE") else f"{SOL_REL} :: TRUST_SCALE unavailable — {i5['error']}")}
    coherence = []
    for off, onc in (("reward", "REWARD"), ("penalty", "PENALTY"), ("threshold", "THRESHOLD")):
        v, c, s = params[off]["value"], sol.get(onc), sol.get("TRUST_SCALE")
        coherence.append({"off-chain (config)": f"{off} = {v}", "on-chain (.sol)": f"{onc} = {c}",
                          "check": (None if None in (v, c, s) else int(round(v * s)) == c)})
    return {
        "VoteContract": getattr(contracts, "VoteContract", None),
        "TrustContract": getattr(contracts, "TrustContract", None),
        "merkle_root_fn": getattr(merkle, "calculate_canonical_consensus_merkle_root", None),
        "model_state_hash": msh,
        "params": params,
        "sol_constants": sol,
        "coherence": coherence,
        "sources": {"contracts": f"{CONTRACTS_REL} (sha256 {str(i1['sha256'])[:16]}…)",
                    "merkle": f"{MERKLE_REL} (sha256 {str(i2['sha256'])[:16]}…)"},
        "load_report": [i1, i2, i3, i4, i5],
    }


@st.cache_resource(show_spinner=False)
def final_model_hash_r10() -> Dict[str, Any]:
    proto = build_protocol()
    msh = proto["model_state_hash"]
    out = {"value": None, "source": FINAL_MODEL_REL, "error": None, "file_sha256": None}
    if msh is None:
        out["error"] = "model_state_hash not available (see protocol load report)"
        return out
    path = _full(FINAL_MODEL_REL)
    if not _inside_project(path) or not os.path.isfile(path):
        out["error"] = f"{FINAL_MODEL_REL} not found"
        return out
    try:
        import torch  # only here: the adapter loads the model file, the pipeline never does
        with open(path, "rb") as f:
            out["file_sha256"] = hashlib.sha256(f.read()).hexdigest()
        sd = torch.load(path, map_location="cpu", weights_only=True)
        if not isinstance(sd, dict) or not all(torch.is_tensor(v) for v in sd.values()):
            out["error"] = "not a plain state_dict of tensors"
            return out
        out["value"] = msh(sd)
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def file_meta(rel: str) -> Dict[str, Any]:
    """I/O only: modification time and SHA-256 of a project file (for provenance display).
    Missing file -> values None with the reason; never a default."""
    out = {"rel": rel, "mtime": None, "sha256": None, "error": None}
    path = _full(rel)
    if not _inside_project(path):
        out["error"] = "path outside project refused"
        return out
    try:
        out["mtime"] = datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")
        with open(path, "rb") as f:
            out["sha256"] = hashlib.sha256(f.read()).hexdigest()
    except OSError as e:
        out["error"] = f"{type(e).__name__}: {e}"
    return out
