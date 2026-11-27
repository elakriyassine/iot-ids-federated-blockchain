"""
Isolated Write Smoke Test for BesuFLBridge (Shadow Mode).

This script deploys a TEMPORARY fresh FLTrustRegistry contract on the running
Hyperledger Besu QBFT blockchain and exercises the entire FL round lifecycle
via BesuFLBridge methods.

SAFETY RULES:
- The canonical contract (0xaB1aFa1403114C04d148f9c18de1D097FF0f5902) is untouched.
- contract_deployed.json is NEVER overwritten.
- All round state-changing operations are dispatched strictly through BesuFLBridge.
- Legacy gasPrice=0 and explicit signing are enforced for all transactions.
- Zero private keys are printed.
"""
import sys
import json
from pathlib import Path

# Add docker/besu directory to path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware
from eth_account import Account
from solcx import compile_standard, install_solc

from blockchain_bridge import BesuFLBridge, RoundPhase, VoteDecision

RPC_URL = "http://127.0.0.1:18545"
SOLC_VERSION = "0.8.19"
CHAIN_ID = 1337


def main():
    print("=" * 60)
    print("BesuFLBridge Transaction Smoke Test (Temporary Contract)")
    print("=" * 60)

    # 1. Connect to Besu node
    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    assert w3.is_connected(), f"FATAL: Cannot connect to Besu at {RPC_URL}"
    assert w3.eth.chain_id == CHAIN_ID, f"Expected Chain ID {CHAIN_ID}, got {w3.eth.chain_id}"
    print(f"Connected to Besu QBFT (Chain ID: {w3.eth.chain_id})")

    # 2. Record canonical deployment file hash / content to verify it remains untouched
    deployed_file = BASE_DIR / "contract_deployed.json"
    assert deployed_file.exists(), "contract_deployed.json must exist"
    with open(deployed_file, "r", encoding="utf-8") as f:
        canonical_deployed_raw = f.read()
    canonical_data = json.loads(canonical_deployed_raw)
    canonical_address = canonical_data.get("contract_address")
    print(f"Canonical Contract Address: {canonical_address} (PROTECTED - WILL NOT BE MODIFIED)")

    # 3. Load test configuration & credentials
    with open(BASE_DIR / "network_config.json", "r", encoding="utf-8") as f:
        config = json.load(f)
    with open(BASE_DIR / "secrets" / "test_accounts.json", "r", encoding="utf-8") as f:
        secrets = json.load(f)

    deployer_key = secrets["deployer"]["private_key"]
    deployer_addr = secrets["deployer"]["address"]
    agg_addr = config["aggregator"]["address"]

    agents = config["fl_agents"]
    agent_addrs = [a["address"] for a in agents]
    agent_names = [a["name"] for a in agents]

    # 4. Compile FLTrustRegistry.sol
    print(f"\n[1/6] Compiling FLTrustRegistry.sol using solc {SOLC_VERSION}...")
    install_solc(SOLC_VERSION)
    sol_file = BASE_DIR / "contracts" / "FLTrustRegistry.sol"
    with open(sol_file, "r", encoding="utf-8") as f:
        source = f.read()

    compiled = compile_standard({
        "language": "Solidity",
        "sources": {"FLTrustRegistry.sol": {"content": source}},
        "settings": {"outputSelection": {"*": {"*": ["abi", "evm.bytecode"]}}}
    }, solc_version=SOLC_VERSION)

    contract_data = compiled["contracts"]["FLTrustRegistry.sol"]["FLTrustRegistry"]
    abi = contract_data["abi"]
    bytecode = contract_data["evm"]["bytecode"]["object"]

    # 5. Deploy TEMPORARY fresh contract (Signed by Deployer)
    print("\n[2/6] Deploying TEMPORARY fresh contract for isolated bridge testing...")
    Contract = w3.eth.contract(abi=abi, bytecode=bytecode)
    nonce = w3.eth.get_transaction_count(deployer_addr)

    deploy_tx = Contract.constructor(agent_addrs, agent_names, agg_addr).build_transaction({
        "from": deployer_addr,
        "nonce": nonce,
        "gas": 5000000,
        "gasPrice": 0,
        "chainId": CHAIN_ID,
    })

    signed_deploy = w3.eth.account.sign_transaction(deploy_tx, deployer_key)
    tx_hash = w3.eth.send_raw_transaction(signed_deploy.raw_transaction)
    receipt = w3.eth.wait_for_transaction_receipt(tx_hash)
    assert receipt.status == 1, "Temporary contract deployment failed"

    temp_contract_address = receipt.contractAddress
    print(f"  Temporary Contract Address: {temp_contract_address}")
    assert temp_contract_address.lower() != canonical_address.lower(), (
        "Temporary contract must have a new address distinct from canonical contract"
    )

    # 6. Instantiate BesuFLBridge with temporary contract override
    print("\n[3/6] Instantiating BesuFLBridge with temporary contract override...")
    bridge = BesuFLBridge(
        rpc_url=RPC_URL,
        contract_address=temp_contract_address,
        contract_abi=abi
    )

    # Verify bridge initial state
    assert bridge.is_connected() is True
    assert bridge.get_contract_address().lower() == temp_contract_address.lower()
    assert bridge.get_current_round() == 0
    assert bridge.get_active_agent_count() == 5
    assert bridge.get_expected_vote_count() == 20
    for name in agent_names:
        assert bridge.get_trust(name) == 1000
        assert bridge.is_excluded(name) is False
    print("  Bridge successfully connected to temporary contract instance.")

    # 7. Execute Exactly ONE Synthetic Round using Bridge Methods
    print("\n[4/6] Executing Round 1 through BesuFLBridge methods...")

    # Phase 1: Open Round (Aggregator) -> HASH_SUBMISSION
    print("  -> Calling bridge.open_round(1)...")
    res_open = bridge.open_round(1)
    assert res_open["status"] == 1
    assert bridge.get_current_round() == 1
    assert bridge.get_round_phase(1) == RoundPhase.HASH_SUBMISSION
    assert bridge.get_round_active_agent_count(1) == 5
    assert bridge.get_round_expected_vote_count(1) == 20
    for name in agent_names:
        assert bridge.was_active_in_round(1, name) is True
    print(f"     Round 1 opened (Tx: {res_open['transaction_hash'][:16]}..., Phase: HASH_SUBMISSION)")

    # Phase 2: Submit Model Hashes for All 5 Agents
    print("  -> Submitting model hashes for all 5 agents...")
    agent_hashes = {}
    for name in ["esp32", "rpizero", "rpi3", "jetson", "gateway"]:
        h = w3.keccak(text=f"smoke_test_model_{name}_r1")
        agent_hashes[name] = h
        res_hash = bridge.submit_model_hash(name, 1, h)
        assert res_hash["status"] == 1
        stored_hash = bridge.get_model_hash(1, name)
        assert stored_hash == h, f"Stored hash mismatch for {name}"
        print(f"     {name:10s} hash submitted: {h.hex()[:16]}... (Gas: {res_hash['gas_used']})")

    # Phase 3: Start Voting Phase (Aggregator) -> VOTING
    print("  -> Calling bridge.start_voting(1)...")
    res_voting_start = bridge.start_voting(1)
    assert res_voting_start["status"] == 1
    assert bridge.get_round_phase(1) == RoundPhase.VOTING
    print(f"     Voting phase started (Tx: {res_voting_start['transaction_hash'][:16]}..., Phase: VOTING)")

    # Phase 4: Submit 20 Votes across all 5 agents
    # Policy: Honest agents accept each other and reject Jetson; Jetson rejects all.
    print("  -> Submitting 20 peer evaluation votes...")
    agent_list = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
    vote_count = 0
    for voter in agent_list:
        for candidate in agent_list:
            if voter == candidate:
                continue

            if voter == "jetson" or candidate == "jetson":
                decision = VoteDecision.REJECT
            else:
                decision = VoteDecision.ACCEPT

            res_vote = bridge.submit_vote(voter, 1, candidate, decision)
            assert res_vote["status"] == 1
            vote_count += 1

            recorded_vote = bridge.get_vote(1, voter, candidate)
            assert recorded_vote == decision

    assert vote_count == 20, f"Expected 20 votes submitted, got {vote_count}"
    print("     All 20 votes submitted and verified.")

    # Phase 5: Finalize Voting (Aggregator) -> On-chain consensus & trust computation
    print("  -> Calling bridge.finalize_voting(1)...")
    res_finalize_v = bridge.finalize_voting(1)
    assert res_finalize_v["status"] == 1
    assert bridge.get_round_phase(1) == RoundPhase.VOTING_FINALIZED
    print(f"     Voting finalized (Tx: {res_finalize_v['transaction_hash'][:16]}..., Gas: {res_finalize_v['gas_used']})")

    # Verify trust outcomes
    print("\n[5/6] Verifying consensus decisions and trust score updates...")
    for name in ["esp32", "rpizero", "rpi3", "gateway"]:
        trust = bridge.get_trust(name)
        is_excl = bridge.is_excluded(name)
        is_accepted = bridge.is_accepted_for_round(1, name)
        decision = bridge.get_round_decision(1, name)

        assert trust == 1000, f"{name} trust should be 1000, got {trust}"
        assert is_excl is False, f"{name} must not be excluded"
        assert is_accepted is True, f"{name} should be accepted"
        assert decision == VoteDecision.ACCEPT, f"{name} decision should be ACCEPT, got {decision}"
        print(f"  {name:10s}: ACCEPTED | Trust = {trust} (1.000) | ACTIVE")

    # Jetson verification: 1000 - 150 = 850, remains ACTIVE (< 200 threshold)
    jetson_trust = bridge.get_trust("jetson")
    jetson_excl = bridge.is_excluded("jetson")
    jetson_accepted = bridge.is_accepted_for_round(1, "jetson")
    jetson_decision = bridge.get_round_decision(1, "jetson")

    assert jetson_trust == 850, f"Jetson trust should be 850, got {jetson_trust}"
    assert jetson_excl is False, "Jetson must remain ACTIVE at trust 850"
    assert jetson_accepted is False, "Jetson must not be accepted"
    assert jetson_decision == VoteDecision.REJECT, f"Jetson decision should be REJECT, got {jetson_decision}"
    print(f"  jetson    : REJECTED | Trust = {jetson_trust} (0.850) | ACTIVE (Verified)")

    # Phase 6: Register Global Model Hash & Merkle Root (Aggregator) -> GLOBAL_MODEL_REGISTERED
    print("\n[6/6] Registering global model hash and finalizing round...")
    global_model_hash = w3.keccak(text="smoke_test_global_model_hash_r1")
    merkle_root = w3.keccak(text="smoke_test_merkle_root_r1")

    res_reg = bridge.register_global_model_hash(1, global_model_hash, merkle_root)
    assert res_reg["status"] == 1
    assert bridge.get_round_phase(1) == RoundPhase.GLOBAL_MODEL_REGISTERED
    print(f"  Global model hash registered (Tx: {res_reg['transaction_hash'][:16]}..., Phase: GLOBAL_MODEL_REGISTERED)")

    # Phase 7: Finalize Round (Aggregator) -> FINALIZED
    res_fin = bridge.finalize_round(1)
    assert res_fin["status"] == 1
    assert bridge.get_round_phase(1) == RoundPhase.FINALIZED
    assert bridge.get_round_phase_name(1) == "FINALIZED"
    print(f"  Round 1 finalized (Tx: {res_fin['transaction_hash'][:16]}..., Phase: FINALIZED)")

    # 8. Integrity Verification: Confirm canonical deployment file was NOT modified
    with open(deployed_file, "r", encoding="utf-8") as f:
        current_deployed_raw = f.read()
    assert current_deployed_raw == canonical_deployed_raw, (
        "CRITICAL ERROR: contract_deployed.json was altered during test execution!"
    )
    print(f"\nIntegrity Check: contract_deployed.json remains untouched (canonical: {canonical_address}).")

    print("\n" + "=" * 60)
    print("BESU FL BRIDGE TRANSACTION SMOKE TEST PASSED SUCCESSFULLY")
    print("=" * 60)


if __name__ == "__main__":
    main()
