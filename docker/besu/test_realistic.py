"""
Test B: Realistic FL Scenario (10 rounds).
Deploys a FRESH contract signed by DEPLOYER.
Simulates:
  Rounds 1-3: All agents honest.
  Rounds 4-10: Jetson performs SignFlip attack (Byzantine).

Validates exact Jetson trajectory:
  R1  = 1.000 ACTIVE  (1000)
  R2  = 1.000 ACTIVE  (1000)
  R3  = 1.000 ACTIVE  (1000)
  R4  = 0.850 ACTIVE  (850)
  R5  = 0.700 ACTIVE  (700)
  R6  = 0.550 ACTIVE  (550)
  R7  = 0.400 ACTIVE  (400)
  R8  = 0.250 ACTIVE  (250)
  R9  = 0.100 EXCLUDED (100)
  R10 = 0.100 EXCLUDED (100) - only 4 active agents, expected votes = 12

Uses explicit signing for all transactions.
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

DECISION_ACCEPT = 1
DECISION_REJECT = 2
DECISION_ABSTAIN = 3

BYZANTINE_START = 4

JETSON_EXPECTED = {
    1: {"trust": 1000, "excluded": False},
    2: {"trust": 1000, "excluded": False},
    3: {"trust": 1000, "excluded": False},
    4: {"trust": 850, "excluded": False},
    5: {"trust": 700, "excluded": False},
    6: {"trust": 550, "excluded": False},
    7: {"trust": 400, "excluded": False},
    8: {"trust": 250, "excluded": False},
    9: {"trust": 100, "excluded": True},
    10: {"trust": 100, "excluded": True},
}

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
    print("TEST B: Realistic FL Scenario (10 Rounds, Fresh Contract)")
    print("Rounds 1-3: Honest | Round 4+: Jetson Byzantine (SignFlip)")
    print("=" * 60)

    # 1. Connect
    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
    assert w3.is_connected(), f"FATAL: Cannot connect to Besu at {RPC_URL}"
    print(f"Connected to Besu (Chain ID: {w3.eth.chain_id})")

    # 2. Load configurations and secrets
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
    jetson_addr = next(a["address"] for a in agents if a["name"] == "jetson")

    # 3. Compile FLTrustRegistry.sol
    print("\nCompiling FLTrustRegistry.sol...")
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
    print("Deploying FRESH FLTrustRegistry contract for Test B...")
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
    print(f"  Deployed at: {contract_addr}")
    contract = w3.eth.contract(address=contract_addr, abi=abi)

    # 5. Execute 10 FL rounds
    print("\nStarting 10-round FL execution...")
    for round_n in range(1, 11):
        # 5.1 Open round (Aggregator) -> HASH_SUBMISSION
        open_tx = contract.functions.openRound(round_n).build_transaction({
            "from": agg_addr,
            "nonce": w3.eth.get_transaction_count(agg_addr),
            "gas": 300000,
            "gasPrice": 0,
            "chainId": w3.eth.chain_id,
        })
        send_signed_transaction(w3, open_tx, agg_key)

        # 5.2 Determine active agents
        active_agents = [
            a for a in agents
            if not contract.functions.isExcluded(a["address"]).call()
        ]
        active_count = len(active_agents)
        expected_votes = active_count * (active_count - 1)

        onchain_active = contract.functions.getActiveAgentCount().call()
        onchain_expected_votes = contract.functions.getExpectedVoteCount().call()
        round_snap_active = contract.functions.getRoundActiveAgentCount(round_n).call()
        round_snap_expected = contract.functions.getRoundExpectedVoteCount(round_n).call()

        assert onchain_active == active_count, (
            f"Active count mismatch: on-chain {onchain_active} vs expected {active_count}"
        )
        assert onchain_expected_votes == expected_votes, (
            f"Expected votes mismatch: on-chain {onchain_expected_votes} vs expected {expected_votes}"
        )
        assert round_snap_active == active_count, (
            f"Snapshot active count mismatch in R{round_n}: {round_snap_active} vs {active_count}"
        )
        assert round_snap_expected == expected_votes, (
            f"Snapshot expected votes mismatch in R{round_n}: {round_snap_expected} vs {expected_votes}"
        )

        for a in agents:
            is_active_snap = contract.functions.wasActiveInRound(round_n, a["address"]).call()
            expected_snap = False if (round_n == 10 and a["name"] == "jetson") else True
            assert is_active_snap == expected_snap, (
                f"wasActiveInRound mismatch in R{round_n} for {a['name']}: {is_active_snap} vs {expected_snap}"
            )

        if round_n == 9:
            assert round_snap_active == 5, f"Round 9 snapshot must have 5 active agents, got {round_snap_active}"
            assert round_snap_expected == 20, f"Round 9 snapshot must expect 20 votes, got {round_snap_expected}"
            assert contract.functions.wasActiveInRound(9, jetson_addr).call() is True

        if round_n == 10:
            assert active_count == 4, f"Round 10 must have 4 active agents, got {active_count}"
            assert expected_votes == 12, f"Round 10 must expect 12 votes, got {expected_votes}"
            assert round_snap_active == 4, f"Round 10 snapshot must have 4 active agents, got {round_snap_active}"
            assert round_snap_expected == 12, f"Round 10 snapshot must expect 12 votes, got {round_snap_expected}"
            assert contract.functions.wasActiveInRound(10, jetson_addr).call() is False

        # 5.3 Submit model hashes for all ACTIVE agents
        for a in active_agents:
            h = w3.keccak(text=f"model_{a['name']}_r{round_n}")
            tx = contract.functions.submitModelHash(round_n, h).build_transaction({
                "from": a["address"],
                "nonce": w3.eth.get_transaction_count(a["address"]),
                "gas": 200000,
                "gasPrice": 0,
                "chainId": w3.eth.chain_id,
            })
            send_signed_transaction(w3, tx, a["private_key"])

        # 5.4 Start voting phase (Aggregator) -> VOTING
        start_v_tx = contract.functions.startVotingPhase(round_n).build_transaction({
            "from": agg_addr,
            "nonce": w3.eth.get_transaction_count(agg_addr),
            "gas": 300000,
            "gasPrice": 0,
            "chainId": w3.eth.chain_id,
        })
        send_signed_transaction(w3, start_v_tx, agg_key)

        # 5.5 Active agents cast votes
        is_byz_round = (round_n >= BYZANTINE_START)
        for i, voter in enumerate(active_agents):
            for j, candidate in enumerate(active_agents):
                if i == j:
                    continue

                voter_is_jetson = (voter["name"] == "jetson")
                target_is_jetson = (candidate["name"] == "jetson")

                if not is_byz_round:
                    decision = DECISION_ACCEPT
                elif voter_is_jetson or target_is_jetson:
                    decision = DECISION_REJECT
                else:
                    decision = DECISION_ACCEPT

                tx = contract.functions.submitVote(
                    round_n, candidate["address"], decision
                ).build_transaction({
                    "from": voter["address"],
                    "nonce": w3.eth.get_transaction_count(voter["address"]),
                    "gas": 200000,
                    "gasPrice": 0,
                    "chainId": w3.eth.chain_id,
                })
                send_signed_transaction(w3, tx, voter["private_key"])

        # Verify vote count matches dynamic expected count
        actual_votes = contract.functions.roundVoteCount(round_n).call()
        assert actual_votes == expected_votes, (
            f"Vote count mismatch in R{round_n}: got {actual_votes}, expected {expected_votes}"
        )

        # 5.6 Finalize voting and compute on-chain consensus (Aggregator) -> VOTING_FINALIZED
        finalize_v_tx = contract.functions.finalizeVoting(round_n).build_transaction({
            "from": agg_addr,
            "nonce": w3.eth.get_transaction_count(agg_addr),
            "gas": 1500000,
            "gasPrice": 0,
            "chainId": w3.eth.chain_id,
        })
        v_receipt = send_signed_transaction(w3, finalize_v_tx, agg_key)

        # 5.7 Validate Jetson trajectory against strict specification
        jt = contract.functions.getTrust(jetson_addr).call()
        je = contract.functions.isExcluded(jetson_addr).call()
        exp_trust = JETSON_EXPECTED[round_n]["trust"]
        exp_excl = JETSON_EXPECTED[round_n]["excluded"]

        assert jt == exp_trust, (
            f"Round {round_n}: Jetson trust is {jt}, expected {exp_trust}"
        )
        assert je == exp_excl, (
            f"Round {round_n}: Jetson excluded is {je}, expected {exp_excl}"
        )

        # 5.8 Off-chain aggregation: register global model hash -> GLOBAL_MODEL_REGISTERED
        gh = w3.keccak(text=f"global_model_r{round_n}")
        mr = w3.keccak(text=f"merkle_root_r{round_n}")
        reg_tx = contract.functions.registerGlobalModelHash(round_n, gh, mr).build_transaction({
            "from": agg_addr,
            "nonce": w3.eth.get_transaction_count(agg_addr),
            "gas": 300000,
            "gasPrice": 0,
            "chainId": w3.eth.chain_id,
        })
        send_signed_transaction(w3, reg_tx, agg_key)

        # 5.9 Finalize round (Aggregator) -> FINALIZED
        fin_tx = contract.functions.finalizeRound(round_n).build_transaction({
            "from": agg_addr,
            "nonce": w3.eth.get_transaction_count(agg_addr),
            "gas": 200000,
            "gasPrice": 0,
            "chainId": w3.eth.chain_id,
        })
        send_signed_transaction(w3, fin_tx, agg_key)

        status = "EXCLUDED" if je else "ACTIVE"
        byz_tag = " [BYZANTINE]" if (is_byz_round and not je) else ""
        print(f"  Round {round_n:2d}: Jetson trust = {jt/1000:.3f} [{status}]{byz_tag} "
              f"| active agents = {active_count} | votes = {actual_votes} | gas = {v_receipt.gasUsed}")

    # 6. Final state assertions
    print("\n--- FINAL STATE VERIFICATION ---")
    for a in agents:
        trust = contract.functions.getTrust(a["address"]).call()
        excl = contract.functions.isExcluded(a["address"]).call()
        if a["name"] == "jetson":
            assert trust == 100, f"Jetson final trust must be 100, got {trust}"
            assert excl is True, "Jetson must be excluded"
            print(f"  {a['name']:10s}: trust = {trust/1000:.3f} | EXCLUDED (Verified)")
        else:
            assert trust == 1000, f"{a['name']} final trust must be 1000, got {trust}"
            assert excl is False, f"{a['name']} must be active"
            print(f"  {a['name']:10s}: trust = {trust/1000:.3f} | ACTIVE   (Verified)")

    assert contract.functions.getActiveAgentCount().call() == 4
    assert contract.functions.getExpectedVoteCount().call() == 12

    print("\n" + "=" * 60)
    print("TEST B PASSED: Realistic FL scenario verified successfully.")
    print("Jetson trajectory exactly matched specification (1.0 -> 0.100 EXCLUDED).")
    print("=" * 60)

if __name__ == "__main__":
    main()
