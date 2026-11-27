"""
Intelligence — Integrated Threat Analysis Pipeline (9 steps).

This page is the ADAPTER layer (the only one allowed to touch the disk here):
  - loads and verifies (SHA-256 + AST) the real protocol code of the Docker run:
      docker/agent/contracts.py            -> VoteContract, TrustContract
      docker/shared/canonical_consensus_merkle.py -> canonical Merkle root
      docker/aggregator/aggregator.py      -> model_state_hash (AST extraction only)
  - reads protocol parameters from src_fl/config_byzantin.json (protocole_agents, whitelisted keys only;
    docker/.env is never opened) and the
    on-chain constants from the repository source FLTrustRegistry.sol
  - loads ledgers, saved audit, XAI / LLM artifacts (no historical NB09 CSV export)
  - re-hashes docker/output/aggregator/final_global_model.pth (R10)
  - runs the LIVE detection on one X_test sample (TEST split)
  - obtains the Besu snapshot through besu_reader (read-only)
Then it hands everything to utils/pipeline.py (pure) and renders the result.

Never: a write, a transaction, Docker/Redis access, a random value, a fallback value.
Outputs of the Docker LLM reporter service and pre-final-run snapshots are never read.
"""

import ast
import builtins
import hashlib
import json
import html
import importlib.util
import os
import re
import sys
from typing import Any, Dict, Optional, Tuple

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# Existing dashboard convention: dashboard root on sys.path for `utils.*`
DASHBOARD_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DASHBOARD_DIR not in sys.path:
    sys.path.insert(0, DASHBOARD_DIR)

from utils.data_loader import BASE_DIR, load_all_data, load_final_ledgers  # noqa: E402
from utils.model_loader import load_ids_model, predict_sample  # noqa: E402
from utils.besu_reader import read_onchain_snapshot, rpc_state, snapshot_label  # noqa: E402
from utils.provenance import PROVENANCE, badge, split_badge  # noqa: E402
from utils.style import apply_theme, render_sidebar  # noqa: E402
from utils.charts import _apply_dark_layout, create_gauge_chart, create_shap_horizontal_bar  # noqa: E402
from utils import pipeline  # noqa: E402
from utils.blockchain_utils import MITRE_PROVENANCE, get_mitre_info  # noqa: E402

st.set_page_config(page_title="Intelligence · FL-IDS-IoT SOC", layout="wide",
                   page_icon="🧠", initial_sidebar_state="expanded")
apply_theme()
render_sidebar()
st.info("Cette page rejoue le run Docker v1 du 17-18/09/2026 (historique). Le système v2 (modèle de la démo, rapport hybride LLM v2, runs multi-agents FIX 3, chaîne v2) est sur la page « Système v2 ».")

# ============================================================================
# ADAPTER — pinned sources (values from the read-only audits of step 4)
# ============================================================================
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


def xai_inputs(data) -> Dict[str, Any]:
    xa = data.get("xai_artifacts")
    src = "models/08a_explainability_artifacts.pkl"
    if not isinstance(xa, dict):
        return {"source": src, "missing_reason": f"{src} not loaded"}
    shap, pfi = xa.get("feature_importance_shap"), xa.get("feature_importance_pfi")
    out = {"source": src, "shap": shap, "pfi": pfi, "ecs_stored": xa.get("ecs_global"),
           "attention_by_class": xa.get("attention_by_class"), "class_names": xa.get("class_names"),
           "feature_names": xa.get("feature_names")}
    if shap is None or pfi is None:
        out["missing_reason"] = (f"{src}: key feature_importance_"
                                 f"{'shap' if shap is None else 'pfi'} absent (keys: {sorted(xa)})")
    pv = {"value": None, "source": "not computed"}
    if shap is not None and pfi is not None:
        try:
            from scipy.stats import spearmanr
            res = spearmanr(np.asarray(shap, dtype=float), np.asarray(pfi, dtype=float))
            pv = {"value": float(res.pvalue), "rho_scipy": float(res.statistic), "label": pipeline.LIVE,
                  "source": "scipy.stats.spearmanr computed now on PRECOMPUTED arrays"}
        except ImportError:
            pv = {"value": None, "source": "scipy not installed in the dashboard interpreter"}
        except Exception as e:
            pv = {"value": None, "source": f"spearmanr failed: {type(e).__name__}: {e}"}
    out["p_value"] = pv
    return out


