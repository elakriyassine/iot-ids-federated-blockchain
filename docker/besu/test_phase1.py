"""
Verify Besu QBFT network status.
Checks:
  1. JSON-RPC connectivity to Besu node 1 (localhost:18545)
  2. Chain ID equals 1337
  3. Peer count is sensible (>= 1, expected 3 in 4-node network)
  4. QBFT validator set queried via RPC contains exactly 4 validators
  5. Account balances for deployer, aggregator, and FL agents
  6. QBFT consensus block production (verifies blocks increment over time)
"""
import sys
import time
import json
from pathlib import Path
from web3 import Web3
from web3.middleware import ExtraDataToPOAMiddleware

BASE = Path(__file__).parent
RPC_URL = "http://localhost:18545"

def main():
    print("=" * 60)
    print("PHASE 1: Besu QBFT Network Verification Test")
    print("=" * 60)

    w3 = Web3(Web3.HTTPProvider(RPC_URL))
    w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)

    # 1. Connectivity check
    if not w3.is_connected():
        print(f"FATAL: Cannot connect to Besu node 1 at {RPC_URL}")
        print("Ensure network is running: docker compose -f docker-compose-besu.yml up -d")
        sys.exit(1)

    print("Connected to Besu: True")

    # 2. Chain ID check
    chain_id = w3.eth.chain_id
    print(f"Chain ID: {chain_id}")
    assert chain_id == 1337, f"Expected Chain ID 1337, got {chain_id}"

    # 3. Peer count check
    peer_count = w3.net.peer_count
    print(f"Connected Peers: {peer_count}")
    assert peer_count >= 1, (
        f"Sensible peer count check failed: got {peer_count} peers (expected >= 1)."
    )

    # 4. Load public network configuration
    config_path = BASE / "network_config.json"
    if not config_path.exists():
        print("FATAL: network_config.json not found. Run generate_network.py first.")
        sys.exit(1)

    with open(config_path) as f:
        config = json.load(f)

    expected_validators = [v["address"].lower() for v in config["validators"]]
    assert len(expected_validators) == 4, "Expected 4 validators in config"

    # 5. QBFT validator set verification via RPC
    print("\nQuerying QBFT validator set via qbft_getValidatorsByBlockNumber...")
    qbft_resp = w3.provider.make_request("qbft_getValidatorsByBlockNumber", ["latest"])
    if "error" in qbft_resp:
        print(f"FATAL: qbft_getValidatorsByBlockNumber returned error: {qbft_resp['error']}")
        sys.exit(1)

    actual_validators = [v.lower() for v in qbft_resp.get("result", [])]
    print(f"  Validators returned: {len(actual_validators)}")
    for v in actual_validators:
        print(f"    {v}")

    assert len(actual_validators) == 4, (
        f"Expected exactly 4 QBFT validators, got {len(actual_validators)}"
    )
    assert set(actual_validators) == set(expected_validators), (
        "On-chain QBFT validator set does not match configured validator addresses!"
    )
    print("  Validator set check: PASSED (4 matching validators)")

    # 6. Verify account balances
    print("\nChecking Pre-funded Balances:")
    deployer_bal = w3.eth.get_balance(config["deployer"]["address"])
    print(f"  Deployer   ({config['deployer']['address'][:14]}...): {w3.from_wei(deployer_bal, 'ether')} ETH")
    assert deployer_bal > 0, "Deployer balance is zero"

    agg_bal = w3.eth.get_balance(config["aggregator"]["address"])
    print(f"  Aggregator ({config['aggregator']['address'][:14]}...): {w3.from_wei(agg_bal, 'ether')} ETH")
    assert agg_bal > 0, "Aggregator balance is zero"

    for a in config["fl_agents"]:
        bal = w3.eth.get_balance(a["address"])
        print(f"  Agent {a['name']:7s} ({a['address'][:14]}...): {w3.from_wei(bal, 'ether')} ETH")
        assert bal > 0, f"Agent {a['name']} balance is zero"

    # 7. Verify block progression
    print("\nWaiting for QBFT block production (sampling over 10 seconds)...")
    start_block = w3.eth.block_number
    for i in range(5):
        time.sleep(2)
        curr = w3.eth.get_block("latest")
        print(f"  Block #{curr.number} | Hash: {curr.hash.hex()[:16]}... | Txns: {len(curr.transactions)}")

    end_block = w3.eth.block_number
    new_blocks = end_block - start_block
    print(f"\nBlocks produced during test: {new_blocks}")
    assert new_blocks > 0, "FATAL: Block number did not advance. QBFT consensus not producing blocks!"

    print("\n" + "=" * 60)
    print("PHASE 1 PASSED: Besu QBFT network fully operational.")
    print("=" * 60)

if __name__ == "__main__":
    main()
