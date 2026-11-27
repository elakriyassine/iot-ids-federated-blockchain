"""
Live state of the v2 chain for the console banner: READ-ONLY JSON-RPC on 127.0.0.1:18545.

Only the methods of READ_METHODS can be sent (block number, chain id, QBFT validators): no transaction, no key, no
account. The verification of the run contract itself stays with the validated dashboard reader (chain_bridge, .call()
only). Configuration values (chain id of the genesis, validators of the compose file) are read in the project files.
"""
import http.client
import json
import re
import socket
import time
from pathlib import Path

HOST, PORT = "127.0.0.1", 18545
READ_METHODS = ("eth_blockNumber", "eth_chainId", "qbft_getValidatorsByBlockNumber")
TIMEOUT_S = 1.5
PROBE_S = 0.3
ROOT = Path(__file__).resolve().parents[2]
GENESIS_REL = "docker/besu/genesis.json"
BESU_COMPOSE_REL = "docker/besu/docker-compose-besu.yml"


def rpc(method: str, params=None, timeout: float = TIMEOUT_S):
    if method not in READ_METHODS:
        raise ValueError(f"méthode refusée (lecture seule) : {method}")
    c = http.client.HTTPConnection(HOST, PORT, timeout=timeout)
    try:
        c.request("POST", "/", body=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                                               "params": list(params or [])}),
                  headers={"Content-Type": "application/json"})
        r = json.loads(c.getresponse().read().decode("utf-8"))
    finally:
        c.close()
    if "error" in r:
        raise RuntimeError(r["error"])
    return r["result"]


def config() -> dict:
    """Chain id of the genesis and validator containers declared in the compose file (configuration)."""
    genesis = json.loads((ROOT / GENESIS_REL).read_text(encoding="utf-8"))
    validators = re.findall(r"(?m)^\s+container_name:\s*(v2-besu-validator-\d+)\s*$",
                            (ROOT / BESU_COMPOSE_REL).read_text(encoding="utf-8"))
    return {"chain_id": int(genesis["config"]["chainId"]), "validators": len(validators)}


def read_state(timeout: float = TIMEOUT_S) -> dict:
    """{ok, block, chain_id, validators, at}: ok False (with the time) if the chain does not answer."""
    at = time.strftime("%H:%M:%S")
    try:
        with socket.create_connection((HOST, PORT), timeout=PROBE_S):      # closed port: answer at once
            pass
        block = int(rpc("eth_blockNumber", timeout=timeout), 16)
        chain_id = int(rpc("eth_chainId", timeout=timeout), 16)
        validators = len(rpc("qbft_getValidatorsByBlockNumber", ["latest"], timeout=timeout))
        return {"ok": True, "block": block, "chain_id": chain_id, "validators": validators, "at": at}
    except Exception as e:
        return {"ok": False, "block": None, "chain_id": None, "validators": None, "at": at,
                "reason": f"{type(e).__name__}"}