def llm_inputs(data) -> Dict[str, Any]:
    res = data.get("llm_results") or {}
    src_json = "models/08b_colab_results_v2.json"

    def dig(*keys):
        cur = res
        for k in keys:
            if not isinstance(cur, dict) or k not in cur:
                return {"value": None, "label": pipeline.NC, "source": f"{src_json} :: {' → '.join(keys)} absent"}
            cur = cur[k]
        return {"value": float(cur), "label": pipeline.PRECOMPUTED, "source": f"{src_json} :: {' → '.join(keys)}"}

    ev = data.get("llm_eval")
    src_csv = "results/metrics/08b_evaluation_v2.csv"
    if ev is not None and {"audience", "faith_ft"} <= set(ev.columns):
        sub = ev[ev["audience"].astype(str).str.lower() == "expert"]["faith_ft"]
        faith = ({"value": float(sub.mean()), "label": pipeline.PRECOMPUTED,
                  "source": f"{src_csv} :: mean(faith_ft) where audience == 'expert' (n={len(sub)})"}
                 if len(sub) else {"value": None, "label": pipeline.NC, "source": f"{src_csv}: no expert row"})
    else:
        faith = {"value": None, "label": pipeline.NC, "source": f"{src_csv}: columns audience/faith_ft absent"}
    return {"comparisons": res.get("comparisons") or [],
            "gauges": {"MITRE awareness (FT)": dig("mitre_awareness", "ft_pct"),
                       "NIST compliance (FT)": dig("nist_compliance", "ft_mean"),
                       "Faithfulness (Expert, FT)": faith}}


# ============================================================================
# RENDERING helpers (HTML without indentation -> no raw-HTML rendering)
# ============================================================================
STATUS_STYLE = {
    pipeline.OK: ("#10b981", "OK"),
    pipeline.CHECK_FAILED: ("#ef4444", "CHECK FAILED"),
    pipeline.NC: ("#ef4444", "NON CONFIRMÉ"),
    pipeline.BLOCKED: ("#64748b", "BLOCKED"),
}


def H(*lines: str) -> str:
    """Join HTML lines with no leading whitespace (Markdown would treat it as code)."""
    return "".join(line.strip() for line in lines)


def esc(v: Any) -> str:
    return html.escape(str(v))


def short(v: Any, n: int = 12) -> str:
    s = str(v) if v is not None else "—"
    return s if len(s) <= n + 1 else s[:n] + "…"


def badges(labels) -> str:
    return " ".join(badge(lab) for lab in labels if lab in PROVENANCE)


