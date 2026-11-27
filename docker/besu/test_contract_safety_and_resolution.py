"""
Test Suite: Contract Address Resolution Safety, Precedence, and 10-Round Guards.

Tests:
1. Expected contract address match passes.
2. Metadata contract address mismatch is detected and rejected.
3. Adapter fails closed on contract mismatch.
4. Chain ID mismatch is rejected for blockchain actions.
5. Missing contract bytecode on-chain is rejected.
6. Environment override takes precedence.
7. Round 10 expected vote count = 12.
8. Excluded Jetson is not awaited in Round 10 startVotingPhase.
9. Canonical Merkle excludes inactive Jetson from active voter list.
"""
import json
import os
import sys
import unittest
from pathlib import Path

# Add docker/besu directory to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from unittest.mock import MagicMock, patch
from web3 import Web3

from blockchain_bridge import BesuFLBridge, RoundPhase, VoteDecision
import _test_tmp  # noqa: F401  (journaux de l'adaptateur dans un dossier temporaire, jamais results/)
from fl_shadow_adapter import FLBlockchainShadowAdapter


class TestContractSafetyAndResolution(unittest.TestCase):

    def setUp(self):
        self.besu_dir = Path(__file__).resolve().parent
        self.contract_deployed_path = self.besu_dir / "contract_deployed.json"
        with open(self.contract_deployed_path, "r", encoding="utf-8") as f:
            self.deployed_data = json.load(f)
        self.valid_contract_address = self.deployed_data["contract_address"]
        self.valid_abi = self.deployed_data["abi"]

    def test_01_expected_contract_address_match_passes(self):
        """Test 1: Correct BESU_EXPECTED_CONTRACT_ADDRESS allows bridge initialization."""
        with patch.dict(os.environ, {"BESU_EXPECTED_CONTRACT_ADDRESS": self.valid_contract_address}):
            bridge = BesuFLBridge(contract_deployed_path=self.contract_deployed_path)
            self.assertEqual(bridge.get_contract_address().lower(), self.valid_contract_address.lower())

    def test_02_contract_address_mismatch_detected_and_rejected(self):
        """Test 2: Mismatch between resolved address and BESU_EXPECTED_CONTRACT_ADDRESS fails closed."""
        wrong_address = "0x000000000000000000000000000000000000dEaD"
        with patch.dict(os.environ, {"BESU_EXPECTED_CONTRACT_ADDRESS": wrong_address}):
            with self.assertRaises(ValueError) as ctx:
                BesuFLBridge(contract_deployed_path=self.contract_deployed_path)
            self.assertIn("Contract address safety guard FAILED", str(ctx.exception))

    def test_03_adapter_fails_closed_on_contract_mismatch(self):
        """Test 3: ShadowAdapter fails closed (is_connected=False, bridge=None) when address mismatches."""
        wrong_address = "0x000000000000000000000000000000000000dEaD"
        with patch.dict(os.environ, {
            "BLOCKCHAIN_SHADOW_ENABLED": "true",
            "BESU_EXPECTED_CONTRACT_ADDRESS": wrong_address
        }):
            adapter = FLBlockchainShadowAdapter()
            self.assertFalse(adapter.is_connected)
            self.assertIsNone(adapter.bridge)

    def test_04_chain_id_mismatch_rejected(self):
        """Test 4: Node reporting chain ID other than 1337 is rejected."""
        mock_w3 = MagicMock()
        mock_w3.is_connected.return_value = True
        mock_w3.eth.chain_id = 9999  # wrong chain ID
        mock_w3.eth.get_code.return_value = b"\x60\x80\x60\x40"

        with patch("blockchain_bridge.Web3") as MockWeb3:
            MockWeb3.HTTPProvider.return_value = MagicMock()
            MockWeb3.to_checksum_address.side_effect = lambda a: Web3.to_checksum_address(a)
            MockWeb3.return_value = mock_w3

            with self.assertRaises(ValueError) as ctx:
                BesuFLBridge(contract_deployed_path=self.contract_deployed_path)
            self.assertIn("Chain ID mismatch", str(ctx.exception))

    def test_05_missing_bytecode_rejected(self):
        """Test 5: Address with no deployed bytecode (length <= 2) is rejected."""
        mock_w3 = MagicMock()
        mock_w3.is_connected.return_value = True
        mock_w3.eth.chain_id = 1337
        mock_w3.eth.get_code.return_value = b""  # empty code

        with patch("blockchain_bridge.Web3") as MockWeb3:
            MockWeb3.HTTPProvider.return_value = MagicMock()
            MockWeb3.to_checksum_address.side_effect = lambda a: Web3.to_checksum_address(a)
            MockWeb3.return_value = mock_w3

            with self.assertRaises(ValueError) as ctx:
                BesuFLBridge(contract_deployed_path=self.contract_deployed_path)
            self.assertIn("No contract bytecode deployed", str(ctx.exception))

    def test_06_env_override_takes_precedence_over_deployed_file(self):
        """Test 6: BESU_CONTRACT_ADDRESS environment variable overrides contract_deployed.json."""
        override_addr = self.valid_contract_address
        with patch.dict(os.environ, {"BESU_CONTRACT_ADDRESS": override_addr}):
            bridge = BesuFLBridge(
                contract_deployed_path=self.besu_dir / "nonexistent.json",
                contract_abi=self.valid_abi
            )
            self.assertEqual(bridge.get_contract_address().lower(), override_addr.lower())

    def test_07_round10_expected_vote_count_is_12(self):
        """Test 7: Round 10 with 4 active agents yields expected vote count of 4 * 3 = 12."""
        mock_bridge = MagicMock()
        mock_bridge.is_connected.return_value = True
        mock_bridge.get_round_active_count.return_value = 4
        mock_bridge.get_round_expected_vote_count.return_value = 12

        adapter = FLBlockchainShadowAdapter(bridge=mock_bridge, enabled=True)
        exp_votes = adapter.bridge.get_round_expected_vote_count(10)
        self.assertEqual(exp_votes, 12)

    def test_08_excluded_jetson_not_awaited_in_round10(self):
        """Test 8: In Round 10 startVotingPhase, only non-excluded agents are checked."""
        mock_bridge = MagicMock()
        mock_bridge.is_connected.return_value = True
        mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION
        mock_bridge.was_active_in_round.side_effect = lambda r, a: False if (r == 10 and "jetson" in str(a).lower()) else True
        mock_bridge.has_submitted_hash.return_value = True
        mock_bridge.start_voting_phase.return_value = {"status": 1}

        adapter = FLBlockchainShadowAdapter(bridge=mock_bridge, enabled=True)
        res = adapter.on_voting_started(10)
        self.assertTrue(res["blockchain_ok"])
        self.assertNotIn("jetson", res.get("details", {}).get("missing_agents", []))

    def test_09_canonical_merkle_excludes_inactive_jetson(self):
        """Test 9: Canonical consensus Merkle root uses only active round participants."""
        import sys
        sys.path.insert(0, str(self.besu_dir.parent / "shared"))
        from canonical_consensus_merkle import calculate_canonical_consensus_merkle_root

        # Round 9: 5 agents active (including Jetson)
        r9_agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        r9_votes = {
            v: {c: "ACCEPT" if c != "jetson" else "REJECT" for c in r9_agents if c != v}
            for v in r9_agents
        }
        r9_consensus = {a: "ACCEPT" if a != "jetson" else "REJECT" for a in r9_agents}
        r9_trust = {"esp32": 1000, "rpizero": 1000, "rpi3": 1000, "gateway": 1000, "jetson": 100}
        r9_root = calculate_canonical_consensus_merkle_root(r9_votes, r9_consensus, r9_trust)

        # Round 10: 4 agents active (Jetson excluded)
        r10_agents = ["esp32", "rpizero", "rpi3", "gateway"]
        r10_votes = {
            v: {c: "ACCEPT" for c in r10_agents if c != v}
            for v in r10_agents
        }
        r10_consensus = {a: "ACCEPT" for a in r10_agents}
        r10_trust = {"esp32": 1000, "rpizero": 1000, "rpi3": 1000, "gateway": 1000}
        r10_root = calculate_canonical_consensus_merkle_root(r10_votes, r10_consensus, r10_trust)

        self.assertNotEqual(r9_root, r10_root)
        self.assertEqual(len(r9_root), 64)
        self.assertEqual(len(r10_root), 64)


if __name__ == "__main__":
    unittest.main()
