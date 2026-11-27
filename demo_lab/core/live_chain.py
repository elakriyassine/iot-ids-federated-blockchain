"""
Fast read-only access to the FLTrustRegistry contract of ANY run, for the live page: batched JSON-RPC, verified
rounds kept in a cache, called from a background thread.

Same guards as dashboard/utils/besu_readonly_cli.py, whose list of 3 pinned runs cannot read a new run: closed list of
JSON-RPC methods in the only function that sends a request, closed list of view functions declared view / pure by the
ABI, host and port fixed by core/chain_live.py, chain id of the genesis, code present at the address. The address and the
ABI are read in the folder of the run. No account, no key, no signature, no transaction. The comparison of a value uses
the validated compare_live / verify_round_hash of the dashboard (through demo_soc.adapters.chain_bridge).

A round is compared with values that cannot move after its end: per-round getters of the contract and the events of the
round. Trust and exclusions come from the events (TrustUpdated, AgentExcluded), never from getTrust / isExcluded, whose
value changes as soon as finalizeVoting of the next round is mined.
"""
import http.client
import json
import re
import time

from demo_lab.core import chain_live

READ_METHODS = ("eth_blockNumber", "eth_chainId", "eth_getCode", "eth_call", "eth_getLogs", "eth_getTransactionReceipt",
                "eth_getTransactionByHash", "eth_getBlockByNumber", "qbft_getSignerMetrics",
                "qbft_getValidatorsByBlockNumber", "net_peerCount")
VIEW_FUNCTIONS = ("roundPhase", "roundVoteCount", "roundExpectedVoteCount", "roundActiveCount", "roundGlobalModelHash",
                  "roundMerkleRoot", "wasActiveInRound")
PER_ROUND = VIEW_FUNCTIONS[:-1]
EVENT_OF_TX = {"VotingFinalized": "finalizeVoting", "RoundOpened": "openRound", "ModelHashSubmitted": "submitModelHash",
               "VotingPhaseStarted": "startVotingPhase", "VoteSubmitted": "submitVote",
               "GlobalModelRegistered": "registerGlobalModelHash", "RoundFinalized": "finalizeRound"}
PHASE_FINALIZED = 5               # RoundPhase.FINALIZED of the contract (docker/fl_v2/chaine.py)
VOTE_NAMES = {1: "ACCEPT", 2: "REJECT", 3: "ABSTAIN"}
DECISION_NAMES = {1: "ACCEPTED", 2: "REJECTED", 3: "ABSTAIN"}
LOG_CHUNK = 2000                  # blocks of one eth_getLogs (Besu refuses a range that is too long)
BATCH_MAX = 500                   # requests of one JSON-RPC batch
TIMEOUT_S = 5.0
SLOW_READ_S = 30.0                # validators and peers change rarely
VERIFIED, MISMATCH = "ON-CHAIN VERIFIED", "MISMATCH"
NC = "NON CONFIRMÉ"
_ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")


class ChainUnavailable(RuntimeError):
    """The chain did not answer, or answered with an error; the message is sober."""


def http_transport(payload: list) -> list:
    """One HTTP request for one JSON-RPC batch, on the host and port of core/chain_live.py."""
    c = http.client.HTTPConnection(chain_live.HOST, chain_live.PORT, timeout=TIMEOUT_S)
    try:
        c.request("POST", "/", body=json.dumps(payload), headers={"Content-Type": "application/json"})
        return json.loads(c.getresponse().read().decode("utf-8"))
    finally:
        c.close()