def step_summary(s: Dict[str, Any]) -> list:
    o, n = s.get("outputs") or {}, s["step"]
    if s["status"] in (pipeline.NC, pipeline.BLOCKED):
        return [s.get("reason") or "—"]
    if n == 1:
        return [f"<b>{esc(o['class_name'])}</b> · conf {o['confidence']:.4f} · {esc(o['correct_label'])}",
                f"severity {esc(o['severity'])} · MITRE {esc(o['mitre_id'])} · {o['latency_ms']:.1f} ms",
                f"X_test[{esc(o['sample_index'])}] · {esc(short(o['checkpoint'], 40))}"]
    if n == 2:
        e, att = o["ecs"], o["attention"]
        rho = f"{e['rho']:.4f}" if e.get("rho") is not None else "NON CONFIRMÉ"
        stored = f"{float(e['stored']):.4f}" if e.get("stored") is not None else "—"
        return [f"attention peak <b>T{att['peak_t']}</b> ({att['peak_weight']:.3f})",
                f"ECS ρ = {rho} (stored {stored})",
                "top-5 SHAP: " + esc(", ".join(i["feature"] for i in o["top5_shap"]["items"][:5]) or "—")]
    if n == 3:
        out = []
        for r, v in o["rounds"].items():
            low = min(v["received"].items(), key=lambda kv: kv[1]["mean"])
            out.append(f"R{r}: {v['n_cells']} evaluations · lowest received: <b>{esc(low[0])}</b> "
                       f"({low[1]['min']:.3f}–{low[1]['max']:.3f})")
        return out
    if n == 4:
        out = []
        for r, v in o["rounds"].items():
            rej = {c: t["REJECT"] for c, t in v["tally"].items() if t["REJECT"]}
            out.append(f"R{r}: REJECT votes {esc(rej) if rej else 'none'}")
        return out
    if n == 5:
        return [f"R{r}: rejected {esc(v['rejected']) if v['rejected'] else 'none'} · "
                f"{v['n_active']} active · majority {v['majority_offchain']} off-chain / "
                f"{v['majority_onchain']} on-chain · rules identical: {v['rules_identical_in_run']}"
                for r, v in o["rounds"].items()]
    if n == 6:
        out = []
        for r, v in o["rounds"].items():
            ch = [f"{a} {x['before']:.2f}→{x['after']:.2f}" for a, x in v["rows"].items()
                  if x["delta"] not in (None, 0.0)]
            out.append(f"R{r}: {esc(', '.join(ch)) if ch else 'no trust change'} · "
                       f"excluded {esc(v['recomputed_excluded'])}")
        return out
    if n in (7, 8):
        dec = [c for c in s["checks"] if c["ok"] is not None]
        ok = sum(1 for c in dec if c["ok"])
        extra = ""
        if n == 8:
            extra = (f" · block {o.get('block_number')}" if o.get("live")
                     else " · saved audit (Besu not read now)")
        return [f"{ok}/{len(dec)} decidable checks passed{extra}"]
    if n == 9:
        r = o["report"]
        return [f"NB08b report {esc(r.get('incident_id'))} ({esc(r.get('class_name'))})"
                if r.get("text") else esc(r["source"]), "+ LIVE template summary (no LLM)"]
    return []


def render_step_card(s: Dict[str, Any]) -> None:
    color, txt = STATUS_STYLE.get(s["status"], ("#64748b", s["status"]))
    extra = " " + split_badge("TEST") if s["step"] == 1 and s["status"] == pipeline.OK else ""
    body = "".join(f"<div style='font-size:12px;color:#cbd5e1;margin-top:3px;'>{line}</div>"
                   for line in step_summary(s))
    st.markdown(H(
        f"<div style='background:#111827;border:1px solid #1e3a5f;border-left:4px solid {color};"
        f"border-radius:8px;padding:10px 14px;margin-bottom:8px;'>",
        "<div style='display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;'>",
        f"<div style='font-weight:800;color:#f1f5f9;font-size:14px;'>{s['step']} · {esc(s['title'])}</div>",
        f"<div>{badges(s['labels'])}{extra} <span style='color:{color};font-size:10px;font-weight:800;"
        f"border:1px solid {color};border-radius:4px;padding:1px 6px;'>{txt}</span></div>",
        "</div>", body, "</div>"), unsafe_allow_html=True)
    with st.expander(f"Contrôles, sources et notes — étape {s['step']}", expanded=False):
        if s["checks"]:
            st.dataframe(pd.DataFrame([{
                "check": c["name"], "expected (local)": short(c["expected"], 70),
                "got": short(c["got"], 70),
                "result": {True: "PASS", False: "FAIL", None: "n/a"}[c["ok"]],
                "label": c["label"], "note": c.get("note") or c.get("reason") or ""}
                for c in s["checks"]]), use_container_width=True, hide_index=True)
        for src in s["sources"]:
            st.caption(f"source · {src}")
        for note in s["notes"]:
            st.caption(f"note · {note}")


def heatmap(z, x, y, title, zmin=None, zmax=None, text=None):
    fig = go.Figure(go.Heatmap(z=z, x=x, y=y, zmin=zmin, zmax=zmax, colorscale="Viridis",
                               text=text, texttemplate="%{text}" if text is not None else None,
                               colorbar=dict(tickfont=dict(color="#94a3b8", size=9))))
    return _apply_dark_layout(fig, height=300, title=dict(text=title, font=dict(size=12, color="#94a3b8")),
                              margin=dict(l=90, r=20, t=40, b=40))


