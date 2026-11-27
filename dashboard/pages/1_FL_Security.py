"""
FL Security — final Docker FL/MAS run (R1–R10), Byzantine defence and blockchain audit.

Every value carries its provenance. No hard-coded agent, round, threshold, trust
schedule, phase or metric; no fallback value; no pre-written verification message.

Sources:
  - final run R1–R10: the 5 final ledgers (load_final_ledgers) — EMPIRICAL REPLAY
  - deterministic recomputations: the real protocol code of the run
    (contracts.py VoteContract/TrustContract, canonical Merkle) through utils/pipeline.py — LIVE
  - protocol parameters: src_fl/config_byzantin.json (protocole_agents; docker/.env is never opened)
    and FLTrustRegistry.sol via utils/protocol_adapter.py
  - on-chain: besu_reader snapshot (live) or the saved on-chain audit
  - NB07: saved CSV files — PRECOMPUTED
  - Besu performance: ONLY the global metrics of the Aggregator metrics export
Never read here: the older-run local blockchain export, the older vote/trust CSV exports,
the historical NB09 exports (votes, local F1, training times; earlier than the final run)
and the per-round fields of the Besu metrics export.
"""

import copy
import html
import os
import sys
from typing import Any, Dict

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

DASHBOARD_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if DASHBOARD_DIR not in sys.path:
    sys.path.insert(0, DASHBOARD_DIR)

from utils.data_loader import load_all_data, load_final_ledgers  # noqa: E402
from utils.besu_reader import read_onchain_snapshot, rpc_state, snapshot_label  # noqa: E402
from utils.blockchain_utils import _hash_payload, verify_chain  # noqa: E402
from utils.charts import _apply_dark_layout  # noqa: E402
from utils.provenance import PROVENANCE, badge, split_badge  # noqa: E402
from utils.style import apply_theme, render_sidebar  # noqa: E402
from utils import pipeline  # noqa: E402
from utils.protocol_adapter import build_protocol, final_model_hash_r10  # noqa: E402

st.set_page_config(page_title="FL Security · FL-IDS-IoT SOC", layout="wide",
                   page_icon="🔐", initial_sidebar_state="expanded")
apply_theme()
render_sidebar()
st.info("Cette page rejoue le run Docker v1 du 17-18/09/2026 (historique). Le système v2 (modèle de la démo, rapport hybride LLM v2, runs multi-agents FIX 3, chaîne v2) est sur la page « Système v2 ».")

LEDGER_FIELDS = ("consensus", "votes", "evaluation_matrix", "trust_scores",
                 "excluded_agents", "model_global_hash")
VOTE_CODE = {"ACCEPT": 1, "ABSTAIN": 0, "REJECT": -1}
GLOBAL_METRIC_KEYS = ("total_rounds", "total_transactions", "successful_transactions",
                      "failed_transactions", "success_rate", "total_gas_used",
                      "avg_tx_latency_ms", "total_latency_ms")
NB07_RESULTS_REL = "results/metrics/07_phase1_results.csv"
NB07_PIVOT_REL = "results/metrics/07_phase1_pivot.csv"
METRICS_REL = "docker/besu/deployments/final_10round_blockchain_pfe_metrics_20260918_000851.json"


def H(*lines: str) -> str:
    return "".join(line.strip() for line in lines)


def esc(v: Any) -> str:
    return html.escape(str(v))


def short(v: Any, n: int = 12) -> str:
    s = "—" if v is None else str(v)
    return s if len(s) <= n + 1 else s[:n] + "…"


def section(title: str, labels, note: str = "") -> None:
    b = " ".join(badge(lab) for lab in labels if lab in PROVENANCE)
    st.markdown(H(f"<div style='margin-top:18px;border-bottom:1px solid #1e3a5f;padding-bottom:4px;'>",
                  f"<span style='font-size:16px;font-weight:800;color:#f1f5f9;'>{esc(title)}</span> {b}",
                  f"<div style='font-size:11px;color:#94a3b8;'>{esc(note)}</div></div>" if note else "</div>"),
                unsafe_allow_html=True)


