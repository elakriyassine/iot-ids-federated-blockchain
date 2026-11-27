r"""
Dashboard-side READ-ONLY access to the FLTrustRegistry contract.

Live reads are delegated to dashboard/utils/besu_readonly_cli.py, executed in a
subprocess by the interpreter of the v2 environment (C:\PFE_IOT\env_v2, web3 7.0.0;
The v1 environment env_besu is never used):
  - absolute interpreter path, checked to be exactly the env_v2 interpreter;
    CLI path checked to be inside the project
  - argv list, shell=False, timeout, PYTHONDONTWRITEBYTECODE=1
  - one of the 3 Docker v2 runs (--run), each with its own pinned FLTrustRegistry
    deployment, v2 chain on 127.0.0.1:18545
  - strict JSON parsing and schema check

Never: a transaction, a signature, an unlock, a fallback value.
Labels produced here:
  ON-CHAIN READ-ONLY  -> snapshot read live now (status from the CLI)
  ON-CHAIN VERIFIED   -> explicit comparison live == local
  MISMATCH            -> explicit comparison live != local
  NON CONFIRMÉ        -> Besu/RPC unavailable, value missing, or no comparison possible
SAVED ON-CHAIN AUDIT values are loaded by data_loader (besu_audit), not here.
"""

import json
import os
import subprocess
from typing import Any, Dict, Optional

import streamlit as st

from utils.data_loader import BASE_DIR

RPC_URL = "http://127.0.0.1:18545"
V2_PYTHON = os.path.join(os.path.dirname(BASE_DIR), "env_v2", "Scripts", "python.exe")   # C:\PFE_IOT\env_v2
RUNS = ("1att_bruit_gaussien_r1", "2att_collusion_r1", "1att_sign_flip_r1")               # Docker v2 runs
DEFAULT_RUN = "2att_collusion_r1"     # run shown by the demos (src_fl.demo_v2.SCENARIO_DEMO)
CLI_PATH = os.path.join(BASE_DIR, "dashboard", "utils", "besu_readonly_cli.py")
SCHEMA = "besu_readonly_v1"
RPC_TIMEOUT_S = 5.0          # per RPC request inside the CLI
SUBPROCESS_TIMEOUT_S = 45.0  # whole CLI run (web3 import + ~100 view calls)
SNAPSHOT_TTL_S = 30          # cache: a SOC dashboard does not need sub-second reads

_REQUIRED_KEYS = {"schema", "status", "ok", "reason", "contract_address", "chain_id",
                  "block_number", "current_round", "rounds", "agents", "call_errors"}


def _canon(p: str) -> str:
    return os.path.normcase(os.path.realpath(os.path.abspath(p)))


def _inside_project(p: str) -> bool:
    try:
        return os.path.commonpath([_canon(p), _canon(BASE_DIR)]) == _canon(BASE_DIR)
    except ValueError:
        return False


def _not_confirmed(reason: str) -> Dict[str, Any]:
    return {"schema": SCHEMA, "ok": False, "status": "NON CONFIRMÉ", "reason": reason,
            "rounds": {}, "agents": [], "call_errors": []}


@st.cache_data(ttl=SNAPSHOT_TTL_S, show_spinner=False)
def read_onchain_snapshot(run: str = DEFAULT_RUN) -> Dict[str, Any]:
    """Run the read-only CLI with the env_v2 interpreter for one Docker v2 run and return its JSON snapshot.
    Any failure returns NON CONFIRMÉ with the reason. Never a fallback value."""
    if run not in RUNS:
        return _not_confirmed(f"run refused (not one of the FIX 3 runs): {run!r}")
    if not os.path.isabs(V2_PYTHON) or _inside_project(V2_PYTHON) or \
            _canon(os.path.dirname(os.path.dirname(os.path.dirname(V2_PYTHON)))) != _canon(os.path.dirname(BASE_DIR)):
        return _not_confirmed(f"env_v2 interpreter path refused: {V2_PYTHON}")
    if not os.path.isabs(CLI_PATH) or not _inside_project(CLI_PATH):
        return _not_confirmed(f"read-only CLI path refused (must be absolute, inside project): {CLI_PATH}")
    for path, what in ((V2_PYTHON, "env_v2 interpreter"), (CLI_PATH, "read-only CLI")):
        if not os.path.isfile(path):
            return _not_confirmed(f"{what} not found: {path}")

    argv = [V2_PYTHON, "-B", CLI_PATH, "--rpc", RPC_URL, "--timeout", str(RPC_TIMEOUT_S), "--run", run]
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, shell=False,
                              timeout=SUBPROCESS_TIMEOUT_S, cwd=BASE_DIR, env=env)
    except subprocess.TimeoutExpired:
        return _not_confirmed(f"read-only CLI timeout after {SUBPROCESS_TIMEOUT_S:.0f}s")
    except Exception as e:
        return _not_confirmed(f"cannot start read-only CLI: {type(e).__name__}: {e}")

    lines = [l for l in (proc.stdout or "").splitlines() if l.strip()]
    if len(lines) != 1:
        return _not_confirmed(f"CLI output must be exactly one JSON line, got {len(lines)} "
                              f"(rc={proc.returncode}, stderr={(proc.stderr or '')[-200:]!r})")
    try:
        snap = json.loads(lines[0])
    except json.JSONDecodeError as e:
        return _not_confirmed(f"CLI output is not valid JSON: {e}")
    if not isinstance(snap, dict) or snap.get("schema") != SCHEMA or not _REQUIRED_KEYS <= set(snap):
        return _not_confirmed("CLI output does not match schema besu_readonly_v1")
    return snap


