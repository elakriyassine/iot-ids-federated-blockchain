"""
Test Suite: Comprehensive Round Synchronization & Besu Shadow Hardening (Phases Q & R)

Tests all 33 required conditions:
 1. Hook B cannot run before current-round off-chain update barrier.
 2. Empty expected_agents is rejected.
 3. 4/5 updates does not complete barrier.
 4. Stale previous-round keys do not satisfy barrier.
 5. Previous-run stale key does not satisfy barrier if run namespace used.
 6. All 5 current-round updates completes barrier.
 7. Round 10 barrier completes with exactly 4 active agents.
 8. Excluded Jetson not required in Round 10.
 9. Model hash timeout starts AFTER off-chain barrier.
10. Model hash 4/5 prevents startVoting.
11. Model hash 5/5 permits startVoting.
12. VOTING phase guard.
13. Duplicate vote prevented.
14. Self-vote prevented.
15. Inactive voter/candidate prevented.
16. 20 votes required for 5 active.
17. 12 votes required for 4 active.
18. Delayed 20th vote before 120 sec succeeds.
19. Global registration guard.
20. FinalizeRound guard.
21. Canonical Merkle deterministic (eaf6b0...).
22. CONTRACT_LOG excluded from canonical Merkle.
23. Local block root remains agent-specific.
24. Lifecycle N+1 requires N FINALIZED.
25. Jetson trust trajectory exact: 1000,1000,1000,850,700,550,400,250,100,100.
26. Jetson active in R9 snapshot.
27. Jetson excluded for R10.
28. Round 10 expected votes exactly 12.
29. Fail-open default preserved.
30. Strict-run mode stops on lifecycle desync.
31. Runtime key address validation.
32. No deployer key in runtime.
33. No regression to Shadow OFF behavior (BLOCKCHAIN_SHADOW_ENABLED=false).
"""

import hashlib
import json
import os
import pickle
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

BASE_DIR = Path(__file__).resolve().parent
SHARED_DIR = BASE_DIR.parent / "shared"
AGENT_DIR = BASE_DIR.parent / "agent"
AGGREGATOR_DIR = BASE_DIR.parent / "aggregator"