def not_confirmed(what: str, reason: Any) -> None:
    st.markdown(badge("NON CONFIRMÉ", str(reason)) + f" {esc(what)} — {esc(reason)}", unsafe_allow_html=True)


# ============================================================================
# VIEW MODEL — derived only from ledgers, protocol code, audit and snapshot
# ============================================================================
def build_view(ledgers, protocol, audit, snapshot, final_hash) -> Dict[str, Any]:
    L = pipeline._Ledger(ledgers)
    view: Dict[str, Any] = {"ok": L.ok, "reason": None}
    if not L.ok:
        view["reason"] = "final ledgers not loaded"
        return view
    rounds = tuple(sorted(L.rounds))
    g = {r: {f: L.get(r, f)[0] for f in LEDGER_FIELDS} for r in rounds}
    view["rounds"] = list(rounds)
    view["last_round"] = L.last_round

    overview = []
    for r in rounds:
        cons = g[r]["consensus"] if isinstance(g[r]["consensus"], dict) else None
        votes = g[r]["votes"] if isinstance(g[r]["votes"], dict) else None
        n = len(cons) if cons is not None else None
        overview.append({
            "round": r,
            "active": n,
            "active_agents": sorted(cons) if cons is not None else None,
            "votes_received": sum(len(v) for v in votes.values()) if votes is not None else None,
            "votes_expected": n * (n - 1) if n is not None else None,
            "rejected": sorted(a for a, d in cons.items() if d == "REJECTED") if cons is not None else None,
            "excluded": sorted(g[r]["excluded_agents"]) if isinstance(g[r]["excluded_agents"], list) else None,
            "model_hash": g[r]["model_global_hash"],
        })
    view["overview"] = overview

    # Trust: ledger values + LIVE recomputation with the run's TrustContract.
    agents = sorted({a for r in rounds if isinstance(g[r]["trust_scores"], dict) for a in g[r]["trust_scores"]})
    view["agents"] = agents
    view["trust_series"] = {a: [(g[r]["trust_scores"] or {}).get(a) for r in rounds] for a in agents}
    excl_round = {}
    for a in agents:
        hit = [r for r in rounds if isinstance(g[r]["excluded_agents"], list) and a in g[r]["excluded_agents"]]
        excl_round[a] = hit[0] if hit else None
    view["exclusion_round"] = excl_round

    # Genesis trust (previous state of the first round) read from the ledgers themselves
    genesis = []
    for a in ledgers.get("loaded_agents") or []:
        for blk in ledgers["agents"][a].get("chain") or []:
            if isinstance(blk, dict) and isinstance(blk.get("round_id"), int) and blk["round_id"] < 1:
                genesis.append(blk.get("trust_scores"))
    genesis_ok = bool(genesis) and all(x == genesis[0] for x in genesis) and isinstance(genesis[0], dict)
    first = rounds[0]
    params = protocol.get("params") or {}
    tc_cls = protocol.get("TrustContract")
    first_check = {"round": first, "ok": None, "reason": None}
    if not genesis_ok:
        first_check["reason"] = "genesis trust not identical/available in loaded ledgers"
    elif tc_cls is None or any((params.get(k) or {}).get("value") is None for k in ("reward", "penalty", "threshold")):
        first_check["reason"] = "TrustContract or parameters not available"
    else:
        tc = tc_cls(reward=params["reward"]["value"], penalty=params["penalty"]["value"],
                    threshold=params["threshold"]["value"])
        new = tc.update_scores(dict(genesis[0]), dict(g[first]["consensus"] or {}))
        excl = tc.check_exclusion(new)
        first_check["ok"] = (pipeline._floats_equal(new, g[first]["trust_scores"] or {}) and
                             sorted(excl) == sorted(g[first]["excluded_agents"] or []))
        first_check["recomputed"] = new
    view["first_round_trust_check"] = first_check

    view["step_consensus"] = pipeline.step_consensus(L, rounds, protocol)
    view["step_trust"] = pipeline.step_trust_exclusion(L, rounds[1:], protocol)
    view["step_crypto"] = pipeline.step_crypto_audit(L, rounds, protocol, audit, final_hash)
    view["step_besu"] = pipeline.step_besu(L, rounds, protocol, snapshot, audit,
                                           view["step_crypto"], final_hash)

    # Peer evaluation / votes per round (ledger), F1 received from peers
    view["matrices"] = {r: {"evaluation_matrix": g[r]["evaluation_matrix"], "votes": g[r]["votes"],
                            "active_agents": overview[i]["active_agents"]} for i, r in enumerate(rounds)}
    received = {}
    for a in agents:
        vals = []
        for r in rounds:
            em = g[r]["evaluation_matrix"] if isinstance(g[r]["evaluation_matrix"], dict) else {}
            got = [float(row[a]) for ev, row in em.items() if ev != a and isinstance(row, dict) and a in row]
            vals.append(float(np.mean(got)) if got else None)
        received[a] = vals
    view["received_f1"] = received
    with_reject = [o["round"] for o in overview if o["rejected"]]
    view["default_round"] = with_reject[0] if with_reject else rounds[0]
    return view


