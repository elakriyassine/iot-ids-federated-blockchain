"""
Command Center — FL-IDS-IoT SOC Dashboard (entry page).

Executive overview in which EVERY value carries its provenance and split.
No fallback value, no hard-coded metric, agent, round, trust, phase or validator count.

Sources:
  - IDS model: load_ids_model() — exact row of the LIVE model in 04_all_results.csv, 04_multiseed.csv
  - NB03 / NB04 / NB05 / NB06 / NB07: saved CSV files (PRECOMPUTED), explicit split per value
  - ECS / MITRE / NIST: NB08a / NB08b artifacts (PRECOMPUTED)
  - final FL run: the 5 final ledgers (EMPIRICAL REPLAY) + real protocol code through utils/pipeline.py
  - on-chain: besu_reader snapshot (live) or the saved on-chain audit
  - devices / Byzantine role / validators: docker compose CONFIGURATION files (not measurements)
Selection rule for the NB03→NB05 progression: rank 1 on VALIDATION; VAL and TEST come from the SAME row.
NB06: every configuration shown, none chosen. NB07: min–max range, no "best" defence.
"""

import html
import os
import re
import sys
from typing import Any, Dict, List, Optional

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

DASHBOARD_DIR = os.path.dirname(os.path.abspath(__file__))
if DASHBOARD_DIR not in sys.path:
    sys.path.insert(0, DASHBOARD_DIR)

from utils.data_loader import BASE_DIR, load_all_data, load_final_ledgers  # noqa: E402
from utils.model_loader import load_ids_model  # noqa: E402
from utils.besu_reader import read_onchain_snapshot, rpc_state, snapshot_label  # noqa: E402
from utils.blockchain_utils import verify_chain  # noqa: E402
from utils.charts import _apply_dark_layout  # noqa: E402
from utils.provenance import PROVENANCE, badge, split_badge  # noqa: E402
from utils.style import apply_theme, render_sidebar  # noqa: E402
from utils import pipeline  # noqa: E402
from utils.protocol_adapter import build_protocol, file_meta, final_model_hash_r10  # noqa: E402

st.set_page_config(page_title="Command Center · FL-IDS-IoT SOC", layout="wide",
                   page_icon="🛡️", initial_sidebar_state="expanded")
apply_theme()
render_sidebar()
st.info("Cette page rejoue le run Docker v1 du 17-18/09/2026 (historique). Le système v2 (modèle de la démo, rapport hybride LLM v2, runs multi-agents FIX 3, chaîne v2) est sur la page « Système v2 ».")

COMPOSE_REL = "docker/docker-compose.yml"
BESU_COMPOSE_REL = "docker/besu/docker-compose-besu.yml"
NB03_REL = "results/metrics/03_baselines_ml.csv"
NB04_REL = "results/metrics/04_all_results.csv"
NB05_REL = "results/metrics/05_final_comparison.csv"
NB06_REL = "results/metrics/06_test_final_descriptive.csv"
NB07_REL = "results/metrics/07_phase1_results.csv"
XAI_REL = "models/08a_explainability_artifacts.pkl"
LLM_REL = "models/08b_colab_results_v2.json"
METRICS_REL = "docker/besu/deployments/final_10round_blockchain_pfe_metrics_20260918_000851.json"
GLOBAL_METRIC_KEYS = ("total_transactions", "successful_transactions", "failed_transactions",
                      "success_rate", "total_gas_used", "avg_tx_latency_ms")


def H(*lines: str) -> str:
    return "".join(line.strip() for line in lines)


def esc(v: Any) -> str:
    return html.escape(str(v))


def nc(reason: str) -> Dict[str, Any]:
    return {"value": None, "label": "NON CONFIRMÉ", "split": None, "source": reason}


def fmt(v: Any, digits: int = 4) -> str:
    if v is None:
        return "NON CONFIRMÉ"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return str(v)


# ============================================================================
# I/O helpers (configuration files — read only)
# ============================================================================
def _read_text(rel: str) -> Optional[str]:
    try:
        with open(os.path.join(BASE_DIR, rel.replace("/", os.sep)), "r", encoding="utf-8-sig") as f:
            return f.read()
    except OSError:
        return None