# ============================================================================
# PAGE
# ============================================================================
data = load_all_data()
ledgers = load_final_ledgers()
protocol = build_protocol()
ids = load_ids_model()
snapshot = read_onchain_snapshot()

st.markdown(H(
    "<div style='font-size:24px;font-weight:800;color:#00d4ff;'>Integrated Threat Analysis Pipeline</div>",
    "<div style='font-size:12px;color:#94a3b8;'>9 steps · every value carries its provenance · "
    "no random value · no fallback value</div>"), unsafe_allow_html=True)

h1, h2, h3 = st.columns([2, 2, 3])
with h1:
    st.markdown("**Détection IDS (LIVE)**")
    if ids.get("ok"):
        st.code(ids["display_label"], language=None)
    else:
        st.error(f"IDS model NON CONFIRMÉ — {ids.get('error_code')}: {ids.get('error')}")
with h2:
    st.markdown("**Besu / FLTrustRegistry**")
    st.markdown(H(f"<div>{badge(snapshot_label(snapshot), snapshot.get('reason'))} "
                  f"<span style='color:#94a3b8;font-size:12px;'>RPC {esc(rpc_state(snapshot))}"
                  f"{' · block ' + esc(snapshot.get('block_number')) if snapshot.get('ok') else ''}</span></div>"),
                  unsafe_allow_html=True)
    if not snapshot.get("ok"):
        st.caption(f"reason: {snapshot.get('reason')} — step 8 then compares with the SAVED ON-CHAIN AUDIT")
with h3:
    st.markdown("**Légende des provenances**")
    st.markdown(H("<div style='line-height:2;'>", " ".join(badge(k) for k in PROVENANCE), "</div>"),
                unsafe_allow_html=True)

with st.expander("Protocole chargé (sources vérifiées SHA-256 + AST, paramètres et constantes)", expanded=False):
    st.dataframe(pd.DataFrame([{"file": i["rel"], "sha256": short(i["sha256"], 16),
                                "pinned": short(i["expected"], 16), "status": "OK" if i["ok"] else "NON CONFIRMÉ",
                                "error": i["error"] or ""} for i in protocol["load_report"]]),
                 use_container_width=True, hide_index=True)
    st.dataframe(pd.DataFrame([{"parameter": k, "value": v["value"], "source": v["source"]}
                               for k, v in protocol["params"].items()]), use_container_width=True, hide_index=True)
    st.dataframe(pd.DataFrame(protocol["coherence"]), use_container_width=True, hide_index=True)
    st.caption("On-chain majority rule (FLTrustRegistry.sol): (activeCount − 1) // 2 + 1 — "
               "off-chain majority: CONSENSUS_MAJORITY.")

st.markdown("---")

# ---------------- controls ----------------
X_test, y_test, le = data.get("X_test"), data.get("y_test"), data.get("label_encoder")
c1, c2, c3 = st.columns([2, 3, 2])
with c1:
    scenario = st.radio("Scénario FL (ledgers du run Docker final)", list(pipeline.SCENARIOS),
                        format_func=lambda k: pipeline.SCENARIOS[k]["title"], key="intel_scenario")
sample_idx = None
with c2:
    if X_test is None or y_test is None or le is None:
        st.error("X_test / y_test / label_encoder not loaded — detection NON CONFIRMÉ")
    else:
        y_arr = np.asarray(y_test).astype(int).ravel()
        present = sorted(set(y_arr.tolist()))
        names = {cid: str(le.inverse_transform([cid])[0]) for cid in present}
        cls = st.selectbox("Classe réelle de l'échantillon (TEST)", present,
                           format_func=lambda c: f"{names[c]} (n={int((y_arr == c).sum())})", key="intel_cls")
        positions = np.flatnonzero(y_arr == cls)
        k = st.number_input(f"Occurrence n° (0 … {len(positions) - 1})", min_value=0,
                            max_value=int(len(positions) - 1), value=0, step=1, key="intel_k")
        sample_idx = int(positions[int(k)])
        st.caption(f"X_test index = {sample_idx} · deterministic choice (no random sampling)")
with c3:
    st.write("")
    run = st.button("RUN INTEGRATED ANALYSIS", type="primary", use_container_width=True)