def nb07_view(data) -> Dict[str, Any]:
    df, pv = data.get("byz_phase1"), data.get("byz_pivot")
    out = {"table": None, "pivot": None, "reason": None, "pivot_check": None, "split": None}
    need = {"Attack", "Defense", "Val_F1_final"}
    if df is None or not need <= set(df.columns):
        out["reason"] = f"{NB07_RESULTS_REL}: columns {sorted(need)} not available"
        return out
    if df.duplicated(["Attack", "Defense"]).any():
        out["reason"] = f"{NB07_RESULTS_REL}: several rows per (Attack, Defense) — no aggregation invented"
        return out
    out["table"] = df
    out["pivot"] = df.pivot(index="Attack", columns="Defense", values="Val_F1_final")
    out["split"] = "VAL" if {"Val_F1_final", "Val_Acc_final"} & set(df.columns) else None
    if pv is not None and "Attack" in pv.columns:
        diffs, n = [], 0
        for _, row in pv.iterrows():
            for d in [c for c in pv.columns if c != "Attack"]:
                n += 1
                ref = out["pivot"].loc[row["Attack"], d] if (row["Attack"] in out["pivot"].index and
                                                              d in out["pivot"].columns) else None
                if ref is None or pd.isna(ref) or abs(float(ref) - float(row[d])) > 1e-12:
                    diffs.append(f"{row['Attack']}/{d}")
        out["pivot_check"] = {"cells": n, "diffs": diffs}
    return out


# ============================================================================
# DATA
# ============================================================================
data = load_all_data()
ledgers = load_final_ledgers()
protocol = build_protocol()
audit = data.get("besu_audit")
snapshot = read_onchain_snapshot()
final_hash = final_model_hash_r10()
view = build_view(ledgers, {k: protocol[k] for k in ("VoteContract", "TrustContract", "merkle_root_fn",
                                                     "params", "sources")},
                  audit, snapshot, final_hash)
st.session_state["fls_view"] = view

st.markdown(H("<div style='font-size:24px;font-weight:800;color:#00d4ff;'>FL Security — final Docker run</div>",
              "<div style='font-size:12px;color:#94a3b8;'>Federated learning under Byzantine attack, "
              "trust-based exclusion and blockchain audit · every value carries its provenance</div>"),
            unsafe_allow_html=True)
st.markdown(H(f"<div>{badge(snapshot_label(snapshot), snapshot.get('reason'))} "
              f"<span style='color:#94a3b8;font-size:12px;'>Besu RPC {esc(rpc_state(snapshot))}"
              f"{' · block ' + esc(snapshot.get('block_number')) if snapshot.get('ok') else ''}</span></div>"),
            unsafe_allow_html=True)