def parse_compose_agents(text: Optional[str]) -> Dict[str, Dict[str, Any]]:
    """Per service block of docker-compose.yml: AGENT_ID, DEVICE_TYPE, IS_BYZANTINE, BYZANTINE_TYPE."""
    out: Dict[str, Dict[str, Any]] = {}
    if not text:
        return out
    blocks = re.split(r"(?m)^  (?=[A-Za-z0-9_.-]+:\s*$)", text)
    for b in blocks:
        m = re.search(r"(?m)^\s+AGENT_ID:\s*\"?([^\s\"]+)\"?\s*$", b)
        if not m:
            continue

        def val(key):
            k = re.search(rf"(?m)^\s+{key}:\s*\"?([^\s\"]+)\"?\s*$", b)
            return k.group(1) if k else None

        byz = val("IS_BYZANTINE")
        out[m.group(1)] = {"device": val("DEVICE_TYPE"),
                           "byzantine": None if byz is None else byz.lower() == "true",
                           "byzantine_type": val("BYZANTINE_TYPE")}
    return out


def count_validators(text: Optional[str]) -> Optional[int]:
    if not text:
        return None
    n = len(re.findall(r"(?m)^\s+container_name:\s*besu-validator-\d+\s*$", text))
    return n or None


# ============================================================================
# VIEW MODEL
# ============================================================================
def rank1_row(df: Optional[pd.DataFrame], rel: str, rank_col: Optional[str]) -> Dict[str, Any]:
    """Rank 1 on validation. rank_col given -> row where rank_col == 1; else argmax Val_F1_macro.
    VAL and TEST are read from the SAME row. Ambiguity -> NON CONFIRMÉ."""
    need = {"Val_F1_macro", "Test_F1_macro"}
    if df is None or not need <= set(df.columns):
        return {"ok": False, "reason": f"{rel}: columns {sorted(need)} not available"}
    if rank_col:
        if rank_col not in df.columns:
            return {"ok": False, "reason": f"{rel}: column {rank_col} absent"}
        rows = df.index[df[rank_col] == 1].tolist()
        rule = f"{rank_col} == 1"
    else:
        mx = df["Val_F1_macro"].max()
        rows = df.index[df["Val_F1_macro"] == mx].tolist()
        rule = "argmax Val_F1_macro"
    if len(rows) != 1:
        return {"ok": False, "reason": f"{rel}: {len(rows)} rows match '{rule}', expected exactly 1"}
    i = rows[0]
    ident = {c: df.at[i, c] for c in ("Modele", "Scenario", "Config") if c in df.columns}
    return {"ok": True, "row_index": int(i), "rule": rule, "source": rel, "ident": ident,
            "val": float(df.at[i, "Val_F1_macro"]), "test": float(df.at[i, "Test_F1_macro"]),
            "test_descriptive_only": bool(df.at[i, "Test_Descriptive_Only"])
            if "Test_Descriptive_Only" in df.columns else None}


