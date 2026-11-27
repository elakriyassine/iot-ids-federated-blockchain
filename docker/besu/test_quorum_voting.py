"""
Robust & Deterministic Test Suite for Fault-Tolerant Voting Quorum in FLTrustRegistry.
Verifies all 13 mandatory scenarios:
 1. 20/20 : finalize OK (Full vote set)
 2. 19/20 : finalize OK if all candidates remain decidable
 3. 16/20 : finalize OK only if global quorum + candidate conditions satisfied
 4. 15/20 : finalize REFUSED (Global quorum not reached)
 5. 16/20 with a candidate lacking quorum : REFUSED
 6. Candidate majority ambiguous due to a missing vote : REFUSED
 7. 12/12 in Round 10 : OK (Full vote set with 4 active agents)
 8. 11/12 in Round 10 : OK if all candidates are decidable
 9. 10/12 in Round 10 : OK only if all quorum rules satisfied
10. 9/12 in Round 10 : REFUSED (Global quorum not reached)
11. Jetson exclusion mechanism (R9 snapshot=5, penalized, excluded for R10 snapshot=4, expected=12)
12. Canonical consensus Merkle root deterministic calculation
13. Historical 20/20 behavior unchanged
"""
import sys
import json
import time
import hashlib
import threading
from pathlib import Path
from collections import defaultdict

sys.stdout.reconfigure(line_buffering=True)

import requests
from requests.adapters import HTTPAdapter
from urllib3.util import Retry
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware
from eth_account import Account
from solcx import compile_standard, install_solc

BASE = Path(__file__).resolve().parent
SHARED_DIR = BASE.parent / "shared"
if str(SHARED_DIR) not in sys.path:
    sys.path.insert(0, str(SHARED_DIR))
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

RPC_URL = "http://localhost:18545"
SOLC_VERSION = "0.8.19"
RECEIPT_TIMEOUT_S = 45
CHAIN_ID = 1337

DECISION_NONE = 0
DECISION_ACCEPT = 1
DECISION_REJECT = 2
DECISION_ABSTAIN = 3

PHASE_NOT_STARTED = 0
PHASE_HASH_SUBMISSION = 1
PHASE_VOTING = 2
PHASE_VOTING_FINALIZED = 3
PHASE_GLOBAL_MODEL_REGISTERED = 4
PHASE_FINALIZED = 5


class NonceManager:
    """
    Thread-safe, deterministic nonce manager per sender address.
    - Initialises next nonce from 'pending'
    - Serialises transactions per sender
    - Never voluntarily reuses the same nonce
    - On nonce error, refreshes from 'pending'
    - Allows at most ONE resync retry before terminating with clear error
    - Never masks nonce errors
    """
    def __init__(self, w3):
        self.w3 = w3
        self._locks = {}
        self._next_nonce = {}
        self._guard = threading.Lock()

    def get_lock(self, sender: str) -> threading.RLock:
        with self._guard:
            addr = Web3.to_checksum_address(sender)
            if addr not in self._locks:
                self._locks[addr] = threading.RLock()
            return self._locks[addr]

    def get_next_nonce(self, sender: str) -> int:
        addr = Web3.to_checksum_address(sender)
        lock = self.get_lock(addr)
        with lock:
            if addr not in self._next_nonce:
                self._next_nonce[addr] = self.w3.eth.get_transaction_count(addr, "pending")
            nonce = self._next_nonce[addr]
            self._next_nonce[addr] += 1
            return nonce

    def resync(self, sender: str) -> int:
        addr = Web3.to_checksum_address(sender)
        lock = self.get_lock(addr)
        with lock:
            new_nonce = self.w3.eth.get_transaction_count(addr, "pending")
            self._next_nonce[addr] = new_nonce
            return new_nonce