if not view.get("ok"):
    not_confirmed("Final FL run", view.get("reason"))
    st.stop()

rounds = view["rounds"]
params = protocol["params"]

# ---------------------------------------------------------------------------
# 1. Runtime overview
# ---------------------------------------------------------------------------
section("1 · FL runtime overview", ["EMPIRICAL REPLAY", "LIVE"],
        "Ledger values of the final run; consensus recomputed now with the run's VoteContract.")
cons_checks = {int(c["name"].split(":")[0][1:]): c["ok"] for c in view["step_consensus"]["checks"]}
st.dataframe(pd.DataFrame([{
    "round": o["round"], "active agents": o["active"], "votes received / expected":
        f"{o['votes_received']} / {o['votes_expected']}", "rejected": ", ".join(o["rejected"] or []) or "—",
    "excluded (cumulative)": ", ".join(o["excluded"] or []) or "—",
    "consensus recomputed == ledger": {True: "PASS", False: "FAIL", None: "n/a"}[cons_checks.get(o["round"])],
    "active agent list": ", ".join(o["active_agents"] or [])} for o in view["overview"]]),
    use_container_width=True, hide_index=True)
st.caption(f"Status of the LIVE consensus recomputation: {view['step_consensus']['status']} · "
           f"off-chain majority = {params.get('majority_offchain', {}).get('value')} "
           f"({params.get('majority_offchain', {}).get('source')})")

# ---------------------------------------------------------------------------
# 2. Trust & Byzantine evolution
# ---------------------------------------------------------------------------
section("2 · Trust & Byzantine evolution", ["EMPIRICAL REPLAY", "LIVE"],
        "Trust on the 0–1 off-chain scale. Exclusion round derived from ledger excluded_agents.")
thr = params.get("threshold") or {}
fig = go.Figure()
for a in view["agents"]:
    fig.add_trace(go.Scatter(x=[f"R{r}" for r in rounds], y=view["trust_series"][a], mode="lines+markers",
                             name=a, connectgaps=False))
if thr.get("value") is not None:
    fig.add_hline(y=thr["value"], line_dash="dot", line_color="#ef4444",
                  annotation_text=f"exclusion threshold {thr['value']} ({thr.get('source')})",
                  annotation_font_color="#94a3b8")
for a, r in view["exclusion_round"].items():
    if r is not None:
        fig.add_annotation(x=f"R{r}", y=view["trust_series"][a][rounds.index(r)], text=f"{a} excluded",
                           showarrow=True, arrowcolor="#ef4444", font=dict(color="#ef4444", size=11))
_apply_dark_layout(fig, height=360, yaxis=dict(title=dict(text="trust [0–1]")),
                   title=dict(text="Ledger trust per agent (EMPIRICAL REPLAY)", font=dict(size=12, color="#94a3b8")))
st.plotly_chart(fig, use_container_width=True)
if thr.get("value") is None:
    not_confirmed("Exclusion threshold", thr.get("source"))
st_t, fc = view["step_trust"], view["first_round_trust_check"]
n_ok = sum(1 for c in st_t["checks"] if c["ok"] is True)
st.caption(f"LIVE recomputation with TrustContract: R{rounds[1]}–R{rounds[-1]} {n_ok}/{len(st_t['checks'])} checks "
           f"passed (status {st_t['status']}); R{fc['round']} from the genesis block: "
           f"{ {True: 'PASS', False: 'FAIL', None: 'n/a'}[fc['ok']] } {fc.get('reason') or ''}")
st.caption("Historical trust is never compared with the current getTrust(); the final state is compared in section 7.")

# ---------------------------------------------------------------------------
# 3. Peer evaluation & vote matrix
# ---------------------------------------------------------------------------
section("3 · Peer evaluation & vote matrix", ["EMPIRICAL REPLAY"],
        "evaluation_matrix = sklearn F1 macro of each peer model on the evaluator's local validation set.")