def build_view(data, ledgers, ids, protocol, snapshot, final_hash) -> Dict[str, Any]:
    v: Dict[str, Any] = {}

    # --- IDS model (LIVE detection model of the dashboard)
    cc = ids.get("csv_checks") or {}
    sel = ids.get("selection") or {}
    v["ids"] = {
        "ok": bool(ids.get("ok")),
        "label": ids.get("display_label"),
        "error": ids.get("error"),
        "test_f1": cc.get("test_f1_macro"),
        "val_f1": cc.get("val_f1_macro"),
        "val_f1_multiseed_mean": sel.get("val_f1_macro_mean"),
        "val_f1_multiseed_std": sel.get("val_f1_macro_std"),
        "rank": sel.get("rank"),
    }
    dl = data.get("dl_all")
    acc = None
    if dl is not None and {"Modele", "Test_Accuracy"} <= set(dl.columns) and ids.get("model_name"):
        rows = dl[dl["Modele"] == ids["model_name"]]
        acc = float(rows.iloc[0]["Test_Accuracy"]) if len(rows) == 1 else None
    v["ids"]["test_accuracy"] = acc

    # --- Explainability / LLM (PRECOMPUTED)
    xa = data.get("xai_artifacts") or {}
    llm = data.get("llm_results") or {}
    v["ecs"] = ({"value": float(xa["ecs_global"]), "label": "PRECOMPUTED", "split": None,
                 "source": f"{XAI_REL} :: ecs_global"} if xa.get("ecs_global") is not None
                else nc(f"{XAI_REL} :: ecs_global absent"))

    def llm_metric(k1, k2):
        node = llm.get(k1)
        if isinstance(node, dict) and node.get(k2) is not None:
            return {"value": float(node[k2]), "label": "PRECOMPUTED", "split": "TEST",
                    "source": f"{LLM_REL} :: {k1} → {k2}"}
        return nc(f"{LLM_REL} :: {k1} → {k2} absent")

    v["mitre"] = llm_metric("mitre_awareness", "ft_pct")
    v["nist"] = llm_metric("nist_compliance", "ft_mean")

    # --- Progression NB03 → NB05 (rank 1 on validation, same row for VAL and TEST)
    v["progression"] = {
        "NB03 ML": rank1_row(data.get("ml_baselines"), NB03_REL, "Rang_Validation"),
        "NB04 DL": rank1_row(data.get("dl_all"), NB04_REL, "Rang_Validation"),
        "NB05 FL": rank1_row(data.get("fl_comparison"), NB05_REL, None),
    }

    # --- NB06: every configuration of the file (raw file, nothing chosen)
    raw06 = None
    try:
        raw06 = pd.read_csv(os.path.join(BASE_DIR, NB06_REL.replace("/", os.sep)))
    except Exception as e:  # visible, never silent
        v["nb06_error"] = f"{type(e).__name__}: {e}"
    loaded06 = data.get("dp_summary")
    if raw06 is not None and {"Configuration", "Test_F1_macro"} <= set(raw06.columns):
        kept = set(loaded06["Configuration"]) if loaded06 is not None and "Configuration" in loaded06.columns else set()
        v["nb06"] = [{"configuration": r["Configuration"], "test_f1_macro": float(r["Test_F1_macro"]),
                      "test_accuracy": float(r["Test_Accuracy"]) if "Test_Accuracy" in raw06.columns else None,
                      "kept_by_data_loader": r["Configuration"] in kept} for _, r in raw06.iterrows()]
    else:
        v["nb06"] = None

    # --- NB07: min–max range, no best defence
    b = data.get("byz_phase1")
    if b is not None and {"N_Attackers", "Val_F1_final", "Attack", "Defense"} <= set(b.columns):
        att, clean = b[b["N_Attackers"] > 0], b[b["N_Attackers"] == 0]
        v["nb07"] = {
            "attack_min": float(att["Val_F1_final"].min()) if len(att) else None,
            "attack_max": float(att["Val_F1_final"].max()) if len(att) else None,
            "clean_min": float(clean["Val_F1_final"].min()) if len(clean) else None,
            "clean_max": float(clean["Val_F1_final"].max()) if len(clean) else None,
            "n_attack_rows": int(len(att)), "n_attacks": int(att["Attack"].nunique()),
            "n_defenses": int(b["Defense"].nunique()),
        }
    else:
        v["nb07"] = None

    # --- Final FL run (ledgers + protocol code) and on-chain
    L = pipeline._Ledger(ledgers)
    v["ledger_ok"] = L.ok
    if L.ok:
        rounds = tuple(sorted(L.rounds))
        last = L.last_round
        cons_last = L.get(last, "consensus")[0] or {}
        trust_last = L.get(last, "trust_scores")[0] or {}
        excl_last = L.get(last, "excluded_agents")[0] or []
        agents = sorted({a for r in rounds for a in (L.get(r, "trust_scores")[0] or {})})
        excl_round = {}
        for a in agents:
            hit = [r for r in rounds if a in (L.get(r, "excluded_agents")[0] or [])]
            excl_round[a] = hit[0] if hit else None
        p = {k: protocol[k] for k in ("VoteContract", "TrustContract", "merkle_root_fn", "params", "sources")}
        crypto = pipeline.step_crypto_audit(L, rounds, p, data.get("besu_audit"), final_hash)
        besu = pipeline.step_besu(L, rounds, p, snapshot, data.get("besu_audit"), crypto, final_hash)
        besu_ok = besu["status"] not in (pipeline.NC, pipeline.BLOCKED)
        final_items = (besu["outputs"].get("final_state") or []) if besu_ok else []
        onchain = {}
        for a in agents:
            t = [c for c in final_items if f"getTrust({a})" in c["name"]]
            x = [c for c in final_items if f"isExcluded({a})" in c["name"]]
            onchain[a] = {"trust": t[0]["got"] if t else None, "trust_label": t[0]["label"] if t else "NON CONFIRMÉ",
                          "excluded": x[0]["got"] if x else None, "excluded_label": x[0]["label"] if x else "NON CONFIRMÉ"}
        rows_last = ((besu["outputs"].get("rounds") or {}).get(last, [])) if besu_ok else []
        active_chk = [c for c in rows_last if "active" in c["name"].lower() and "count" in c["name"].lower()]
        dec = [c for c in besu["checks"] if c["ok"] is not None]
        v["fl"] = {
            "rounds": list(rounds), "last_round": last, "agents": agents,
            "active_last": sorted(cons_last), "trust_last": trust_last, "excluded_last": sorted(excl_last),
            "exclusion_round": excl_round, "onchain": onchain,
            "active_last_onchain": active_chk[0]["got"] if active_chk else None,
            "active_last_onchain_label": active_chk[0]["label"] if active_chk else "NON CONFIRMÉ",
            "besu_labels": besu["labels"], "besu_status": besu["status"], "besu_source": besu["outputs"].get("source"),
            "besu_checks_ok": sum(1 for c in dec if c["ok"]), "besu_checks_total": len(dec),
            "trust_scale": (protocol["params"].get("trust_scale") or {}).get("value"),
        }
        integ = {}
        for a in ledgers.get("loaded_agents") or []:
            res = verify_chain(ledgers["agents"][a]["chain"])
            integ[a] = (sum(1 for x in res if x["valid"]), len(res))
        v["integrity"] = integ
    else:
        v["fl"], v["integrity"] = None, {}

    # --- On-chain round / phase (live snapshot or saved audit)
    audit = data.get("besu_audit") or {}
    if pipeline.snapshot_is_live(snapshot):
        cr = snapshot.get("current_round")
        ph = ((snapshot.get("rounds") or {}).get(str(cr)) or {}).get("roundPhase") if cr is not None else None
        v["chain"] = {"current_round": cr, "phase": ph, "label": "ON-CHAIN READ-ONLY",
                      "contract": snapshot.get("contract_address"), "block": snapshot.get("block_number"),
                      "source": f"FLTrustRegistry .call() @ block {snapshot.get('block_number')}"}
    else:
        cr = audit.get("current_round")
        ph = ((audit.get("rounds") or {}).get(str(cr)) or {}).get("phase") if cr is not None else None
        v["chain"] = {"current_round": cr, "phase": ph,
                      "label": "SAVED ON-CHAIN AUDIT" if cr is not None else "NON CONFIRMÉ",
                      "contract": audit.get("contract_address"), "block": None,
                      "source": "docker/besu/deployments/final_10round_onchain_audit_20260918.json"}

    # --- Configuration (compose files)
    v["compose_agents"] = parse_compose_agents(_read_text(COMPOSE_REL))
    v["validators"] = count_validators(_read_text(BESU_COMPOSE_REL))
    v["compose_meta"] = {"agents": file_meta(COMPOSE_REL), "besu": file_meta(BESU_COMPOSE_REL)}

    # --- Besu global metrics only
    gm = (data.get("besu_metrics") or {}).get("global_metrics")
    v["metrics"] = gm if isinstance(gm, dict) else None
    return v