def _norm_hex(v: Any) -> Optional[str]:
    if v is None:
        return None
    s = str(v).strip().lower()
    s = s[2:] if s.startswith("0x") else s
    return s or None


def compare_live(snapshot: Dict[str, Any], live_value: Any, local_value: Any,
                 is_hash: bool = False) -> Dict[str, Any]:
    """ON-CHAIN VERIFIED only if the snapshot is a successful live read AND
    live == local explicitly. Otherwise MISMATCH or NON CONFIRMÉ."""
    if not snapshot.get("ok") or snapshot.get("status") != "ON-CHAIN READ-ONLY":
        return {"label": "NON CONFIRMÉ", "reason": f"no live read ({snapshot.get('reason')})",
                "live": None, "local": local_value}
    if live_value is None or local_value is None:
        return {"label": "NON CONFIRMÉ", "reason": "value missing on one side",
                "live": live_value, "local": local_value}
    lv, lo = (_norm_hex(live_value), _norm_hex(local_value)) if is_hash else (live_value, local_value)
    return {"label": "ON-CHAIN VERIFIED" if lv == lo else "MISMATCH",
            "reason": None if lv == lo else "live value differs from local value",
            "live": live_value, "local": local_value}


def live_round_field(snapshot: Dict[str, Any], round_n: int, getter: str) -> Any:
    """Value of one per-round getter in the snapshot, or None (never a default)."""
    return (snapshot.get("rounds") or {}).get(str(int(round_n)), {}).get(getter)


def verify_round_hash(snapshot: Dict[str, Any], round_n: int, getter: str,
                      local_hex: Optional[str]) -> Dict[str, Any]:
    """getter: 'roundGlobalModelHash' or 'roundMerkleRoot'."""
    if getter not in ("roundGlobalModelHash", "roundMerkleRoot"):
        raise ValueError(f"not a hash getter: {getter}")
    return compare_live(snapshot, live_round_field(snapshot, round_n, getter), local_hex, is_hash=True)


def live_agent(snapshot: Dict[str, Any], address: str) -> Optional[Dict[str, Any]]:
    """Agent record from the snapshot by address (case-insensitive), or None."""
    a = str(address).lower()
    for rec in snapshot.get("agents") or []:
        if str(rec.get("address", "")).lower() == a:
            return rec
    return None


def snapshot_label(snapshot: Dict[str, Any]) -> str:
    """Provenance label for the snapshot as a whole (valid utils.provenance label).
    CLI status 'OFFLINE' is a connectivity state, not a label -> NON CONFIRMÉ."""
    if snapshot.get("ok") and snapshot.get("status") == "ON-CHAIN READ-ONLY":
        return "ON-CHAIN READ-ONLY"
    return "NON CONFIRMÉ"


def rpc_state(snapshot: Dict[str, Any]) -> str:
    """Connectivity state for display: ONLINE / OFFLINE / DEGRADED / UNAVAILABLE."""
    if snapshot.get("ok"):
        return "ONLINE"
    if snapshot.get("status") == "OFFLINE":
        return "OFFLINE"
    if snapshot.get("block_number") is not None:
        return "DEGRADED"  # reached the node but some reads failed
    return "UNAVAILABLE"
