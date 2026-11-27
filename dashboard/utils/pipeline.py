"""
Integrated analysis pipeline of the Intelligence page — PURE orchestration.

Exactly 9 visual steps:
  1 Detection · 2 XAI · 3 Cross-Evaluation · 4 Vote · 5 Consensus FL ·
  6 Trust / Exclusion · 7 Cryptographic Audit ·
  8 Besu / FLTrustRegistry Verification · 9 SOC Report

PURITY CONTRACT (verified by check_etape4.py, AST):
  - no filesystem access (no open, no Path, no read_*, no *.load, no torch)
  - no Streamlit, no besu_reader, no subprocess, no RPC, no Docker/Redis
  - no dynamic import, no exec/eval/compile
  - imports limited to: typing, math, copy, dataclasses, numpy

Everything arrives ALREADY PREPARED by the adapter (dashboard/pages/2_Intelligence.py):
  protocol classes/functions (loaded and SHA-verified by the adapter), protocol
  parameters with their sources, final ledgers, saved on-chain audit, Besu snapshot,
  LIVE detection result, XAI arrays, R10 model re-hash (no historical local_f1 CSV).
A missing input never produces a default value: the step (or item) becomes
NON CONFIRMÉ with the reason.
"""

import copy
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

# ---------------------------------------------------------------------------
# Provenance labels (must all exist in utils/provenance.PROVENANCE — checked)
# ---------------------------------------------------------------------------
LIVE = "LIVE"
PRECOMPUTED = "PRECOMPUTED"
EMPIRICAL = "EMPIRICAL REPLAY"
SAVED = "SAVED ON-CHAIN AUDIT"
ONCHAIN_RO = "ON-CHAIN READ-ONLY"
VERIFIED = "ON-CHAIN VERIFIED"
MISMATCH = "MISMATCH"
LIVE_CRYPTO = "LIVE CRYPTOGRAPHIC AUDIT"
CRYPTO_ONLY = "CRYPTOGRAPHIC AUDIT ONLY"
NC = "NON CONFIRMÉ"
USED_LABELS = (LIVE, PRECOMPUTED, EMPIRICAL, SAVED, ONCHAIN_RO, VERIFIED,
               MISMATCH, LIVE_CRYPTO, CRYPTO_ONLY, NC)

# Step / item statuses
OK = "OK"
CHECK_FAILED = "CHECK_FAILED"
BLOCKED = "BLOCKED"
NOT_APPLICABLE = "NOT_APPLICABLE"

STEPS = (
    (1, "Detection"),
    (2, "XAI"),
    (3, "Cross-Evaluation"),
    (4, "Vote"),
    (5, "Consensus FL"),
    (6, "Trust / Exclusion"),
    (7, "Cryptographic Audit"),
    (8, "Besu / FLTrustRegistry Verification"),
    (9, "SOC Report"),
)
# A step is BLOCKED when a prerequisite is NON CONFIRMÉ or BLOCKED.
# Detection (1-2, 9) and the FL scenario (3-8) are two distinct parts.
DEPENDS = {2: (1,), 4: (3,), 5: (4,), 6: (5,), 7: (6,), 8: (7,), 9: (1,)}

SCENARIOS = {
    "A": {"rounds": (3,), "title": "Scénario A — Round 3"},
    "B": {"rounds": (4,), "title": "Scénario B — Round 4"},
    "C": {"rounds": (9, 10), "title": "Scénario C — Rounds 9 → 10"},
}

LEDGER_SRC = "docker/output/<agent>/blockchain_<agent>.json"
FLOAT_TOL = 1e-12
ECS_TOL = 1e-6
R1_R9_HASH_NOTE = ("ledger hash available for saved/live chain comparison; original model "
                   "weights unavailable for local re-hashing")


# ---------------------------------------------------------------------------
# Small pure helpers
# ---------------------------------------------------------------------------
def _norm_hex(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = str(v).strip().lower()
    if s.startswith("0x"):
        s = s[2:]
    return s or None


def _check(name: str, expected: Any, got: Any, ok: Optional[bool], label: str,
           note: Optional[str] = None, blocking: bool = True) -> Dict[str, Any]:
    """One explicit comparison. ok=None means 'not decidable' (never a silent pass)."""
    return {"name": name, "expected": expected, "got": got, "ok": ok,
            "label": label, "note": note, "blocking": blocking}


def _step(num: int, status: str, labels, sources, outputs=None, checks=None,
          notes=None, reason: Optional[str] = None) -> Dict[str, Any]:
    return {
        "step": num,
        "title": dict(STEPS)[num],
        "status": status,
        "labels": list(labels),
        "sources": list(sources),
        "outputs": outputs or {},
        "checks": checks or [],
        "notes": notes or [],
        "reason": reason,
    }


def _nc(num: int, reason: str, sources=()) -> Dict[str, Any]:
    return _step(num, NC, (NC,), sources, reason=reason)


def _status_from_checks(checks: List[Dict[str, Any]]) -> str:
    if any(c["ok"] is False and c.get("blocking", True) for c in checks):
        return CHECK_FAILED
    return OK


def _param(params: Dict[str, Any], key: str) -> Tuple[Any, Optional[str]]:
    """(value, None) or (None, reason). Never a default."""
    p = (params or {}).get(key)
    if not isinstance(p, dict) or p.get("value") is None:
        return None, f"parameter '{key}' not provided by adapter"
    return p["value"], None


def _floats_equal(a: Dict[str, Any], b: Dict[str, Any], tol: float = FLOAT_TOL) -> bool:
    if not isinstance(a, dict) or not isinstance(b, dict) or set(a) != set(b):
        return False
    return all(abs(float(a[k]) - float(b[k])) <= tol for k in a)


def _rankdata(x: np.ndarray) -> np.ndarray:
    """Average ranks for ties (same convention as scipy.stats.rankdata 'average')."""
    x = np.asarray(x, dtype=float)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), dtype=float)
    ranks[order] = np.arange(1, len(x) + 1, dtype=float)
    _, inv = np.unique(x, return_inverse=True)
    sums = np.bincount(inv, weights=ranks)
    counts = np.bincount(inv)
    return (sums / counts)[inv]