if run:
    detection = {"result": None, "error": None, "sample": {"index": sample_idx, "split": "TEST"},
                 "model": {k: ids.get(k) for k in ("display_label", "checkpoint", "sha256", "params")}}
    if not ids.get("ok"):
        detection["error"] = f"IDS model not loaded: {ids.get('error_code')}"
    elif sample_idx is None:
        detection["error"] = "no sample selected"
    else:
        try:
            detection["result"] = predict_sample(ids["model"], X_test[sample_idx], le,
                                                 data.get("xai_artifacts"),
                                                 y_true=int(np.asarray(y_test).ravel()[sample_idx]))
        except Exception as e:
            detection["error"] = f"predict_sample failed: {type(e).__name__}: {e}"
    inputs = {
        "detection": detection,
        "xai": xai_inputs(data),
        "ledgers": ledgers,
        "protocol": {k: protocol[k] for k in ("VoteContract", "TrustContract", "merkle_root_fn",
                                              "params", "sources")},
        "audit": data.get("besu_audit"),
        "snapshot": snapshot,
        "final_model_hash": final_model_hash_r10(),
        "llm": llm_inputs(data),
    }
    st.session_state["intel_result"] = pipeline.run_scenario(inputs, scenario)
    st.session_state["intel_inputs_xai"] = inputs["xai"]

result = st.session_state.get("intel_result")
if not result:
    st.info("Choisis un scénario et un échantillon, puis lance RUN INTEGRATED ANALYSIS.")
    st.stop()

steps = {s["step"]: s for s in result["steps"]}
st.markdown(H(f"<div style='font-size:16px;font-weight:800;color:#f1f5f9;margin:6px 0;'>{esc(result['title'])}"
              f" · rounds {esc(result['rounds'])}</div>",
              "<div style='font-size:11px;color:#94a3b8;margin-bottom:8px;'>Steps 1–2 and 9: LIVE detection "
              "of one TEST sample (centralized IDS model). Steps 3–8: FL scenario replayed from the final "
              "Docker run ledgers. Two distinct parts: the FL runtime model did not produce this detection.</div>"),
            unsafe_allow_html=True)

col_a, col_b = st.columns(2)
for n, _ in pipeline.STEPS:
    with (col_a if n <= 5 else col_b):
        render_step_card(steps[n])

st.markdown("---")
tab1, tab2, tab3, tab4 = st.tabs(["Détection & XAI", "Fédération (votes · consensus · trust)",
                                  "Crypto & Besu", "Rapport SOC"])