sel = st.select_slider("Round", options=rounds, value=view["default_round"], key="fls_round",
                       format_func=lambda r: f"R{r}")
m = view["matrices"][sel]
cL, cR = st.columns(2)
with cL:
    em = m["evaluation_matrix"]
    if isinstance(em, dict) and em:
        ev = sorted(em)
        cands = sorted({c for row in em.values() for c in row})
        z = [[em[e].get(c) for c in cands] for e in ev]
        fig = go.Figure(go.Heatmap(z=z, x=cands, y=ev, zmin=0, zmax=1, colorscale="Viridis",
                                   text=[["" if v is None else f"{v:.3f}" for v in row] for row in z],
                                   texttemplate="%{text}"))
        _apply_dark_layout(fig, height=320, title=dict(text=f"R{sel} evaluation_matrix (evaluator → model)",
                                                       font=dict(size=12, color="#94a3b8")))
        st.plotly_chart(fig, use_container_width=True)
    else:
        not_confirmed(f"R{sel} evaluation_matrix", "not confirmed by the ledgers")
with cR:
    vt = m["votes"]
    if isinstance(vt, dict) and vt:
        voters = sorted(vt)
        cands = sorted({c for row in vt.values() for c in row})
        z = [[VOTE_CODE.get(vt[v].get(c)) if c in vt[v] else None for c in cands] for v in voters]
        txt = [[vt[v].get(c, "") for c in cands] for v in voters]
        fig = go.Figure(go.Heatmap(z=z, x=cands, y=voters, zmin=-1, zmax=1, showscale=False,
                                   colorscale=[[0, "#ef4444"], [0.5, "#64748b"], [1, "#10b981"]],
                                   text=txt, texttemplate="%{text}"))
        _apply_dark_layout(fig, height=320, title=dict(text=f"R{sel} ledger votes (voter → candidate) · "
                                                            f"{len(voters)} voters",
                                                       font=dict(size=12, color="#94a3b8")))
        st.plotly_chart(fig, use_container_width=True)
    else:
        not_confirmed(f"R{sel} votes", "not confirmed by the ledgers")
st.caption(f"Active agents in R{sel} (ledger consensus): {', '.join(m['active_agents'] or [])} · "
           "empty cell = no vote (an agent does not vote for itself)")

# ---------------------------------------------------------------------------
# 4. FL performance
# ---------------------------------------------------------------------------
section("4 · FL performance", ["EMPIRICAL REPLAY"],
        "Mean F1 macro RECEIVED by each agent's model from its peers (final run ledgers).")
fig = go.Figure()
for a in view["agents"]:
    fig.add_trace(go.Scatter(x=[f"R{r}" for r in rounds], y=view["received_f1"][a], mode="lines+markers",
                             name=a, connectgaps=False))
_apply_dark_layout(fig, height=320, yaxis=dict(title=dict(text="mean received F1 macro")),
                   title=dict(text="Peer-evaluated F1 of each local model (EMPIRICAL REPLAY)",
                              font=dict(size=12, color="#94a3b8")))
st.plotly_chart(fig, use_container_width=True)

# ---------------------------------------------------------------------------
# 5. NB07 benchmark
# ---------------------------------------------------------------------------
nb = nb07_view(data)
section("5 · NB07 Byzantine defence benchmark", ["PRECOMPUTED"],
        f"{NB07_RESULTS_REL} (Phase 1). Figures only — no ranking or conclusion is computed here.")
if nb["table"] is None:
    not_confirmed("NB07 benchmark", nb["reason"])