def spearman_rho(a, b) -> Optional[float]:
    """Spearman rank correlation, numpy only. None if not computable."""
    a = np.asarray(a, dtype=float).ravel()
    b = np.asarray(b, dtype=float).ravel()
    if a.shape != b.shape or a.size < 3 or not (np.isfinite(a).all() and np.isfinite(b).all()):
        return None
    ra, rb = _rankdata(a), _rankdata(b)
    if np.std(ra) == 0 or np.std(rb) == 0:
        return None
    return float(np.corrcoef(ra, rb)[0, 1])


def my_f1_interval(scores: Dict[str, float], votes: Dict[str, str],
                   accept_ratio: float, reject_ratio: float) -> Optional[Dict[str, Any]]:
    """Secondary analysis: set of my_f1 values that yield exactly `votes`.
    Rules (contracts.py VoteContract.cast_votes):
      ACCEPT  <=> s >= accept*f                 -> f <= s/accept   (closed upper bound)
      REJECT  <=> s <= reject*f                 -> f >= s/reject   (closed lower bound)
      ABSTAIN <=> reject*f < s < accept*f       -> s/accept < f < s/reject (OPEN bounds)
    Domain: f >= 0. Returns {"lo", "lo_closed", "hi", "hi_closed"} (hi may be inf, then
    open), or None if no my_f1 reproduces the votes."""
    lo, lo_closed = 0.0, True
    hi, hi_closed = math.inf, False

    def tighten_lo(v, closed):
        nonlocal lo, lo_closed
        if v > lo:
            lo, lo_closed = v, closed
        elif v == lo:
            lo_closed = lo_closed and closed

    def tighten_hi(v, closed):
        nonlocal hi, hi_closed
        if v < hi:
            hi, hi_closed = v, closed
        elif v == hi:
            hi_closed = hi_closed and closed

    for cand, s in scores.items():
        v = votes.get(cand)
        s = float(s)
        if v == "ACCEPT":
            tighten_hi(s / accept_ratio, True)
        elif v == "REJECT":
            tighten_lo(s / reject_ratio, True)
        elif v == "ABSTAIN":
            tighten_lo(s / accept_ratio, False)
            tighten_hi(s / reject_ratio, False)
        else:
            return None
    if lo > hi or (lo == hi and not (lo_closed and hi_closed)):
        return None
    return {"lo": lo, "lo_closed": lo_closed, "hi": hi, "hi_closed": hi_closed and hi != math.inf}


def format_interval(iv: Optional[Dict[str, Any]], digits: int = 4) -> str:
    """Mathematical notation: '[' / ']' closed bound, '(' / ')' open bound; +∞ always open."""
    if not iv:
        return "∅ (no my_f1 reproduces these votes)"
    left = "[" if iv["lo_closed"] else "("
    right = "]" if iv["hi_closed"] else ")"
    hi = "+∞" if iv["hi"] == math.inf else f"{iv['hi']:.{digits}f}"
    return f"{left}{iv['lo']:.{digits}f}, {hi}{right}"


# ---------------------------------------------------------------------------
# Ledger context (global fields confirmed by >= 2 ledgers only)
# ---------------------------------------------------------------------------
class _Ledger:
    def __init__(self, ledgers: Optional[Dict[str, Any]]):
        self.ok = isinstance(ledgers, dict) and bool((ledgers or {}).get("rounds"))
        self.rounds: Dict[int, Any] = {}
        self.consistency: Dict[Tuple[int, str], Dict[str, Any]] = {}
        if self.ok:
            self.rounds = {int(k): v for k, v in ledgers["rounds"].items()}
            for c in ledgers.get("consistency") or []:
                self.consistency[(int(c["round"]), c["field"])] = c
        self.last_round = max(self.rounds) if self.rounds else None

    def get(self, r: int, field: str) -> Tuple[Any, str]:
        """(value, source text). value None if not confirmed (reason in source)."""
        c = self.consistency.get((r, field))
        status = c["status"] if c else "ABSENT"
        src = f"{LEDGER_SRC} :: round {r} :: {field} [{status}]"
        entry = self.rounds.get(r)
        if entry is None:
            return None, f"{src} — round absent from ledgers"
        return (entry.get("global") or {}).get(field), src