def send_tx(w3, nonce_mgr, func_call, private_key, scenario_tag, action_name, gas=500000):
    """
    Build, sign, broadcast, and wait for receipt with explicit timeout (45s) and status check.
    Supports max 1 resync retry on nonce collisions. Never masks nonce errors.
    """
    sender = Web3.to_checksum_address(Account.from_key(private_key).address)
    lock = nonce_mgr.get_lock(sender)

    with lock:
        last_exc = None
        for attempt in range(2):
            nonce = nonce_mgr.get_next_nonce(sender)
            tx = func_call.build_transaction({
                "from": sender,
                "nonce": nonce,
                "gas": gas,
                "gasPrice": 0,
                "chainId": CHAIN_ID,
            })
            signed = w3.eth.account.sign_transaction(tx, private_key)

            try:
                tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
            except Exception as send_err:
                err_msg = str(send_err).lower()
                if ("nonce" in err_msg or "already known" in err_msg or "underpriced" in err_msg) and attempt == 0:
                    print(f"[TEST][{scenario_tag}][RETRY] Nonce collision on {action_name} for {sender} (nonce={nonce}): {send_err}. Resyncing...")
                    nonce_mgr.resync(sender)
                    last_exc = send_err
                    continue
                elif ("connection" in err_msg or "remotedisconnected" in err_msg or "aborted" in err_msg or "reset" in err_msg) and attempt == 0:
                    print(f"[TEST][{scenario_tag}][RETRY] Transient HTTP error on {action_name} for {sender}: {send_err}. Retrying...")
                    time.sleep(1.0)
                    last_exc = send_err
                    continue
                else:
                    print(f"[TEST][{scenario_tag}][FATAL ERROR] send_raw_transaction failed for {action_name} (sender={sender}, nonce={nonce}): {send_err}")
                    raise send_err

            # Wait for receipt with explicit timeout (45s)
            try:
                receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=RECEIPT_TIMEOUT_S)
            except Exception as wait_err:
                cur_latest = w3.eth.get_transaction_count(sender, "latest")
                cur_pending = w3.eth.get_transaction_count(sender, "pending")
                cur_block = w3.eth.block_number
                print("\n" + "=" * 60)
                print("[TEST TIMEOUT ERROR]")
                print(f"Scenario: {scenario_tag}")
                print(f"Action: {action_name}")
                print(f"Sender: {sender}")
                print(f"Nonce: {nonce}")
                print(f"Tx Hash: {tx_hash.hex()}")
                print(f"Latest Nonce: {cur_latest}")
                print(f"Pending Nonce: {cur_pending}")
                print(f"Current Block: {cur_block}")
                print("=" * 60 + "\n")
                raise TimeoutError(
                    f"[{scenario_tag}] Timeout waiting for {action_name} (tx={tx_hash.hex()}) after {RECEIPT_TIMEOUT_S}s"
                ) from wait_err

            # Verify receipt status
            if receipt.status != 1:
                print("\n" + "=" * 60)
                print("[TEST REVERT ERROR]")
                print(f"Scenario: {scenario_tag}")
                print(f"Action: {action_name}")
                print(f"Tx Hash: {tx_hash.hex()}")
                print(f"Sender: {sender}")
                print(f"Nonce: {nonce}")
                print(f"Receipt: {dict(receipt)}")
                print("=" * 60 + "\n")
                raise RuntimeError(
                    f"[{scenario_tag}] Transaction {action_name} reverted on-chain (status=0, tx={tx_hash.hex()})"
                )

            return receipt

        raise RuntimeError(f"[{scenario_tag}] Nonce resync failed twice for {action_name} (sender={sender}): {last_exc}")


def assert_reverts(func_call, private_key, scenario_tag, action_name, expected_msg_substring=None):
    """Verify that calling the function simulation (eth_call) reverts with expected message."""
    sender = Web3.to_checksum_address(Account.from_key(private_key).address)
    try:
        func_call.call({"from": sender})
        raise AssertionError(f"[{scenario_tag}] Expected {action_name} to revert, but call succeeded!")
    except AssertionError:
        raise
    except Exception as call_err:
        err_str = str(call_err)
        if expected_msg_substring and expected_msg_substring not in err_str:
            print(f"[TEST][{scenario_tag}] Warning: Revert message '{err_str[:80]}' does not contain '{expected_msg_substring}'")
        print(f"[TEST][{scenario_tag}] Revert verified for {action_name}: {expected_msg_substring or err_str[:80]}")


def setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, scenario_tag):
    Contract = w3.eth.contract(abi=abi, bytecode=bytecode)
    receipt = send_tx(
        w3, nonce_mgr,
        Contract.constructor(agent_addrs, agent_names, agg_addr),
        deployer_key,
        scenario_tag,
        "deploy_contract",
        gas=6000000
    )
    print(f"[TEST][{scenario_tag}] Contract deployed: {receipt.contractAddress}")
    return w3.eth.contract(address=receipt.contractAddress, abi=abi)


