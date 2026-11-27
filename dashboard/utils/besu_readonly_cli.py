r"""
READ-ONLY command-line reader of the FLTrustRegistry contract (Hyperledger Besu).

Executed ONLY by the interpreter of the v2 environment (C:\PFE_IOT\env_v2, web3 7.0.0),
as a subprocess of the dashboard (dashboard/utils/besu_reader.py). Never imported by the dashboard.

    <env_v2>\Scripts\python.exe -B besu_readonly_cli.py --rpc http://127.0.0.1:18545 --run 2att_collusion_r1

Output: exactly ONE line of strict JSON on stdout (schema "besu_readonly_v1").
Nothing else is printed. Nothing is written to disk.

Safety, enforced in code (not by convention):
  1. Network layer: ReadOnlyHTTPProvider refuses every JSON-RPC method that is not
     in ALLOWED_RPC_METHODS (eth_sendTransaction, eth_sendRawTransaction,
     eth_sign*, personal_*, eth_accounts, ... can never leave the process).
  2. Contract layer: only functions listed in ALLOWED_VIEW_FUNCTIONS are called,
     and only if the ABI declares them `view` or `pure`. Only `.call()` is used.
  3. RPC endpoint: only 127.0.0.1:18545 / localhost:18545; chain id must be 1337.
  4. Contract: only the deployment file of one of the 3 Docker v2 runs
     (docker/output/run_<run>/contract_deployed.json), only the address pinned below for that run.
  5. No account, no key, no signing, no unlock anywhere in this file.
  6. Failures -> status NON CONFIRMÉ / OFFLINE with the reason; never a fallback value.
  7. All reads are pinned to ONE block number (consistent snapshot).
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from urllib.parse import urlparse

sys.dont_write_bytecode = True

SCHEMA = "besu_readonly_v1"
# one FLTrustRegistry per Docker v2 run on the v2 chain (docker/output/run_<run>/contract_deployed.json)
EXPECTED_CONTRACTS = {
    "1att_bruit_gaussien_r1": "0x144B90Df5Fa4561fd8439677D50404fDb5e6fa75",
    "2att_collusion_r1": "0x2a4b35B84049A520b107eC142D77e2a26A3301CB",
    "1att_sign_flip_r1": "0x78a8DfC4E1B333d9De0aaCb0C721090573EEbedf",
}
DEFAULT_RUN = "2att_collusion_r1"
EXPECTED_CHAIN_ID = 1337  # private Besu QBFT network of the v2 (docker/besu/genesis.json)
# dashboard/utils/besu_readonly_cli.py -> project root
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def deployment_rel(run):
    return os.path.join("docker", "output", f"run_{run}", "contract_deployed.json")
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
ALLOWED_PORT = 18545

ALLOWED_RPC_METHODS = frozenset({
    "web3_clientVersion",
    "eth_chainId",
    "eth_blockNumber",
    "eth_getCode",
    "eth_call",
})

ALLOWED_VIEW_FUNCTIONS = frozenset({
    "currentRound",
    "roundPhase",
    "roundVoteCount",
    "roundExpectedVoteCount",
    "roundActiveCount",
    "roundGlobalModelHash",
    "roundMerkleRoot",
    "getAgents",
    "getTrust",
    "isExcluded",
    "wasActiveInRound",
})
PER_ROUND = ("roundPhase", "roundVoteCount", "roundExpectedVoteCount",
             "roundActiveCount", "roundGlobalModelHash", "roundMerkleRoot")
MAX_ROUNDS = 100  # sanity bound for the loop over rounds


def _emit(payload):
    sys.stdout.write(json.dumps(payload, sort_keys=True, ensure_ascii=True) + "\n")
    sys.stdout.flush()


def _base(rpc, run=DEFAULT_RUN):
    return {
        "schema": SCHEMA,
        "status": "NON CONFIRMÉ",
        "ok": False,
        "reason": None,
        "rpc_url": rpc,
        "read_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run": run,
        "contract_address": None,
        "deployment_file": deployment_rel(run).replace(os.sep, "/") if run in EXPECTED_CONTRACTS else None,
        "deployment_sha256": None,
        "client_version": None,
        "chain_id": None,
        "block_number": None,
        "code_present": None,
        "current_round": None,
        "rounds": {},
        "agents": [],
        "call_errors": [],
    }


def _hex(v):
    if isinstance(v, (bytes, bytearray)):
        return "0x" + bytes(v).hex()
    return v


def build_readonly_web3(rpc, timeout):
    """Web3 instance whose provider refuses every non-allow-listed JSON-RPC method."""
    from web3 import Web3, HTTPProvider

    class ReadOnlyHTTPProvider(HTTPProvider):
        def make_request(self, method, params):
            if str(method) not in ALLOWED_RPC_METHODS:
                raise PermissionError(f"read-only provider refused RPC method {method!r}")
            return super().make_request(method, params)

    return Web3(ReadOnlyHTTPProvider(rpc, request_kwargs={"timeout": timeout}))


def main():
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--timeout", type=float, default=5.0)
    ap.add_argument("--run", default=DEFAULT_RUN)
    args = ap.parse_args()
    out = _base(args.rpc, args.run)
    if args.run not in EXPECTED_CONTRACTS:
        out["reason"] = f"run refused: {args.run!r} (only {sorted(EXPECTED_CONTRACTS)})"
        return _emit(out)
    expected = EXPECTED_CONTRACTS[args.run]

    # ---- RPC endpoint allow-list (host AND port)
    parsed = urlparse(args.rpc)
    host = parsed.hostname
    try:
        port = parsed.port
    except ValueError:
        port = None
    if parsed.scheme not in ("http", "https") or host not in ALLOWED_HOSTS or port != ALLOWED_PORT:
        out["reason"] = (f"RPC endpoint refused: host={host!r} port={port!r} "
                         f"(only 127.0.0.1:{ALLOWED_PORT} / localhost:{ALLOWED_PORT})")
        return _emit(out)

    # ---- canonical deployment file
    dep_path = os.path.join(PROJECT_ROOT, deployment_rel(args.run))
    try:
        with open(dep_path, "rb") as f:
            raw = f.read()
        out["deployment_sha256"] = hashlib.sha256(raw).hexdigest()
        dep = json.loads(raw.decode("utf-8"))
        address = dep["contract_address"]
        abi = dep["abi"]
        if isinstance(abi, str):
            abi = json.loads(abi)
    except Exception as e:
        out["reason"] = f"deployment file unreadable: {type(e).__name__}: {e}"
        return _emit(out)
    if str(address).lower() != expected.lower():
        out["reason"] = f"unexpected contract address {address} (expected {expected})"
        return _emit(out)
    out["contract_address"] = expected

    view_ok = {e["name"] for e in abi
               if e.get("type") == "function" and e.get("stateMutability") in ("view", "pure")}
    missing = sorted(ALLOWED_VIEW_FUNCTIONS - view_ok)
    if missing:
        out["reason"] = f"ABI does not declare these as view/pure: {missing}"
        return _emit(out)

    # ---- web3 with a read-only provider
    try:
        from web3 import Web3
        w3 = build_readonly_web3(args.rpc, args.timeout)
    except Exception as e:
        out["reason"] = f"web3 unavailable in this interpreter: {type(e).__name__}: {e}"
        return _emit(out)
    try:
        connected = bool(w3.is_connected())
    except Exception as e:
        connected = False
        out["reason"] = f"connection error: {type(e).__name__}: {e}"
    if not connected:
        out["status"] = "OFFLINE"
        out["reason"] = out["reason"] or f"no answer from {args.rpc}"
        return _emit(out)

    try:
        out["client_version"] = w3.client_version
        out["chain_id"] = int(w3.eth.chain_id)
    except Exception as e:
        out["reason"] = f"chain id read failed: {type(e).__name__}: {e}"
        return _emit(out)
    if out["chain_id"] != EXPECTED_CHAIN_ID:
        out["reason"] = (f"wrong chain: chain_id={out['chain_id']} "
                         f"(expected {EXPECTED_CHAIN_ID}) -> contract NOT read")
        return _emit(out)
    try:
        block = int(w3.eth.block_number)
        out["block_number"] = block
        caddr = Web3.to_checksum_address(expected)
        out["code_present"] = len(w3.eth.get_code(caddr, block_identifier=block)) > 0
    except Exception as e:
        out["reason"] = f"chain read failed: {type(e).__name__}: {e}"
        return _emit(out)
    if not out["code_present"]:
        out["reason"] = f"no contract code at {expected} on this chain (block {block})"
        return _emit(out)

    contract = w3.eth.contract(address=caddr, abi=abi)

    def call(name, *a):
        if name not in ALLOWED_VIEW_FUNCTIONS or name not in view_ok:
            raise PermissionError(f"function {name!r} not allowed")
        try:
            return getattr(contract.functions, name)(*a).call(block_identifier=block)
        except Exception as e:
            out["call_errors"].append(f"{name}{a}: {type(e).__name__}: {str(e)[:120]}")
            return None

    cur = call("currentRound")
    out["current_round"] = int(cur) if cur is not None else None
    if out["current_round"] is None:
        out["reason"] = "currentRound() unreadable"
        return _emit(out)

    for r in range(1, min(out["current_round"], MAX_ROUNDS) + 1):
        rec = {}
        for g in PER_ROUND:
            v = call(g, r)
            rec[g] = _hex(v) if g in ("roundGlobalModelHash", "roundMerkleRoot") else (
                int(v) if v is not None else None)
        out["rounds"][str(r)] = rec

    agents = call("getAgents") or []
    for addr in agents:
        a = Web3.to_checksum_address(addr)
        t = call("getTrust", a)
        x = call("isExcluded", a)
        active = {}
        for r in range(1, min(out["current_round"], MAX_ROUNDS) + 1):
            v = call("wasActiveInRound", r, a)
            active[str(r)] = bool(v) if v is not None else None
        out["agents"].append({
            "address": a,
            "trust": int(t) if t is not None else None,
            "excluded": bool(x) if x is not None else None,
            "active_in_round": active,
        })

    out["ok"] = not out["call_errors"]
    out["status"] = "ON-CHAIN READ-ONLY" if out["ok"] else "NON CONFIRMÉ"
    if out["call_errors"]:
        out["reason"] = f"{len(out['call_errors'])} view call(s) failed"
    return _emit(out)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # last-resort: still strict JSON, never a value
        o = _base(None)
        o["reason"] = f"unexpected error: {type(e).__name__}: {e}"
        _emit(o)
