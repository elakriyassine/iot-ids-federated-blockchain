"""
Centralized Data Loader for the FL-IDS-IoT SOC Dashboard.
Loads all real project artifacts with safe exception handling and cached access.

READ-ONLY: this module only reads files. It never writes, never touches
Docker, Redis or Besu.

Step 1 changes (additive, backward compatible):
  - [MODIFIED] load failures are recorded in d['_errors'] instead of being
    silently swallowed (the value itself is still None, as before).
  - [ADDED] d['_sources'] records the relative path of every loaded key.
  - [ADDED] get_metric(): returns {value, label, source, split} or an explicit
    NON CONFIRMÉ result. No default value, no hardcoded expected value.
  - [ADDED] load_final_ledgers(): loads the 5 agent ledgers of the final
    Docker run separately and checks consistency of GLOBAL fields only.

Change (subtractive):
  - [REMOVED] the old sources 09_blockchain_full.json (older run 2026-09-05) and
    09_trust_history.csv are no longer loaded (former keys 'blockchain' and
    'trust_history'). The final run is accessed via load_final_ledgers().

Change (subtractive):
  - [REMOVED] 09_votes_all_rounds.csv, 09_fl_performance.csv and 09_agent_training_times.csv
    (historical artifacts associated with NB09, earlier than the final run) are no longer
    loaded (former keys 'votes', 'fl_perf', 'training_times'). Dashboard votes come only
    from the final ledgers (load_final_ledgers()).

Change (subtractive):
  - [REMOVED] the 224 historical Docker LLM reports results/metrics/09_llm_reports/report_*.json
    (ANCIEN RUN, 2026-08-28 -> 2026-09-05, earlier than the final run) are no longer loaded
    (former key 'llm_docker_reports'): no page, pipeline step or test used them. The files stay on disk.
"""

import json
import os
import pickle
import numpy as np
import pandas as pd
import streamlit as st

from utils.provenance import missing  # [ADDED]

# Base directory is the project root containing results/, models/, data/, docker/
_cur_dir = os.path.dirname(os.path.abspath(__file__))
BASE_DIR = os.path.dirname(os.path.dirname(_cur_dir)) if os.path.basename(_cur_dir) == 'utils' else os.path.dirname(_cur_dir)
if not os.path.exists(os.path.join(BASE_DIR, 'results')) and os.path.exists(os.path.join(os.path.dirname(BASE_DIR), 'results')):
    BASE_DIR = os.path.dirname(BASE_DIR)


def _full(path):  # [ADDED] shared path helper
    return os.path.join(BASE_DIR, path.replace('/', os.sep))