# ---------------- tab 1: detection & XAI ----------------
with tab1:
    s1, s2 = steps[1], steps[2]
    if s1["status"] == pipeline.OK:
        o = s1["outputs"]
        st.markdown(H(f"<div>{badge('LIVE')} {split_badge('TEST')} "
                      f"<b style='color:#f1f5f9;'>{esc(o['class_name'])}</b> "
                      f"<span style='color:#94a3b8;'>true: {esc(o['true_class_name'])} · "
                      f"{esc(o['correct_label'])}</span></div>"), unsafe_allow_html=True)
        st.dataframe(pd.DataFrame(o["top3"]), use_container_width=True, hide_index=True)
    if s2["status"] in (pipeline.OK, pipeline.CHECK_FAILED):
        o = s2["outputs"]
        w = o["attention"]["weights"]
        fig = go.Figure(go.Bar(x=[f"T{i}" for i in range(len(w))], y=w,
                               marker_color=["#00d4ff" if i == o["attention"]["peak_t"] else "#1e3a5f"
                                             for i in range(len(w))]))
        _apply_dark_layout(fig, height=260, title=dict(text=f"Attention of this sample — LIVE · peak "
                                                             f"T{o['attention']['peak_t']} (computed)",
                                                        font=dict(size=12, color="#94a3b8")))
        st.plotly_chart(fig, use_container_width=True)
        xin = st.session_state.get("intel_inputs_xai") or {}
        cA, cB = st.columns(2)
        with cA:
            st.markdown(badge("PRECOMPUTED", xin.get("source")) + " global SHAP (NB08a, federated MSCNN-BiLSTM-Attention model — same "
                        "architecture as the main model)",
                        unsafe_allow_html=True)
            if xin.get("shap") is not None and xin.get("feature_names") is not None:
                vals = np.abs(np.asarray(xin["shap"], dtype=float))
                top = np.argsort(vals)[-15:][::-1]
                st.plotly_chart(create_shap_horizontal_bar([xin["feature_names"][i] for i in top],
                                                           [float(vals[i]) for i in top],
                                                           "Global SHAP — top 15 (PRECOMPUTED)"),
                                use_container_width=True)
            else:
                st.markdown(badge("NON CONFIRMÉ", xin.get("missing_reason")) + " SHAP array unavailable",
                            unsafe_allow_html=True)
        with cB:
            e, pv = o["ecs"], o["p_value"]
            st.markdown(badge(e["computation_label"]) + " computation · " + badge(e["inputs_label"]) +
                        " inputs — ECS = Spearman(SHAP, PFI)", unsafe_allow_html=True)
            st.metric("ECS recomputed now", f"{e['rho']:.6f}" if e.get("rho") is not None else "NON CONFIRMÉ")
            st.metric("ecs_global stored (NB08a)", f"{float(e['stored']):.6f}" if e.get("stored") is not None else "—")
            st.metric("p-value", f"{pv['value']:.3g}" if pv.get("value") is not None else "NON CONFIRMÉ")
            st.caption(f"p-value source: {pv.get('source')}")
            st.markdown(badge("NON CONFIRMÉ", o["top_k_claim"]["source"]) +
                        " top-k SHAP/PFI overlap — not present in the artifacts", unsafe_allow_html=True)
            if e.get("reason"):
                st.caption(e["reason"])
        abc, cn = xin.get("attention_by_class"), xin.get("class_names")
        if abc is not None and cn is not None:
            m = np.asarray(abc, dtype=float)
            peak = int(m.mean(axis=0).argmax())
            fig = heatmap(m, [f"T{i}" for i in range(m.shape[1])], list(cn),
                          f"Attention by class — PRECOMPUTED (NB08a) · mean peak T{peak} (computed from data)")
            fig.update_layout(height=520)
            st.plotly_chart(fig, use_container_width=True)

# ---------------- tab 2: federation ----------------
with tab2:
    s3, s4, s5, s6 = steps[3], steps[4], steps[5], steps[6]
    for r in result["rounds"]:
        st.markdown(f"#### Round {r}")
        cL, cR = st.columns(2)
        with cL:
            if s3["status"] == pipeline.OK:
                em = s3["outputs"]["rounds"][r]["matrix"]
                ev = sorted(em)
                cands = sorted({c for row in em.values() for c in row})
                z = [[em[e].get(c) for c in cands] for e in ev]
                txt = [[("" if v is None else f"{v:.3f}") for v in row] for row in z]
                st.markdown(badge("EMPIRICAL REPLAY") + " evaluation_matrix (F1 macro, evaluator's local val)",
                            unsafe_allow_html=True)
                st.plotly_chart(heatmap(z, cands, ev, "evaluator (rows) → evaluated model (columns)",
                                        0, 1, txt), use_container_width=True)
        with cR:
            if s4["status"] in (pipeline.OK, pipeline.CHECK_FAILED):
                v = s4["outputs"]["rounds"][r]
                st.markdown(badge("EMPIRICAL REPLAY") + " ledger votes of the final run",
                            unsafe_allow_html=True)
                st.dataframe(pd.DataFrame({voter: pv["ledger_votes"] for voter, pv in v["per_voter"].items()}).T,
                             use_container_width=True)
                st.dataframe(pd.DataFrame([{
                    "voter": voter,
                    "my_f1 set giving same votes (secondary)":
                        (pipeline.format_interval(pv["my_f1_interval"])
                         if pv.get("my_f1_interval_computed") else "—"),
                    "reason": pv["reason"] or ""} for voter, pv in v["per_voter"].items()]),
                    use_container_width=True, hide_index=True)
        if s5["status"] in (pipeline.OK, pipeline.CHECK_FAILED):
            v = s5["outputs"]["rounds"][r]
            st.markdown(badge("LIVE") + " VoteContract.compute_consensus vs " + badge("EMPIRICAL REPLAY") +
                        f" ledger · majority {v['majority_offchain']} (off-chain) / {v['majority_onchain']} "
                        f"(on-chain rule) · identical in this run: {v['rules_identical_in_run']}",
                        unsafe_allow_html=True)
            st.dataframe(pd.DataFrame([{"candidate": c, **v["counts"][c], "recomputed": v["recomputed"].get(c),
                                        "ledger": v["ledger"].get(c), "on-chain rule": v["onchain_rule_result"][c]}
                                       for c in v["active_agents"]]), use_container_width=True, hide_index=True)
        if s6["status"] in (pipeline.OK, pipeline.CHECK_FAILED):
            v = s6["outputs"]["rounds"][r]
            st.markdown(badge("LIVE") + " TrustContract.update_scores / check_exclusion · trust on the "
                        "<b>0–1</b> scale (off-chain)", unsafe_allow_html=True)
            st.dataframe(pd.DataFrame([{"agent": a, "trust before [0–1]": x["before"], "trust after [0–1]": x["after"],
                                        "delta": x["delta"], "decision": x["decision"], "excluded": x["excluded"]}
                                       for a, x in v["rows"].items()]), use_container_width=True, hide_index=True)
            if not v["is_final_round"]:
                st.caption("Historical trust: never compared with the current getTrust() (step 8 compares the "
                           "final state only).")

