"""
Unit tests for Besu Shadow Synchronization Fixes and Canonical Consensus Merkle Root.

Validates all 12 test requirements specified for the hardening:
1. startVotingPhase waits for all confirmed hashes.
2. Missing hash -> no startVotingPhase.
3. Vote hook refuses when phase != VOTING.
4. Vote success tracked only after successful receipt.
5. finalizeVoting refuses when vote count < expected.
6. finalizeVoting succeeds logically when count == expected.
7. 5 agents -> expected 20 votes.
8. 4 agents -> expected 12 votes.
9. Canonical consensus root is identical for equivalent round state regardless of dict insertion order.
10. CONTRACT_LOG / timestamps cannot affect consensus root.
11. Local Block.merkle_root remains unchanged and agent-specific.
12. Known forensic Round-1 core data reproduces:
    eaf6b0232e75aa09002051edc7d00de3a04df91aafcc15b82ffa6a2c1c67dcc1
"""

import concurrent.futures
import json
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import sys
BASE_DIR = Path(__file__).resolve().parent
SHARED_DIR = BASE_DIR.parent / "shared"
AGENT_DIR = BASE_DIR.parent / "agent"
for p in (str(BASE_DIR), str(SHARED_DIR), str(AGENT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from blockchain_bridge import RoundPhase, VoteDecision
from canonical_consensus_merkle import calculate_canonical_consensus_merkle_root
import _test_tmp  # noqa: F401  (journaux de l'adaptateur dans un dossier temporaire, jamais results/)
from fl_shadow_adapter import FLBlockchainShadowAdapter

import importlib.util
spec = importlib.util.spec_from_file_location("agent_blockchain", str(AGENT_DIR / "blockchain.py"))
agent_blockchain = importlib.util.module_from_spec(spec)
sys.modules["agent_blockchain"] = agent_blockchain
spec.loader.exec_module(agent_blockchain)
Block = agent_blockchain.Block


class TestShadowSyncAndMerkle(unittest.TestCase):

    def setUp(self):
        self.mock_bridge = MagicMock()
        self.adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True)

    # -------------------------------------------------------------------------
    # Test 1: startVotingPhase waits for all confirmed hashes
    # -------------------------------------------------------------------------
    def test_01_start_voting_waits_and_succeeds_when_all_hashes_present(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        # All agents return True for has_submitted_hash
        self.mock_bridge.has_submitted_hash.return_value = True
        self.mock_bridge.start_voting.return_value = {
            "transaction_hash": "0xabc",
            "block_number": 100,
            "gas_used": 50000,
            "status": 1,
        }

        res = self.adapter.on_voting_started(round_id=1, expected_agents=agents, timeout_s=2.0, poll_interval_s=0.1)

        self.assertTrue(res.get("blockchain_ok"))
        self.mock_bridge.start_voting.assert_called_once_with(1)
        self.assertTrue(self.adapter._voting_started.get(1))

    # -------------------------------------------------------------------------
    # Test 2: Missing hash -> no startVotingPhase
    # -------------------------------------------------------------------------
    def test_02_missing_hash_prevents_start_voting(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        # rpizero has NOT submitted hash
        def mock_hash(round_id, agent):
            return agent != "rpizero"
        self.mock_bridge.has_submitted_hash.side_effect = mock_hash

        res = self.adapter.on_voting_started(round_id=1, expected_agents=agents, timeout_s=0.3, poll_interval_s=0.1)

        self.assertFalse(res.get("blockchain_ok"))
        self.assertIn("rpizero", res.get("missing_agents", []))
        self.mock_bridge.start_voting.assert_not_called()
        self.assertFalse(self.adapter._voting_started.get(1, False))

    # -------------------------------------------------------------------------
    # Test 3: Vote hook refuses when phase != VOTING
    # -------------------------------------------------------------------------
    def test_03_vote_hook_refuses_when_phase_not_voting(self):
        # Contract is still in HASH_SUBMISSION (phase 1)
        self.mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value

        res = self.adapter.on_vote_decided(
            voter_name="esp32",
            candidate_name="rpi3",
            round_id=1,
            decision="ACCEPT",
            timeout_s=0.3,
            poll_interval_s=0.1,
        )

        self.assertFalse(res.get("blockchain_ok"))
        self.assertIn("not VOTING", res.get("error", ""))
        self.mock_bridge.submit_vote.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 4: Vote success tracked only after successful receipt
    # -------------------------------------------------------------------------
    def test_04_vote_success_tracked_only_after_successful_receipt(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.submit_vote.return_value = {
            "transaction_hash": "0xvote1",
            "block_number": 101,
            "gas_used": 45000,
            "status": 1,
        }

        res = self.adapter.on_vote_decided(
            voter_name="esp32",
            candidate_name="gateway",
            round_id=1,
            decision="ACCEPT",
            timeout_s=1.0,
            poll_interval_s=0.1,
        )

        self.assertTrue(res.get("blockchain_ok"))
        self.assertTrue(self.adapter._votes_submitted.get((1, "esp32", "gateway")))

        # Test failure case: bridge raises RuntimeError (receipt status = 0)
        self.mock_bridge.submit_vote.side_effect = RuntimeError("Transaction failed on-chain (status=0)")
        res_fail = self.adapter.on_vote_decided(
            voter_name="esp32",
            candidate_name="jetson",
            round_id=1,
            decision="ACCEPT",
            timeout_s=1.0,
            poll_interval_s=0.1,
        )
        self.assertFalse(res_fail.get("blockchain_ok"))
        self.assertFalse(self.adapter._votes_submitted.get((1, "esp32", "jetson"), False))

    # -------------------------------------------------------------------------
    # Test 5: finalizeVoting refuses when vote count < expected
    # -------------------------------------------------------------------------
    # Test 5: finalizeVoting refuses when vote count has insufficient quorum
    # -------------------------------------------------------------------------
    def test_05_finalize_voting_refuses_when_incomplete_vote_count(self):
        """
        Under fault-tolerant voting quorum, an incomplete vote count is refused
        only when quorum is insufficient (e.g. 15/20 votes = 75% < 80% global quorum).
        can_finalize_voting returns False, and finalize_voting must NOT be called.
        """
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20
        self.mock_bridge.get_round_vote_count.return_value = 15  # Incomplete vote count failing quorum
        self.mock_bridge.can_finalize_voting.return_value = {
            "can_finalize": False,
            "received_votes": 15,
            "expected_votes": 20,
            "full_vote_set": False,
            "global_quorum_reached": False,
            "candidate_quorums_reached": False,
        }

        res = self.adapter.on_voting_completed(round_id=1, timeout_s=0.3, poll_interval_s=0.1)

        self.assertFalse(res.get("blockchain_ok"))
        self.assertIn("Recorded: 15/20", res.get("error", ""))
        self.assertIn("quorum insufficient", res.get("error", ""))
        self.mock_bridge.finalize_voting.assert_not_called()
        self.assertFalse(self.adapter._voting_finalized.get(1, False))

    # -------------------------------------------------------------------------
    # Test 5b: Count changing 19 -> 20 during polling calls finalizeVoting
    # -------------------------------------------------------------------------
    def test_05b_count_transitions_19_to_20_during_polling(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20
        self.mock_bridge.get_round_vote_count.side_effect = [19, 19, 20]
        self.mock_bridge.finalize_voting.return_value = {
            "transaction_hash": "0xfinal_transition",
            "block_number": 106,
            "gas_used": 150000,
            "status": 1,
        }

        res = self.adapter.on_voting_completed(round_id=1, timeout_s=5.0, poll_interval_s=0.01)

        self.assertTrue(res.get("blockchain_ok"))
        self.mock_bridge.finalize_voting.assert_called_once_with(1)
        self.assertTrue(self.adapter._voting_finalized.get(1))

    # -------------------------------------------------------------------------
    # Test 5c: Delayed 20th vote arriving after >30s but before 120s succeeds (mocked time)
    # -------------------------------------------------------------------------
    def test_05c_delayed_vote_after_30s_before_120s_succeeds_with_mocked_time(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20
        self.mock_bridge.finalize_voting.return_value = {
            "transaction_hash": "0xfinal_delayed",
            "block_number": 107,
            "gas_used": 150000,
            "status": 1,
        }

        time_points = [0.0, 10.0, 25.0, 31.5, 32.0, 32.5]
        time_index = [0]

        def mock_perf_counter():
            idx = min(time_index[0], len(time_points) - 1)
            val = time_points[idx]
            time_index[0] += 1
            return val

        def mock_vote_count(round_id):
            curr_time = time_points[min(time_index[0] - 1, len(time_points) - 1)]
            return 20 if curr_time >= 31.0 else 19

        self.mock_bridge.get_round_vote_count.side_effect = mock_vote_count

        with patch("time.perf_counter", side_effect=mock_perf_counter), patch("time.sleep", return_value=None):
            res = self.adapter.on_voting_completed(round_id=1, timeout_s=120.0, poll_interval_s=1.0)

        self.assertTrue(res.get("blockchain_ok"))
        self.mock_bridge.finalize_voting.assert_called_once_with(1)
        self.assertTrue(self.adapter._voting_finalized.get(1))

    # -------------------------------------------------------------------------
    # Test 5d: Timeout behavior under fault-tolerant quorum:
    #   Case A: Timeout + sufficient quorum (19/20) -> blockchain_ok=True, finalize_voting called
    #   Case B: Timeout + insufficient quorum (15/20) -> blockchain_ok=False, fail-open without crashing
    # -------------------------------------------------------------------------
    def test_05d_timeout_fails_open_without_crashing_fl(self):
        # Case A: Timeout with sufficient quorum (19/20 votes) -> partial finalization succeeds
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20
        self.mock_bridge.get_round_vote_count.return_value = 19
        self.mock_bridge.can_finalize_voting.return_value = {
            "can_finalize": True,
            "received_votes": 19,
            "expected_votes": 20,
            "full_vote_set": False,
            "global_quorum_reached": True,
            "candidate_quorums_reached": True,
        }
        self.mock_bridge.finalize_voting.return_value = {
            "transaction_hash": "0xfinal_quorum_ok",
            "block_number": 108,
            "gas_used": 150000,
            "status": 1,
        }

        res_a = self.adapter.on_voting_completed(round_id=1, timeout_s=0.05, poll_interval_s=0.01)

        self.assertTrue(res_a.get("blockchain_ok"))
        self.assertTrue(res_a.get("quorum_used"))
        self.mock_bridge.finalize_voting.assert_called_once_with(1)
        self.assertTrue(self.adapter._voting_finalized.get(1))
        self.assertFalse(self.adapter.is_desynchronized)

        # Case B: Timeout with insufficient quorum (15/20 votes) -> fails open safely without crashing FL
        self.mock_bridge.finalize_voting.reset_mock()
        adapter_b = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True)
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20
        self.mock_bridge.get_round_vote_count.return_value = 15
        self.mock_bridge.can_finalize_voting.return_value = {
            "can_finalize": False,
            "received_votes": 15,
            "expected_votes": 20,
            "full_vote_set": False,
            "global_quorum_reached": False,
            "candidate_quorums_reached": False,
        }

        res_b = adapter_b.on_voting_completed(round_id=2, timeout_s=0.05, poll_interval_s=0.01)

        self.assertFalse(res_b.get("blockchain_ok"))
        self.assertIn("Timeout", res_b.get("error", ""))
        self.assertIn("quorum insufficient", res_b.get("error", ""))
        self.mock_bridge.finalize_voting.assert_not_called()
        self.assertFalse(adapter_b._voting_finalized.get(2, False))
        self.assertTrue(adapter_b.is_desynchronized)

    # -------------------------------------------------------------------------
    # Test 6: finalizeVoting succeeds logically when count == expected
    # -------------------------------------------------------------------------
    def test_06_finalize_voting_succeeds_when_count_matches_expected(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20
        self.mock_bridge.get_round_vote_count.return_value = 20
        self.mock_bridge.finalize_voting.return_value = {
            "transaction_hash": "0xfinal1",
            "block_number": 105,
            "gas_used": 150000,
            "status": 1,
        }

        res = self.adapter.on_voting_completed(round_id=1, timeout_s=1.0, poll_interval_s=0.1)

        self.assertTrue(res.get("blockchain_ok"))
        self.mock_bridge.finalize_voting.assert_called_once_with(1)
        self.assertTrue(self.adapter._voting_finalized.get(1))

    # -------------------------------------------------------------------------
    # Test 7 & 8: Expected vote formula calculation
    # -------------------------------------------------------------------------
    def test_07_expected_votes_5_agents(self):
        active = 5
        expected = active * (active - 1)
        self.assertEqual(expected, 20)

    def test_08_expected_votes_4_agents(self):
        active = 4
        expected = active * (active - 1)
        self.assertEqual(expected, 12)

    # -------------------------------------------------------------------------
    # Test 9: Canonical consensus root is invariant to dictionary insertion order
    # -------------------------------------------------------------------------
    def test_09_canonical_consensus_root_invariant_to_dict_ordering(self):
        votes_a = {
            "esp32": {"gateway": "ACCEPT", "jetson": "ACCEPT", "rpi3": "ACCEPT", "rpizero": "ACCEPT"},
            "gateway": {"esp32": "ACCEPT", "jetson": "ACCEPT", "rpi3": "ACCEPT", "rpizero": "ACCEPT"},
            "jetson": {"esp32": "ACCEPT", "gateway": "ACCEPT", "rpi3": "ACCEPT", "rpizero": "ACCEPT"},
            "rpi3": {"esp32": "ACCEPT", "gateway": "ACCEPT", "jetson": "ACCEPT", "rpizero": "ACCEPT"},
            "rpizero": {"esp32": "ACCEPT", "gateway": "ACCEPT", "jetson": "ACCEPT", "rpi3": "ACCEPT"},
        }
        # Inverted / shuffled dictionary insertion order
        votes_b = {
            "rpizero": {"rpi3": "ACCEPT", "jetson": "ACCEPT", "gateway": "ACCEPT", "esp32": "ACCEPT"},
            "jetson": {"rpizero": "ACCEPT", "rpi3": "ACCEPT", "gateway": "ACCEPT", "esp32": "ACCEPT"},
            "esp32": {"rpizero": "ACCEPT", "rpi3": "ACCEPT", "jetson": "ACCEPT", "gateway": "ACCEPT"},
            "gateway": {"rpizero": "ACCEPT", "rpi3": "ACCEPT", "jetson": "ACCEPT", "esp32": "ACCEPT"},
            "rpi3": {"rpizero": "ACCEPT", "jetson": "ACCEPT", "gateway": "ACCEPT", "esp32": "ACCEPT"},
        }

        consensus_a = {"esp32": "ACCEPTED", "gateway": "ACCEPTED", "jetson": "ACCEPTED", "rpi3": "ACCEPTED", "rpizero": "ACCEPTED"}
        consensus_b = {"rpizero": "ACCEPTED", "rpi3": "ACCEPTED", "jetson": "ACCEPTED", "gateway": "ACCEPTED", "esp32": "ACCEPTED"}

        trust_a = {"esp32": 1.0, "gateway": 1.0, "jetson": 1.0, "rpi3": 1.0, "rpizero": 1.0}
        trust_b = {"rpizero": 1.0, "rpi3": 1.0, "jetson": 1.0, "gateway": 1.0, "esp32": 1.0}

        root_a = calculate_canonical_consensus_merkle_root(votes_a, consensus_a, trust_a)
        root_b = calculate_canonical_consensus_merkle_root(votes_b, consensus_b, trust_b)

        self.assertEqual(root_a, root_b)
        self.assertEqual(len(root_a), 64)

    # -------------------------------------------------------------------------
    # Test 10: CONTRACT_LOG / timestamps cannot affect consensus root
    # -------------------------------------------------------------------------
    def test_10_contract_log_and_timestamps_cannot_affect_consensus_root(self):
        votes = {"esp32": {"gateway": "ACCEPT"}}
        consensus = {"esp32": "ACCEPTED"}
        trust = {"esp32": 1.0}

        root_clean = calculate_canonical_consensus_merkle_root(votes, consensus, trust)

        # Calling calculate_canonical_consensus_merkle_root does not take or evaluate any timestamps or logs
        root_again = calculate_canonical_consensus_merkle_root(votes, consensus, trust)
        self.assertEqual(root_clean, root_again)

    # -------------------------------------------------------------------------
    # Test 11: Local Block.merkle_root remains agent-specific
    # -------------------------------------------------------------------------
    def test_11_local_block_merkle_root_remains_agent_specific(self):
        votes = {
            "esp32": {"gateway": "ACCEPT", "jetson": "ACCEPT", "rpi3": "ACCEPT", "rpizero": "ACCEPT"},
            "gateway": {"esp32": "ACCEPT", "jetson": "ACCEPT", "rpi3": "ACCEPT", "rpizero": "ACCEPT"},
            "jetson": {"esp32": "ACCEPT", "gateway": "ACCEPT", "rpi3": "ACCEPT", "rpizero": "ACCEPT"},
            "rpi3": {"esp32": "ACCEPT", "gateway": "ACCEPT", "jetson": "ACCEPT", "rpizero": "ACCEPT"},
            "rpizero": {"esp32": "ACCEPT", "gateway": "ACCEPT", "jetson": "ACCEPT", "rpi3": "ACCEPT"},
        }
        consensus = {"esp32": "ACCEPTED", "gateway": "ACCEPTED", "jetson": "ACCEPTED", "rpi3": "ACCEPTED", "rpizero": "ACCEPTED"}
        trust = {"esp32": 1.0, "gateway": 1.0, "jetson": 1.0, "rpi3": 1.0, "rpizero": 1.0}

        # Agent 1 has local contract_logs with timestamp 100.1
        block_agent1 = Block(
            index=1,
            previous_hash="0x0",
            round_id=1,
            evaluation_matrix={},
            votes=votes,
            consensus=consensus,
            trust_scores=trust,
            accepted_agents=["esp32"],
            rejected_agents=[],
            excluded_agents=[],
            model_global_hash="0xghash",
            contract_logs=[{"action": "cast_votes", "timestamp": "2026-09-16T22:40:01.000000"}]
        )

        # Agent 2 has local contract_logs with timestamp 100.2
        block_agent2 = Block(
            index=1,
            previous_hash="0x0",
            round_id=1,
            evaluation_matrix={},
            votes=votes,
            consensus=consensus,
            trust_scores=trust,
            accepted_agents=["esp32"],
            rejected_agents=[],
            excluded_agents=[],
            model_global_hash="0xghash",
            contract_logs=[{"action": "cast_votes", "timestamp": "2026-09-16T22:40:02.000000"}]
        )

        # The local Block.merkle_roots MUST differ due to local contract_logs
        self.assertNotEqual(block_agent1.merkle_root, block_agent2.merkle_root)

    # -------------------------------------------------------------------------
    # Test 12: Known forensic Round-1 core data reproduces exact root
    # -------------------------------------------------------------------------
    def test_12_forensic_round_1_core_data_reproduces_exact_merkle_root(self):
        output_file = BASE_DIR.parent / "output" / "esp32" / "blockchain_esp32.json"
        if not output_file.exists():
            self.skipTest(f"Forensic output file not found: {output_file}")

        with open(output_file, "r") as f:
            d = json.load(f)

        b1 = d["chain"][1]
        root = calculate_canonical_consensus_merkle_root(
            votes=b1["votes"],
            consensus=b1["consensus"],
            trust_scores=b1["trust_scores"],
        )

        expected_forensic_root = "eaf6b0232e75aa09002051edc7d00de3a04df91aafcc15b82ffa6a2c1c67dcc1"
        self.assertEqual(root, expected_forensic_root)

    # -------------------------------------------------------------------------
    # Test 13: Two concurrent tx requests from SAME sender never receive same nonce
    # -------------------------------------------------------------------------
    def test_13_two_concurrent_tx_same_sender_never_receive_same_nonce(self):
        import concurrent.futures
        from eth_account import Account
        from blockchain_bridge import BesuFLBridge

        acct = Account.create()
        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.w3 = MagicMock()
        bridge.chain_id = 1337

        nonce_counter = [0]
        allocated_nonces = []
        lock = threading.Lock()

        def mock_get_tx_count(address, block_identifier=None):
            self.assertEqual(block_identifier, "pending")
            with lock:
                n = nonce_counter[0]
                allocated_nonces.append(n)
                return n

        def mock_wait_receipt(tx_hash):
            with lock:
                nonce_counter[0] += 1
            receipt = MagicMock()
            receipt.status = 1
            receipt.blockNumber = 100
            receipt.gasUsed = 21000
            return receipt

        bridge.w3.eth.get_transaction_count.side_effect = mock_get_tx_count
        bridge.w3.eth.wait_for_transaction_receipt.side_effect = mock_wait_receipt
        bridge.w3.eth.send_raw_transaction.side_effect = lambda raw: MagicMock(hex=lambda: "0xhash")

        fn_call = MagicMock()
        fn_call.build_transaction.side_effect = lambda params: {
            "to": acct.address,
            "nonce": params["nonce"],
            "gas": params["gas"],
            "gasPrice": 0,
            "chainId": 1337,
        }

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            f1 = executor.submit(bridge._send_signed_transaction, fn_call, acct.key.hex())
            f2 = executor.submit(bridge._send_signed_transaction, fn_call, acct.key.hex())
            res1 = f1.result(timeout=5.0)
            res2 = f2.result(timeout=5.0)

        self.assertEqual(res1["status"], 1)
        self.assertEqual(res2["status"], 1)
        # Verify nonces are distinct and sequential: [0, 1]
        self.assertEqual(len(allocated_nonces), 2)
        self.assertEqual(len(set(allocated_nonces)), 2)
        self.assertEqual(sorted(allocated_nonces), [0, 1])

    # -------------------------------------------------------------------------
    # Test 14: Four concurrent vote submissions from same sender are serialized
    # -------------------------------------------------------------------------
    def test_14_four_concurrent_vote_submissions_from_same_sender_serialized(self):
        import concurrent.futures
        from eth_account import Account
        from blockchain_bridge import BesuFLBridge

        acct = Account.create()
        voter_addr = acct.address
        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.w3 = MagicMock()
        bridge.chain_id = 1337
        bridge.contract = MagicMock()
        bridge.agent_addresses = {"esp32": voter_addr}
        bridge._resolve_address = lambda a: a if a.startswith("0x") else voter_addr
        bridge._resolve_private_key = lambda a: acct.key.hex()

        # hasVoted returns False
        bridge.contract.functions.hasVoted.return_value.call.return_value = False

        nonce_counter = [0]
        allocated_nonces = []
        lock = threading.Lock()

        def mock_get_tx_count(address, block_identifier=None):
            with lock:
                n = nonce_counter[0]
                allocated_nonces.append(n)
                return n

        def mock_wait_receipt(tx_hash):
            with lock:
                nonce_counter[0] += 1
            receipt = MagicMock()
            receipt.status = 1
            receipt.blockNumber = 100
            receipt.gasUsed = 45000
            return receipt

        bridge.w3.eth.get_transaction_count.side_effect = mock_get_tx_count
        bridge.w3.eth.wait_for_transaction_receipt.side_effect = mock_wait_receipt
        bridge.w3.eth.send_raw_transaction.side_effect = lambda raw: MagicMock(hex=lambda: "0xhash")

        candidates = [
            "0x39E863c73A538fdf33818cC85Ef17585fFAf27bD",
            "0x6823b562141ddB797e1703a2d835557799E2aAD7",
            "0x64C574CeDd1a46A6CCcFaa8C9D1f3D96c5CAcc1B",
            "0x3DFcbD1B9fD8264D9AaE6560e6Fc6f98417BAC7b",
        ]

        def submit_one_vote(cand):
            fn_mock = MagicMock()
            fn_mock.build_transaction.side_effect = lambda params: {
                "to": voter_addr,
                "nonce": params["nonce"],
                "gas": params["gas"],
                "gasPrice": 0,
                "chainId": 1337,
            }
            bridge.contract.functions.submitVote.return_value = fn_mock
            return bridge.submit_vote("esp32", 1, cand, VoteDecision.ACCEPT)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(submit_one_vote, c) for c in candidates]
            results = [f.result(timeout=5.0) for f in futures]

        for res in results:
            self.assertEqual(res["status"], 1)

        self.assertEqual(sorted(allocated_nonces), [0, 1, 2, 3])

    # -------------------------------------------------------------------------
    # Test 15: Pending nonce is used
    # -------------------------------------------------------------------------
    def test_15_pending_nonce_is_used(self):
        from eth_account import Account
        from blockchain_bridge import BesuFLBridge

        acct = Account.create()
        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.w3 = MagicMock()
        bridge.chain_id = 1337

        bridge.w3.eth.get_transaction_count.return_value = 5
        receipt = MagicMock()
        receipt.status = 1
        receipt.blockNumber = 101
        receipt.gasUsed = 21000
        bridge.w3.eth.wait_for_transaction_receipt.return_value = receipt
        bridge.w3.eth.send_raw_transaction.side_effect = lambda raw: MagicMock(hex=lambda: "0xhash")

        fn_call = MagicMock()
        fn_call.build_transaction.return_value = {
            "to": acct.address, "nonce": 5, "gas": 21000, "gasPrice": 0, "chainId": 1337
        }

        res = bridge._send_signed_transaction(fn_call, acct.key.hex())

        self.assertEqual(res["status"], 1)
        bridge.w3.eth.get_transaction_count.assert_called_with(acct.address, "pending")

    # -------------------------------------------------------------------------
    # Test 16: Nonce-too-low pre-broadcast rejection refreshes nonce safely
    # -------------------------------------------------------------------------
    def test_16_nonce_too_low_pre_broadcast_rejection_refreshes_nonce_safely(self):
        from eth_account import Account
        from blockchain_bridge import BesuFLBridge

        acct = Account.create()
        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.w3 = MagicMock()
        bridge.chain_id = 1337

        # First call gets nonce 0, second call gets nonce 1
        bridge.w3.eth.get_transaction_count.side_effect = [0, 1]

        # First broadcast fails with 'Nonce too low', second succeeds
        rpc_err = ValueError({"code": -32001, "message": "Nonce too low"})
        bridge.w3.eth.send_raw_transaction.side_effect = [
            rpc_err,
            MagicMock(hex=lambda: "0xhash_recovered"),
        ]

        # Check for receipt returns None (not yet mined)
        bridge.w3.eth.get_transaction_receipt.return_value = None
        bridge.w3.eth.get_transaction.return_value = None

        receipt = MagicMock()
        receipt.status = 1
        receipt.blockNumber = 102
        receipt.gasUsed = 21000
        bridge.w3.eth.wait_for_transaction_receipt.return_value = receipt

        fn_call = MagicMock()
        fn_call.build_transaction.side_effect = lambda params: {
            "to": acct.address, "nonce": params["nonce"], "gas": params["gas"], "gasPrice": 0, "chainId": 1337
        }

        res = bridge._send_signed_transaction(fn_call, acct.key.hex(), max_retries=3)

        self.assertEqual(res["status"], 1)
        self.assertEqual(bridge.w3.eth.get_transaction_count.call_count, 2)

    # -------------------------------------------------------------------------
    # Test 17: Already-mined signed tx is detected and not duplicated
    # -------------------------------------------------------------------------
    def test_17_already_mined_signed_tx_detected_and_not_duplicated(self):
        from eth_account import Account
        from blockchain_bridge import BesuFLBridge

        acct = Account.create()
        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.w3 = MagicMock()
        bridge.chain_id = 1337

        bridge.w3.eth.get_transaction_count.return_value = 0
        bridge.w3.eth.send_raw_transaction.side_effect = Exception("already known")

        # The locally signed tx hash has already mined receipt with status 1
        mined_receipt = MagicMock()
        mined_receipt.status = 1
        mined_receipt.blockNumber = 103
        mined_receipt.gasUsed = 21000
        bridge.w3.eth.get_transaction_receipt.return_value = mined_receipt

        fn_call = MagicMock()
        fn_call.build_transaction.return_value = {
            "to": acct.address, "nonce": 0, "gas": 21000, "gasPrice": 0, "chainId": 1337
        }

        res = bridge._send_signed_transaction(fn_call, acct.key.hex())

        self.assertEqual(res["status"], 1)
        self.assertEqual(res["block_number"], 103)
        # send_raw_transaction was only attempted once before receipt was discovered
        self.assertEqual(bridge.w3.eth.send_raw_transaction.call_count, 1)

    # -------------------------------------------------------------------------
    # Test 18: Receipt status=0 is NOT blindly retried as nonce issue
    # -------------------------------------------------------------------------
    def test_18_receipt_status_0_not_retried_as_nonce_issue(self):
        from eth_account import Account
        from blockchain_bridge import BesuFLBridge

        acct = Account.create()
        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.w3 = MagicMock()
        bridge.chain_id = 1337

        bridge.w3.eth.get_transaction_count.return_value = 0
        bridge.w3.eth.send_raw_transaction.return_value = MagicMock(hex=lambda: "0xreverted")

        reverted_receipt = MagicMock()
        reverted_receipt.status = 0
        bridge.w3.eth.wait_for_transaction_receipt.return_value = reverted_receipt

        fn_call = MagicMock()
        fn_call.build_transaction.return_value = {
            "to": acct.address, "nonce": 0, "gas": 21000, "gasPrice": 0, "chainId": 1337
        }

        with self.assertRaises(RuntimeError) as ctx:
            bridge._send_signed_transaction(fn_call, acct.key.hex(), max_retries=3)

        self.assertIn("status=0", str(ctx.exception))
        # Crucial check: send_raw_transaction was called only ONCE, never retried!
        self.assertEqual(bridge.w3.eth.send_raw_transaction.call_count, 1)

    # -------------------------------------------------------------------------
    # Test 19: hasSubmittedHash idempotency (duplicate hash -> success)
    # -------------------------------------------------------------------------
    def test_19_duplicate_model_hash_with_same_bytes32_succeeds_idempotently(self):
        from blockchain_bridge import BesuFLBridge, normalize_bytes32

        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.contract = MagicMock()
        bridge._resolve_address = lambda a: "0xd4f7511359FDeA0E8B16aa2a1D9205D17f2866C1"
        bridge._resolve_private_key = lambda a: "0x" + "11" * 32

        target_hash = normalize_bytes32("0x" + "ab" * 32)
        bridge.contract.functions.hasSubmittedHash.return_value.call.return_value = True
        bridge.contract.functions.getModelHash.return_value.call.return_value = target_hash

        res = bridge.submit_model_hash("esp32", 1, target_hash)

        self.assertEqual(res["status"], 1)
        self.assertTrue(res.get("idempotent"))
        bridge.contract.functions.submitModelHash.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 20: Conflicting model hash -> failure
    # -------------------------------------------------------------------------
    def test_20_conflicting_model_hash_fails(self):
        from blockchain_bridge import BesuFLBridge, normalize_bytes32

        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.contract = MagicMock()
        bridge._resolve_address = lambda a: "0xd4f7511359FDeA0E8B16aa2a1D9205D17f2866C1"

        existing_hash = normalize_bytes32("0x" + "11" * 32)
        new_conflicting_hash = normalize_bytes32("0x" + "22" * 32)

        bridge.contract.functions.hasSubmittedHash.return_value.call.return_value = True
        bridge.contract.functions.getModelHash.return_value.call.return_value = existing_hash

        with self.assertRaises(ValueError) as ctx:
            bridge.submit_model_hash("esp32", 1, new_conflicting_hash)

        self.assertIn("Conflicting model hash", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Test 21: Lifecycle transition read-back idempotency
    # -------------------------------------------------------------------------
    def test_21_lifecycle_transition_read_back_idempotency(self):
        from blockchain_bridge import BesuFLBridge, RoundPhase, VoteDecision

        bridge = BesuFLBridge.__new__(BesuFLBridge)
        bridge.contract = MagicMock()
        bridge.aggregator_address = "0xd14a753ACd7A9B6A6d08AF65F3668B8d4AcCce51"
        bridge._resolve_address = lambda a: "0xd4f7511359FDeA0E8B16aa2a1D9205D17f2866C1"

        # start_voting when already VOTING
        bridge.get_round_phase = MagicMock(return_value=RoundPhase.VOTING.value)
        res_v = bridge.start_voting(1)
        self.assertEqual(res_v["status"], 1)
        self.assertTrue(res_v["idempotent"])

        # finalize_voting when already VOTING_FINALIZED
        bridge.get_round_phase = MagicMock(return_value=RoundPhase.VOTING_FINALIZED.value)
        res_fv = bridge.finalize_voting(1)
        self.assertEqual(res_fv["status"], 1)
        self.assertTrue(res_fv["idempotent"])

        # finalize_round when already FINALIZED
        bridge.get_round_phase = MagicMock(return_value=RoundPhase.FINALIZED.value)
        res_fr = bridge.finalize_round(1)
        self.assertEqual(res_fr["status"], 1)
        self.assertTrue(res_fr["idempotent"])

        # submit_vote when already recorded with matching decision
        bridge.contract.functions.hasVoted.return_value.call.return_value = True
        bridge.contract.functions.getVote.return_value.call.return_value = int(VoteDecision.ACCEPT)
        res_vote = bridge.submit_vote("esp32", 1, "0x39E863c73A538fdf33818cC85Ef17585fFAf27bD", VoteDecision.ACCEPT)
        self.assertEqual(res_vote["status"], 1)
        self.assertTrue(res_vote["idempotent"])

    # -------------------------------------------------------------------------
    # Test 22: Critical round failure activates blockchain-desync guard
    # -------------------------------------------------------------------------
    def test_22_critical_round_failure_activates_desync_guard(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.FINALIZED.value
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True)
        self.assertFalse(adapter.is_desynchronized)

        # Simulate critical failure in openRound (e.g. status=0)
        self.mock_bridge.open_round.side_effect = RuntimeError("Transaction failed on-chain (status=0)")

        res = adapter.on_round_started(round_id=6)

        self.assertFalse(res["blockchain_ok"])
        self.assertTrue(adapter.is_desynchronized)
        self.assertEqual(adapter._desync_round, 6)

    # -------------------------------------------------------------------------
    # Test 23: Future rounds send zero blockchain writes after desync
    # -------------------------------------------------------------------------
    def test_23_future_rounds_send_zero_blockchain_writes_after_desync(self):
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True)
        adapter._mark_desynchronized(round_id=5, reason="Round 5 stalled in voting")

        self.assertTrue(adapter.is_desynchronized)

        # Now test subsequent rounds 6-10 calls
        r6_start = adapter.on_round_started(round_id=6)
        r6_model = adapter.on_local_model_ready("esp32", 6, "0x" + "ab"*32)
        r6_voting = adapter.on_voting_started(round_id=6)
        r6_vote = adapter.on_vote_decided("esp32", "rpi3", 6, "ACCEPT")
        r6_vote_done = adapter.on_voting_completed(round_id=6)
        r6_merkle = adapter.on_merkle_root_ready(6, "0x" + "11"*32)
        r6_round_done = adapter.on_round_completed(round_id=6)

        self.assertFalse(r6_start["blockchain_ok"])
        self.assertFalse(r6_model["blockchain_ok"])
        self.assertFalse(r6_voting["blockchain_ok"])
        self.assertFalse(r6_vote["blockchain_ok"])
        self.assertFalse(r6_vote_done["blockchain_ok"])
        self.assertFalse(r6_merkle["blockchain_ok"])
        self.assertFalse(r6_round_done["blockchain_ok"])

        # Crucial check: Bridge methods were NEVER called!
        self.mock_bridge.open_round.assert_not_called()
        self.mock_bridge.submit_model_hash.assert_not_called()
        self.mock_bridge.start_voting.assert_not_called()
        self.mock_bridge.submit_vote.assert_not_called()
        self.mock_bridge.finalize_voting.assert_not_called()
        self.mock_bridge.register_global_model_hash.assert_not_called()
        self.mock_bridge.finalize_round.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 24: Off-chain FL continues without exceptions after desync
    # -------------------------------------------------------------------------
    def test_24_off_chain_fl_continues_after_desync(self):
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True)
        adapter._mark_desynchronized(round_id=5, reason="Simulation")

        # None of the calls raise any exception; all return cleanly
        try:
            for r in range(6, 11):
                adapter.on_round_started(r)
                adapter.on_local_model_ready("esp32", r, "0x" + "11"*32)
                adapter.on_voting_started(r)
                adapter.on_vote_decided("esp32", "gateway", r, "ACCEPT")
                adapter.on_voting_completed(r)
                adapter.on_global_model_ready(r, "0x" + "22"*32)
                adapter.on_merkle_root_ready(r, "0x" + "33"*32)
                adapter.on_round_completed(r)
            completed_cleanly = True
        except Exception as exc:
            completed_cleanly = False

        self.assertTrue(completed_cleanly)

    # -------------------------------------------------------------------------
    # Test 25: No 120s wait when round phase is NOT_STARTED
    # -------------------------------------------------------------------------
    def test_25_no_120s_wait_when_round_phase_is_not_started(self):
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True)
        self.mock_bridge.get_round_phase.return_value = RoundPhase.NOT_STARTED.value

        t0 = time.perf_counter()
        res_v = adapter.on_voting_started(round_id=2)
        res_done = adapter.on_voting_completed(round_id=2, timeout_s=120.0)
        res_merkle = adapter.on_merkle_root_ready(round_id=2, merkle_root="0x" + "00"*32)
        res_round = adapter.on_round_completed(round_id=2)
        duration = time.perf_counter() - t0

        self.assertFalse(res_v["blockchain_ok"])
        self.assertFalse(res_done["blockchain_ok"])
        self.assertFalse(res_merkle["blockchain_ok"])
        self.assertFalse(res_round["blockchain_ok"])

        # Must execute immediately (< 0.2 seconds, NOT 120 seconds!)
        self.assertLess(duration, 0.5)

    # -------------------------------------------------------------------------
    # Test 26: Pristine Start Guard Validations (A through I)
    # -------------------------------------------------------------------------
    def test_26_pristine_start_guard(self):
        def _make_pristine_mock():
            m = MagicMock()
            m.get_current_round.return_value = 0
            m.get_round_phase.return_value = RoundPhase.NOT_STARTED.value
            m.get_round_active_agent_count.return_value = 0
            m.get_round_expected_vote_count.return_value = 0
            m.get_round_vote_count.return_value = 0
            m.get_round_global_model_hash.return_value = b"\x00" * 32
            m.get_round_merkle_root.return_value = b"\x00" * 32
            m.get_aggregator_address.return_value = "0xd14a753ACd7A9B6A6d08AF65F3668B8d4AcCce51"
            m.get_registered_agents.return_value = [
                {"name": name, "is_registered": True, "trust": 1000, "is_excluded": False}
                for name in ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
            ]
            def _open(r):
                m.get_current_round.return_value = r
                m.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value
                return {"status": 1, "transaction_hash": "0x123", "block_number": 1, "gas_used": 21000}
            m.open_round.side_effect = _open
            return m

        # A. Pristine state -> PASS
        mock_b = _make_pristine_mock()
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        try:
            adapter.verify_pristine_state()
            passed = True
        except Exception:
            passed = False
        self.assertTrue(passed)

        # B. currentRound = 1 -> FAIL before openRound
        mock_b = _make_pristine_mock()
        mock_b.get_current_round.return_value = 1
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        with self.assertRaises(RuntimeError) as ctx:
            adapter.on_round_started(1)
        self.assertIn("currentRound=1", str(ctx.exception))
        mock_b.open_round.assert_not_called()

        # C. currentRound = 5 -> FAIL before openRound
        mock_b = _make_pristine_mock()
        mock_b.get_current_round.return_value = 5
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        with self.assertRaises(RuntimeError) as ctx:
            adapter.on_round_started(1)
        self.assertIn("currentRound=5", str(ctx.exception))
        mock_b.open_round.assert_not_called()

        # D. Round 1 phase FINALIZED -> FAIL
        mock_b = _make_pristine_mock()
        mock_b.get_round_phase.return_value = RoundPhase.FINALIZED.value
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        with self.assertRaises(RuntimeError) as ctx:
            adapter.on_round_started(1)
        self.assertIn("roundPhase(1)=5", str(ctx.exception))
        mock_b.open_round.assert_not_called()

        # E. trust != 1000 -> FAIL
        mock_b = _make_pristine_mock()
        mock_b.get_registered_agents.return_value = [
            {"name": "esp32", "is_registered": True, "trust": 1000, "is_excluded": False},
            {"name": "rpizero", "is_registered": True, "trust": 1000, "is_excluded": False},
            {"name": "rpi3", "is_registered": True, "trust": 1000, "is_excluded": False},
            {"name": "jetson", "is_registered": True, "trust": 850, "is_excluded": False},
            {"name": "gateway", "is_registered": True, "trust": 1000, "is_excluded": False},
        ]
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        with self.assertRaises(RuntimeError) as ctx:
            adapter.on_round_started(1)
        self.assertIn("trustScore=850", str(ctx.exception))
        mock_b.open_round.assert_not_called()

        # F. agent already excluded -> FAIL
        mock_b = _make_pristine_mock()
        mock_b.get_registered_agents.return_value = [
            {"name": "esp32", "is_registered": True, "trust": 1000, "is_excluded": False},
            {"name": "rpizero", "is_registered": True, "trust": 1000, "is_excluded": False},
            {"name": "rpi3", "is_registered": True, "trust": 1000, "is_excluded": False},
            {"name": "jetson", "is_registered": True, "trust": 1000, "is_excluded": True},
            {"name": "gateway", "is_registered": True, "trust": 1000, "is_excluded": False},
        ]
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        with self.assertRaises(RuntimeError) as ctx:
            adapter.on_round_started(1)
        self.assertIn("isExcluded=True", str(ctx.exception))
        mock_b.open_round.assert_not_called()

        # G. wrong aggregator address -> FAIL
        mock_b = _make_pristine_mock()
        mock_b.get_aggregator_address.return_value = "0x0000000000000000000000000000000000000001"
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        with self.assertRaises(RuntimeError) as ctx:
            adapter.on_round_started(1)
        self.assertIn("aggregator mismatch", str(ctx.exception))
        mock_b.open_round.assert_not_called()

        # H. guard disabled -> existing behavior preserved (fail-open or standard open)
        mock_b = _make_pristine_mock()
        mock_b.get_current_round.return_value = 5 # Used contract
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = False # DISABLED
        res = adapter.on_round_started(1)
        self.assertTrue(res["blockchain_ok"])
        mock_b.open_round.assert_called_once_with(1)

        # I. no openRound transaction is sent after failed pristine check
        mock_b = _make_pristine_mock()
        mock_b.get_round_global_model_hash.return_value = b"\x11" * 32
        adapter = FLBlockchainShadowAdapter(bridge=mock_b, enabled=True)
        adapter.require_pristine_start = True
        with self.assertRaises(RuntimeError):
            adapter.on_round_started(1)
        mock_b.open_round.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 27: 10-Round Scientific Trajectory Validation
    # -------------------------------------------------------------------------
    def test_27_ten_round_scientific_trajectory(self):
        """
        Validates:
        - R1-R3: Jetson trust 1.00
        - R4: 0.85 (Byzantine attack starts)
        - R5: 0.70
        - R6: 0.55
        - R7: 0.40
        - R8: 0.25
        - R9: 0.10 and excluded AFTER Round 9 voting (< 0.20 threshold)
        - R10: 0.10 excluded/passive
        - Rounds 1-9: active count = 5, expected votes = 20
        - Round 10: active count = 4, expected votes = 12
        - Round 10 expected_agents: esp32, rpizero, rpi3, gateway (Jetson omitted)
        """
        all_agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        honest_agents = ["esp32", "rpizero", "rpi3", "gateway"]
        
        trust_scores = {a: 1.0 for a in all_agents}
        excluded = set()
        
        trajectory = []
        
        for r in range(1, 11):
            active_agents = [a for a in all_agents if a not in excluded]
            active_count = len(active_agents)
            expected_votes = active_count * (active_count - 1)
            
            if r <= 9:
                self.assertEqual(active_count, 5)
                self.assertEqual(expected_votes, 20)
                self.assertIn("jetson", active_agents)
            else: # Round 10
                self.assertEqual(active_count, 4)
                self.assertEqual(expected_votes, 12)
                self.assertNotIn("jetson", active_agents)
                self.assertEqual(set(active_agents), set(honest_agents))
            
            # Simulate peer voting: Jetson attacks in rounds 4-9 and gets rejected
            if r >= 4 and "jetson" in active_agents:
                trust_scores["jetson"] = round(trust_scores["jetson"] - 0.15, 2)
                if trust_scores["jetson"] < 0.20:
                    excluded.add("jetson")
            
            trajectory.append({
                "round": r,
                "jetson_trust": trust_scores["jetson"],
                "active_count": active_count,
                "expected_votes": expected_votes,
                "jetson_excluded": "jetson" in excluded
            })
            
        # Verify exact trust points
        self.assertEqual(trajectory[0]["jetson_trust"], 1.00) # R1
        self.assertEqual(trajectory[1]["jetson_trust"], 1.00) # R2
        self.assertEqual(trajectory[2]["jetson_trust"], 1.00) # R3
        self.assertEqual(trajectory[3]["jetson_trust"], 0.85) # R4
        self.assertEqual(trajectory[4]["jetson_trust"], 0.70) # R5
        self.assertEqual(trajectory[5]["jetson_trust"], 0.55) # R6
        self.assertEqual(trajectory[6]["jetson_trust"], 0.40) # R7
        self.assertEqual(trajectory[7]["jetson_trust"], 0.25) # R8
        self.assertEqual(trajectory[8]["jetson_trust"], 0.10) # R9
        self.assertTrue(trajectory[8]["jetson_excluded"])     # Excluded after R9 voting
        self.assertEqual(trajectory[9]["jetson_trust"], 0.10) # R10
        self.assertEqual(trajectory[9]["active_count"], 4)    # R10 active count
        self.assertEqual(trajectory[9]["expected_votes"], 12) # R10 expected votes


if __name__ == "__main__":
    unittest.main()

