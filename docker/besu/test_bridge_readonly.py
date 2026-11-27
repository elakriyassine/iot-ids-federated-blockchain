"""
Read-Only Verification Script for BesuFLBridge.

This test connects to the live Hyperledger Besu QBFT node and queries
the deployed FLTrustRegistry contract using the BesuFLBridge layer.

SAFETY:
This test performs ZERO state-changing transactions. It only calls view/pure
contract functions and RPC queries.
"""
import sys
from pathlib import Path

# Add current directory to path if needed
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from blockchain_bridge import BesuFLBridge, RoundPhase, VoteDecision


def main():
    print("=" * 60)
    print("BesuFLBridge Read-Only Verification Test")
    print("=" * 60)

    # 1. Initialize bridge
    bridge = BesuFLBridge()

    # 2. Verify JSON-RPC connectivity
    connected = bridge.is_connected()
    print(f"Connected to RPC ({bridge.rpc_url}): {connected}")
    assert connected, f"FATAL: Unable to connect to Besu at {bridge.rpc_url}"

    # 3. Verify Chain ID
    chain_id = bridge.get_chain_id()
    print(f"Chain ID: {chain_id}")
    assert chain_id == 1337, f"Expected Chain ID 1337, got {chain_id}"

    # 4. Verify Deployed Contract Address
    contract_addr = bridge.get_contract_address()
    print(f"Contract Address: {contract_addr}")
    assert contract_addr.startswith("0x"), "Invalid contract address format"

    # 5. Read Deployer and Aggregator addresses
    deployer = bridge.get_deployer_address()
    aggregator = bridge.get_aggregator_address()
    print(f"Contract Deployer:   {deployer}")
    print(f"Contract Aggregator: {aggregator}")

    if bridge.deployer_address:
        assert deployer.lower() == bridge.deployer_address.lower(), (
            f"Deployer mismatch: {deployer} != {bridge.deployer_address}"
        )
    if bridge.aggregator_address:
        assert aggregator.lower() == bridge.aggregator_address.lower(), (
            f"Aggregator mismatch: {aggregator} != {bridge.aggregator_address}"
        )

    # 6. Read Active Agent Count and Expected Vote Count
    active_count = bridge.get_active_agent_count()
    expected_votes = bridge.get_expected_vote_count()
    print(f"\nCurrent Active Agent Count: {active_count}")
    print(f"Current Expected Vote Count: {expected_votes}")
    assert active_count >= 1, "Expected at least 1 active agent"

    # 7. Read Current Round State
    current_round = bridge.get_current_round()
    print(f"Current Round: {current_round}")
    if current_round > 0:
        phase_val = bridge.get_round_phase(current_round)
        phase_name = bridge.get_round_phase_name(current_round)
        print(f"Round {current_round} Phase: {phase_name} ({phase_val})")
        round_active = bridge.get_round_active_agent_count(current_round)
        round_expected = bridge.get_round_expected_vote_count(current_round)
        print(f"Round {current_round} Snapshotted Active Agents: {round_active}")
        print(f"Round {current_round} Snapshotted Expected Votes:  {round_expected}")

    # 8. Query All 5 Registered Agents (Trust & Exclusion State)
    print("\nRegistered Agents Status:")
    registered_agents = bridge.get_registered_agents()
    assert len(registered_agents) == 5, f"Expected 5 registered agents, got {len(registered_agents)}"

    for agent in registered_agents:
        addr = agent["address"]
        name = agent["name"]
        trust = agent["trust"]
        trust_float = agent["trust_float"]
        is_excl = agent["is_excluded"]
        status_str = "EXCLUDED" if is_excl else "ACTIVE"

        # Cross-verify with direct view methods
        direct_trust = bridge.get_trust(addr)
        direct_excl = bridge.is_excluded(addr)
        assert direct_trust == trust, f"Trust mismatch for {name}: {direct_trust} != {trust}"
        assert direct_excl == is_excl, f"Exclusion mismatch for {name}: {direct_excl} != {is_excl}"

        print(f"  [{status_str:8s}] {name:10s} ({addr}): Trust = {trust} ({trust_float:.3f})")

    print("\n" + "=" * 60)
    print("READ-ONLY VERIFICATION PASSED (Zero Transactions Sent)")
    print("=" * 60)


if __name__ == "__main__":
    main()