# ============================================================================
# DATA
# ============================================================================
data = load_all_data()
ledgers = load_final_ledgers()
ids = load_ids_model()
protocol = build_protocol()
snapshot = read_onchain_snapshot()
view = build_view(data, ledgers, ids, protocol, snapshot, final_model_hash_r10())
st.session_state["cc_view"] = view


def card(title: str, value: str, labels: List[str], split: Optional[str], source: str, color: str = "#00d4ff") -> str:
    b = " ".join(badge(lab, source) for lab in labels if lab in PROVENANCE)
    s = (" " + split_badge(split)) if split else ""
    return H(f"<div style='background:#111827;border:1px solid #1e3a5f;border-top:3px solid {color};"
             "border-radius:8px;padding:10px 10px;min-height:118px;'>",
             f"<div style='font-size:22px;font-weight:800;color:{color};'>{esc(value)}</div>",
             f"<div style='font-size:11px;font-weight:700;color:#94a3b8;text-transform:uppercase;'>{esc(title)}</div>",
             f"<div style='margin-top:6px;'>{b}{s}</div>",
             f"<div style='font-size:9px;color:#64748b;margin-top:4px;'>{esc(source)}</div></div>")


# ============================================================================
# HEADER
# ============================================================================
st.markdown(H("<div style='font-size:24px;font-weight:800;color:#00d4ff;'>Command Center</div>",
              "<div style='font-size:12px;color:#94a3b8;'>FL-IDS-IoT · every value with its provenance and split · "
              "no fallback value</div>"), unsafe_allow_html=True)