@st.cache_data(show_spinner=False)
def load_all_data():
    """
    Load all metrics, models, datasets, blockchain states and audits.
    Guarantees no crash via try/except blocks on every single file read.
    Failures are recorded in d['_errors'] (key -> reason).
    """
    d = {'_errors': {}, '_sources': {}}  # [MODIFIED]

    def _csv(key, path):  # [MODIFIED] records source + error
        d['_sources'][key] = path
        try:
            d[key] = pd.read_csv(_full(path))
        except Exception as e:
            d[key] = None
            d['_errors'][key] = f"{path}: {type(e).__name__}: {e}"

    def _json(key, path):  # [MODIFIED] records source + error
        d['_sources'][key] = path
        try:
            with open(_full(path), 'r', encoding='utf-8') as f:
                d[key] = json.load(f)
        except Exception as e:
            d[key] = None
            d['_errors'][key] = f"{path}: {type(e).__name__}: {e}"

    def _pkl(key, path):  # [MODIFIED] records source + error
        d['_sources'][key] = path
        try:
            with open(_full(path), 'rb') as f:
                d[key] = pickle.load(f)
        except Exception as e:
            d[key] = None
            d['_errors'][key] = f"{path}: {type(e).__name__}: {e}"

    # NB03-NB04
    _csv('ml_baselines', 'results/metrics/03_baselines_ml.csv')
    _csv('dl_all', 'results/metrics/04_all_results.csv')

    # NB05 FL
    _csv('fl_comparison', 'results/metrics/05_final_comparison.csv')

    # NB06 DP
    _csv('dp_summary', 'results/metrics/06_test_final_descriptive.csv')

    # NB07 Byzantine
    _csv('byz_phase1', 'results/metrics/07_phase1_results.csv')
    _csv('byz_pivot', 'results/metrics/07_phase1_pivot.csv')

    # NB08a XAI
    _pkl('xai_artifacts', 'models/08a_explainability_artifacts.pkl')
    _csv('pfi_results', 'results/metrics/08a_pfi_results.csv')
    _csv('fidelity', 'results/metrics/08a_fidelity_check.csv')

    # NB08b LLM
    _json('llm_results', 'models/08b_colab_results_v2.json')
    _csv('llm_eval', 'results/metrics/08b_evaluation_v2.csv')
    _csv('llm_by_group', 'results/metrics/08b_metrics_by_group_v2.csv')

    # Besu audit
    _json('besu_audit', 'docker/besu/deployments/final_10round_onchain_audit_20260918.json')
    _json('besu_metrics', 'docker/besu/deployments/final_10round_blockchain_pfe_metrics_20260918_000851.json')

    # Model + Data
    _pkl('X_test', 'data/processed/X_test.pkl')
    _pkl('y_test', 'data/processed/y_test.pkl')
    _pkl('label_encoder', 'models/label_encoder.pkl')

    # Clean LLM tokens
    if d.get('llm_results'):
        for comp in d['llm_results'].get('comparisons', []):
            for key in ['response_base', 'response_ft']:
                if key in comp and comp[key]:
                    text = comp[key]
                    for tok in ['<|system|>', '<|user|>', '<|assistant|>', '</s>', '<s>']:
                        text = text.replace(tok, '')
                    comp[key] = text.strip()

    # Filter Adaptive_Project
    if d.get('dp_summary') is not None:
        try:
            d['dp_summary'] = d['dp_summary'][
                ~d['dp_summary'].apply(lambda r: 'Adaptive_Project' in str(r.values), axis=1)
            ]
        except Exception as e:  # [MODIFIED] no silent pass
            d['_errors']['dp_summary_filter'] = f"Adaptive_Project filter failed: {type(e).__name__}: {e}"

    return d


# ============================================================================
# [ADDED] get_metric — traceable metric access, no defaults, no expected values
# ============================================================================

_VALID_SPLITS = (None, "TRAIN", "VAL", "TEST")


def get_metric(data, key, column, filters=None, split=None, label="PRECOMPUTED"):
    """
    Read ONE value from an already loaded DataFrame (data[key]).

    Returns {"value", "label", "source", "split"}.
    Returns provenance.missing(reason) if the file, the column, a filter column
    is absent, if the filters do not match EXACTLY one row, or if the value is NaN.

    No default value is ever substituted. No expected value is hardcoded.
    `split` is declared by the caller and must be one of TRAIN / VAL / TEST / None.
    """
    if split not in _VALID_SPLITS:
        raise ValueError(f"Invalid split: {split!r}")

    src = data.get('_sources', {}).get(key, key)
    df = data.get(key)
    if df is None:
        reason = data.get('_errors', {}).get(key, 'not loaded')
        return missing(f"{src}: file not available ({reason})")
    if not isinstance(df, pd.DataFrame):
        return missing(f"{src}: not a table")
    if column not in df.columns:
        return missing(f"{src}: column '{column}' absent (columns: {list(df.columns)})")

    sub = df
    desc = []
    for col, val in (filters or {}).items():
        if col not in sub.columns:
            return missing(f"{src}: filter column '{col}' absent")
        sub = sub[sub[col] == val]
        desc.append(f"{col} == {val!r}")

    if len(sub) != 1:
        return missing(f"{src}: {len(sub)} rows match [{', '.join(desc) or 'no filter'}], expected exactly 1")

    value = sub.iloc[0][column]
    if pd.isna(value):
        return missing(f"{src} :: {column}: value is NaN")
    if isinstance(value, (np.integer, np.floating)):
        value = value.item()

    source = f"{src} :: {column}" + (f" [{', '.join(desc)}]" if desc else "")
    return {"value": value, "label": label, "source": source, "split": split}