class Rpc:
    """The only way out to the chain: closed list of read methods."""

    def __init__(self, transport=None):
        self.transport = transport or http_transport
        self.requests = 0

    def batch(self, calls: list) -> list:
        """calls = [(method, params)]; results in the same order. Any error raises ChainUnavailable."""
        for method, _ in calls:
            if method not in READ_METHODS:
                raise ValueError(f"méthode refusée (lecture seule) : {method}")
        results = []
        for start in range(0, len(calls), BATCH_MAX):
            part = calls[start:start + BATCH_MAX]
            payload = [{"jsonrpc": "2.0", "id": i, "method": m, "params": list(p)} for i, (m, p) in enumerate(part)]
            try:
                answers = self.transport(payload)
            except (OSError, ValueError, http.client.HTTPException) as e:
                raise ChainUnavailable(f"chaîne sans réponse ({type(e).__name__})") from None
            self.requests += 1
            if not isinstance(answers, list):
                raise ChainUnavailable("réponse de la chaîne illisible")
            by_id = {a.get("id"): a for a in answers}
            for i, (method, _) in enumerate(part):
                a = by_id.get(i)
                if a is None or "error" in a:
                    raise ChainUnavailable(f"{method} refusé par la chaîne")
                results.append(a["result"])
        return results

    def call(self, method: str, params=()):
        return self.batch([(method, params)])[0]


def _word(hexdata: str, i: int) -> str:
    return hexdata[64 * i:64 * (i + 1)]


def _decode(kind: str, word: str):
    if kind == "address":
        return "0x" + word[-40:]
    if kind == "bool":
        return int(word, 16) != 0
    if kind.startswith("bytes"):
        return word
    return int(word, 16)


def _encode(kind: str, value) -> str:
    if kind == "address":
        if not _ADDRESS.fullmatch(str(value)):
            raise ValueError("adresse refusée")
        return str(value)[2:].lower().rjust(64, "0")
    return format(int(value), "x").rjust(64, "0")


class ContractView:
    """ABI of the run: view functions and events, decoded by hand (only fixed-size types are read)."""

    def __init__(self, deployment: dict):
        from web3 import Web3
        self.address = str(deployment["contract_address"])
        if not _ADDRESS.fullmatch(self.address):
            raise ValueError("adresse de contrat refusée")
        self.first_block = int(deployment["block_number"])
        self.functions, self.events = {}, {}
        for e in deployment["abi"]:
            types = [i["type"] for i in e.get("inputs", [])]
            signature = f"{e.get('name')}({','.join(types)})"
            if e.get("type") == "function" and e.get("name") in VIEW_FUNCTIONS and e.get("stateMutability") in ("view", "pure"):
                self.functions[e["name"]] = {"selector": bytes(Web3.keccak(text=signature))[:4].hex(), "inputs": types,
                                             "output": e["outputs"][0]["type"]}
            elif e.get("type") == "event" and "string" not in types:
                self.events["0x" + bytes(Web3.keccak(text=signature)).hex()] = {"name": e["name"], "inputs": e["inputs"]}
        missing = sorted(set(VIEW_FUNCTIONS) - set(self.functions))
        if missing:
            raise ValueError(f"ABI : fonctions view absentes {missing}")

    def call(self, name: str, *args) -> tuple:
        if name not in VIEW_FUNCTIONS:
            raise ValueError(f"fonction refusée : {name}")
        f = self.functions[name]
        data = f["selector"] + "".join(_encode(k, v) for k, v in zip(f["inputs"], args))
        return "eth_call", ({"to": self.address, "data": "0x" + data}, "latest")

    def output(self, name: str, result: str):
        return _decode(self.functions[name]["output"], str(result)[2:])

    def decode_log(self, log: dict):
        ev = self.events.get(str(log["topics"][0]).lower()) if log.get("topics") else None
        if ev is None:
            return None
        topics, data, args, n = log["topics"][1:], str(log.get("data") or "0x")[2:], {}, 0
        for i in ev["inputs"]:
            if i["indexed"]:
                args[i["name"]] = _decode(i["type"], str(topics[0])[2:])
                topics = topics[1:]
            else:
                args[i["name"]] = _decode(i["type"], _word(data, n))
                n += 1
        return {"event": ev["name"], "args": args, "tx": str(log["transactionHash"]), "block": _int(log["blockNumber"])}


def _int(value) -> int:
    return int(value, 16) if isinstance(value, str) else int(value)


def _bridge():
    """Validated comparison functions of the dashboard (imported once, on the first verification)."""
    from demo_soc.adapters import chain_bridge
    return chain_bridge


def preload() -> None:
    """Imports of the first read, done ahead of it (core/live_system.preheat)."""
    from web3 import Web3  # noqa: F401
    _bridge()


