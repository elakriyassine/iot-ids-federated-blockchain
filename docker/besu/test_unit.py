"""
Test A: Unit/Integration Test for FLTrustRegistry.
Deploys a FRESH contract (signed by DEPLOYER).
Executes the full 6-phase round lifecycle:
  openRound
  -> all 5 model hashes submitted (Active Agents)
  -> startVotingPhase (Aggregator)
  -> all 20 votes submitted (Active Agents)
  -> finalizeVoting (Aggregator) - on-chain consensus computed
  -> synthetic off-chain aggregation
  -> registerGlobalModelHash (Aggregator)
  -> finalizeRound (Aggregator)

Uses explicit signing for ALL transactions (no SignAndSendRawMiddleware).
Strict assertions verify state at every step.
"""
import sys
import json
from pathlib import Path
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware
from eth_account import Account
from solcx import compile_standard, install_solc

BASE = Path(__file__).parent
RPC_URL = "http://localhost:18545"
SOLC_VERSION = "0.8.19"

# Enum mappings for FLTrustRegistry
# VoteDecision: NONE=0, ACCEPT=1, REJECT=2, ABSTAIN=3
# RoundPhase: NOT_STARTED=0, HASH_SUBMISSION=1, VOTING=2,
#             VOTING_FINALIZED=3, GLOBAL_MODEL_REGISTERED=4, FINALIZED=5
DECISION_ACCEPT = 1
DECISION_REJECT = 2
DECISION_ABSTAIN = 3

PHASE_NOT_STARTED = 0
PHASE_HASH_SUBMISSION = 1
PHASE_VOTING = 2
PHASE_VOTING_FINALIZED = 3
PHASE_GLOBAL_MODEL_REGISTERED = 4
PHASE_FINALIZED = 5

def send_signed_transaction(w3, tx_params, private_key):
    """Sign and send a raw transaction, returning the receipt."""
    sender_addr = Account.from_key(private_key).address
    if "from" not in tx_params:
        tx_params["from"] = sender_addr
    if "nonce" not in tx_params:
        tx_params["nonce"] = w3.eth.get_transaction_count(sender_addr)
    if "gasPrice" not in tx_params:
        tx_params["gasPrice"] = 0
    if "chainId" not in tx_params:
        tx_params["chainId"] = w3.eth.chain_id

    signed = w3.eth.account.sign_transaction(tx_params, private_key)
    tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    assert receipt.status == 1, f"Transaction failed: {tx_hash.hex()}"
    return receipt