# ---------------------------------------------------------------------------
# Step 1 — Detection (LIVE, TEST split)
# ---------------------------------------------------------------------------
def step_detection(det: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not isinstance(det, dict) or det.get("result") is None:
        reason = (det or {}).get("error") or "no LIVE detection provided by adapter"
        return _nc(1, reason)
    res, model, sample = det["result"], det.get("model") or {}, det.get("sample") or {}
    outputs = {
        "class_name": res.get("class_name"),
        "class_id": res.get("class_id"),
        "confidence": res.get("confidence"),
        "top3": res.get("top3"),
        "true_class_name": res.get("true_class_name"),
        "correct_label": res.get("correct_label"),
        "severity": res.get("severity"),
        "sev_color": res.get("sev_color"),
        "mitre_id": res.get("mitre_id"),
        "mitre_technique": res.get("mitre_technique"),
        "latency_ms": res.get("latency_ms"),
        "sample_index": sample.get("index"),
        "split": sample.get("split"),
        "model_label": model.get("display_label"),
        "checkpoint": model.get("checkpoint"),
        "checkpoint_sha256": model.get("sha256"),
        "errors": res.get("errors") or [],
    }
    checks = [_check("prediction vs ground truth (X_test label)",
                     res.get("true_class_name"), res.get("class_name"), res.get("correct"),
                     LIVE, note="informational: a WRONG prediction is a real result",
                     blocking=False)]
    sources = [f"{model.get('checkpoint')} (sha256 {str(model.get('sha256'))[:16]}…)",
               f"data/processed/X_test.pkl [index {sample.get('index')}]"]
    return _step(1, OK, (LIVE,), sources, outputs, checks,
                 notes=["IDS model and FL scenario are two distinct parts: the FL runtime "
                        "model (CNN_BiLSTM_Attention in the current Docker run, until FIX 3) "
                        "did not produce this detection."])


# ---------------------------------------------------------------------------
# Step 2 — XAI
# ---------------------------------------------------------------------------
def step_xai(det: Optional[Dict[str, Any]], xai: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    res = (det or {}).get("result")
    if res is None or res.get("attention_weights") is None:
        return _nc(2, "attention weights of the LIVE detection not available")
    xai = xai or {}
    att = np.asarray(res["attention_weights"], dtype=float).ravel()
    outputs: Dict[str, Any] = {
        "attention": {"weights": att.tolist(), "peak_t": int(att.argmax()),
                      "peak_weight": float(att.max()), "label": LIVE,
                      "source": "model.get_attention_weights (same weights as the prediction)"},
        "top5_shap": {"items": res.get("top5_shap") or [], "label": PRECOMPUTED,
                      "scope": res.get("top5_shap_scope")},
    }
    checks: List[Dict[str, Any]] = []
    notes = []

    # ECS = Spearman(SHAP, PFI): LIVE computation on PRECOMPUTED inputs
    shap, pfi, stored = xai.get("shap"), xai.get("pfi"), xai.get("ecs_stored")
    ecs: Dict[str, Any] = {"computation_label": LIVE, "inputs_label": PRECOMPUTED,
                           "inputs_source": xai.get("source"), "stored": stored,
                           "rho": None, "reason": None}
    if shap is None or pfi is None:
        ecs["reason"] = xai.get("missing_reason") or "SHAP or PFI array not provided"
        ecs["computation_label"] = NC
    else:
        ecs["rho"] = spearman_rho(shap, pfi)
        if ecs["rho"] is None:
            ecs["reason"] = "Spearman not computable (length/NaN/constant)"
            ecs["computation_label"] = NC
        elif stored is None:
            ecs["reason"] = "stored ecs_global absent: no comparison"
        else:
            same = abs(ecs["rho"] - float(stored)) <= ECS_TOL
            checks.append(_check("ECS recomputed (Spearman SHAP vs PFI) == stored ecs_global",
                                 float(stored), ecs["rho"], same, LIVE,
                                 note=None if same else "definition used by NB08a NON CONFIRMÉ"))
    outputs["ecs"] = ecs
    notes.append("ECS: LIVE computation on PRECOMPUTED inputs — SHAP/PFI themselves were "
                 "NOT recomputed (NB08a, federated MSCNN-BiLSTM-Attention model "
                 "models/05_final_fl_model.pth, same architecture as the main model).")

    pv = xai.get("p_value")
    outputs["p_value"] = (pv if isinstance(pv, dict) and pv.get("value") is not None
                          else {"value": None, "label": NC,
                                "source": (pv or {}).get("source") or "not provided"})
    outputs["top_k_claim"] = {"value": None, "label": NC,
                              "source": "former top-k SHAP/PFI overlap claim: value absent from loaded artifacts"}

    abc = xai.get("attention_by_class")
    if abc is not None:
        m = np.asarray(abc, dtype=float)
        if m.ndim == 2 and m.size:
            outputs["attention_by_class"] = {"peak_t_mean": int(m.mean(axis=0).argmax()),
                                             "shape": list(m.shape), "label": PRECOMPUTED}
    return _step(2, _status_from_checks(checks), (LIVE, PRECOMPUTED),
                 [outputs["attention"]["source"], xai.get("source") or "xai artifacts not provided"],
                 outputs, checks, notes)


# ---------------------------------------------------------------------------
# Step 3 — Cross-Evaluation (EMPIRICAL REPLAY)
# ---------------------------------------------------------------------------
def step_cross_eval(L: _Ledger, rounds) -> Dict[str, Any]:
    out, sources = {}, []
    for r in rounds:
        em, src = L.get(r, "evaluation_matrix")
        sources.append(src)
        if not isinstance(em, dict) or not em:
            return _nc(3, f"evaluation_matrix of round {r} not confirmed", sources)
        received: Dict[str, List[float]] = {}
        for ev, row in em.items():
            for cand, s in row.items():
                received.setdefault(cand, []).append(float(s))
        out[r] = {
            "matrix": em,
            "evaluators": sorted(em),
            "n_cells": sum(len(v) for v in em.values()),
            "received": {c: {"min": min(v), "max": max(v), "mean": float(np.mean(v)), "n": len(v)}
                         for c, v in sorted(received.items())},
        }
    notes = ["Metric: sklearn F1 macro of the peer model on the EVALUATOR's local validation "
             "set (docker/agent/evaluator.py).",
             "Not recomputable: peer state_dicts were exchanged through Redis and not persisted."]
    return _step(3, OK, (EMPIRICAL,), sources, {"rounds": out}, [], notes)


# ---------------------------------------------------------------------------
# Step 4 — Vote (EMPIRICAL REPLAY of the final ledgers)
# ---------------------------------------------------------------------------
def step_votes(L: _Ledger, rounds, protocol: Dict[str, Any]) -> Dict[str, Any]:
    params = protocol.get("params") or {}
    acc, e1 = _param(params, "accept_ratio")
    rej, e2 = _param(params, "reject_ratio")
    out, sources = {}, []
    for r in rounds:
        votes, src = L.get(r, "votes")
        em, _ = L.get(r, "evaluation_matrix")
        sources.append(src)
        if not isinstance(votes, dict) or not votes:
            return _nc(4, f"votes of round {r} not confirmed", sources)
        tally: Dict[str, Dict[str, int]] = {}
        for voter, vv in votes.items():
            for cand, dec in vv.items():
                t = tally.setdefault(cand, {"ACCEPT": 0, "REJECT": 0, "ABSTAIN": 0})
                t[dec if dec in t else "ABSTAIN"] += 1
        per_voter = {}
        for voter in sorted(votes):
            item = {"ledger_votes": votes[voter], "my_f1_interval": None, "my_f1_interval_computed": False,
                    "reason": None}
            if None in (acc, rej):
                item["reason"] = e1 or e2
            elif not isinstance(em, dict) or voter not in em:
                item["reason"] = "evaluation_matrix row absent"
            else:
                item["my_f1_interval"] = my_f1_interval(em[voter], votes[voter], acc, rej)
                item["my_f1_interval_computed"] = True
            per_voter[voter] = item
        out[r] = {"votes": votes, "tally": tally, "per_voter": per_voter}
    notes = [
        "Votes shown = ledger votes of the final Docker run (EMPIRICAL REPLAY).",
        "my_local_f1 of the final run: NON CONFIRMÉ (absent from every final-run artifact); "
        "no historical local_f1 export is used.",
        "my_f1 interval = secondary analysis (values of my_f1 that give the same votes), "
        "computed only from the ledger evaluation_matrix, the ledger votes and the accept/reject "
        "ratios provided in `protocol`; not a recomputation of the real vote.",
    ]
    return _step(4, OK, (EMPIRICAL,), sources, {"rounds": out}, [], notes)


# ---------------------------------------------------------------------------
# Step 5 — Consensus FL (LIVE recomputation with the real VoteContract)
# ---------------------------------------------------------------------------
def step_consensus(L: _Ledger, rounds, protocol: Dict[str, Any]) -> Dict[str, Any]:
    params = protocol.get("params") or {}
    acc, e1 = _param(params, "accept_ratio")
    rej, e2 = _param(params, "reject_ratio")
    maj, e3 = _param(params, "majority_offchain")
    VoteContract = protocol.get("VoteContract")
    if None in (acc, rej, maj) or VoteContract is None:
        return _nc(5, e1 or e2 or e3 or "VoteContract not provided by adapter")
    out, sources, checks = {}, [protocol.get("sources", {}).get("contracts", "contracts.py")], []
    for r in rounds:
        votes, s1 = L.get(r, "votes")
        led, s2 = L.get(r, "consensus")
        sources += [s1, s2]
        if not isinstance(votes, dict) or not isinstance(led, dict) or not led:
            return _nc(5, f"votes/consensus of round {r} not confirmed", sources)
        active = sorted(led)  # FL agents inferred from ledger consensus
        got = VoteContract(majority_threshold=maj, accept_ratio=acc,
                           reject_ratio=rej).compute_consensus(copy.deepcopy(votes), active)
        counts = {}
        for cand in active:
            c = {"ACCEPT": 0, "REJECT": 0, "ABSTAIN": 0}
            for voter, vv in votes.items():
                d = vv.get(cand, "ABSTAIN")
                c[d if d in c else "ABSTAIN"] += 1
            counts[cand] = c
        maj_on = (len(active) - 1) // 2 + 1
        onchain = {cand: ("ACCEPTED" if counts[cand]["ACCEPT"] >= maj_on else
                          "REJECTED" if counts[cand]["REJECT"] >= maj_on else "ABSTAIN")
                   for cand in active}
        out[r] = {"active_agents": active, "n_active": len(active), "counts": counts,
                  "recomputed": got, "ledger": led,
                  "majority_offchain": maj, "majority_onchain": maj_on,
                  "onchain_rule_result": onchain,
                  "rules_identical_in_run": onchain == dict(got),
                  "rejected": sorted(a for a, d in dict(got).items() if d == "REJECTED")}
        checks.append(_check(f"R{r}: VoteContract.compute_consensus == ledger consensus",
                             led, dict(got), dict(got) == led, LIVE))
    notes = [f"Off-chain majority = protocole_agents.majorite ({params.get('majority_offchain', {}).get('source')}).",
             "On-chain majority = (activeCount − 1) // 2 + 1 (FLTrustRegistry.sol source) — "
             "shown separately; 'identical in this run' is computed, not assumed.",
             "Active agents = FL agents inferred from ledger consensus."]
    return _step(5, _status_from_checks(checks), (LIVE, EMPIRICAL), sources,
                 {"rounds": out}, checks, notes)


# ---------------------------------------------------------------------------
# Step 6 — Trust / Exclusion (LIVE recomputation with the real TrustContract)
# ---------------------------------------------------------------------------
def step_trust_exclusion(L: _Ledger, rounds, protocol: Dict[str, Any]) -> Dict[str, Any]:
    params = protocol.get("params") or {}
    reward, e1 = _param(params, "reward")
    penalty, e2 = _param(params, "penalty")
    threshold, e3 = _param(params, "threshold")
    TrustContract = protocol.get("TrustContract")
    if None in (reward, penalty, threshold) or TrustContract is None:
        return _nc(6, e1 or e2 or e3 or "TrustContract not provided by adapter")
    out, sources, checks = {}, [protocol.get("sources", {}).get("contracts", "contracts.py")], []
    for r in rounds:
        cons, s1 = L.get(r, "consensus")
        led_trust, s2 = L.get(r, "trust_scores")
        led_excl, s3 = L.get(r, "excluded_agents")
        sources += [s1, s2, s3]
        if r - 1 >= 1:
            prev, sp = L.get(r - 1, "trust_scores")
            sources.append(sp)
        else:
            prev = None
        if not isinstance(cons, dict) or not isinstance(led_trust, dict) or not isinstance(prev, dict):
            return _nc(6, f"consensus/trust of round {r} or {r - 1} not confirmed", sources)
        tc = TrustContract(reward=reward, penalty=penalty, threshold=threshold)
        new = tc.update_scores(dict(prev), dict(cons))
        excl = tc.check_exclusion(new)
        rows = {}
        for a in sorted(set(prev) | set(new)):
            b, n = prev.get(a), new.get(a)
            rows[a] = {"before": b, "after": n,
                       "delta": (None if b is None or n is None else n - b),
                       "decision": cons.get(a, "not judged this round"),
                       "excluded": a in excl}
        out[r] = {"rows": rows, "recomputed_trust": new, "ledger_trust": led_trust,
                  "recomputed_excluded": list(excl),
                  "ledger_excluded": sorted(led_excl) if isinstance(led_excl, list) else None,
                  "newly_excluded": sorted(set(excl) - set(a for a in prev if prev[a] < threshold)),
                  "is_final_round": r == L.last_round}
        checks.append(_check(f"R{r}: TrustContract.update_scores == ledger trust_scores (tol {FLOAT_TOL})",
                             led_trust, new, _floats_equal(new, led_trust), LIVE))
        checks.append(_check(f"R{r}: TrustContract.check_exclusion == ledger excluded_agents",
                             out[r]["ledger_excluded"], sorted(excl),
                             None if out[r]["ledger_excluded"] is None else sorted(excl) == out[r]["ledger_excluded"],
                             LIVE))
    notes = ["Trust before = trust_scores of the previous ledger block (0–1 scale).",
             "Historical trust (R3/R4/R9) is NEVER compared with the CURRENT getTrust(); "
             "only the final state (last round) is compared on-chain, in step 8."]
    return _step(6, _status_from_checks(checks), (LIVE, EMPIRICAL), sources,
                 {"rounds": out}, checks, notes)


# ---------------------------------------------------------------------------
# Step 7 — Cryptographic Audit
# ---------------------------------------------------------------------------
def step_crypto_audit(L: _Ledger, rounds, protocol: Dict[str, Any], audit: Optional[Dict[str, Any]],
                      final_hash: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    merkle_fn = protocol.get("merkle_root_fn")
    if merkle_fn is None:
        return _nc(7, "canonical Merkle function not provided by adapter")
    a_rounds = (audit or {}).get("rounds") or {}
    out, checks = {}, []
    sources = [protocol.get("sources", {}).get("merkle", "canonical_consensus_merkle.py"),
               "docker/besu/deployments/final_10round_onchain_audit_20260918.json"]
    fh = final_hash or {}
    for r in rounds:
        votes, _ = L.get(r, "votes")
        cons, _ = L.get(r, "consensus")
        trust, _ = L.get(r, "trust_scores")
        mh, smh = L.get(r, "model_global_hash")
        if not all(isinstance(x, dict) for x in (votes, cons, trust)):
            return _nc(7, f"global fields of round {r} not confirmed", sources)
        root = merkle_fn(copy.deepcopy(votes), copy.deepcopy(cons), copy.deepcopy(trust))
        saved = (a_rounds.get(str(r)) or {}).get("canonical_merkle_root")
        checks.append(_check(f"R{r}: canonical Merkle root (LIVE) == saved audit",
                             _norm_hex(saved), _norm_hex(root),
                             None if saved is None else _norm_hex(saved) == _norm_hex(root),
                             LIVE_CRYPTO))
        item = {"canonical_root": _norm_hex(root), "saved_root": _norm_hex(saved),
                "ledger_model_hash": _norm_hex(mh), "model_hash_label": None,
                "model_hash_note": None, "rehash": None}
        if r == L.last_round:
            item["rehash"] = _norm_hex(fh.get("value"))
            item["model_hash_label"] = LIVE_CRYPTO if item["rehash"] else NC
            item["model_hash_note"] = (f"real re-hash model_state_hash({fh.get('source')})"
                                       if item["rehash"] else f"re-hash unavailable: {fh.get('error')}")
            checks.append(_check(f"R{r}: model_state_hash(final_global_model.pth) == ledger model_global_hash",
                                 item["ledger_model_hash"], item["rehash"],
                                 None if not item["rehash"] or not item["ledger_model_hash"]
                                 else item["rehash"] == item["ledger_model_hash"], LIVE_CRYPTO))
        else:
            item["model_hash_label"] = EMPIRICAL
            item["model_hash_note"] = R1_R9_HASH_NOTE
        saved_mh = (a_rounds.get(str(r)) or {}).get("global_model_hash")
        checks.append(_check(f"R{r}: ledger model_global_hash == saved audit global_model_hash",
                             _norm_hex(saved_mh), item["ledger_model_hash"],
                             None if saved_mh is None or item["ledger_model_hash"] is None
                             else _norm_hex(saved_mh) == item["ledger_model_hash"], SAVED))
        out[r] = item
    notes = ["Canonical root = VOTE txs (sorted voters) + CONSENSUS tx + TRUST_UPDATE tx, "
             "computed now with the project's own function.",
             f"R1–R9 model hashes: {R1_R9_HASH_NOTE} (no local cryptographic recomputation)."]
    labels = [LIVE_CRYPTO]  # Merkle recomputed now, always
    if any("saved audit" in c["name"] and c["ok"] is not None for c in checks):
        labels.append(SAVED)  # saved on-chain audit actually compared
    if any(r != L.last_round for r in rounds):
        labels.append(EMPIRICAL)  # R1–R9 model hash: ledger value only, weights unavailable
    return _step(7, _status_from_checks(checks), labels, sources, {"rounds": out}, checks, notes)


# ---------------------------------------------------------------------------
# Step 8 — Besu / FLTrustRegistry Verification
# ---------------------------------------------------------------------------
def snapshot_is_live(snapshot: Optional[Dict[str, Any]]) -> bool:
    return bool(isinstance(snapshot, dict) and snapshot.get("ok")
                and snapshot.get("status") == ONCHAIN_RO)


def compare_onchain(snapshot: Optional[Dict[str, Any]], live_value: Any, local_value: Any,
                    is_hash: bool = False) -> Dict[str, Any]:
    """Same semantics as besu_reader.compare_live (equivalence tested by check_etape4):
    ON-CHAIN VERIFIED only for a successful live snapshot AND explicit equality."""
    if not snapshot_is_live(snapshot):
        return {"label": NC, "reason": f"no live read ({(snapshot or {}).get('reason')})",
                "live": None, "local": local_value}
    if live_value is None or local_value is None:
        return {"label": NC, "reason": "value missing on one side",
                "live": live_value, "local": local_value}
    lv, lo = (_norm_hex(live_value), _norm_hex(local_value)) if is_hash else (live_value, local_value)
    return {"label": VERIFIED if lv == lo else MISMATCH,
            "reason": None if lv == lo else "live value differs from local value",
            "live": live_value, "local": local_value}


def _cmp_saved(saved_value: Any, local_value: Any, is_hash: bool = False) -> Dict[str, Any]:
    if saved_value is None or local_value is None:
        return {"label": NC, "reason": "value missing in saved audit or locally",
                "saved": saved_value, "local": local_value}
    sv, lo = (_norm_hex(saved_value), _norm_hex(local_value)) if is_hash else (saved_value, local_value)
    return {"label": SAVED if sv == lo else NC,
            "reason": None if sv == lo else "differs from saved on-chain audit",
            "saved": saved_value, "local": local_value}


def active_names(saved: Any) -> Optional[List[str]]:
    """Saved-audit active_agents -> sorted list of active agent names.
    Real format: {name: bool} (wasActiveInRound per agent); a plain list is also accepted.
    Unknown format -> None (NON CONFIRMÉ, never guessed)."""
    if isinstance(saved, dict):
        if not all(isinstance(v, bool) for v in saved.values()):
            return None
        return sorted(k for k, v in saved.items() if v)
    if isinstance(saved, list):
        return sorted(saved)
    return None


def _item(check_name: str, cmp: Dict[str, Any], note: Optional[str] = None) -> Dict[str, Any]:
    ok = {VERIFIED: True, SAVED: True, MISMATCH: False}.get(cmp["label"])
    if cmp["label"] == NC and cmp.get("reason") == "differs from saved on-chain audit":
        ok = False
    d = _check(check_name, cmp.get("local"), cmp.get("live", cmp.get("saved")), ok, cmp["label"], note)
    d["reason"] = cmp.get("reason")
    return d


def step_besu(L: _Ledger, rounds, protocol: Dict[str, Any], snapshot: Optional[Dict[str, Any]],
              audit: Optional[Dict[str, Any]], crypto_step: Dict[str, Any],
              final_hash: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    params = protocol.get("params") or {}
    scale, escale = _param(params, "trust_scale")
    live = snapshot_is_live(snapshot)
    audit = audit or {}
    names = {n: (v or {}).get("address") for n, v in (audit.get("agents_final") or {}).items()}
    snap_agents = {str(a.get("address", "")).lower(): a for a in ((snapshot or {}).get("agents") or [])}
    a_rounds = audit.get("rounds") or {}
    crypto_rounds = (crypto_step.get("outputs") or {}).get("rounds") or {}
    checks: List[Dict[str, Any]] = []
    per_round: Dict[int, List[Dict[str, Any]]] = {}

    if live:
        src = (f"FLTrustRegistry {snapshot.get('contract_address')} .call() @ block "
               f"{snapshot.get('block_number')} (chainId {snapshot.get('chain_id')}, besu_readonly_v1)")
        if audit.get("contract_address"):
            checks.append(_item("snapshot contract == saved audit contract",
                                compare_onchain(snapshot, snapshot.get("contract_address"),
                                                audit.get("contract_address"), is_hash=True)))
    else:
        src = "docker/besu/deployments/final_10round_onchain_audit_20260918.json (Besu not read now: " \
              f"{(snapshot or {}).get('reason') or 'no snapshot'})"
        if not audit:
            return _nc(8, "no live Besu snapshot and no saved on-chain audit", [src])

    for r in rounds:
        items = []
        cons, _ = L.get(r, "consensus")
        votes, _ = L.get(r, "votes")
        mh, _ = L.get(r, "model_global_hash")
        root = (crypto_rounds.get(r) or {}).get("canonical_root")
        n_act = len(cons) if isinstance(cons, dict) else None
        n_votes = sum(len(v) for v in votes.values()) if isinstance(votes, dict) else None
        n_exp = n_act * (n_act - 1) if n_act is not None else None
        mh_note = None if r == L.last_round else R1_R9_HASH_NOTE
        if live:
            sr = ((snapshot.get("rounds") or {}).get(str(r))) or {}
            items.append(_item(f"R{r} roundMerkleRoot == canonical root (LIVE)",
                               compare_onchain(snapshot, sr.get("roundMerkleRoot"), root, True)))
            items.append(_item(f"R{r} roundGlobalModelHash == ledger model_global_hash",
                               compare_onchain(snapshot, sr.get("roundGlobalModelHash"), mh, True), mh_note))
            if r == L.last_round:
                items.append(_item(f"R{r} roundGlobalModelHash == re-hash final_global_model.pth",
                                   compare_onchain(snapshot, sr.get("roundGlobalModelHash"),
                                                   (final_hash or {}).get("value"), True),
                                   "cryptographic: weights re-hashed locally now"))
            items.append(_item(f"R{r} roundActiveCount == agents in ledger consensus",
                               compare_onchain(snapshot, sr.get("roundActiveCount"), n_act)))
            items.append(_item(f"R{r} roundVoteCount == votes in ledger",
                               compare_onchain(snapshot, sr.get("roundVoteCount"), n_votes)))
            items.append(_item(f"R{r} roundExpectedVoteCount == n(n−1)",
                               compare_onchain(snapshot, sr.get("roundExpectedVoteCount"), n_exp)))
            for name, addr in sorted(names.items()):
                rec = snap_agents.get(str(addr).lower()) if addr else None
                lv = ((rec or {}).get("active_in_round") or {}).get(str(r))
                loc = (name in cons) if isinstance(cons, dict) else None
                items.append(_item(f"R{r} wasActiveInRound({name})", compare_onchain(snapshot, lv, loc)))
        else:
            ar = a_rounds.get(str(r)) or {}
            items.append(_item(f"R{r} saved canonical_merkle_root == canonical root (LIVE)",
                               _cmp_saved(ar.get("canonical_merkle_root"), root, True)))
            items.append(_item(f"R{r} saved global_model_hash == ledger model_global_hash",
                               _cmp_saved(ar.get("global_model_hash"), mh, True), mh_note))
            items.append(_item(f"R{r} saved active_count == agents in ledger consensus",
                               _cmp_saved(ar.get("active_count"), n_act)))
            items.append(_item(f"R{r} saved actual_votes == votes in ledger",
                               _cmp_saved(ar.get("actual_votes"), n_votes)))
            items.append(_item(f"R{r} saved expected_votes == n(n−1)",
                               _cmp_saved(ar.get("expected_votes"), n_exp)))
            saved_active = active_names(ar.get("active_agents"))
            if ar.get("active_agents") is not None and isinstance(cons, dict):
                items.append(_item(f"R{r} saved active_agents (wasActiveInRound == true) == ledger consensus agents",
                                   _cmp_saved(saved_active, sorted(cons))))
        per_round[r] = items
        checks += items

    # Final state: ONLY when the scenario contains the last ledger round
    final_items: List[Dict[str, Any]] = []
    if L.last_round in rounds:
        lt, _ = L.get(L.last_round, "trust_scores")
        le, _ = L.get(L.last_round, "excluded_agents")
        if scale is None:
            final_items.append(_check("final trust comparison", None, None, None, NC,
                                      note=escale, blocking=False))
        elif live and snapshot.get("current_round") != L.last_round:
            final_items.append(_check("final trust comparison", L.last_round,
                                      snapshot.get("current_round"), None, NOT_APPLICABLE,
                                      note="contract currentRound differs from the last ledger round",
                                      blocking=False))
        else:
            for name, addr in sorted(names.items()):
                t = (lt or {}).get(name) if isinstance(lt, dict) else None
                scaled = int(round(float(t) * scale)) if t is not None else None
                if live:
                    rec = snap_agents.get(str(addr).lower()) if addr else None
                    c1 = compare_onchain(snapshot, (rec or {}).get("trust"), scaled)
                    c2 = compare_onchain(snapshot, (rec or {}).get("excluded"),
                                         (name in le) if isinstance(le, list) else None)
                else:
                    af = (audit.get("agents_final") or {}).get(name) or {}
                    c1 = _cmp_saved(af.get("trust"), scaled)
                    c2 = _cmp_saved(af.get("excluded"), (name in le) if isinstance(le, list) else None)
                final_items.append(_item(
                    f"final state getTrust({name}) [0–{scale}] == round(ledger R{L.last_round} trust "
                    f"{t!r} [0–1] × {scale})", c1))
                final_items.append(_item(f"final state isExcluded({name}) == ledger excluded_agents", c2))
    else:
        final_items.append(_check("historical trust vs current getTrust()", None, None, None,
                                  NOT_APPLICABLE, blocking=False,
                                  note="historical trust is never compared with the CURRENT contract "
                                       "state (would create an artificial MISMATCH)"))
    checks += final_items

    labels = [ONCHAIN_RO] if live else [SAVED]
    got_labels = {c["label"] for c in checks}
    for lab in (VERIFIED, MISMATCH, NC):
        if lab in got_labels and lab not in labels:
            labels.append(lab)
    outputs = {"live": live, "source": src,
               "block_number": (snapshot or {}).get("block_number") if live else None,
               "current_round": (snapshot or {}).get("current_round") if live else audit.get("current_round"),
               "rounds": per_round, "final_state": final_items,
               "trust_scale": scale, "trust_scale_source": (params.get("trust_scale") or {}).get("source")}
    notes = ["getTrust() is the CURRENT contract state at the read block, not a per-round history.",
             "On-chain constants read from the repository source FLTrustRegistry.sol; "
             "live reading of TRUST_SCALE/REWARD/PENALTY/THRESHOLD = sub-lot 3c (not done)."]
    status = CHECK_FAILED if any(c["ok"] is False for c in checks) else OK
    return _step(8, status, labels, [src], outputs, checks, notes)


# ---------------------------------------------------------------------------
# Step 9 — SOC Report (PRECOMPUTED NB08b + LIVE template summary)
# ---------------------------------------------------------------------------
def select_report(comparisons: List[Dict[str, Any]], class_name: str) -> Optional[Dict[str, Any]]:
    """Expert NB08b report whose class matches EXACTLY the detected class. No fallback."""
    if not class_name:
        return None
    hits = [c for c in (comparisons or [])
            if str(c.get("audience", "")).lower() == "expert"
            and str(c.get("class_name", "")).upper() == str(class_name).upper()
            and c.get("response_ft")]
    return sorted(hits, key=lambda c: str(c.get("incident_id")))[0] if hits else None


def step_soc_report(det_step: Dict[str, Any], llm: Optional[Dict[str, Any]],
                    scenario_title: str, fl_steps: Dict[int, Dict[str, Any]]) -> Dict[str, Any]:
    d = det_step.get("outputs") or {}
    llm = llm or {}
    rep = select_report(llm.get("comparisons") or [], d.get("class_name"))
    report = ({"label": PRECOMPUTED, "incident_id": rep.get("incident_id"),
               "class_name": rep.get("class_name"), "group": rep.get("group"),
               "mitre_id": rep.get("mitre_id"), "text": rep.get("response_ft"),
               "source": "models/08b_colab_results_v2.json :: comparisons (audience=expert)"}
              if rep else
              {"label": NC, "text": None,
               "source": f"no expert NB08b report for class {d.get('class_name')!r} (no fallback)"})

    # LIVE template summary (no LLM): assembled from the results above
    lines = [f"[LIVE template — no LLM] {scenario_title}",
             f"Detection (LIVE, TEST): {d.get('class_name')} — confidence "
             f"{d.get('confidence'):.4f} — {d.get('correct_label')} — severity {d.get('severity')}"
             if d.get("confidence") is not None else "Detection: NON CONFIRMÉ"]
    s5 = fl_steps.get(5) or {}
    for r, o in ((s5.get("outputs") or {}).get("rounds") or {}).items():
        lines.append(f"R{r} consensus (LIVE recompute): rejected={o.get('rejected')} "
                     f"active={o.get('n_active')} majority={o.get('majority_offchain')}")
    s6 = fl_steps.get(6) or {}
    for r, o in ((s6.get("outputs") or {}).get("rounds") or {}).items():
        lines.append(f"R{r} exclusion (LIVE recompute): {o.get('recomputed_excluded')}")
    for n in (7, 8):
        s = fl_steps.get(n) or {}
        ok = sum(1 for c in s.get("checks", []) if c["ok"] is True)
        tot = sum(1 for c in s.get("checks", []) if c["ok"] is not None)
        lines.append(f"Step {n} {dict(STEPS)[n]}: {s.get('status')} — {ok}/{tot} decidable checks passed "
                     f"— labels {s.get('labels')}")
    outputs = {"report": report, "template_summary": "\n".join(lines),
               "template_label": LIVE, "gauges": llm.get("gauges") or {}}
    notes = ["Report text = PRECOMPUTED NB08b (TinyLlama QLoRA), shown in full, never truncated.",
             "Summary = LIVE template assembled from the pipeline results — NOT generated by an LLM.",
             "Outputs of the Docker LLM reporter service are never used."]
    return _step(9, OK if rep else NC, (PRECOMPUTED, LIVE) if rep else (NC, LIVE),
                 [report["source"]], outputs, [], notes,
                 reason=None if rep else report["source"])


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def run_scenario(inputs: Dict[str, Any], scenario: str) -> Dict[str, Any]:
    """Run the 9 steps for scenario 'A' | 'B' | 'C'. Pure: only uses `inputs`."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario!r}")
    sc = SCENARIOS[scenario]
    rounds = tuple(sc["rounds"])
    L = _Ledger(inputs.get("ledgers"))
    protocol = inputs.get("protocol") or {}
    steps: Dict[int, Dict[str, Any]] = {}

    def guard(num, fn, *args):
        for dep in DEPENDS.get(num, ()):
            if steps.get(dep, {}).get("status") in (NC, BLOCKED):
                return _step(num, BLOCKED, (NC,), [], reason=f"blocked: step {dep} not confirmed")
        try:
            return fn(*args)
        except Exception as e:  # visible, never silent
            return _nc(num, f"step error: {type(e).__name__}: {e}")

    fl_missing = None
    if not L.ok:
        fl_missing = "final ledgers not provided / not loaded"
    else:
        absent = [r for r in rounds if r not in L.rounds]
        if absent:
            fl_missing = f"rounds {absent} absent from ledgers"

    steps[1] = guard(1, step_detection, inputs.get("detection"))
    steps[2] = guard(2, step_xai, inputs.get("detection"), inputs.get("xai"))
    if fl_missing:
        steps[3] = _nc(3, fl_missing)
    else:
        steps[3] = guard(3, step_cross_eval, L, rounds)
    steps[4] = guard(4, step_votes, L, rounds, protocol)
    steps[5] = guard(5, step_consensus, L, rounds, protocol)
    steps[6] = guard(6, step_trust_exclusion, L, rounds, protocol)
    steps[7] = guard(7, step_crypto_audit, L, rounds, protocol, inputs.get("audit"),
                     inputs.get("final_model_hash"))
    steps[8] = guard(8, step_besu, L, rounds, protocol, inputs.get("snapshot"),
                     inputs.get("audit"), steps[7], inputs.get("final_model_hash"))
    steps[9] = guard(9, step_soc_report, steps[1], inputs.get("llm"), sc["title"], steps)

    return {"scenario": scenario, "title": sc["title"], "rounds": list(rounds),
            "last_ledger_round": L.last_round,
            "steps": [steps[n] for n, _ in STEPS]}