else:
    if nb["split"]:
        st.markdown(split_badge(nb["split"]) + " split declared by the column names Val_F1_final / Val_Acc_final",
                    unsafe_allow_html=True)
    pv = nb["pivot"]
    fig = go.Figure()
    for d in pv.columns:
        fig.add_trace(go.Bar(x=list(pv.index), y=[None if pd.isna(v) else float(v) for v in pv[d]], name=str(d)))
    _apply_dark_layout(fig, height=340, barmode="group", yaxis=dict(title=dict(text="Val_F1_final")),
                       title=dict(text="Validation F1 per attack and defence (PRECOMPUTED)",
                                  font=dict(size=12, color="#94a3b8")))
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(nb["table"], use_container_width=True, hide_index=True)
    pc = nb["pivot_check"]
    if pc is not None:
        st.caption(f"{NB07_PIVOT_REL} vs {NB07_RESULTS_REL}: {pc['cells'] - len(pc['diffs'])}/{pc['cells']} "
                   f"cells identical{'' if not pc['diffs'] else ' — differences: ' + ', '.join(pc['diffs'])}")

# ---------------------------------------------------------------------------
# 6. Local ledger cryptographic integrity
# ---------------------------------------------------------------------------
section("6 · Local ledger cryptographic integrity", ["LIVE CRYPTOGRAPHIC AUDIT"],
        "Block hashes and previous_hash links recomputed now (blockchain_utils.verify_chain) on a FINAL ledger. "
        "This is the agents' local ledger, not the Besu blockchain.")
loaded = ledgers.get("loaded_agents") or []
if not loaded:
    not_confirmed("Final ledgers", "no ledger loaded")
else:
    agent = st.selectbox("Final ledger", loaded, key="fls_ledger_agent")
    chain = ledgers["agents"][agent]["chain"]
    res = verify_chain(chain)
    n_valid = sum(1 for x in res if x["valid"])
    st.session_state["fls_integrity"] = {"agent": agent, "valid": n_valid, "total": len(res)}
    color = "#10b981" if res and n_valid == len(res) else "#ef4444"
    st.markdown(H(f"<div style='color:{color};font-weight:800;'>{n_valid}/{len(res)} blocks valid "
                  f"(hash recomputed and previous_hash linked) — {esc(ledgers['agents'][agent]['path'])}</div>"),
                unsafe_allow_html=True)
    issues = [i for i in ledgers.get("integrity_issues") or [] if i["agent"] == agent]
    if issues:
        st.dataframe(pd.DataFrame(issues), use_container_width=True, hide_index=True)
    st.dataframe(pd.DataFrame([{"block": x["index"], "round_id": chain[i].get("round_id"),
                                "hash valid": x["hash_valid"], "previous_hash linked": x["previous_hash_valid"],
                                "stored hash": short(x["stored_hash"], 16),
                                "recomputed hash": short(x["computed_hash"], 16)} for i, x in enumerate(res)]),
                 use_container_width=True, hide_index=True)

    st.markdown("**Tamper test — on an in-memory copy only (no file is modified)**")
    t1, t2, t3 = st.columns(3)
    with t1:
        blk_idx = st.selectbox("Block", list(range(1, len(chain))), key="fls_tamper_block")
    ts_keys = sorted((chain[blk_idx].get("trust_scores") or {}).keys())
    with t2:
        field = st.selectbox("trust_scores entry to alter", ts_keys, key="fls_tamper_field") if ts_keys else None
    with t3:
        rehash = st.radio("Attacker behaviour", ["alter only", "alter and recompute this block's hash"],
                          key="fls_tamper_mode")
    if st.button("RUN TAMPER TEST (memory copy)", key="fls_tamper_run"):
        if field is None:
            not_confirmed("Tamper test", "selected block has no trust_scores entry")
        else:
            forged = copy.deepcopy(chain)
            old = forged[blk_idx]["trust_scores"][field]
            forged[blk_idx]["trust_scores"][field] = float(old) + 1.0  # obvious, visible alteration
            if rehash != "alter only":
                forged[blk_idx]["hash"] = _hash_payload(forged[blk_idx])
            after = verify_chain(forged)
            broken = [{"block": x["index"], "hash valid": x["hash_valid"],
                       "previous_hash linked": x["previous_hash_valid"]} for x in after if not x["valid"]]
            original_still = sum(1 for x in verify_chain(chain) if x["valid"])
            st.session_state["fls_tamper"] = {"block": blk_idx, "field": field, "mode": rehash,
                                              "broken": broken, "original_valid_after": original_still,
                                              "original_total": len(chain)}
            color = "#ef4444" if broken else "#f59e0b"
            st.markdown(H(f"<div style='color:{color};font-weight:800;'>Result computed now: "
                          f"{len(broken)} invalid block(s) in the forged copy "
                          f"{[b['block'] for b in broken]} — original ledger still "
                          f"{original_still}/{len(chain)} valid</div>"), unsafe_allow_html=True)
            if broken:
                st.dataframe(pd.DataFrame(broken), use_container_width=True, hide_index=True)
            st.caption(f"Altered: block {blk_idx} trust_scores['{field}'] {old} → {old + 1.0} (memory copy).")