def main():
    print("=" * 60)
    print("TEST A: FLTrustRegistry Unit & Lifecycle Integration Test")
    print("=" * 60)

    # 1. Connect
    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    assert w3.is_connected(), f"FATAL: Cannot connect to Besu at {RPC_URL}"
    print(f"Connected to Besu (Chain ID: {w3.eth.chain_id})")

    # 2. Load config and secrets
    with open(BASE / "network_config.json") as f:
        config = json.load(f)
    with open(BASE / "secrets" / "test_accounts.json") as f:
        secrets = json.load(f)

    deployer_key = secrets["deployer"]["private_key"]
    deployer_addr = secrets["deployer"]["address"]
    agg_key = secrets["aggregator"]["private_key"]
    agg_addr = secrets["aggregator"]["address"]

    agents = secrets["fl_agents"]
    agent_addrs = [a["address"] for a in agents]
    agent_names = [a["name"] for a in agents]

    # 3. Compile contract
    print("\n[1/8] Compiling FLTrustRegistry.sol...")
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

    # 4. Deploy FRESH contract explicitly signed by DEPLOYER
    print("\n[2/8] Deploying fresh contract signed by deployer...")
    Contract = w3.eth.contract(abi=abi, bytecode=bytecode)
    deploy_tx = Contract.constructor(agent_addrs, agent_names, agg_addr).build_transaction({
        "from": deployer_addr,
        "nonce": w3.eth.get_transaction_count(deployer_addr),
        "gas": 5000000,
        "gasPrice": 0,
        "chainId": w3.eth.chain_id,
    })
    receipt = send_signed_transaction(w3, deploy_tx, deployer_key)
    contract_addr = receipt.contractAddress
    print(f"  Contract deployed at: {contract_addr}")

    contract = w3.eth.contract(address=contract_addr, abi=abi)

    # Assert deployment correctness
    assert contract.functions.deployer().call().lower() == deployer_addr.lower()
    assert contract.functions.aggregator().call().lower() == agg_addr.lower()
    assert contract.functions.getActiveAgentCount().call() == 5
    assert contract.functions.getExpectedVoteCount().call() == 20
    assert contract.functions.currentRound().call() == 0
    for a in agents:
        assert contract.functions.getTrust(a["address"]).call() == 1000
        assert not contract.functions.isExcluded(a["address"]).call()
    print("  Initial state verified successfully.")

    # 5. Open Round 1 (Aggregator) -> HASH_SUBMISSION
    print("\n[3/8] Opening Round 1 (Aggregator)...")
    open_tx = contract.functions.openRound(1).build_transaction({
        "from": agg_addr,
        "nonce": w3.eth.get_transaction_count(agg_addr),
        "gas": 300000,
        "gasPrice": 0,
        "chainId": w3.eth.chain_id,
    })
    send_signed_transaction(w3, open_tx, agg_key)

    assert contract.functions.currentRound().call() == 1
    assert contract.functions.getRoundPhase(1).call() == PHASE_HASH_SUBMISSION
    assert contract.functions.getRoundActiveAgentCount(1).call() == 5
    assert contract.functions.getRoundExpectedVoteCount(1).call() == 20
    for a in agents:
        assert contract.functions.wasActiveInRound(1, a["address"]).call() is True
    print("  Round 1 opened -> Phase: HASH_SUBMISSION (Snapshot: 5 active, 20 expected votes)")

    # 6. Submit Model Hashes (Active Agents)
    print("\n[4/8] Submitting model hashes for all 5 agents...")
    agent_hashes = {}
    for a in agents:
        h = w3.keccak(text=f"unit_test_model_{a['name']}_r1")
        agent_hashes[a["address"]] = h
        tx = contract.functions.submitModelHash(1, h).build_transaction({
            "from": a["address"],
            "nonce": w3.eth.get_transaction_count(a["address"]),
            "gas": 200000,
            "gasPrice": 0,
            "chainId": w3.eth.chain_id,
        })
        send_signed_transaction(w3, tx, a["private_key"])
        stored_hash = contract.functions.getModelHash(1, a["address"]).call()
        assert stored_hash == h, f"Hash mismatch for {a['name']}"
        print(f"  {a['name']:10s} hash submitted: {h.hex()[:16]}...")

    # 7. Start Voting Phase (Aggregator) -> VOTING
    print("\n[5/8] Starting voting phase (Aggregator)...")
    start_v_tx = contract.functions.startVotingPhase(1).build_transaction({
        "from": agg_addr,
        "nonce": w3.eth.get_transaction_count(agg_addr),
        "gas": 300000,
        "gasPrice": 0,
        "chainId": w3.eth.chain_id,
    })
    send_signed_transaction(w3, start_v_tx, agg_key)
    assert contract.functions.getRoundPhase(1).call() == PHASE_VOTING
    print("  Voting phase started -> Phase: VOTING")

    # 8. Submit Votes (Active Agents)
    # Scenario: Jetson rejects all, everyone rejects Jetson; honest agents accept each other
    print("\n[6/8] Submitting 20 votes across 5 agents...")
    for i, voter in enumerate(agents):
        for j, candidate in enumerate(agents):
            if i == j:
                continue

            voter_is_jetson = (voter["name"] == "jetson")
            target_is_jetson = (candidate["name"] == "jetson")

            if voter_is_jetson or target_is_jetson:
                decision = DECISION_REJECT
            else:
                decision = DECISION_ACCEPT

            tx = contract.functions.submitVote(
                1, candidate["address"], decision
            ).build_transaction({
                "from": voter["address"],
                "nonce": w3.eth.get_transaction_count(voter["address"]),
                "gas": 200000,
                "gasPrice": 0,
                "chainId": w3.eth.chain_id,
            })
            send_signed_transaction(w3, tx, voter["private_key"])

            recorded_vote = contract.functions.getVote(
                1, voter["address"], candidate["address"]
            ).call()
            assert recorded_vote == decision

        print(f"  {voter['name']:10s} submitted 4 votes.")

    total_votes = contract.functions.roundVoteCount(1).call()
    assert total_votes == 20, f"Expected 20 votes, got {total_votes}"
    print("  All 20 votes recorded successfully.")

    # 9. Finalize Voting (Aggregator) -> VOTING_FINALIZED
    print("\n[7/8] Finalizing voting phase and computing on-chain consensus (Aggregator)...")
    finalize_v_tx = contract.functions.finalizeVoting(1).build_transaction({
        "from": agg_addr,
        "nonce": w3.eth.get_transaction_count(agg_addr),
        "gas": 1500000,
        "gasPrice": 0,
        "chainId": w3.eth.chain_id,
    })
    receipt = send_signed_transaction(w3, finalize_v_tx, agg_key)
    print(f"  finalizeVoting gas used: {receipt.gasUsed}")

    assert contract.functions.getRoundPhase(1).call() == PHASE_VOTING_FINALIZED

    # Assert consensus results & trust updates
    for a in agents:
        decision = contract.functions.getRoundDecision(1, a["address"]).call()
        trust = contract.functions.getTrust(a["address"]).call()
        excl = contract.functions.isExcluded(a["address"]).call()
        is_accepted = contract.functions.isAcceptedForRound(1, a["address"]).call()

        if a["name"] == "jetson":
            assert decision == DECISION_REJECT, f"Jetson should be rejected, got {decision}"
            assert not is_accepted, "Jetson should not be accepted"
            assert trust == 850, f"Jetson trust should be 850 (1000-150), got {trust}"
            assert not excl, "Jetson should remain active at trust=850"
            print(f"  {a['name']:10s}: REJECTED  | trust = {trust/1000:.3f} | ACTIVE")
        else:
            assert decision == DECISION_ACCEPT, f"{a['name']} should be accepted, got {decision}"
            assert is_accepted, f"{a['name']} should be accepted"
            assert trust == 1000, f"{a['name']} trust should be capped at 1000, got {trust}"
            assert not excl, f"{a['name']} should be active"
            print(f"  {a['name']:10s}: ACCEPTED  | trust = {trust/1000:.3f} | ACTIVE")

    # 10. Register Global Model Hash & Finalize Round (Aggregator)
    print("\n[8/8] Registering global model hash and finalizing round...")
    global_model_hash = w3.keccak(text="unit_test_synthetic_global_model_r1")
    merkle_root = w3.keccak(text="unit_test_synthetic_merkle_root_r1")

    # Step: Register global model hash -> GLOBAL_MODEL_REGISTERED
    reg_tx = contract.functions.registerGlobalModelHash(
        1, global_model_hash, merkle_root
    ).build_transaction({
        "from": agg_addr,
        "nonce": w3.eth.get_transaction_count(agg_addr),
        "gas": 300000,
        "gasPrice": 0,
        "chainId": w3.eth.chain_id,
    })
    send_signed_transaction(w3, reg_tx, agg_key)

    assert contract.functions.getRoundPhase(1).call() == PHASE_GLOBAL_MODEL_REGISTERED
    assert contract.functions.roundGlobalModelHash(1).call() == global_model_hash
    assert contract.functions.roundMerkleRoot(1).call() == merkle_root
    print("  Global model hash registered -> Phase: GLOBAL_MODEL_REGISTERED")

    # Step: Finalize round -> FINALIZED
    fin_tx = contract.functions.finalizeRound(1).build_transaction({
        "from": agg_addr,
        "nonce": w3.eth.get_transaction_count(agg_addr),
        "gas": 200000,
        "gasPrice": 0,
        "chainId": w3.eth.chain_id,
    })
    send_signed_transaction(w3, fin_tx, agg_key)

    assert contract.functions.getRoundPhase(1).call() == PHASE_FINALIZED
    print("  Round finalized -> Phase: FINALIZED")

    print("\n" + "=" * 60)
    print("TEST A PASSED: All lifecycle phases, votes, consensus, and assertions VERIFIED.")
    print("=" * 60)

if __name__ == "__main__":
    main()