# ============================================================================
# [ADDED] load_final_ledgers — 5 agent ledgers of the final Docker run
# ============================================================================

MAS_AGENTS = ("esp32", "rpizero", "rpi3", "jetson", "gateway")
LEDGER_PATH_TEMPLATE = "docker/output/{agent}/blockchain_{agent}.json"

# Fields confirmed present in blockchain_gateway.json (every block, genesis included).
# GLOBAL: expected identical across agents for a given round -> mismatch = INCOHÉRENT.
GLOBAL_FIELDS = (
    "model_global_hash",
    "consensus",
    "accepted_agents",
    "rejected_agents",
    "excluded_agents",
    "trust_scores",
)
# SHARED_INFO: full matrices present in each ledger; whether they are strictly
# global is NON CONFIRMÉ -> differences are reported as informational only.
SHARED_INFO_FIELDS = (
    "evaluation_matrix",
    "votes",
)
# LOCAL: agent-specific by design -> never compared across agents.
LOCAL_FIELDS = (
    "index",
    "hash",
    "previous_hash",
    "merkle_root",
    "timestamp",       # synthetic (2025-01-01 + 60 s per round), not the real run time
    "contract_logs",   # rolling window of recent entries, not round-specific
    "n_transactions",
)
EXPECTED_SOURCE_COUNT = len(MAS_AGENTS)  # 5

_AGENT_LIST_FIELDS = ("accepted_agents", "rejected_agents", "excluded_agents")


def _values_equal(field, a, b, tol=1e-9):
    """Structural equality. Agent lists compared as sets; floats with tolerance."""
    if field in _AGENT_LIST_FIELDS and isinstance(a, list) and isinstance(b, list):
        return sorted(a) == sorted(b)
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tol
    if isinstance(a, dict) and isinstance(b, dict):
        if set(a) != set(b):
            return False
        return all(_values_equal(None, a[k], b[k], tol) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_values_equal(None, x, y, tol) for x, y in zip(a, b))
    return a == b


def _status_for(kind, n_sources, differing):
    """Return (status_code, display) including source coverage."""
    cov = f"{n_sources}/{EXPECTED_SOURCE_COUNT}"
    if n_sources == 0:
        return "ABSENT", f"ABSENT — {cov}"
    if n_sources == 1:
        return "SINGLE_SOURCE", f"SOURCE UNIQUE — {cov}"
    if not differing:
        if n_sources == EXPECTED_SOURCE_COUNT:
            return "COHERENT", f"COHÉRENT — {cov} SOURCES"
        return "COHERENT_PARTIAL", f"COHÉRENT PARTIEL — {cov} SOURCES"
    if kind == "GLOBAL":
        return "INCONSISTENT", f"INCOHÉRENT — {cov} SOURCES"
    return "DIFFERENT_INFO", f"DIFFÉRENT (informatif) — {cov} SOURCES"