# ---------------- tab 3: crypto & besu ----------------
with tab3:
    s7, s8 = steps[7], steps[8]
    if s7["status"] in (pipeline.OK, pipeline.CHECK_FAILED):
        st.markdown(badge("LIVE CRYPTOGRAPHIC AUDIT") + " canonical Merkle roots and model hashes",
                    unsafe_allow_html=True)
        st.dataframe(pd.DataFrame([{"round": r, "canonical root (LIVE)": v["canonical_root"],
                                    "saved audit root": v["saved_root"], "ledger model hash": v["ledger_model_hash"],
                                    "model hash provenance": v["model_hash_label"],
                                    "R10 re-hash": v["rehash"] or "", "note": v["model_hash_note"]}
                                   for r, v in s7["outputs"]["rounds"].items()]), use_container_width=True,
                     hide_index=True)
    if s8["status"] in (pipeline.OK, pipeline.CHECK_FAILED):
        o = s8["outputs"]
        st.markdown(badges(s8["labels"]) + f" <span style='color:#94a3b8;font-size:12px;'>{esc(o['source'])}</span>",
                    unsafe_allow_html=True)
        rows = []
        for r, items in o["rounds"].items():
            rows += [{"round": r, "check": c["name"], "local": short(c["expected"], 20), "chain / audit": short(c["got"], 20),
                      "label": c["label"], "note": c.get("note") or c.get("reason") or ""} for c in items]
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        st.markdown(f"**Final state** — trust shown on both scales: ledger **[0–1]** and contract "
                    f"**[0–{esc(o['trust_scale'])}]** · {esc(o['trust_scale_source'])}")
        st.dataframe(pd.DataFrame([{"check": c["name"], "local": short(c["expected"], 20),
                                    "chain / audit": short(c["got"], 20), "label": c["label"],
                                    "note": c.get("note") or c.get("reason") or ""} for c in o["final_state"]]),
                     use_container_width=True, hide_index=True)

# ---------------- MITRE of the PRECOMPUTED NB08b report vs canonical dashboard mapping ----------------
# The NB08b report (models/08b_colab_results_v2.json) is a historical PRECOMPUTED artefact: it is shown unchanged.
# Its saved mitre_id is only COMPARED with the single MITRE table of the v2 (config/mitre_mapping.json);
# any saved id that differs from the table gets a note built from that table (src_fl.mitre.note_id_enregistre).
from src_fl.mitre import note_id_enregistre  # noqa: E402  (v2 root put on sys.path by utils.blockchain_utils)

MITRE_STATE_COLORS = {"IDENTIQUE": "#10b981", "SOUS-TECHNIQUE": "#f59e0b", "DIVERGENT": "#ef4444"}