st.markdown(H(f"<div>{badge(snapshot_label(snapshot), snapshot.get('reason'))} "
              f"<span style='color:#94a3b8;font-size:12px;'>Besu RPC {esc(rpc_state(snapshot))}"
              f"{' · block ' + esc(snapshot.get('block_number')) if snapshot.get('ok') else ''}</span></div>"),
            unsafe_allow_html=True)

# ============================================================================
# ROW 1 — KPI
# ============================================================================
i = view["ids"]
fl = view["fl"]
integ = view["integrity"]
n_valid = sum(a for a, _ in integ.values())
n_total = sum(b for _, b in integ.values())
k = st.columns(4)
with k[0]:
    st.markdown(card("IDS LIVE model · Test F1 macro", fmt(i["test_f1"]),
                     ["PRECOMPUTED"] if i["test_f1"] is not None else ["NON CONFIRMÉ"], "TEST",
                     f"{NB04_REL} (row of the LIVE model)"), unsafe_allow_html=True)
with k[1]:
    ms = (f"{i['val_f1_multiseed_mean']:.4f} ± {i['val_f1_multiseed_std']:.4f}"
          if i["val_f1_multiseed_mean"] is not None and i["val_f1_multiseed_std"] is not None else "NON CONFIRMÉ")
    st.markdown(card(f"Selection · multi-seed Val F1 (rank {i['rank']})", ms,
                     ["PRECOMPUTED"] if i["val_f1_multiseed_mean"] is not None else ["NON CONFIRMÉ"], "VAL",
                     "results/metrics/04_multiseed.csv", "#10b981"), unsafe_allow_html=True)
with k[2]:
    st.markdown(card("IDS LIVE model · Test accuracy", fmt(i["test_accuracy"], 2) + ("%" if i["test_accuracy"] is not None else ""),
                     ["PRECOMPUTED"] if i["test_accuracy"] is not None else ["NON CONFIRMÉ"], "TEST",
                     NB04_REL, "#10b981"), unsafe_allow_html=True)
with k[3]:
    st.markdown(card("Final ledgers · blocks valid", f"{n_valid}/{n_total}" if n_total else "NON CONFIRMÉ",
                     ["LIVE CRYPTOGRAPHIC AUDIT"] if n_total else ["NON CONFIRMÉ"], None,
                     f"verify_chain() on {len(integ)} final ledgers (local ledgers, not Besu)",
                     "#10b981" if n_total and n_valid == n_total else "#ef4444"), unsafe_allow_html=True)
k2 = st.columns(4)
with k2[0]:
    e = view["ecs"]
    st.markdown(card("ECS (Spearman SHAP vs PFI)", fmt(e["value"]), [e["label"]], e["split"], e["source"], "#8b5cf6"),
                unsafe_allow_html=True)