@st.cache_data(show_spinner=False)
def load_final_ledgers():
    """
    Load docker/output/{agent}/blockchain_{agent}.json for the 5 agents, READ-ONLY.
    No file is ever corrected or rewritten.

    Returns:
      agents:           {agent: {path, loaded, error, declared_length, declared_last_hash,
                                 n_blocks, chain}}
      loaded_agents:    [agent, ...]
      missing_agents:   [agent, ...]   (file absent, unreadable, or invalid root structure)
      integrity_issues: [{agent, issue, declared, actual}]   (root-level checks)
      schema_issues:    [{agent, index, round_id, field, kind, issue}]   (block-level)
      rounds:           {round_id: {
                            --- LEDGER SOURCE COVERAGE (how many ledger files contain this round;
                                NOT the number of active FL agents) ---
                            source_agents:         [agents whose ledger contains this round],
                            missing_sources:       [agents without this round],
                            source_count:          int,
                            expected_source_count: 5,
                            coverage_complete:     bool,
                            by_agent:              {agent: {field: value}}  (fields present only),
                            observed:              {field: {agent: value}}  (all observed values)
                            global:                {field: value confirmed by >= 2 agreeing
                                                    ledgers, else None (SOURCE UNIQUE,
                                                    INCOHÉRENT, DIFFÉRENT, ABSENT)}
                            --- FL AGENTS INFERRED FROM LEDGER CONSENSUS (not yet confirmed on-chain) ---
                            inferred_fl_agents:        [agents] or None
                            inferred_fl_agent_count:   int or None
                            inferred_fl_agents_source: provenance string
                        }}
      consistency:      [{round, field, kind, status_code, status, source_count,
                          expected_source_count, agents, differing_agents, values}]

    Local fields are kept in agents[agent]['chain'] for display / tamper test of
    ONE ledger and are NEVER compared across agents.
    Genesis block (round_id < 1) is excluded from rounds.
    """
    result = {
        "agents": {},
        "loaded_agents": [],
        "missing_agents": [],
        "integrity_issues": [],
        "schema_issues": [],
        "rounds": {},
        "consistency": [],
    }

    # 1. Load each ledger separately + read-only root structure validation
    for agent in MAS_AGENTS:
        rel = LEDGER_PATH_TEMPLATE.format(agent=agent)
        info = {"path": rel, "loaded": False, "error": None}
        result["agents"][agent] = info
        try:
            with open(_full(rel), 'r', encoding='utf-8') as f:
                raw = json.load(f)
        except Exception as e:
            info["error"] = f"{type(e).__name__}: {e}"
            result["missing_agents"].append(agent)
            continue

        if not isinstance(raw, dict):
            info["error"] = f"root is {type(raw).__name__}, expected dict"
        elif "chain" not in raw:
            info["error"] = "root key 'chain' absent"
        elif not isinstance(raw["chain"], list):
            info["error"] = f"'chain' is {type(raw['chain']).__name__}, expected list"
        if info["error"]:
            result["integrity_issues"].append(
                {"agent": agent, "issue": "INVALID_ROOT", "declared": None, "actual": info["error"]})
            result["missing_agents"].append(agent)
            continue

        chain = raw["chain"]
        declared_length = raw.get("length")
        declared_last_hash = raw.get("last_hash")
        info.update(loaded=True, declared_length=declared_length,
                    declared_last_hash=declared_last_hash, n_blocks=len(chain), chain=chain)
        result["loaded_agents"].append(agent)

        # length declared vs actual
        if declared_length is None:
            result["integrity_issues"].append(
                {"agent": agent, "issue": "LENGTH_NOT_DECLARED", "declared": None, "actual": len(chain)})
        elif declared_length != len(chain):
            result["integrity_issues"].append(
                {"agent": agent, "issue": "LENGTH_MISMATCH", "declared": declared_length, "actual": len(chain)})

        # last_hash declared vs hash of the last block
        actual_last = chain[-1].get("hash") if chain and isinstance(chain[-1], dict) else None
        if declared_last_hash is None:
            result["integrity_issues"].append(
                {"agent": agent, "issue": "LAST_HASH_NOT_DECLARED", "declared": None, "actual": actual_last})
        elif actual_last is None:
            result["integrity_issues"].append(
                {"agent": agent, "issue": "LAST_BLOCK_HASH_ABSENT", "declared": declared_last_hash, "actual": None})
        elif declared_last_hash != actual_last:
            result["integrity_issues"].append(
                {"agent": agent, "issue": "LAST_HASH_MISMATCH", "declared": declared_last_hash, "actual": actual_last})

    # 2. Per-block extraction, field by field (a missing field never drops the block)
    for agent in result["loaded_agents"]:
        for pos, block in enumerate(result["agents"][agent]["chain"]):
            if not isinstance(block, dict):
                result["schema_issues"].append(
                    {"agent": agent, "index": pos, "round_id": None, "field": None,
                     "kind": "BLOCK", "issue": f"block is {type(block).__name__}, expected dict"})
                continue
            idx = block.get("index", pos)

            # round_id is mandatory: without it the block cannot be placed
            r = block.get("round_id")
            if r is None or isinstance(r, bool) or not isinstance(r, int):
                result["schema_issues"].append(
                    {"agent": agent, "index": idx, "round_id": r, "field": "round_id",
                     "kind": "MANDATORY", "issue": "absent or not an integer -> block not placed"})
                continue

            # every other field: recorded individually if absent
            for field in GLOBAL_FIELDS + SHARED_INFO_FIELDS + LOCAL_FIELDS:
                if field not in block:
                    kind = ("GLOBAL" if field in GLOBAL_FIELDS
                            else "SHARED_INFO" if field in SHARED_INFO_FIELDS else "LOCAL")
                    result["schema_issues"].append(
                        {"agent": agent, "index": idx, "round_id": r, "field": field,
                         "kind": kind, "issue": "field absent"})

            if r < 1:
                continue  # genesis

            entry = result["rounds"].setdefault(r, {"by_agent": {}})
            if agent in entry["by_agent"]:
                result["integrity_issues"].append(
                    {"agent": agent, "issue": f"DUPLICATE_ROUND_{r}",
                     "declared": None, "actual": f"block index {idx} ignored, first occurrence kept"})
                continue
            entry["by_agent"][agent] = {
                f: block[f] for f in GLOBAL_FIELDS + SHARED_INFO_FIELDS if f in block
            }

    # 3. Consistency of global fields only, with source coverage
    for r in sorted(result["rounds"]):
        entry = result["rounds"][r]
        agents_r = list(entry["by_agent"])
        entry["source_agents"] = agents_r
        entry["missing_sources"] = [a for a in MAS_AGENTS if a not in agents_r]
        entry["source_count"] = len(agents_r)
        entry["expected_source_count"] = EXPECTED_SOURCE_COUNT
        entry["coverage_complete"] = len(agents_r) == EXPECTED_SOURCE_COUNT
        entry["global"] = {}
        entry["observed"] = {}

        for field in GLOBAL_FIELDS + SHARED_INFO_FIELDS:
            kind = "GLOBAL" if field in GLOBAL_FIELDS else "SHARED_INFO"
            vals = {a: entry["by_agent"][a][field] for a in agents_r if field in entry["by_agent"][a]}
            holders = list(vals)
            differing = []
            if holders:
                ref = holders[0]
                differing = [a for a in holders[1:] if not _values_equal(field, vals[ref], vals[a])]
            status_code, status = _status_for(kind, len(holders), differing)

            # Every observed value stays visible, per source agent
            entry["observed"][field] = vals
            # Only a value confirmed by >= 2 agreeing sources becomes "global".
            # SINGLE_SOURCE, INCONSISTENT, DIFFERENT_INFO, ABSENT -> None
            if status_code in ("COHERENT", "COHERENT_PARTIAL"):
                entry["global"][field] = vals[holders[0]]
            else:
                entry["global"][field] = None  # never pick one silently

            result["consistency"].append({
                "round": r,
                "field": field,
                "kind": kind,
                "status_code": status_code,
                "status": status,
                "source_count": len(holders),
                "expected_source_count": EXPECTED_SOURCE_COUNT,
                "agents": holders,
                "differing_agents": differing,
                "values": vals if differing else None,
            })

    # 4. FL AGENTS INFERRED FROM LEDGER CONSENSUS (distinct from LEDGER SOURCE COVERAGE)
    #    Not called "active FL agents" until confirmed on-chain by roundActiveCount(round).
    #    Derived from the keys of the CONFIRMED global consensus of the round
    #    (agents whose model was judged this round). If consensus is not
    #    confirmed (single source / inconsistent / absent) -> None, never guessed.
    #    The expected active count will be compared later with on-chain
    #    roundActiveCount(round) (step 3), not here.
    for r in sorted(result["rounds"]):
        entry = result["rounds"][r]
        cons = entry["global"].get("consensus")
        if isinstance(cons, dict):
            entry["inferred_fl_agents"] = sorted(cons)
            entry["inferred_fl_agent_count"] = len(cons)
            entry["inferred_fl_agents_source"] = "FL agents inferred from ledger consensus (keys of confirmed global consensus)"
        else:
            entry["inferred_fl_agents"] = None
            entry["inferred_fl_agent_count"] = None
            entry["inferred_fl_agents_source"] = "NON CONFIRMÉ: consensus not confirmed by >= 2 ledgers"

    return result