# ---------------------------------------------------------------------------
# 7. Besu / FLTrustRegistry audit
# ---------------------------------------------------------------------------
s8, s7 = view["step_besu"], view["step_crypto"]
section("7 · Besu / FLTrustRegistry audit R1–R10", s8["labels"], s8["outputs"].get("source", ""))
if s8["status"] in (pipeline.NC, pipeline.BLOCKED):
    not_confirmed("Besu audit", s8.get("reason"))
else:
    o = s8["outputs"]
    dec = [c for c in s8["checks"] if c["ok"] is not None]
    st.markdown(f"**{sum(1 for c in dec if c['ok'])}/{len(dec)} decidable checks passed** · status {s8['status']}")
    rows = []
    for r, items in o["rounds"].items():
        rows += [{"round": r, "check": c["name"], "local": short(c["expected"], 18),
                  "chain / saved audit": short(c["got"], 18), "label": c["label"],
                  "note": c.get("note") or c.get("reason") or ""} for c in items]
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True, height=360)
    st.markdown(f"**Final state** — ledger trust **[0–1]**, contract trust **[0–{esc(o['trust_scale'])}]** "
                f"({esc(o['trust_scale_source'])})")
    st.dataframe(pd.DataFrame([{"check": c["name"], "local": short(c["expected"], 18),
                                "chain / saved audit": short(c["got"], 18), "label": c["label"],
                                "note": c.get("note") or c.get("reason") or ""} for c in o["final_state"]]),
                 use_container_width=True, hide_index=True)
    c7 = [c for c in s7["checks"] if c["ok"] is not None]
    st.caption(f"Cryptographic audit (canonical Merkle recomputed now, model hashes): "
               f"{sum(1 for c in c7 if c['ok'])}/{len(c7)} checks passed · labels {', '.join(s7['labels'])}")

# ---------------------------------------------------------------------------
# 8. Besu performance metrics (global only)
# ---------------------------------------------------------------------------
section("8 · Besu performance metrics", ["PRECOMPUTED"],
        f"{METRICS_REL} — global metrics only; per-round fields of this export are not used.")
gm = (data.get("besu_metrics") or {}).get("global_metrics")
if not isinstance(gm, dict):
    not_confirmed("Besu global metrics", f"{METRICS_REL}: global_metrics absent")
else:
    cols = st.columns(4)
    for i, k in enumerate(GLOBAL_METRIC_KEYS):
        with cols[i % 4]:
            st.metric(k, "NON CONFIRMÉ" if gm.get(k) is None else f"{gm[k]:,}")
    tot, ok_n, ko = gm.get("total_transactions"), gm.get("successful_transactions"), gm.get("failed_transactions")
    if None not in (tot, ok_n, ko):
        outcome = "toutes réussies" if ok_n == tot and ko == 0 else f"{ok_n} réussies, {ko} échouées"
        st.markdown(f"Le module de métriques de l'Aggregator a suivi {tot} transactions lifecycle, {outcome}.")
    st.caption("These are the transactions tracked by the Aggregator metrics module, not the total number of "
               "transactions stored on the chain.")