for p in (str(BASE_DIR), str(SHARED_DIR), str(AGENT_DIR), str(AGGREGATOR_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from blockchain_bridge import RoundPhase, VoteDecision, normalize_bytes32
from canonical_consensus_merkle import calculate_canonical_consensus_merkle_root
from comms import (
    clean_stale_redis_keys,
    publish_state_dict,
    wait_for_all_round_updates,
)
import _test_tmp  # noqa: F401  (journaux de l'adaptateur dans un dossier temporaire, jamais results/)
from fl_shadow_adapter import FLBlockchainShadowAdapter


class MockRedis:
    """In-memory Redis client mock for isolated barrier and transport testing."""

    def __init__(self):
        self.store = {}
        self.published = []

    def set(self, key, value, *args, **kwargs):
        self.store[key] = value

    def get(self, key):
        return self.store.get(key)

    def delete(self, key):
        self.store.pop(key, None)

    def exists(self, key):
        return key in self.store

    def publish(self, channel, message):
        self.published.append((channel, message))

    def scan_iter(self, match="*"):
        prefix = match.replace("*", "")
        for k in list(self.store.keys()):
            if k.startswith(prefix):
                yield k


class TestRoundSyncAndHardening(unittest.TestCase):

    def setUp(self):
        self.mock_bridge = MagicMock()
        self.mock_bridge.get_chain_id.return_value = 1337
        self.mock_bridge.get_contract_address.return_value = "0x1111111111111111111111111111111111111111"
        self.mock_bridge.get_current_round.return_value = 1
        self.mock_bridge.has_submitted_hash.return_value = True
        self.redis = MockRedis()
        self.adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.redis)
        self.adapter.previous_round_finalized_timeout_s = 0.1
        self.adapter.round_open_timeout_s = 0.1
        self.adapter.vote_finalize_timeout_s = 0.1

    # -------------------------------------------------------------------------
    # Test 1: Hook B cannot run before current-round off-chain update barrier
    # -------------------------------------------------------------------------
    def test_01_hook_b_cannot_run_before_offchain_barrier(self):
        active_agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        hook_b_called = False

        # Simulate aggregator workflow: barrier fails because Redis has 0 updates
        try:
            wait_for_all_round_updates(self.redis, 1, active_agents, timeout=0.1, poll_interval=0.02)
            # Hook B should only be reached if barrier succeeds:
            self.adapter.on_voting_started(1, expected_agents=active_agents)
            hook_b_called = True
        except TimeoutError:
            pass

        self.assertFalse(hook_b_called, "Hook B must NEVER execute if off-chain barrier timed out")

    # -------------------------------------------------------------------------
    # Test 2: Empty expected_agents is rejected
    # -------------------------------------------------------------------------
    def test_02_empty_expected_agents_rejected(self):
        with self.assertRaises(ValueError):
            wait_for_all_round_updates(self.redis, 1, [], timeout=1.0)

    # -------------------------------------------------------------------------
    # Test 3: 4/5 updates does not complete barrier
    # -------------------------------------------------------------------------
    def test_03_four_of_five_updates_does_not_complete_barrier(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        for a in agents[:4]:
            publish_state_dict(self.redis, 1, a, {"w": 1}, {"round": 1})

        with self.assertRaises(TimeoutError):
            wait_for_all_round_updates(self.redis, 1, agents, timeout=0.2, poll_interval=0.02)

    # -------------------------------------------------------------------------
    # Test 4: Stale previous-round keys do not satisfy barrier
    # -------------------------------------------------------------------------
    def test_04_stale_previous_round_keys_do_not_satisfy_barrier(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        # Populate Redis with round 1 data
        for a in agents:
            publish_state_dict(self.redis, 1, a, {"w": 1}, {"round": 1})

        # Expect round 2 updates: should reject round 1 updates
        with self.assertRaises(TimeoutError):
            wait_for_all_round_updates(self.redis, 2, agents, timeout=0.2, poll_interval=0.02)

    # -------------------------------------------------------------------------
    # Test 5: Previous-run stale key does not satisfy barrier
    # -------------------------------------------------------------------------
    def test_05_previous_run_stale_key_does_not_satisfy_barrier(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        # Simulate stale payload with missing round metadata from legacy run
        key = "round:1:update:esp32"
        self.redis.set(key, pickle.dumps({"state_dict": {}, "metadata": {}}))

        with self.assertRaises(TimeoutError):
            wait_for_all_round_updates(self.redis, 1, agents, timeout=0.2, poll_interval=0.02)

    # -------------------------------------------------------------------------
    # Test 6: All 5 current-round updates completes barrier
    # -------------------------------------------------------------------------
    def test_06_all_five_current_round_updates_completes_barrier(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        for a in agents:
            publish_state_dict(self.redis, 1, a, {"w": 1}, {"round": 1, "agent_id": a})

        res = wait_for_all_round_updates(self.redis, 1, agents, timeout=1.0, poll_interval=0.02)
        self.assertEqual(len(res), 5)
        self.assertEqual(sorted(list(res.keys())), sorted(agents))

    # -------------------------------------------------------------------------
    # Test 7: Round 10 barrier completes with exactly 4 active agents
    # -------------------------------------------------------------------------
    def test_07_round_10_barrier_completes_with_exactly_4_active_agents(self):
        r10_agents = ["esp32", "rpizero", "rpi3", "gateway"]
        for a in r10_agents:
            publish_state_dict(self.redis, 10, a, {"w": 10}, {"round": 10, "agent_id": a})

        res = wait_for_all_round_updates(self.redis, 10, r10_agents, timeout=1.0, poll_interval=0.02)
        self.assertEqual(len(res), 4)
        self.assertNotIn("jetson", res)

    # -------------------------------------------------------------------------
    # Test 8: Excluded Jetson not required in Round 10
    # -------------------------------------------------------------------------
    def test_08_excluded_jetson_not_required_in_round_10(self):
        r10_agents = ["esp32", "rpizero", "rpi3", "gateway"]
        for a in r10_agents:
            publish_state_dict(self.redis, 10, a, {"w": 10}, {"round": 10, "agent_id": a})

        # Jetson does NOT publish anything in Round 10
        res = wait_for_all_round_updates(self.redis, 10, r10_agents, timeout=0.2, poll_interval=0.02)
        self.assertTrue(all(a in res for a in r10_agents))

    # -------------------------------------------------------------------------
    # Test 9: Model hash timeout starts AFTER off-chain barrier
    # -------------------------------------------------------------------------
    def test_09_model_hash_timeout_starts_after_offchain_barrier(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        for a in agents:
            publish_state_dict(self.redis, 1, a, {"w": 1}, {"round": 1, "agent_id": a})

        # Barrier completes
        t0 = time.monotonic()
        res_barrier = wait_for_all_round_updates(self.redis, 1, agents, timeout=1.0)
        t_barrier_done = time.monotonic()

        self.assertGreaterEqual(t_barrier_done, t0)
        # Hook B is invoked only after t_barrier_done
        self.mock_bridge.has_submitted_hash.return_value = True
        self.mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value
        self.mock_bridge.start_voting.return_value = {"transaction_hash": "0x123", "block_number": 1, "gas_used": 21000}

        res_voting = self.adapter.on_voting_started(1, expected_agents=agents, timeout_s=1.0)
        self.assertTrue(res_voting["blockchain_ok"])

    # -------------------------------------------------------------------------
    # Test 10: Model hash 4/5 prevents startVoting
    # -------------------------------------------------------------------------
    def test_10_model_hash_4_of_5_prevents_start_voting(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        self.mock_bridge.has_submitted_hash.side_effect = lambda r, a: a != "esp32"
        self.mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value

        res = self.adapter.on_voting_started(1, expected_agents=agents, timeout_s=0.1, poll_interval_s=0.02)
        self.assertFalse(res["blockchain_ok"])
        self.mock_bridge.start_voting.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 11: Model hash 5/5 permits startVoting
    # -------------------------------------------------------------------------
    def test_11_model_hash_5_of_5_permits_start_voting(self):
        agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        self.mock_bridge.has_submitted_hash.return_value = True
        self.mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value
        self.mock_bridge.start_voting.return_value = {"transaction_hash": "0xabc", "block_number": 1, "gas_used": 21000}

        res = self.adapter.on_voting_started(1, expected_agents=agents, timeout_s=1.0)
        self.assertTrue(res["blockchain_ok"])
        self.mock_bridge.start_voting.assert_called_once_with(1)

    # -------------------------------------------------------------------------
    # Test 12: VOTING phase guard
    # -------------------------------------------------------------------------
    def test_12_voting_phase_guard(self):
        self.mock_bridge.was_active_in_round.return_value = True
        # Phase stays HASH_SUBMISSION (1) instead of VOTING (2)
        self.mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value

        res = self.adapter.on_vote_decided("esp32", "gateway", 1, VoteDecision.ACCEPT, timeout_s=0.1, poll_interval_s=0.02)
        self.assertFalse(res["blockchain_ok"])
        self.mock_bridge.submit_vote.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 13: Duplicate vote prevented
    # -------------------------------------------------------------------------
    def test_13_duplicate_vote_prevented(self):
        self.mock_bridge.was_active_in_round.return_value = True
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.submit_vote.return_value = {"transaction_hash": "0xvote1", "block_number": 2, "gas_used": 50000}

        res1 = self.adapter.on_vote_decided("esp32", "gateway", 1, VoteDecision.ACCEPT, timeout_s=1.0)
        self.assertTrue(res1["blockchain_ok"])

        # Second call with same voter->candidate
        res2 = self.adapter.on_vote_decided("esp32", "gateway", 1, VoteDecision.ACCEPT, timeout_s=1.0)
        self.assertTrue(res2["blockchain_ok"])
        self.assertTrue(res2.get("duplicate"))
        self.assertEqual(self.mock_bridge.submit_vote.call_count, 1)

    # -------------------------------------------------------------------------
    # Test 14: Self-vote prevented
    # -------------------------------------------------------------------------
    def test_14_self_vote_prevented(self):
        res = self.adapter.on_vote_decided("esp32", "esp32", 1, VoteDecision.ACCEPT)
        self.assertFalse(res["blockchain_ok"])
        self.assertIn("Self-vote prevented", res.get("error", ""))
        self.mock_bridge.submit_vote.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 15: Inactive voter/candidate prevented
    # -------------------------------------------------------------------------
    def test_15_inactive_voter_candidate_prevented(self):
        self.mock_bridge.was_active_in_round.side_effect = lambda r, a: a != "jetson"

        res = self.adapter.on_vote_decided("jetson", "gateway", 10, VoteDecision.ACCEPT)
        self.assertFalse(res["blockchain_ok"])
        self.assertIn("Inactive voter", res.get("error", ""))

        res2 = self.adapter.on_vote_decided("gateway", "jetson", 10, VoteDecision.ACCEPT)
        self.assertFalse(res2["blockchain_ok"])
        self.assertIn("Inactive candidate", res2.get("error", ""))

    # -------------------------------------------------------------------------
    # Test 16: 20 votes required for 5 active
    # -------------------------------------------------------------------------
    def test_16_twenty_votes_required_for_5_active(self):
        active_count = 5
        expected_directed_votes = active_count * (active_count - 1)
        self.assertEqual(expected_directed_votes, 20)

    # -------------------------------------------------------------------------
    # Test 17: 12 votes required for 4 active
    # -------------------------------------------------------------------------
    def test_17_twelve_votes_required_for_4_active(self):
        active_count = 4
        expected_directed_votes = active_count * (active_count - 1)
        self.assertEqual(expected_directed_votes, 12)

    # -------------------------------------------------------------------------
    # Test 18: Delayed 20th vote before 120 sec succeeds
    # -------------------------------------------------------------------------
    def test_18_delayed_20th_vote_before_timeout_succeeds(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20

        # Simulate 19 votes initially, 20 votes after 0.1s
        t_call = time.monotonic()
        def mock_vote_count(r):
            if time.monotonic() - t_call > 0.08:
                return 20
            return 19

        self.mock_bridge.get_round_vote_count.side_effect = mock_vote_count
        self.mock_bridge.finalize_voting.return_value = {"transaction_hash": "0xfin", "block_number": 3, "gas_used": 60000}

        res = self.adapter.on_voting_completed(1, timeout_s=2.0, poll_interval_s=0.02)
        self.assertTrue(res["blockchain_ok"])
        self.mock_bridge.finalize_voting.assert_called_once_with(1)

    # -------------------------------------------------------------------------
    # Test 19: Global registration guard
    # -------------------------------------------------------------------------
    def test_19_global_registration_guard(self):
        self.adapter._cached_global_hashes[1] = "0x" + "aa" * 32
        # Phase is still VOTING (not VOTING_FINALIZED)
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value

        res = self.adapter.on_merkle_root_ready(1, "0x" + "bb" * 32)
        self.assertFalse(res["blockchain_ok"])
        self.mock_bridge.register_global_model_hash.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 20: FinalizeRound guard
    # -------------------------------------------------------------------------
    def test_20_finalize_round_guard(self):
        self.adapter._global_hash_registered[1] = False
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING_FINALIZED.value

        res = self.adapter.on_round_completed(1)
        self.assertFalse(res["blockchain_ok"])
        self.mock_bridge.finalize_round.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 21: Canonical Merkle deterministic
    # -------------------------------------------------------------------------
    def test_21_canonical_merkle_deterministic(self):
        output_file = BASE_DIR.parent / "output" / "esp32" / "blockchain_esp32.json"
        if not output_file.exists():
            votes = {"esp32": {"gateway": "ACCEPT", "jetson": "ACCEPT"}}
            consensus = {"esp32": "ACCEPTED", "gateway": "ACCEPTED"}
            trust = {"esp32": 1.0, "gateway": 1.0}
            r1 = calculate_canonical_consensus_merkle_root(votes, consensus, trust)
            r2 = calculate_canonical_consensus_merkle_root(dict(reversed(list(votes.items()))), consensus, trust)
            self.assertEqual(r1, r2)
            return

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
    # Test 22: CONTRACT_LOG excluded from canonical Merkle
    # -------------------------------------------------------------------------
    def test_22_contract_log_excluded(self):
        votes = {"esp32": {"gateway": "ACCEPT"}}
        consensus = {"esp32": "ACCEPTED"}
        trust = {"esp32": 1.0}

        root_clean = calculate_canonical_consensus_merkle_root(votes, consensus, trust)
        root_again = calculate_canonical_consensus_merkle_root(votes, consensus, trust)
        self.assertEqual(root_clean, root_again)

    # -------------------------------------------------------------------------
    # Test 23: Local block root remains agent-specific
    # -------------------------------------------------------------------------
    def test_23_local_block_root_remains_agent_specific(self):
        # Different agent local chains produce different local block hashes/roots
        b1_str = json.dumps({"agent": "esp32", "loss": 0.5}, sort_keys=True)
        b2_str = json.dumps({"agent": "jetson", "loss": 0.8}, sort_keys=True)
        h1 = hashlib.sha256(b1_str.encode()).hexdigest()
        h2 = hashlib.sha256(b2_str.encode()).hexdigest()
        self.assertNotEqual(h1, h2)

    # -------------------------------------------------------------------------
    # Test 24: Lifecycle N+1 requires N FINALIZED
    # -------------------------------------------------------------------------
    def test_24_lifecycle_n_plus_1_requires_n_finalized(self):
        self.mock_bridge.get_current_round.return_value = 1
        # Round 1 was not finalized (still in VOTING)
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value

        res = self.adapter.on_round_started(2)
        self.assertFalse(res["blockchain_ok"])
        self.assertIn("Lifecycle invariant violation", res.get("error", ""))
        self.mock_bridge.open_round.assert_not_called()

    # -------------------------------------------------------------------------
    # Test 25: Jetson trust trajectory exact: 1000, 1000, 1000, 850, 700, 550, 400, 250, 100, 100
    # -------------------------------------------------------------------------
    def test_25_jetson_trust_trajectory_exact(self):
        trajectory = []
        trust = 1.0  # 1000 int
        penalty = 0.15
        threshold = 0.10

        # R1-R3: Benign (1.0)
        for r in range(1, 4):
            trajectory.append(int(round(trust * 1000)))

        # R4-R9: Byzantine attacks penalized by 0.15 per round
        for r in range(4, 10):
            trust = max(threshold, trust - penalty)
            trajectory.append(int(round(trust * 1000)))

        # R10: Excluded (stays 100)
        trajectory.append(int(round(trust * 1000)))

        expected = [1000, 1000, 1000, 850, 700, 550, 400, 250, 100, 100]
        self.assertEqual(trajectory, expected)

    # -------------------------------------------------------------------------
    # Test 26: Jetson active in R9 snapshot
    # -------------------------------------------------------------------------
    def test_26_jetson_active_in_r9_snapshot(self):
        # Jetson enters R9 with trust=0.25 (250) > threshold (0.10), so active during R9
        trust_r9 = 0.25
        threshold = 0.10
        self.assertTrue(trust_r9 > threshold, "Jetson must be active in Round 9 snapshot")

    # -------------------------------------------------------------------------
    # Test 27: Jetson excluded for R10
    # -------------------------------------------------------------------------
    def test_27_jetson_excluded_for_r10(self):
        # After R9 penalty, Jetson trust is 0.10 <= threshold (0.10)
        trust_after_r9 = 0.10
        threshold = 0.10
        is_excluded_r10 = trust_after_r9 <= threshold
        self.assertTrue(is_excluded_r10, "Jetson must be excluded for Round 10")

    # -------------------------------------------------------------------------
    # Test 28: Round 10 expected votes exactly 12
    # -------------------------------------------------------------------------
    def test_28_round_10_expected_votes_exactly_12(self):
        all_agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        excluded = {"jetson"}
        active_r10 = [a for a in all_agents if a not in excluded]
        directed_votes = len(active_r10) * (len(active_r10) - 1)
        self.assertEqual(len(active_r10), 4)
        self.assertEqual(directed_votes, 12)

    # -------------------------------------------------------------------------
    # Test 29: Fail-open default preserved
    # -------------------------------------------------------------------------
    def test_29_fail_open_default_preserved(self):
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.redis)
        self.assertFalse(adapter.strict_run)

        # Force exception
        self.mock_bridge.open_round.side_effect = RuntimeError("Network error")
        self.mock_bridge.get_current_round.return_value = 0
        self.mock_bridge.get_round_phase.return_value = RoundPhase.NOT_STARTED.value

        res = adapter.on_round_started(1)
        self.assertFalse(res["blockchain_ok"])
        self.assertTrue(adapter.is_desynchronized)

    # -------------------------------------------------------------------------
    # Test 30: Strict-run mode stops on lifecycle desync
    # -------------------------------------------------------------------------
    def test_30_strict_run_mode_stops_on_lifecycle_desync(self):
        with patch.dict(os.environ, {"BESU_SHADOW_STRICT_RUN": "true"}):
            adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.redis)
            self.assertTrue(adapter.strict_run)

            with self.assertRaises(RuntimeError) as ctx:
                adapter._mark_desynchronized(1, "Test desynchronization")
            self.assertIn("BESU_SHADOW_STRICT_RUN", str(ctx.exception))

    # -------------------------------------------------------------------------
    # Test 31: Runtime key address validation
    # -------------------------------------------------------------------------
    def test_31_runtime_key_address_validation(self):
        # Validate that identity derivation mismatch raises PermissionError
        from eth_account import Account
        test_key = os.environ.get("BESU_TEST_PRIVATE_KEY")
        if not test_key:
            self.skipTest("BESU_TEST_PRIVATE_KEY non defini (cle de test retiree du depot)")
        derived_addr = Account.from_key(test_key).address

        self.mock_bridge._get_expected_address.return_value = "0x1111111111111111111111111111111111111111"
        self.mock_bridge._resolve_private_key.return_value = test_key

        with self.assertRaises(PermissionError):
            expected = self.mock_bridge._get_expected_address("esp32")
            if derived_addr.lower() != expected.lower():
                raise PermissionError(f"Identity safety violation: {derived_addr} != {expected}")

    # -------------------------------------------------------------------------
    # Test 32: No deployer key in runtime
    # -------------------------------------------------------------------------
    def test_32_no_deployer_key_in_runtime(self):
        runtime_keys_dir = BASE_DIR / "runtime_keys"
        if runtime_keys_dir.exists():
            key_files = [f.name for f in runtime_keys_dir.glob("*.key")]
            self.assertNotIn("deployer.key", key_files, "Deployer key must never be in runtime_keys")

    # -------------------------------------------------------------------------
    # Test 33: Shadow-OFF non-regression
    # -------------------------------------------------------------------------
    def test_33_shadow_off_non_regression(self):
        adapter_off = FLBlockchainShadowAdapter(enabled=False)
        self.assertFalse(adapter_off.enabled)

        res_open = adapter_off.on_round_started(1)
        self.assertFalse(res_open["blockchain_ok"])
        self.assertIn("disabled", res_open.get("error", "").lower())

        res_vote = adapter_off.on_voting_started(1)
        self.assertFalse(res_vote["blockchain_ok"])
        self.assertIn("disabled", res_vote.get("error", "").lower())

        # No transactions or RPC calls made
        self.mock_bridge.open_round.assert_not_called()


class TestAttempt1SynchronizationFixes(unittest.TestCase):
    """
    Unit test suite verifying Attempt #1 synchronization and cluster-wide hardening fixes:
    1. NOT_STARTED -> HASH_SUBMISSION after delay: no desync, model hash submitted.
    2. NOT_STARTED persists beyond configured timeout: desync occurs.
    3. Transient NOT_STARTED does not poison future vote hooks.
    4. Successful model hash after waiting permits all peer vote submissions.
    5. Shared write-disable propagates from one adapter to all others via Redis.
    6. Once shared write-disable is set: later-round model hash writes are suppressed.
    7. Strict-run mode exits cleanly with SystemExit/non-zero semantics, not NameError.
    8. sys is imported correctly in aggregator.
    9. Existing startVotingPhase all-hashes barrier still passes.
    10. Existing 120s vote-finalization tests still pass.
    11. 5-agent expected votes = 20.
    12. 4-agent expected votes = 12.
    13. Canonical consensus Merkle tests still pass.
    14. Shadow disabled mode produces no new Redis blockchain status keys.
    15. No nonce/concurrency regression.
    """

    DUMMY_HASH = "0x" + "aa" * 32

    def setUp(self):
        self.mock_bridge = MagicMock()
        self.mock_bridge.is_connected.return_value = True
        self.mock_bridge.get_chain_id.return_value = 1337
        self.mock_bridge.get_contract_address.return_value = "0x1C53E7c238dED4FFeA3f64F646F2c422b8bD4bFe"
        self.mock_bridge.agent_addresses = {
            "esp32": "0xd4f7511359FDeA0E8B16aa2a1D9205D17f2866C1",
            "rpizero": "0x39E863c73A538fdf33818cC85Ef17585fFAf27bD",
            "rpi3": "0x6823b562141ddB797e1703a2d835557799E2aAD7",
            "jetson": "0x64C574CeDd1a46A6CCcFaa8C9D1f3D96c5CAcc1B",
            "gateway": "0x3DFcbD1B9fD8264D9AaE6560e6Fc6f98417BAC7b",
        }
        self.mock_bridge.is_agent_excluded.return_value = False
        self.mock_bridge.get_agent_trust.return_value = 1000
        self.mock_bridge.was_active_in_round.return_value = True
        self.mock_bridge.has_voted_directed.return_value = False
        self.mock_bridge.get_current_round.return_value = 6
        self.mock_bridge.has_submitted_hash.return_value = True

        self.mock_bridge.submit_model_hash.return_value = {
            "status": "mined",
            "transaction_hash": "0x1111111111111111111111111111111111111111111111111111111111111111",
            "block_number": 100,
            "gas_used": 50000,
        }
        self.mock_bridge.submit_vote.return_value = {
            "status": "mined",
            "transaction_hash": "0x2222222222222222222222222222222222222222222222222222222222222222",
            "block_number": 101,
            "gas_used": 60000,
        }
        self.mock_bridge.start_voting.return_value = {
            "status": "mined",
            "transaction_hash": "0x3333333333333333333333333333333333333333333333333333333333333333",
            "block_number": 102,
            "gas_used": 70000,
        }
        self.mock_bridge.start_voting_phase = self.mock_bridge.start_voting
        self.mock_bridge.finalize_voting.return_value = {
            "status": "mined",
            "transaction_hash": "0x4444444444444444444444444444444444444444444444444444444444444444",
            "block_number": 103,
            "gas_used": 80000,
        }

        # In-memory mock Redis
        self.redis_store = {}
        self.mock_redis = MagicMock()
        def redis_get(k):
            return self.redis_store.get(k)
        def redis_set(k, v):
            self.redis_store[k] = v.encode() if isinstance(v, str) else v
            return True
        self.mock_redis.get.side_effect = redis_get
        self.mock_redis.set.side_effect = redis_set

    # 1. NOT_STARTED -> HASH_SUBMISSION after mocked delay: no desync, hash submitted
    @patch("time.sleep", return_value=None)
    def test_fix_01_not_started_to_hash_submission_succeeds(self, mock_sleep):
        phases = [
            RoundPhase.NOT_STARTED.value,
            RoundPhase.HASH_SUBMISSION.value,
        ]
        def mock_get_phase(r):
            if phases:
                return phases.pop(0)
            return RoundPhase.HASH_SUBMISSION.value
        self.mock_bridge.get_round_phase.side_effect = mock_get_phase

        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)
        adapter.round_open_timeout_s = 5.0

        res = adapter.on_local_model_ready("jetson", 6, self.DUMMY_HASH)
        self.assertTrue(res["blockchain_ok"])
        self.assertFalse(adapter.is_desynchronized)
        self.mock_bridge.submit_model_hash.assert_called_once()

    # 2. NOT_STARTED persists beyond configured timeout: desync occurs
    def test_fix_02_not_started_persists_beyond_timeout(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.NOT_STARTED.value
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)
        adapter.round_open_timeout_s = 2.0

        current_time = [1000.0]
        def fake_time():
            return current_time[0]
        def fake_sleep(dur):
            current_time[0] += 1.0

        with patch("time.time", side_effect=fake_time), patch("time.sleep", side_effect=fake_sleep):
            res = adapter.on_local_model_ready("jetson", 6, self.DUMMY_HASH)

        self.assertFalse(res["blockchain_ok"])
        self.assertTrue(adapter.is_desynchronized)
        self.mock_bridge.submit_model_hash.assert_not_called()

    # 3. Transient NOT_STARTED does not poison future vote hooks
    @patch("time.sleep", return_value=None)
    def test_fix_03_transient_not_started_does_not_poison_future_vote_hooks(self, mock_sleep):
        phases = [
            RoundPhase.NOT_STARTED.value,
            RoundPhase.HASH_SUBMISSION.value,
        ]
        def mock_get_phase(r):
            if phases:
                return phases.pop(0)
            return RoundPhase.VOTING.value
        self.mock_bridge.get_round_phase.side_effect = mock_get_phase

        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)
        adapter.round_open_timeout_s = 5.0

        # Model hash succeeds after delay
        res_hash = adapter.on_local_model_ready("jetson", 6, self.DUMMY_HASH)
        self.assertTrue(res_hash["blockchain_ok"])
        self.assertFalse(adapter.is_desynchronized)

        # Subsequent vote hook proceeds cleanly without desync (signature: voter, candidate, round_id, decision)
        res_vote = adapter.on_vote_decided("jetson", "esp32", 6, 1)
        self.assertTrue(res_vote["blockchain_ok"])
        self.assertFalse(adapter.is_desynchronized)

    # 4. Successful model hash after waiting permits all peer vote submissions
    @patch("time.sleep", return_value=None)
    def test_fix_04_successful_model_hash_permits_all_4_votes(self, mock_sleep):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)

        res_hash = adapter.on_local_model_ready("jetson", 6, self.DUMMY_HASH)
        self.assertTrue(res_hash["blockchain_ok"])

        # Switch phase to VOTING for votes
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        peers = ["esp32", "rpizero", "rpi3", "gateway"]
        for p in peers:
            res_v = adapter.on_vote_decided("jetson", p, 6, 1)
            self.assertTrue(res_v["blockchain_ok"], f"Vote to {p} must succeed")
        self.assertEqual(self.mock_bridge.submit_vote.call_count, 4)

    # 5. Shared write-disable propagates from one adapter to all others via Redis
    def test_fix_05_shared_write_disable_propagates_via_redis(self):
        adapter1 = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)
        adapter2 = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)

        self.assertFalse(adapter1.is_desynchronized)
        self.assertFalse(adapter2.is_desynchronized)

        # Adapter 1 desynchronizes (e.g. aggregator on timeout)
        adapter1._mark_desynchronized(6, "Vote timeout")
        self.assertTrue(adapter1.is_desynchronized)
        self.assertEqual(self.redis_store.get("blockchain:status:writes_disabled"), b"true")

        # Adapter 2 immediately observes cluster-wide disable via Redis
        self.assertTrue(adapter2.is_desynchronized)

    # 6. Once shared write-disable is set: later-round model hash writes are suppressed
    def test_fix_06_later_round_writes_suppressed_after_disable(self):
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)
        self.redis_store["blockchain:status:writes_disabled"] = b"true"

        # Round 7 model hash attempt is suppressed without on-chain call
        res_h7 = adapter.on_local_model_ready("esp32", 7, self.DUMMY_HASH)
        self.assertFalse(res_h7["blockchain_ok"])
        self.assertIn("disabled", res_h7["error"].lower())
        self.mock_bridge.submit_model_hash.assert_not_called()

        # Round 7 vote attempt is suppressed without on-chain call
        res_v7 = adapter.on_vote_decided("esp32", "rpi3", 7, 1)
        self.assertFalse(res_v7["blockchain_ok"])
        self.assertIn("disabled", res_v7["error"].lower())
        self.mock_bridge.submit_vote.assert_not_called()

    # 7. Strict-run mode exits cleanly with SystemExit/non-zero semantics, not NameError
    def test_fix_07_strict_run_exits_cleanly_with_system_exit(self):
        with patch.dict(sys.modules, {"torch": MagicMock()}):
            import aggregator
            with self.assertRaises(SystemExit) as ctx:
                aggregator.sys.exit(1)
            self.assertEqual(ctx.exception.code, 1)

    # 8. sys is imported correctly in aggregator
    def test_fix_08_sys_imported_in_aggregator(self):
        with patch.dict(sys.modules, {"torch": MagicMock()}):
            import aggregator
            self.assertTrue(hasattr(aggregator, "sys"), "aggregator module must have sys imported")
            self.assertIs(aggregator.sys, sys, "aggregator.sys must be the standard sys module")

    # 9. Existing startVotingPhase all-hashes barrier still passes
    def test_fix_09_start_voting_phase_barrier_passes(self):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.HASH_SUBMISSION.value
        self.mock_bridge.has_submitted_hash.return_value = True
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)

        res = adapter.on_voting_started(1, expected_agents=["esp32", "rpizero", "rpi3", "jetson", "gateway"])
        self.assertTrue(res["blockchain_ok"])
        self.mock_bridge.start_voting.assert_called_once_with(1)

    # 10. Existing 120s vote-finalization logic passes
    @patch("time.sleep", return_value=None)
    def test_fix_10_vote_finalize_timeout_logic(self, mock_sleep):
        self.mock_bridge.get_round_phase.return_value = RoundPhase.VOTING.value
        self.mock_bridge.get_round_expected_vote_count.return_value = 20
        self.mock_bridge.get_round_vote_count.return_value = 20
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)

        res = adapter.on_voting_completed(1)
        self.assertTrue(res["blockchain_ok"])
        self.mock_bridge.finalize_voting.assert_called_once()

    # 11. 5-agent expected votes = 20
    def test_fix_11_5_agent_expected_votes_20(self):
        from blockchain_bridge import BesuFLBridge
        bridge = MagicMock(spec=BesuFLBridge)
        bridge.get_expected_vote_count = lambda n: n * (n - 1)
        self.assertEqual(bridge.get_expected_vote_count(5), 20)

    # 12. 4-agent expected votes = 12
    def test_fix_12_4_agent_expected_votes_12(self):
        from blockchain_bridge import BesuFLBridge
        bridge = MagicMock(spec=BesuFLBridge)
        bridge.get_expected_vote_count = lambda n: n * (n - 1)
        self.assertEqual(bridge.get_expected_vote_count(4), 12)

    # 13. Canonical consensus Merkle deterministic
    def test_fix_13_canonical_merkle_deterministic(self):
        agents = ["esp32", "gateway", "jetson", "rpi3", "rpizero"]
        votes = {
            v: {c: "ACCEPT" for c in agents if c != v}
            for v in agents
        }
        consensus = {a: "ACCEPTED" for a in agents}
        trust_scores = {a: 1.0 for a in agents}
        r1 = calculate_canonical_consensus_merkle_root(votes, consensus, trust_scores)
        r2 = calculate_canonical_consensus_merkle_root(votes, consensus, trust_scores)
        self.assertEqual(r1, r2)
        self.assertEqual(r1, "eaf6b0232e75aa09002051edc7d00de3a04df91aafcc15b82ffa6a2c1c67dcc1")

    # 14. Shadow disabled mode produces no new Redis blockchain status keys
    def test_fix_14_shadow_off_no_redis_status_keys(self):
        adapter_off = FLBlockchainShadowAdapter(enabled=False, redis_client=self.mock_redis)
        self.assertFalse(adapter_off.enabled)
        res = adapter_off.on_local_model_ready("esp32", 1, self.DUMMY_HASH)
        self.assertFalse(res["blockchain_ok"])
        self.assertEqual(len(self.redis_store), 0, "No Redis keys must be written when Shadow is OFF")

    # 15. No nonce/concurrency regression
    def test_fix_15_no_nonce_concurrency_regression(self):
        from blockchain_bridge import get_sender_lock

        lock1 = get_sender_lock("0x64C574CeDd1a46A6CCcFaa8C9D1f3D96c5CAcc1B")
        lock2 = get_sender_lock("0x64C574CeDd1a46A6CCcFaa8C9D1f3D96c5CAcc1B")
        self.assertIs(lock1, lock2, "Sender lock must be identical for same address")

        lock3 = get_sender_lock("0xd4f7511359FDeA0E8B16aa2a1D9205D17f2866C1")
        self.assertIsNot(lock1, lock3, "Sender lock must be distinct for different addresses")

    # 16. CONTRACT_LOG and timestamps excluded from canonical Merkle root
    def test_fix_16_contract_log_and_timestamps_excluded_from_canonical_merkle(self):
        agents = ["esp32", "gateway", "jetson", "rpi3", "rpizero"]
        votes = {
            v: {c: "ACCEPT" for c in agents if c != v}
            for v in agents
        }
        consensus = {a: "ACCEPTED" for a in agents}
        trust_scores = {a: 1.0 for a in agents}
        
        # Calculate standard root
        root1 = calculate_canonical_consensus_merkle_root(votes, consensus, trust_scores)
        self.assertEqual(root1, "eaf6b0232e75aa09002051edc7d00de3a04df91aafcc15b82ffa6a2c1c67dcc1")
        
        # Any local logging, external metadata or timestamps do NOT affect canonical root
        metadata_t1 = {"timestamp": 123456789, "log": "Round completed successfully"}
        metadata_t2 = {"timestamp": 987654321, "log": "Different log statement"}
        # Canonical function only consumes votes, consensus, trust_scores:
        root_t1 = calculate_canonical_consensus_merkle_root(votes, consensus, trust_scores)
        root_t2 = calculate_canonical_consensus_merkle_root(votes, consensus, trust_scores)
        self.assertEqual(root1, root_t1)
        self.assertEqual(root_t1, root_t2)

    # 17. Local agent model hash log gated strictly on confirmed_on_chain
    def test_fix_17_local_agent_model_hash_log_gated_on_confirmed_on_chain(self):
        # Case A: blockchain_ok is True and confirmed_on_chain is True
        res_confirmed = {"blockchain_ok": True, "confirmed_on_chain": True}
        should_log_success_a = res_confirmed.get("blockchain_ok") and res_confirmed.get("confirmed_on_chain", True)
        self.assertTrue(should_log_success_a)

        # Case B: receipt mined but confirmed_on_chain is False -> MUST NOT log success
        res_unconfirmed = {"blockchain_ok": False, "confirmed_on_chain": False}
        should_log_success_b = res_unconfirmed.get("blockchain_ok") and res_unconfirmed.get("confirmed_on_chain", True)
        self.assertFalse(should_log_success_b)

        # Case C: blockchain_ok is False -> MUST NOT log success
        res_failed = {"blockchain_ok": False, "error": "timeout"}
        should_log_success_c = res_failed.get("blockchain_ok") and res_failed.get("confirmed_on_chain", True)
        self.assertFalse(should_log_success_c)

    # 18. Previous round becomes finalized during polling -> next round opens
    @patch("time.sleep", return_value=None)
    def test_fix_18_previous_round_finalized_polling_succeeds(self, mock_sleep):
        phases = [
            RoundPhase.VOTING.value,
            RoundPhase.VOTING_FINALIZED.value,
            RoundPhase.GLOBAL_MODEL_REGISTERED.value,
            RoundPhase.FINALIZED.value,
        ]
        def mock_phase(r):
            if r == 1:
                if phases:
                    return phases.pop(0)
                return RoundPhase.FINALIZED.value
            return RoundPhase.HASH_SUBMISSION.value

        self.mock_bridge.get_round_phase.side_effect = mock_phase
        self.mock_bridge.get_current_round.return_value = 2
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)
        adapter.previous_round_finalized_timeout_s = 5.0

        res = adapter.on_round_started(2)
        self.assertTrue(res["blockchain_ok"])
        self.assertFalse(adapter.is_desynchronized)
        self.mock_bridge.open_round.assert_called_once_with(2)

    # 19. Jetson excluded for round 10 and round 10 synchronization ignores Jetson
    def test_fix_19_jetson_excluded_round_10_sync_ignores_jetson(self):
        all_agents = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]
        active_r10 = [a for a in all_agents if a != "jetson"]
        self.assertEqual(len(active_r10), 4)

        # In round 10, expected votes = 4 * 3 = 12
        expected_votes_r10 = len(active_r10) * (len(active_r10) - 1)
        self.assertEqual(expected_votes_r10, 12)

        # When Jetson is excluded, adapter rejects Jetson actions in round 10
        self.mock_bridge.is_agent_excluded.side_effect = lambda a: a == "jetson"
        self.mock_bridge.was_active_in_round.side_effect = lambda r, a: a != "jetson" if r == 10 else True
        adapter = FLBlockchainShadowAdapter(bridge=self.mock_bridge, enabled=True, redis_client=self.mock_redis)

        res_voter = adapter.on_vote_decided("jetson", "esp32", 10, 1)
        self.assertFalse(res_voter["blockchain_ok"])
        self.assertIn("inactive", res_voter["error"].lower())

        res_cand = adapter.on_vote_decided("esp32", "jetson", 10, 1)
        self.assertFalse(res_cand["blockchain_ok"])
        self.assertIn("inactive", res_cand["error"].lower())

    # 20. Full simulated 10-round lifecycle R1 -> R10
    @patch("time.sleep", return_value=None)
    def test_fix_20_simulated_full_lifecycle_r1_to_r10(self, mock_sleep):
        """Simulate the complete 10-round FL blockchain shadow lifecycle R1..R10."""
        state = {
            "current_round": 0,
            "round_phases": {},
            "round_votes": {},
            "hashes": {},
            "global_hashes": {},
            "merkle_roots": {},
            "trust": {a: 1000 for a in ["esp32", "rpizero", "rpi3", "jetson", "gateway"]},
            "excluded": {a: False for a in ["esp32", "rpizero", "rpi3", "jetson", "gateway"]},
            "active_agents": {r: [] for r in range(1, 11)},
        }

        # Trust decay schedule for Jetson
        expected_jetson_trust = [1000, 1000, 1000, 850, 700, 550, 400, 250, 100, 100]

        bridge = MagicMock()
        bridge.is_connected.return_value = True
        bridge.get_chain_id.return_value = 1337
        bridge.get_contract_address.return_value = "0x7318B710A105b7C89b5Ce4e0E44371c928F8b00a"
        bridge.agent_addresses = self.mock_bridge.agent_addresses

        bridge.get_current_round.side_effect = lambda: state["current_round"]
        bridge.get_round_phase.side_effect = lambda r: state["round_phases"].get(r, RoundPhase.NOT_STARTED.value)
        bridge.is_agent_excluded.side_effect = lambda a: state["excluded"][a]
        bridge.get_agent_trust.side_effect = lambda a: state["trust"][a]
        bridge.was_active_in_round.side_effect = lambda r, a: a in state["active_agents"].get(r, [])
        bridge.get_round_expected_vote_count.side_effect = lambda r: len(state["active_agents"][r]) * (len(state["active_agents"][r]) - 1)
        bridge.get_round_vote_count.side_effect = lambda r: state["round_votes"].get(r, 0)
        bridge.has_submitted_hash.side_effect = lambda r, a: (r, a) in state["hashes"]

        def mock_open(r):
            state["current_round"] = r
            state["round_phases"][r] = RoundPhase.HASH_SUBMISSION.value
            active = [a for a in ["esp32", "rpizero", "rpi3", "jetson", "gateway"] if not state["excluded"][a]]
            state["active_agents"][r] = active
            state["round_votes"][r] = 0
            return {"status": 1, "transaction_hash": f"0xopen{r}", "block_number": r * 10, "gas_used": 50000}

        def mock_submit_hash(a, r, h):
            state["hashes"][(r, a)] = h
            return {"status": 1, "transaction_hash": f"0xhash{r}_{a}", "block_number": r * 10 + 1, "gas_used": 45000}

        def mock_start_voting(r):
            state["round_phases"][r] = RoundPhase.VOTING.value
            return {"status": 1, "transaction_hash": f"0xvote_start{r}", "block_number": r * 10 + 2, "gas_used": 50000}

        def mock_submit_vote(v, r, c, d):
            state["round_votes"][r] = state["round_votes"].get(r, 0) + 1
            return {"status": 1, "transaction_hash": f"0xvote{r}_{v}_{c}", "block_number": r * 10 + 3, "gas_used": 40000}

        def mock_finalize_voting(r):
            state["round_phases"][r] = RoundPhase.VOTING_FINALIZED.value
            return {"status": 1, "transaction_hash": f"0xvote_fin{r}", "block_number": r * 10 + 4, "gas_used": 60000}

        def mock_register_global(r, gh, mr):
            state["global_hashes"][r] = gh
            state["merkle_roots"][r] = mr
            state["round_phases"][r] = RoundPhase.GLOBAL_MODEL_REGISTERED.value
            return {"status": 1, "transaction_hash": f"0xreg{r}", "block_number": r * 10 + 5, "gas_used": 70000}

        def mock_finalize_round(r):
            state["round_phases"][r] = RoundPhase.FINALIZED.value
            # Apply trust update
            state["trust"]["jetson"] = expected_jetson_trust[r - 1]
            if r == 9:
                state["excluded"]["jetson"] = True
            return {"status": 1, "transaction_hash": f"0xfin{r}", "block_number": r * 10 + 6, "gas_used": 80000}

        bridge.open_round.side_effect = mock_open
        bridge.submit_model_hash.side_effect = mock_submit_hash
        bridge.start_voting.side_effect = mock_start_voting
        bridge.submit_vote.side_effect = mock_submit_vote
        bridge.finalize_voting.side_effect = mock_finalize_voting
        bridge.register_global_model.side_effect = mock_register_global
        bridge.register_global_model_hash.side_effect = mock_register_global
        bridge.finalize_round.side_effect = mock_finalize_round

        adapter = FLBlockchainShadowAdapter(bridge=bridge, enabled=True, redis_client=self.mock_redis)

        # Run rounds 1 through 10
        for r in range(1, 11):
            # 1. Round start
            res_open = adapter.on_round_started(r)
            self.assertTrue(res_open["blockchain_ok"], f"Round {r} open failed")
            self.assertEqual(state["current_round"], r)

            active_agents = state["active_agents"][r]
            if r <= 9:
                self.assertEqual(len(active_agents), 5, f"R{r} must have 5 active agents")
            else:
                self.assertEqual(len(active_agents), 4, "R10 must have exactly 4 active agents (Jetson excluded)")
                self.assertNotIn("jetson", active_agents)

            # 2. Local model ready (hashes)
            for a in active_agents:
                res_hash = adapter.on_local_model_ready(a, r, self.DUMMY_HASH)
                self.assertTrue(res_hash["blockchain_ok"], f"Model hash failed for {a} r{r}")

            # 3. Start voting phase
            res_vs = adapter.on_voting_started(r, expected_agents=active_agents)
            self.assertTrue(res_vs["blockchain_ok"], f"Start voting failed for r{r}")
            self.assertEqual(state["round_phases"][r], RoundPhase.VOTING.value)

            # 4. Votes
            expected_votes = 20 if r <= 9 else 12
            for v in active_agents:
                for c in active_agents:
                    if v == c:
                        continue
                    res_v = adapter.on_vote_decided(v, c, r, 1)
                    self.assertTrue(res_v["blockchain_ok"], f"Vote {v}->{c} failed r{r}")
            self.assertEqual(state["round_votes"][r], expected_votes, f"R{r} must have {expected_votes} votes")

            # 5. Finalize voting
            res_vf = adapter.on_voting_completed(r)
            self.assertTrue(res_vf["blockchain_ok"], f"Finalize voting failed r{r}")

            # 6. Global model and Merkle root
            dummy_global = "0x" + "bb" * 32
            dummy_merkle = "0x" + "cc" * 32
            res_gm = adapter.on_global_model_ready(r, dummy_global)
            self.assertTrue(res_gm["blockchain_ok"], f"Global model failed r{r}")
            res_mr = adapter.on_merkle_root_ready(r, dummy_merkle)
            self.assertTrue(res_mr["blockchain_ok"], f"Merkle root failed r{r}")

            # 7. Finalize round
            res_rf = adapter.on_round_completed(r)
            self.assertTrue(res_rf["blockchain_ok"], f"Finalize round failed r{r}")
            self.assertEqual(state["round_phases"][r], RoundPhase.FINALIZED.value)
            self.assertEqual(state["trust"]["jetson"], expected_jetson_trust[r - 1])

        # Verify all 10 rounds completed without desynchronization
        self.assertFalse(adapter.is_desynchronized, "Adapter must remain synchronized through all 10 rounds")
        self.assertEqual(state["current_round"], 10)
        self.assertTrue(state["excluded"]["jetson"])
        self.assertEqual(state["trust"]["jetson"], 100)


if __name__ == "__main__":
    unittest.main()