with k2[1]:
    m = view["mitre"]
    st.markdown(card("MITRE awareness (fine-tuned LLM)", fmt(m["value"], 1) + ("%" if m["value"] is not None else ""),
                     [m["label"]], m["split"], m["source"]), unsafe_allow_html=True)
with k2[2]:
    n = view["nist"]
    st.markdown(card("NIST compliance (fine-tuned LLM)", fmt(n["value"]), [n["label"]], n["split"], n["source"], "#10b981"),
                unsafe_allow_html=True)
with k2[3]:
    ch = view["chain"]
    act = f" · {len(fl['active_last'])} active agents in R{fl['last_round']}" if fl else ""
    st.markdown(card("FLTrustRegistry · currentRound", f"{fmt(ch['current_round'])}{act}", [ch["label"]], None,
                     ch["source"], "#f59e0b"), unsafe_allow_html=True)

# ============================================================================
# ROW 2 — PILLARS + FLEET
# ============================================================================
st.markdown("<div style='margin-top:14px;'></div>", unsafe_allow_html=True)
cP, cF = st.columns([3, 2])
with cP:
    st.markdown("**Project pillars** — each value with its own metric, split and source (not comparable with each other)")
    rows = []
    rows.append({"pillar": "Detection (NB04, LIVE IDS model)", "metric": "F1 macro",
                 "value": f"VAL {fmt(i['val_f1'])} · TEST {fmt(i['test_f1'])}", "split": "VAL / TEST",
                 "provenance": "PRECOMPUTED", "source": NB04_REL})
    for r in view["nb06"] or []:
        rows.append({"pillar": f"Privacy (NB06) · {r['configuration']}", "metric": "F1 macro",
                     "value": f"{r['test_f1_macro']:.4f}" + ("" if r["kept_by_data_loader"] else "  (filtered out by data_loader)"),
                     "split": "TEST (descriptive)", "provenance": "PRECOMPUTED", "source": NB06_REL})
    if view["nb06"] is None:
        rows.append({"pillar": "Privacy (NB06)", "metric": "—", "value": "NON CONFIRMÉ", "split": "—",
                     "provenance": "NON CONFIRMÉ", "source": view.get("nb06_error") or NB06_REL})
    nb7 = view["nb07"]
    rows.append({"pillar": "Robustness (NB07, under attack)", "metric": "Val_F1_final range over all defences",
                 "value": (f"{nb7['attack_min']:.4f} – {nb7['attack_max']:.4f} ({nb7['n_attacks']} attacks × "
                           f"{nb7['n_defenses']} defences)") if nb7 and nb7["attack_min"] is not None else "NON CONFIRMÉ",
                 "split": "VAL", "provenance": "PRECOMPUTED" if nb7 else "NON CONFIRMÉ",
                 "source": f"{NB07_REL} — details: FL Security §5"})
    if fl:
        ex = [f"{a} (R{r})" for a, r in fl["exclusion_round"].items() if r is not None]
        rows.append({"pillar": "Robustness (final MAS run)", "metric": "agents excluded by trust",
                     "value": ", ".join(ex) or "none", "split": "—", "provenance": "EMPIRICAL REPLAY",
                     "source": "final ledgers — details: FL Security §2"})
    rows.append({"pillar": "Explainability (NB08a)", "metric": "ECS", "value": fmt(view["ecs"]["value"]),
                 "split": "—", "provenance": view["ecs"]["label"], "source": view["ecs"]["source"]})
    rows.append({"pillar": "Compliance (NB08b)", "metric": "NIST score (FT)", "value": fmt(view["nist"]["value"]),
                 "split": "TEST", "provenance": view["nist"]["label"], "source": view["nist"]["source"]})
    rows.append({"pillar": "Coverage (NB08b)", "metric": "MITRE awareness % (FT)", "value": fmt(view["mitre"]["value"], 1),
                 "split": "TEST", "provenance": view["mitre"]["label"], "source": view["mitre"]["source"]})
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