class ChainReader:
    """State of the contract of one run. poll() reads only what is new; verify() only the rounds not verified yet."""

    def __init__(self, deployment: dict, rpc: Rpc, addresses: dict, agents, scale: int, compare=None, chain_id=None, validator_names=None):
        self.view, self.rpc, self.addresses, self.agents = ContractView(deployment), rpc, addresses, tuple(agents)
        self.scale, self.compare, self.chain_id = int(scale), compare, chain_id
        self.names = {str(a).lower(): n for n, a in addresses.items()}
        self.validator_names = {str(a).lower(): n for n, a in (validator_names or {}).items()}
        self.block_miner, self.proposed, self.block_time = {}, {}, {}
        self.first_at = {}                       # round -> time of its first verification, kept when it is verified again
        self.deploy_tx, self.deploy_gas = deployment.get("transaction_hash"), None
        self.next_block = self.view.first_block
        self.head = None
        self.checked = False
        self.logs, self.tx_rounds, self.receipts, self.tx_order, self.tx_events = [], {}, {}, [], {}
        self.verified, self.validators, self.peers, self._slow_at = {}, None, None, None

    def _check_contract(self):
        if self.chain_id is not None:
            found = _int(self.rpc.call("eth_chainId"))
            if found != self.chain_id:
                raise ChainUnavailable("autre chaîne que la chaîne v2")
        if str(self.rpc.call("eth_getCode", (self.view.address, "latest"))) in ("0x", "0x0", ""):
            raise ChainUnavailable("aucun contrat à cette adresse")
        self.checked = True

    def _read_slow(self):
        """Validators and peers: optional methods, read every SLOW_READ_S at most."""
        now = time.monotonic()
        if self._slow_at is not None and now - self._slow_at < SLOW_READ_S:
            return
        self._slow_at = now
        try:
            self.validators = len(self.rpc.call("qbft_getValidatorsByBlockNumber", ("latest",)))
            self.peers = _int(self.rpc.call("net_peerCount"))
        except ChainUnavailable:
            self.validators, self.peers = None, None

    def poll(self, to_block=None) -> None:
        """Last block, new events up to `to_block` (end of a finished run) and the receipts of the new transactions."""
        self.head = _int(self.rpc.call("eth_blockNumber"))
        if not self.checked:
            self._check_contract()
        self._read_slow()
        self._read_deployment()
        upper = self.head if to_block is None else min(self.head, int(to_block))
        if upper < self.next_block:
            if self.next_block > self.view.first_block and not self.proposed:      # a read that failed is tried again, also after the run
                self._read_proposers(self.next_block - 1)
            return
        ranges = [(a, min(a + LOG_CHUNK - 1, upper)) for a in range(self.next_block, upper + 1, LOG_CHUNK)]
        answers = self.rpc.batch([("eth_getLogs", ({"address": self.view.address, "fromBlock": hex(a), "toBlock": hex(b)},))
                                  for a, b in ranges])
        new = [d for logs in answers for d in map(self.view.decode_log, logs) if d]
        self.next_block = upper + 1
        self.logs += new
        for d in new:
            r = d["args"].get("roundId")
            if r is not None:
                self.tx_rounds[d["tx"]] = int(r)
            if d["tx"] not in self.tx_events:
                self.tx_order.append(d["tx"])
            self.tx_events.setdefault(d["tx"], set()).add(d["event"])
        missing = [t for t in self.tx_order if t not in self.receipts]
        if missing:
            for t, rc in zip(missing, self.rpc.batch([("eth_getTransactionReceipt", (t,)) for t in missing])):
                self.receipts[t] = {"gas": _int(rc["gasUsed"]), "block": _int(rc["blockNumber"]), "status": _int(rc["status"]),
                                    "sender": self.names.get(str(rc.get("from")).lower())}
        self._read_proposers(upper)

    def _read_deployment(self) -> None:
        """Gas of the deployment of the contract of the run, read once. Optional: left empty if the chain does not give it."""
        if self.deploy_gas is None and self.deploy_tx:
            tx = str(self.deploy_tx)
            try:
                receipt = self.rpc.call("eth_getTransactionReceipt", (tx if tx.startswith("0x") else "0x" + tx,))
                self.deploy_gas = _int(receipt["gasUsed"])
            except (ChainUnavailable, KeyError, TypeError, ValueError):
                pass

    def _read_proposers(self, upper: int) -> None:
        """Blocks proposed during the run and the proposer of each block holding a transaction. Optional reads: a chain that
        does not give them only leaves these numbers empty."""
        try:
            blocks = sorted({r["block"] for r in self.receipts.values()} - set(self.block_miner))
            if blocks:
                answers = self.rpc.batch([("eth_getBlockByNumber", (hex(b), False)) for b in blocks])
                self.block_miner.update({b: str(a["miner"]).lower() for b, a in zip(blocks, answers) if a})
                self.block_time.update({b: _int(a["timestamp"]) for b, a in zip(blocks, answers) if a and "timestamp" in a})     # seconds, written by the proposer
            rows = self.rpc.call("qbft_getSignerMetrics", (hex(self.view.first_block), hex(upper)))
            self.proposed = {str(r["address"]).lower(): _int(r["proposedBlockCount"]) for r in rows}
        except (ChainUnavailable, KeyError, TypeError, ValueError):
            pass

    def per_validator(self) -> list:
        """[{name, blocks, tx}]: blocks proposed during the run and transactions of the run each validator included."""
        tx = {}
        for r in self.transactions():
            m = self.block_miner.get(r["block"])
            tx[m] = tx[m] + 1 if m in tx else 1
        return [{"name": name, "blocks": self.proposed.get(a), "tx": tx[a] if a in tx else 0}
                for a, name in sorted(self.validator_names.items(), key=lambda x: x[1])]

    # -------------------------------------------------------------------------------------------- events, per round
    def _of(self, event: str, r=None) -> list:
        return [d for d in self.logs if d["event"] == event and (r is None or int(d["args"]["roundId"]) == int(r))]

    def round_finalized(self, r: int) -> bool:
        return bool(self._of("RoundFinalized", r))

    def updates(self, r: int) -> dict:
        return {self.names.get(str(d["args"]["agent"]).lower()): d["args"]["hash"] for d in self._of("ModelHashSubmitted", r)}

    def votes(self, r: int) -> dict:
        out = {}
        for d in self._of("VoteSubmitted", r):
            a = d["args"]
            out.setdefault(self.names.get(str(a["voter"]).lower()), {})[self.names.get(str(a["candidate"]).lower())] = \
                VOTE_NAMES.get(a["decision"])
        return out

    def decisions(self, r: int) -> dict:
        return {self.names.get(str(d["args"]["agent"]).lower()): DECISION_NAMES.get(d["args"]["result"])
                for d in self._of("ConsensusResult", r)}

    def trust_after(self, r: int) -> dict:
        """Trust (contract scale) at the end of round r, rebuilt from TrustUpdated (no roundId: round of its transaction)."""
        trust = {a: self.scale for a in self.agents}
        for d in self._of("TrustUpdated"):
            if self.tx_rounds.get(d["tx"], r + 1) <= r:
                trust[self.names.get(str(d["args"]["agent"]).lower())] = d["args"]["newTrust"]
        return trust

    def exclusions(self) -> list:
        """[{agent, round, block}]: the exclusions written on the chain, as the contract decided them."""
        return [{"agent": self.names.get(str(d["args"]["agent"]).lower()), "round": int(d["args"]["roundId"]), "block": d["block"]}
                for d in self._of("AgentExcluded")]

    def excluded(self, r: int) -> list:
        return [self.names.get(str(d["args"]["agent"]).lower()) for d in self._of("AgentExcluded", r)]

    def transactions(self) -> list:
        """One row per transaction of the run, in chain order: type, round, sender, block, gas, status, time of its block (None until read)."""
        rows = []
        for t in list(self.tx_order):
            kind = next((v for k, v in EVENT_OF_TX.items() if k in self.tx_events[t]), None)
            if kind and t in self.receipts:           # a receipt is read just after its events, by another thread
                rows.append({"tx": t, "type": kind, "round": self.tx_rounds.get(t), **self.receipts[t], "time": self.block_time.get(self.receipts[t]["block"])})
        return rows

    # ------------------------------------------------------------------------------------------------- verification
    def verify(self, blocks: list, recomputed_root, reconstructed=()) -> dict:
        """{round: result} for the finalized rounds of `blocks`. A verified round is never read again. `reconstructed`:
        rounds whose block was rebuilt from these same events (their hashes and votes would be compared with themselves)."""
        todo = [b for b in blocks if b["index"] not in self.verified and self.round_finalized(b["index"])]
        if not todo:
            return dict(self.verified)
        calls, keys = [], []
        for b in todo:
            r = b["index"]
            for name in PER_ROUND:
                calls.append(self.view.call(name, r))
                keys.append((r, name, None))
            for a in self.agents:
                calls.append(self.view.call("wasActiveInRound", r, self.addresses[a]))
                keys.append((r, "wasActiveInRound", a))
        answers = self.rpc.batch(calls)
        read = {}
        for (r, name, a), value in zip(keys, answers):
            read[(r, name, a)] = self.view.output(name, value)
        results = {}
        for b in todo:
            results[b["index"]] = self._compare_round(b, read, recomputed_root(b), b["index"] in set(reconstructed))
        for r, res in list(results.items()):
            if res["label"] == VERIFIED:
                if r in self.first_at:          # verified again (« Revérifier ») : its line keeps its time, the new reading is written apart
                    res = results[r] = {**res, "rechecked_at": res["at"], "at": self.first_at[r]}
                self.first_at.setdefault(r, res["at"])
                self.verified[r] = res
        return {**self.verified, **results}

    def _compare_round(self, block: dict, read: dict, root: str, reconstructed: bool) -> dict:
        fns = self.compare or _bridge()
        r, c = block["index"], block["contenu"]
        n = len(c["actifs"])
        rec = {name: read[(r, name, None)] for name in PER_ROUND}
        snapshot = {"ok": True, "status": "ON-CHAIN READ-ONLY", "rounds": {str(r): rec}}
        live = lambda value, local: fns.compare_live(snapshot, value, local)
        items = [("phase FINALIZED", live(rec["roundPhase"], PHASE_FINALIZED)),
                 ("racine de Merkle", fns.verify_round_hash(snapshot, r, "roundMerkleRoot", root)),
                 ("hash du modèle global", fns.verify_round_hash(snapshot, r, "roundGlobalModelHash", c["global_hash"])),
                 ("agents actifs", live(rec["roundActiveCount"], n)),
                 ("votes reçus", live(rec["roundVoteCount"], sum(len(v) for v in c["votes"].values()))),
                 ("votes attendus", live(rec["roundExpectedVoteCount"], n * (n - 1) if n > 1 else 0))]
        items += [(f"activité de {a}", live(read[(r, "wasActiveInRound", a)], a in c["actifs"])) for a in self.agents]
        decisions, trust = self.decisions(r), self.trust_after(r)
        items += [(f"décision sur {a}", live(decisions.get(a), c["consensus"][a])) for a in c["actifs"]]
        items += [(f"confiance de {a}", live(trust[a], round(c["confiance"][a] * self.scale))) for a in self.agents]
        items.append(("exclusions", live(sorted(self.excluded(r)), sorted(c["nouveaux_exclus"]))))
        if not reconstructed:
            updates, votes = self.updates(r), self.votes(r)
            items += [(f"hash du modèle de {a}", live(updates.get(a), c["updates"][a])) for a in c["actifs"]]
            items += [(f"vote {v} → {k}", live(votes.get(v, {}).get(k), d)) for v, vs in c["votes"].items() for k, d in vs.items()]
        labels = [x["label"] for _, x in items]
        label = MISMATCH if MISMATCH in labels else NC if NC in labels else VERIFIED
        return {"round": r, "label": label, "n_ok": labels.count(VERIFIED), "n": len(items),
                "differences": [name for name, x in items if x["label"] != VERIFIED], "at": time.time(),
                "merkle_root": rec["roundMerkleRoot"], "reconstructed": reconstructed}