def mitre_state(class_name: Any, saved_id: Any) -> Dict[str, Any]:
    """IDENTIQUE / SOUS-TECHNIQUE / DIVERGENT between the id saved in the NB08b report and the canonical id."""
    canon_id, canon_name = get_mitre_info(str(class_name))
    saved = None if saved_id in (None, "NONE") else str(saved_id)
    note = note_id_enregistre(str(class_name), saved) if saved != canon_id else None
    if note is not None:
        state = "DIVERGENT"
    elif saved == canon_id:
        state = "IDENTIQUE"
    elif saved and canon_id and saved.startswith(canon_id + "."):
        state = "SOUS-TECHNIQUE"
    else:
        state = "DIVERGENT"
    return {"state": state, "canonical_id": canon_id, "canonical_name": canon_name, "saved_id": saved,
            "provenance": MITRE_PROVENANCE.get(str(class_name).upper()), "note": note}


# ---------------- tab 4: SOC report ----------------
with tab4:
    s9 = steps[9]
    gauges = ((s9.get("outputs") or {}).get("gauges")) or llm_inputs(data)["gauges"]
    gc = st.columns(3)
    for col, (title, g) in zip(gc, gauges.items()):
        with col:
            st.markdown(badge(g["label"], g["source"]), unsafe_allow_html=True)
            if g["value"] is not None:
                is_pct = g["value"] > 1.0
                st.plotly_chart(create_gauge_chart(g["value"] / 100.0 if is_pct else g["value"], title,
                                                   is_pct=is_pct), use_container_width=True)
            else:
                st.caption(f"{title}: NON CONFIRMÉ — {g['source']}")
            st.caption(g["source"])
            if title == "MITRE awareness (FT)":
                st.caption("Métrique PRECOMPUTED du NB08b, mesurée avec le mapping MITRE du NB08b ; "
                           "non recalculée avec le mapping canonique du dashboard.")
    if s9["status"] == pipeline.OK:
        rep = s9["outputs"]["report"]
        st.markdown(badge("PRECOMPUTED", rep["source"]) +
                    f" NB08b expert report · {esc(rep['incident_id'])} · {esc(rep['class_name'])} · "
                    f"MITRE {esc(rep['mitre_id'])}", unsafe_allow_html=True)
        ms = mitre_state(rep["class_name"], rep["mitre_id"])
        prov = ms["provenance"] or {}
        color = MITRE_STATE_COLORS[ms["state"]]
        st.markdown(f"<span style='border:1px solid {color};color:{color};border-radius:4px;padding:1px 6px;"
                    f"font-size:10px;font-weight:600;font-family:monospace;'>{esc(ms['state'])}</span>"
                    f" MITRE canonique (dashboard, audit 7.8) : {esc(ms['canonical_id'] or '—')} — "
                    f"{esc(ms['canonical_name'])}"
                    + (f" · confiance {esc(prov['confidence'])} · {esc(prov['attack_url'])}" if prov else ""),
                    unsafe_allow_html=True)
        if ms["state"] == "SOUS-TECHNIQUE":
            st.info(f"MITRE SOUS-TECHNIQUE : le rapport historique NB08b indique {ms['saved_id']}, sous-technique du "
                    f"MITRE canonique {ms['canonical_id']} ; le rapport est plus précis que la table canonique"
                    + (f" (confiance canonique {prov['confidence']})." if prov else "."))
        elif ms["state"] == "DIVERGENT":
            st.warning(f"MITRE DIVERGENT : le rapport historique NB08b indique {ms['saved_id']}, le MITRE canonique "
                       f"est {ms['canonical_id']}. Le texte PRECOMPUTED ci-dessous est affiché sans modification."
                       + (f" {ms['note']}" if ms["note"] else ""))
        st.text(rep["text"])
    else:
        st.markdown(badge("NON CONFIRMÉ", s9.get("reason")) + f" {esc(s9.get('reason'))}",
                    unsafe_allow_html=True)
    if s9.get("outputs", {}).get("template_summary"):
        st.markdown(badge("LIVE") + " template summary — assembled from the results above, NOT generated by an LLM",
                    unsafe_allow_html=True)
        st.code(s9["outputs"]["template_summary"], language=None)