with cF:
    st.markdown("**Agent fleet — final run**")
    if not fl:
        st.markdown(badge("NON CONFIRMÉ") + " final ledgers not loaded", unsafe_allow_html=True)
    else:
        comp = view["compose_agents"]
        scale = fl["trust_scale"]
        for a in fl["agents"]:
            cfg = comp.get(a) or {}
            t = fl["trust_last"].get(a)
            oc = fl["onchain"].get(a) or {}
            excluded = a in fl["excluded_last"]
            color = "#ef4444" if excluded else "#10b981"
            status = f"EXCLUDED at R{fl['exclusion_round'][a]}" if excluded else (
                "ACTIVE" if a in fl["active_last"] else "INACTIVE")
            byz = ("configured Byzantine: " + str(cfg.get("byzantine_type"))) if cfg.get("byzantine") else (
                "configured honest" if cfg.get("byzantine") is False else "role NON CONFIRMÉ")
            st.markdown(H(
                f"<div style='background:#111827;border:1px solid {color};border-radius:8px;padding:8px 12px;margin-bottom:6px;'>",
                f"<div style='display:flex;justify-content:space-between;'><span style='font-weight:800;color:#f1f5f9;'>"
                f"{esc(a)}</span><span style='color:{color};font-size:11px;font-weight:800;'>{esc(status)}</span></div>",
                f"<div style='font-size:11px;color:#94a3b8;'>device {esc(cfg.get('device') or 'NON CONFIRMÉ')} · {esc(byz)} "
                "(docker-compose.yml)</div>",
                f"<div style='font-size:11px;color:#cbd5e1;'>ledger trust R{fl['last_round']} [0–1]: "
                f"<b>{fmt(t, 3)}</b> {badge('EMPIRICAL REPLAY')} · contract [0–{esc(scale)}]: "
                f"<b>{esc(oc.get('trust') if oc.get('trust') is not None else 'NON CONFIRMÉ')}</b> "
                f"{badge(oc.get('trust_label') or 'NON CONFIRMÉ') if (oc.get('trust_label') or 'NON CONFIRMÉ') in PROVENANCE else ''}</div>",
                "</div>"), unsafe_allow_html=True)
        st.caption(f"Configuration source: {COMPOSE_REL} (sha256 {str(view['compose_meta']['agents']['sha256'])[:12]}…) — "
                   "configuration, not a measurement.")

# ============================================================================
# ROW 3 — PROGRESSION + BESU
# ============================================================================
st.markdown("<div style='margin-top:14px;'></div>", unsafe_allow_html=True)
cG, cB = st.columns([3, 2])
with cG:
    st.markdown("**F1 macro progression NB03 → NB05** — rank 1 on validation; VAL and TEST from the same row "
                + badge("PRECOMPUTED"), unsafe_allow_html=True)
    prog = view["progression"]
    names = list(prog)
    ok_names = [nm for nm in names if prog[nm]["ok"]]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=ok_names, y=[prog[nm]["val"] for nm in ok_names], mode="lines+markers+text",
                             name="VAL (selection)", text=[f"{prog[nm]['val']:.3f}" for nm in ok_names],
                             textposition="top center"))
    fig.add_trace(go.Scatter(x=ok_names, y=[prog[nm]["test"] for nm in ok_names], mode="lines+markers+text",
                             name="TEST (same row)", text=[f"{prog[nm]['test']:.3f}" for nm in ok_names],
                             textposition="bottom center", line=dict(dash="dot")))
    _apply_dark_layout(fig, height=300, yaxis=dict(title=dict(text="F1 macro")))
    st.plotly_chart(fig, use_container_width=True)
    st.dataframe(pd.DataFrame([{"stage": nm, "selected row": ", ".join(f"{k_}={v_}" for k_, v_ in p_["ident"].items())
                                if p_["ok"] else "—", "rule": p_.get("rule", "—"),
                                "VAL F1": p_.get("val"), "TEST F1": p_.get("test"),
                                "note": ("TEST descriptive only" if p_.get("test_descriptive_only") else "")
                                if p_["ok"] else p_["reason"], "source": p_.get("source", "—")}
                               for nm, p_ in prog.items()]), use_container_width=True, hide_index=True)
    st.caption("NB06 (TEST only) and NB07 (VAL only) are not on this line: they do not provide both splits; "
               "see the pillars table.")