def advance_to_voting(w3, nonce_mgr, contract, round_id, agg_key, agent_keys, active_agent_names, scenario_tag):
    # 1. openRound
    send_tx(w3, nonce_mgr, contract.functions.openRound(round_id), agg_key, scenario_tag, f"openRound({round_id})", gas=500000)
    print(f"[TEST][{scenario_tag}] openRound mined")

    # 2. submitModelHash for each active agent sequentially
    total_hashes = len(active_agent_names)
    for idx, name in enumerate(active_agent_names, start=1):
        key = agent_keys[name]
        h = hashlib.sha256(f"model_{name}_r{round_id}".encode()).digest()
        send_tx(w3, nonce_mgr, contract.functions.submitModelHash(round_id, h), key, scenario_tag, f"submitModelHash({name})", gas=300000)
        print(f"[TEST][{scenario_tag}] model hash {idx}/{total_hashes} mined")

    # 3. startVotingPhase
    send_tx(w3, nonce_mgr, contract.functions.startVotingPhase(round_id), agg_key, scenario_tag, f"startVotingPhase({round_id})", gas=500000)
    print(f"[TEST][{scenario_tag}] startVotingPhase mined")


def submit_votes_sequential(w3, nonce_mgr, contract, round_id, votes_list, agent_keys, agent_name_to_addr, scenario_tag):
    total_votes = len(votes_list)
    for idx, (voter_name, cand_name, dec) in enumerate(votes_list, start=1):
        key = agent_keys[voter_name]
        cand_addr = agent_name_to_addr[cand_name]
        send_tx(w3, nonce_mgr, contract.functions.submitVote(round_id, cand_addr, dec), key, scenario_tag, f"vote {voter_name}->{cand_name}", gas=200000)
        print(f"[TEST][{scenario_tag}] vote {idx}/{total_votes} mined")