with cB:
    st.markdown("**Besu / FLTrustRegistry**")
    ch = view["chain"]
    rows = [("Contract", ch["contract"], ch["label"]),
            ("currentRound", ch["current_round"], ch["label"]),
            ("Phase of the current round (RoundPhase enum value)", ch["phase"], ch["label"])]
    if fl:
        rows.append((f"Ledger ↔ chain checks R{fl['rounds'][0]}–R{fl['last_round']}",
                     f"{fl['besu_checks_ok']}/{fl['besu_checks_total']} ({fl['besu_status']})", ", ".join(fl["besu_labels"])))
        rows.append((f"Active agents R{fl['last_round']} (roundActiveCount / saved)", fl["active_last_onchain"],
                     fl["active_last_onchain_label"]))
    vc = view["validators"]
    rows.append(("Validator services configured", vc if vc is not None else "NON CONFIRMÉ",
                 f"configuration: {BESU_COMPOSE_REL} — live validator set not read"))
    st.dataframe(pd.DataFrame([{"item": a, "value": str(b), "provenance / source": c} for a, b, c in rows]),
                 use_container_width=True, hide_index=True)
    gm = view["metrics"]
    st.markdown(badge("PRECOMPUTED", METRICS_REL) + " Aggregator metrics module (global metrics only)",
                unsafe_allow_html=True)
    if gm is None:
        st.markdown(badge("NON CONFIRMÉ") + " global_metrics absent", unsafe_allow_html=True)
    else:
        st.dataframe(pd.DataFrame([{"metric": key, "value": "NON CONFIRMÉ" if gm.get(key) is None else gm[key]}
                                   for key in GLOBAL_METRIC_KEYS]), use_container_width=True, hide_index=True)
        tot, ok_n, ko = gm.get("total_transactions"), gm.get("successful_transactions"), gm.get("failed_transactions")
        if None not in (tot, ok_n, ko):
            outcome = "toutes réussies" if ok_n == tot and ko == 0 else f"{ok_n} réussies, {ko} échouées"
            st.markdown(f"Le module de métriques de l'Aggregator a suivi {tot} transactions lifecycle, {outcome}.")

# ============================================================================
# ROW 4 — ARCHITECTURE (description) + STACK
# ============================================================================
st.markdown("<div style='margin-top:14px;'></div>", unsafe_allow_html=True)
agents_txt = " · ".join(fl["agents"]) if fl else "NON CONFIRMÉ"
st.markdown(H(
    "<div style='background:#111827;border:1px solid #1e3a5f;border-radius:8px;padding:12px;'>",
    "<div style='font-size:11px;color:#94a3b8;margin-bottom:6px;'>ARCHITECTURE (description, not a measurement)</div>",
    "<div style='color:#00d4ff;font-size:12px;'>DATA PLANE · Redis pub/sub (model updates)</div>",
    "<div style='color:#8b5cf6;font-size:12px;'>COORDINATION · SPADE agents over XMPP (Prosody)</div>",
    "<div style='color:#10b981;font-size:12px;'>TRUST PLANE · Hyperledger Besu QBFT + FLTrustRegistry (Solidity)</div>",
    f"<div style='color:#f1f5f9;font-size:12px;margin-top:6px;'>FL agents in the final ledgers: {esc(agents_txt)}</div>",
    "</div>"), unsafe_allow_html=True)
stack = ["Python", "PyTorch", "Docker", "Redis", "SPADE", "XMPP", "Besu", "QBFT", "Solidity", "SHA-256",
         "Merkle", "TinyLlama", "QLoRA", "SHAP", "Streamlit"]
st.markdown(H("<div style='display:flex;flex-wrap:wrap;gap:8px;justify-content:center;padding:10px 0;'>",
              "".join(f"<span style='background:#111827;border:1px solid #1e3a5f;color:#f1f5f9;font-size:11px;"
                      f"font-weight:700;padding:4px 10px;border-radius:4px;'>{esc(s)}</span>" for s in stack),
              "</div>"), unsafe_allow_html=True)
st.caption("Technology stack (description).")