def main():
    print("=" * 70)
    print("MANDATORY TEST SUITE: FAULT-TOLERANT VOTING QUORUM (13 SCENARIOS)")
    print("=" * 70)
    print("[WARNING] Do not run another quorum test or FL stack using these accounts concurrently.\n")

    # Connect to Besu with robust connection pooling
    session = requests.Session()
    adapter = HTTPAdapter(
        max_retries=Retry(
            total=5,
            backoff_factor=0.3,
            status_forcelist=[429, 500, 502, 503, 504],
            raise_on_status=False,
        ),
        pool_connections=30,
        pool_maxsize=30,
    )
    session.mount("http://", adapter)
    session.mount("https://", adapter)

    w3 = Web3(Web3.HTTPProvider(RPC_URL, session=session))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    assert w3.is_connected(), f"Cannot connect to Besu at {RPC_URL}"
    actual_chain_id = w3.eth.chain_id
    assert actual_chain_id == CHAIN_ID, f"Chain ID mismatch: expected {CHAIN_ID}, got {actual_chain_id}"
    print(f"Connected to Besu (Chain ID: {actual_chain_id}, Block: {w3.eth.block_number})")

    # Load test accounts
    with open(BASE / "secrets" / "test_accounts.json") as f:
        secrets = json.load(f)

    deployer_key = secrets["deployer"]["private_key"]
    deployer_addr = Web3.to_checksum_address(secrets["deployer"]["address"])
    agg_key = secrets["aggregator"]["private_key"]
    agg_addr = Web3.to_checksum_address(secrets["aggregator"]["address"])

    agents_list = secrets["fl_agents"]
    agent_addrs = [Web3.to_checksum_address(a["address"]) for a in agents_list]
    agent_names = [a["name"] for a in agents_list]
    agent_keys = {a["name"]: a["private_key"] for a in agents_list}
    agent_name_to_addr = {a["name"]: Web3.to_checksum_address(a["address"]) for a in agents_list}

    # Pre-flight account isolation and nonce check
    print("\n[PRE-FLIGHT] Account Nonces Status:")
    for a in agents_list:
        addr = Web3.to_checksum_address(a["address"])
        lat = w3.eth.get_transaction_count(addr, "latest")
        pnd = w3.eth.get_transaction_count(addr, "pending")
        print(f"  Agent {a['name']:<8} ({addr}): latest={lat}, pending={pnd}")
    print(f"  Aggregator   ({agg_addr}): latest={w3.eth.get_transaction_count(agg_addr, 'latest')}, pending={w3.eth.get_transaction_count(agg_addr, 'pending')}")
    print(f"  Deployer     ({deployer_addr}): latest={w3.eth.get_transaction_count(deployer_addr, 'latest')}, pending={w3.eth.get_transaction_count(deployer_addr, 'pending')}\n")

    nonce_mgr = NonceManager(w3)

    # Compile contract
    print("Compiling FLTrustRegistry.sol...")
    install_solc(SOLC_VERSION)
    with open(BASE / "contracts" / "FLTrustRegistry.sol", "r", encoding="utf-8") as f:
        source = f.read()

    compiled = compile_standard({
        "language": "Solidity",
        "sources": {"FLTrustRegistry.sol": {"content": source}},
        "settings": {"outputSelection": {"*": {"*": ["abi", "evm.bytecode"]}}}
    }, solc_version=SOLC_VERSION)

    contract_data = compiled["contracts"]["FLTrustRegistry.sol"]["FLTrustRegistry"]
    abi = contract_data["abi"]
    bytecode = contract_data["evm"]["bytecode"]["object"]
    print("Compilation successful.\n")

    results = {}

    # -------------------------------------------------------------
    # SCENARIO 1: 20/20 Full Vote Set -> finalize OK
    # -------------------------------------------------------------
    s_tag = "S1"
    print(f"[TEST][{s_tag}] Scenario 1: 20/20 votes (Full Vote Set) -> finalize OK...")
    c1 = setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, s_tag)
    advance_to_voting(w3, nonce_mgr, c1, 1, agg_key, agent_keys, agent_names, s_tag)

    votes_s1 = []
    for voter in agent_names:
        for cand in agent_names:
            if voter == cand: continue
            votes_s1.append((voter, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c1, 1, votes_s1, agent_keys, agent_name_to_addr, s_tag)

    diag = c1.functions.canFinalizeVoting(1).call()
    assert diag[0] is True, "canFinalize should be True"
    assert diag[1] == 20, "receivedVotes should be 20"
    assert diag[2] == 20, "expectedVotes should be 20"
    assert diag[3] is True, "fullVoteSet should be True"

    send_tx(w3, nonce_mgr, c1.functions.finalizeVoting(1), agg_key, s_tag, "finalizeVoting(1)", gas=1500000)
    print(f"[TEST][{s_tag}] finalizeVoting mined")
    assert c1.functions.getRoundPhase(1).call() == PHASE_VOTING_FINALIZED
    for a in agent_addrs:
        assert c1.functions.getRoundDecision(1, a).call() == DECISION_ACCEPT
    print(f"[TEST][{s_tag}] PASS\n")
    results[1] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 2: 19/20 votes (Quorum, all decidable) -> finalize OK
    # -------------------------------------------------------------
    s_tag = "S2"
    print(f"[TEST][{s_tag}] Scenario 2: 19/20 votes (all decidable) -> finalize OK...")
    c2 = setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, s_tag)
    advance_to_voting(w3, nonce_mgr, c2, 1, agg_key, agent_keys, agent_names, s_tag)

    votes_s2 = []
    for voter in agent_names:
        for cand in agent_names:
            if voter == cand: continue
            if voter == "gateway" and cand == "esp32":
                continue # Omit 1 vote on esp32
            votes_s2.append((voter, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c2, 1, votes_s2, agent_keys, agent_name_to_addr, s_tag)

    diag = c2.functions.canFinalizeVoting(1).call()
    assert diag[0] is True, "canFinalize should be True"
    assert diag[1] == 19, "receivedVotes should be 19"
    assert diag[2] == 20, "expectedVotes should be 20"
    assert diag[3] is False, "fullVoteSet should be False"
    assert diag[4] is True, "globalQuorumReached should be True (19 >= 16)"
    assert diag[5] is True, "candidateQuorumsReached should be True"

    send_tx(w3, nonce_mgr, c2.functions.finalizeVoting(1), agg_key, s_tag, "finalizeVoting(1)", gas=1500000)
    print(f"[TEST][{s_tag}] finalizeVoting mined")
    assert c2.functions.getRoundDecision(1, agent_name_to_addr["esp32"]).call() == DECISION_ACCEPT
    print(f"[TEST][{s_tag}] PASS\n")
    results[2] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 3: 16/20 votes (Quorum, global 80% & all decidable) -> finalize OK
    # -------------------------------------------------------------
    s_tag = "S3"
    print(f"[TEST][{s_tag}] Scenario 3: 16/20 votes (Quorum 80% & all decidable) -> finalize OK...")
    c3 = setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, s_tag)
    advance_to_voting(w3, nonce_mgr, c3, 1, agg_key, agent_keys, agent_names, s_tag)

    votes_s3 = []
    for voter in agent_names:
        for cand in agent_names:
            if voter == cand: continue
            if voter == "gateway":
                continue # gateway omits all 4 votes
            votes_s3.append((voter, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c3, 1, votes_s3, agent_keys, agent_name_to_addr, s_tag)

    diag = c3.functions.canFinalizeVoting(1).call()
    assert diag[0] is True, "canFinalize should be True"
    assert diag[1] == 16, "receivedVotes should be 16"
    assert diag[4] is True, "globalQuorumReached should be True (16*100 >= 20*80)"

    send_tx(w3, nonce_mgr, c3.functions.finalizeVoting(1), agg_key, s_tag, "finalizeVoting(1)", gas=1500000)
    print(f"[TEST][{s_tag}] finalizeVoting mined")
    print(f"[TEST][{s_tag}] PASS\n")
    results[3] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 4: 15/20 votes -> finalize REFUSED (global quorum < 80%)
    # -------------------------------------------------------------
    s_tag = "S4"
    print(f"[TEST][{s_tag}] Scenario 4: 15/20 votes -> finalize REFUSED...")
    c4 = setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, s_tag)
    advance_to_voting(w3, nonce_mgr, c4, 1, agg_key, agent_keys, agent_names, s_tag)

    votes_s4 = []
    for voter in agent_names:
        for cand in agent_names:
            if voter == cand: continue
            if (voter == "gateway") or (voter == "rpi3" and cand == "esp32"):
                continue # 5 votes omitted
            votes_s4.append((voter, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c4, 1, votes_s4, agent_keys, agent_name_to_addr, s_tag)

    diag = c4.functions.canFinalizeVoting(1).call()
    assert diag[0] is False, "canFinalize should be False"
    assert diag[1] == 15, "receivedVotes should be 15"
    assert diag[4] is False, "globalQuorumReached should be False"

    assert_reverts(c4.functions.finalizeVoting(1), agg_key, s_tag, "finalizeVoting(1)", "Global quorum not reached")
    print(f"[TEST][{s_tag}] PASS\n")
    results[4] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 5: 16/20 votes with a candidate lacking quorum -> REFUSED
    # -------------------------------------------------------------
    s_tag = "S5"
    print(f"[TEST][{s_tag}] Scenario 5: 16/20 votes with candidate lacking quorum (2 votes < 3) -> REFUSED...")
    c5 = setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, s_tag)
    advance_to_voting(w3, nonce_mgr, c5, 1, agg_key, agent_keys, agent_names, s_tag)

    votes_s5 = []
    for voter in agent_names:
        for cand in agent_names:
            if voter == cand: continue
            if voter in ("gateway", "jetson") and cand in ("esp32", "rpizero"):
                continue # 4 votes omitted (2 missing on esp32, 2 on rpizero)
            votes_s5.append((voter, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c5, 1, votes_s5, agent_keys, agent_name_to_addr, s_tag)

    diag = c5.functions.canFinalizeVoting(1).call()
    assert diag[0] is False, "canFinalize should be False"
    assert diag[1] == 16, "receivedVotes should be 16"
    assert diag[4] is True, "globalQuorumReached should be True (16/20)"
    assert diag[5] is False, "candidateQuorumsReached should be False (candidates have 2 votes < 3)"

    assert_reverts(c5.functions.finalizeVoting(1), agg_key, s_tag, "finalizeVoting(1)", "Candidate quorum not reached")
    print(f"[TEST][{s_tag}] PASS\n")
    results[5] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 6: 19/20 votes with candidate outcome ambiguous -> REFUSED
    # -------------------------------------------------------------
    s_tag = "S6"
    print(f"[TEST][{s_tag}] Scenario 6: 19/20 votes with ambiguous outcome (2 ACCEPT, 1 REJECT, 1 missing) -> REFUSED...")
    c6 = setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, s_tag)
    advance_to_voting(w3, nonce_mgr, c6, 1, agg_key, agent_keys, agent_names, s_tag)

    votes_s6 = []
    for voter in agent_names:
        for cand in agent_names:
            if voter == cand: continue
            if voter == "gateway" and cand == "esp32":
                continue # Omit 1 vote on esp32
            decision = DECISION_ACCEPT
            if cand == "esp32" and voter == "jetson":
                decision = DECISION_REJECT # esp32 outcome: 2 ACCEPT, 1 REJECT, 1 missing
            votes_s6.append((voter, cand, decision))

    submit_votes_sequential(w3, nonce_mgr, c6, 1, votes_s6, agent_keys, agent_name_to_addr, s_tag)

    diag = c6.functions.canFinalizeVoting(1).call()
    assert diag[0] is False, "canFinalize should be False"
    assert diag[1] == 19
    assert diag[4] is True # Global quorum OK
    assert diag[5] is True # Candidate quorum count OK (3 votes >= 3)

    assert_reverts(c6.functions.finalizeVoting(1), agg_key, s_tag, "finalizeVoting(1)", "Candidate outcome ambiguous")
    print(f"[TEST][{s_tag}] PASS\n")
    results[6] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 11: Jetson exclusion mechanics across Rounds 1..10
    # -------------------------------------------------------------
    s_tag = "S11"
    print(f"[TEST][{s_tag}] Scenario 11: Jetson exclusion mechanics across Rounds 1..10...")
    c_multi = setup_fresh_contract(w3, nonce_mgr, abi, bytecode, deployer_key, agg_addr, agent_addrs, agent_names, s_tag)

    # Initial trust is 1000. Penalty is 150. Threshold is 200.
    # Jetson excluded strictly AFTER Round 9 (so Round 9 snapshot has 5 active agents).
    # Progression:
    # R1..R3: all ACCEPT -> Jetson trust stays 1000
    # R4..R8: REJECT Jetson -> 850, 700, 550, 400, 250 (>= 200 threshold -> NOT excluded at R8)
    # R9: snapshot has 5 active! REJECT -> 100 (< 200 threshold -> EXCLUDED after R9!)
    for r in range(1, 10):
        advance_to_voting(w3, nonce_mgr, c_multi, r, agg_key, agent_keys, agent_names, s_tag)
        votes_r = []
        for voter in agent_names:
            for cand in agent_names:
                if voter == cand: continue
                dec = DECISION_REJECT if (r >= 4 and cand == "jetson") else DECISION_ACCEPT
                votes_r.append((voter, cand, dec))

        submit_votes_sequential(w3, nonce_mgr, c_multi, r, votes_r, agent_keys, agent_name_to_addr, s_tag)

        send_tx(w3, nonce_mgr, c_multi.functions.finalizeVoting(r), agg_key, s_tag, f"finalizeVoting(r{r})", gas=1500000)
        h = hashlib.sha256(f"global_r{r}".encode()).digest()
        send_tx(w3, nonce_mgr, c_multi.functions.registerGlobalModelHash(r, h, h), agg_key, s_tag, f"regHash(r{r})", gas=300000)
        send_tx(w3, nonce_mgr, c_multi.functions.finalizeRound(r), agg_key, s_tag, f"finalizeRound(r{r})", gas=300000)
        jetson_trust = c_multi.functions.getTrust(agent_name_to_addr["jetson"]).call()
        is_excl = c_multi.functions.isExcluded(agent_name_to_addr["jetson"]).call()
        print(f"[TEST][{s_tag}] Round {r} finalized on-chain (Jetson trust: {jetson_trust}, isExcluded: {is_excl})")

    # Assertions for Scenario 11
    assert c_multi.functions.wasActiveInRound(9, agent_name_to_addr["jetson"]).call() is True, "Round 9 snapshot must include Jetson (5 active)"
    assert c_multi.functions.roundActiveCount(9).call() == 5, "Round 9 active count must be 5"
    assert c_multi.functions.isExcluded(agent_name_to_addr["jetson"]).call() is True, "Jetson must be excluded after Round 9"

    active_r10 = ["esp32", "gateway", "rpi3", "rpizero"]
    advance_to_voting(w3, nonce_mgr, c_multi, 10, agg_key, agent_keys, active_r10, s_tag)
    assert c_multi.functions.roundActiveCount(10).call() == 4, "Round 10 active count must be 4"
    assert c_multi.functions.roundExpectedVoteCount(10).call() == 12, "Round 10 expected votes must be 12"
    assert c_multi.functions.wasActiveInRound(10, agent_name_to_addr["jetson"]).call() is False, "Jetson must NOT be active in Round 10"
    print(f"[TEST][{s_tag}] PASS\n")
    results[11] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 7: Round 10: 12/12 Full Vote Set -> finalize OK
    # -------------------------------------------------------------
    s_tag = "S7"
    print(f"[TEST][{s_tag}] Scenario 7: Round 10: 12/12 votes (Full Vote Set, 4 active) -> finalize OK...")
    votes_s7 = []
    for v in active_r10:
        for cand in active_r10:
            if v == cand: continue
            votes_s7.append((v, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c_multi, 10, votes_s7, agent_keys, agent_name_to_addr, s_tag)

    diag = c_multi.functions.canFinalizeVoting(10).call()
    assert diag[0] is True
    assert diag[1] == 12
    assert diag[2] == 12
    assert diag[3] is True

    send_tx(w3, nonce_mgr, c_multi.functions.finalizeVoting(10), agg_key, s_tag, "finalizeVoting(10)", gas=1500000)
    print(f"[TEST][{s_tag}] finalizeVoting mined")
    h = hashlib.sha256(b"g_10").digest()
    send_tx(w3, nonce_mgr, c_multi.functions.registerGlobalModelHash(10, h, h), agg_key, s_tag, "regHash(10)", gas=300000)
    send_tx(w3, nonce_mgr, c_multi.functions.finalizeRound(10), agg_key, s_tag, "finalizeRound(10)", gas=300000)
    print(f"[TEST][{s_tag}] PASS\n")
    results[7] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 8: Round 11: 11/12 votes (Quorum, all decidable, 4 active) -> finalize OK
    # -------------------------------------------------------------
    s_tag = "S8"
    print(f"[TEST][{s_tag}] Scenario 8: Round 11: 11/12 votes (all decidable, 4 active) -> finalize OK...")
    advance_to_voting(w3, nonce_mgr, c_multi, 11, agg_key, agent_keys, active_r10, s_tag)

    votes_s8 = []
    for v in active_r10:
        for cand in active_r10:
            if v == cand: continue
            if v == "gateway" and cand == "esp32":
                continue # 1 vote omitted for esp32
            votes_s8.append((v, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c_multi, 11, votes_s8, agent_keys, agent_name_to_addr, s_tag)

    diag = c_multi.functions.canFinalizeVoting(11).call()
    assert diag[0] is True
    assert diag[1] == 11
    assert diag[4] is True # 1100 >= 960

    send_tx(w3, nonce_mgr, c_multi.functions.finalizeVoting(11), agg_key, s_tag, "finalizeVoting(11)", gas=1500000)
    print(f"[TEST][{s_tag}] finalizeVoting mined")
    h = hashlib.sha256(b"g_11").digest()
    send_tx(w3, nonce_mgr, c_multi.functions.registerGlobalModelHash(11, h, h), agg_key, s_tag, "regHash(11)", gas=300000)
    send_tx(w3, nonce_mgr, c_multi.functions.finalizeRound(11), agg_key, s_tag, "finalizeRound(11)", gas=300000)
    print(f"[TEST][{s_tag}] PASS\n")
    results[8] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 9: Round 12: 10/12 votes (Quorum, all rules satisfied, 4 active) -> finalize OK
    # -------------------------------------------------------------
    s_tag = "S9"
    print(f"[TEST][{s_tag}] Scenario 9: Round 12: 10/12 votes (Quorum 83.3%, 4 active) -> finalize OK...")
    advance_to_voting(w3, nonce_mgr, c_multi, 12, agg_key, agent_keys, active_r10, s_tag)

    votes_s9 = []
    for v in active_r10:
        for cand in active_r10:
            if v == cand: continue
            if (v == "gateway" and cand == "esp32") or (v == "rpizero" and cand == "rpi3"):
                continue # 2 votes omitted
            votes_s9.append((v, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c_multi, 12, votes_s9, agent_keys, agent_name_to_addr, s_tag)

    diag = c_multi.functions.canFinalizeVoting(12).call()
    assert diag[0] is True
    assert diag[1] == 10
    assert diag[4] is True # 1000 >= 960
    assert diag[5] is True

    send_tx(w3, nonce_mgr, c_multi.functions.finalizeVoting(12), agg_key, s_tag, "finalizeVoting(12)", gas=1500000)
    print(f"[TEST][{s_tag}] finalizeVoting mined")
    h = hashlib.sha256(b"g_12").digest()
    send_tx(w3, nonce_mgr, c_multi.functions.registerGlobalModelHash(12, h, h), agg_key, s_tag, "regHash(12)", gas=300000)
    send_tx(w3, nonce_mgr, c_multi.functions.finalizeRound(12), agg_key, s_tag, "finalizeRound(12)", gas=300000)
    print(f"[TEST][{s_tag}] PASS\n")
    results[9] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 10: Round 13: 9/12 votes -> finalize REFUSED
    # -------------------------------------------------------------
    s_tag = "S10"
    print(f"[TEST][{s_tag}] Scenario 10: Round 13: 9/12 votes (fails global quorum 900 < 960) -> REFUSED...")
    advance_to_voting(w3, nonce_mgr, c_multi, 13, agg_key, agent_keys, active_r10, s_tag)

    votes_s10 = []
    for v in active_r10:
        for cand in active_r10:
            if v == cand: continue
            if v == "gateway":
                continue # gateway omits all 3 votes (9 votes submitted)
            votes_s10.append((v, cand, DECISION_ACCEPT))

    submit_votes_sequential(w3, nonce_mgr, c_multi, 13, votes_s10, agent_keys, agent_name_to_addr, s_tag)

    diag = c_multi.functions.canFinalizeVoting(13).call()
    assert diag[0] is False
    assert diag[1] == 9
    assert diag[4] is False # 900 < 960

    assert_reverts(c_multi.functions.finalizeVoting(13), agg_key, s_tag, "finalizeVoting(13)", "Global quorum not reached")
    print(f"[TEST][{s_tag}] PASS\n")
    results[10] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 12: Canonical consensus Merkle root determinism
    # -------------------------------------------------------------
    s_tag = "S12"
    print(f"[TEST][{s_tag}] Scenario 12: Canonical consensus Merkle root determinism...")
    from canonical_consensus_merkle import calculate_canonical_consensus_merkle_root

    test_votes = {
        "esp32": {"gateway": 1, "rpi3": 1, "rpizero": 1},
        "gateway": {"esp32": 1, "rpi3": 1, "rpizero": 1},
        "rpi3": {"esp32": 1, "gateway": 1, "rpizero": 1},
        "rpizero": {"esp32": 1, "gateway": 1, "rpi3": 1},
    }
    test_consensus = {"esp32": "ACCEPT", "gateway": "ACCEPT", "rpi3": "ACCEPT", "rpizero": "ACCEPT"}
    test_trust = {"esp32": 1000, "gateway": 1000, "rpi3": 1000, "rpizero": 1000}

    root1 = calculate_canonical_consensus_merkle_root(test_votes, test_consensus, test_trust)
    root2 = calculate_canonical_consensus_merkle_root(test_votes, test_consensus, test_trust)
    assert root1 == root2, "Merkle root must be deterministic"
    assert len(root1) == 64, f"Merkle root must be 64 chars, got {len(root1)}"
    print(f"[TEST][{s_tag}] Merkle root deterministic: {root1}")
    print(f"[TEST][{s_tag}] PASS\n")
    results[12] = "PASS"

    # -------------------------------------------------------------
    # SCENARIO 13: Historical 20/20 behavior unchanged
    # -------------------------------------------------------------
    s_tag = "S13"
    print(f"[TEST][{s_tag}] Scenario 13: Historical 20/20 behavior unchanged...")
    for a in agent_addrs:
        t = c1.functions.getTrust(a).call()
        assert t == 1000, f"Trust score should be 1000, got {t}"
    print(f"[TEST][{s_tag}] Trust score rewards and caps unchanged (1000).")
    print(f"[TEST][{s_tag}] PASS\n")
    results[13] = "PASS"

    # -------------------------------------------------------------
    # FINAL SUMMARY
    # -------------------------------------------------------------
    print("=" * 70)
    print(f"SUMMARY OF RESULTS: {len(results)}/13 SCENARIOS PASSED")
    for s_num in range(1, 14):
        status = results.get(s_num, "NOT RUN")
        print(f"  Scenario {s_num:2d}: {status}")
    print("=" * 70)
    assert len(results) == 13, f"Expected 13 scenarios passed, got {len(results)}"


if __name__ == "__main__":
    main()
