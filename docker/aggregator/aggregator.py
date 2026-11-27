"""Agrégateur calculateur pur : applique le consensus sans décider."""

import hashlib
import json
import logging
import os
import sys
import time

import torch

from comms import (
    clean_stale_redis_keys,
    connect_redis,
    publish_global_model,
    wait_for_all_round_updates,
    wait_for_all_updates,
    wait_for_all_votes,
)
try:
    from canonical_consensus_merkle import calculate_canonical_consensus_merkle_root
except ImportError:
    from shared.canonical_consensus_merkle import calculate_canonical_consensus_merkle_root
from contracts import TrustContract, VoteContract
from events import emit_event
from trust import check_exclusion, update_trust_scores
from voter import compute_consensus

logger = logging.getLogger("aggregator")


ALL_AGENTS = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]


def model_state_hash(state_dict):
    digest = hashlib.sha256()
    for key in sorted(state_dict):
        tensor = state_dict[key].detach().cpu().contiguous()
        digest.update(key.encode("utf-8"))
        digest.update(str(tensor.dtype).encode("ascii"))
        digest.update(str(tuple(tensor.shape)).encode("ascii"))
        digest.update(tensor.numpy().tobytes())
    return digest.hexdigest()


def weighted_aggregate(
    accepted,
    all_updates,
    trust_scores,
    accept_vote_counts,
):
    raw_weights = {
        agent_id: (
            trust_scores[agent_id]
            * accept_vote_counts[agent_id]
        )
        for agent_id in accepted
    }
    total_weight = sum(raw_weights.values())
    if total_weight <= 0:
        raise ValueError(
            "La somme des poids vote-confiance doit être positive"
        )
    normalized = {
        agent_id: raw_weights[agent_id] / total_weight
        for agent_id in accepted
    }
    reference = all_updates[accepted[0]]["state_dict"]
    global_state = {}
    for key, reference_tensor in reference.items():
        if reference_tensor.is_floating_point():
            aggregate = torch.zeros_like(reference_tensor)
            for agent_id in accepted:
                aggregate.add_(
                    all_updates[agent_id]["state_dict"][key],
                    alpha=normalized[agent_id],
                )
            global_state[key] = aggregate
        else:
            global_state[key] = reference_tensor.detach().cpu().clone()
    return global_state, normalized


def main():
    logging.basicConfig(
        level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO")),
        format="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
    )

    n_rounds = int(os.environ["N_ROUNDS"])
    trust_threshold = float(os.environ["TRUST_THRESHOLD"])
    trust_reward = float(os.environ["TRUST_REWARD"])
    trust_penalty = float(os.environ["TRUST_PENALTY"])
    consensus_majority = int(os.environ["CONSENSUS_MAJORITY"])

    # Smart Contracts initialization
    vote_contract = VoteContract(
        majority_threshold=consensus_majority,
    )
    trust_contract = TrustContract(
        reward=trust_reward,
        penalty=trust_penalty,
        threshold=trust_threshold,
    )

    redis_client = connect_redis(
        os.environ["REDIS_HOST"], int(os.environ["REDIS_PORT"])
    )
    last_global_state = torch.load(
        "/shared/initial_model/model.pth", map_location="cpu"
    )
    trust_scores = {name: 1.0 for name in ALL_AGENTS}
    excluded = set()

    # Clean stale Redis keys from previous runs before evaluating startup barrier
    clean_stale_redis_keys(redis_client)

    logger.info("[aggregator] Waiting for all agents to signal readiness...")
    while sum(
        1 for name in ALL_AGENTS if redis_client.exists(f"agent:ready:{name}")
    ) != len(ALL_AGENTS):
        time.sleep(1)
    redis_client.set("agent:ready:aggregator", "1")
    emit_event(redis_client, "AGGREGATOR_READY", "aggregator", 0, {})

    # Blockchain Shadow Mode Adapter Initialization (Guarded & Fail-Open)
    shadow_adapter = None
    if os.getenv("BLOCKCHAIN_SHADOW_ENABLED", "false").lower() in ("true", "1", "yes"):
        try:
            try:
                from blockchain.fl_shadow_adapter import FLBlockchainShadowAdapter
            except ImportError:
                from fl_shadow_adapter import FLBlockchainShadowAdapter

            shadow_adapter = FLBlockchainShadowAdapter(redis_client=redis_client)
            logger.info("[aggregator] [BLOCKCHAIN-SHADOW] initialized")

            if os.getenv("BESU_REQUIRE_PRISTINE_START", "false").lower() in ("true", "1", "yes"):
                logger.info("[aggregator] [BLOCKCHAIN-SHADOW] Verifying pristine contract state before start...")
                shadow_adapter.verify_pristine_state()
        except Exception as exc:
            if os.getenv("BESU_REQUIRE_PRISTINE_START", "false").lower() in ("true", "1", "yes"):
                logger.critical(f"[aggregator] {exc}")
                sys.exit(1)
            logger.warning(
                f"[aggregator] [BLOCKCHAIN-SHADOW] initialization failed: {exc} - FL continues normally"
            )
            shadow_adapter = None
    else:
        logger.info("[aggregator] [BLOCKCHAIN-SHADOW] disabled")

    round_log = []
    for round_n in range(1, n_rounds + 1):
        active_agents = [name for name in ALL_AGENTS if name not in excluded]

        # [BLOCKCHAIN-SHADOW] Hook A: Round Start (openRound on-chain)
        if shadow_adapter is not None:
            try:
                res = shadow_adapter.on_round_started(round_n)
                if res.get("blockchain_ok"):
                    logger.info(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] round {round_n} opened on-chain"
                    )
                else:
                    logger.warning(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_round_started: {res.get('error')} - FL continues normally"
                    )
                    if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                        logger.critical(
                            f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_round_started failure: {res.get('error')}"
                        )
                        sys.exit(1)
            except Exception as exc:
                if os.getenv("BESU_REQUIRE_PRISTINE_START", "false").lower() in ("true", "1", "yes") and round_n == 1:
                    logger.critical(f"[aggregator] {exc}")
                    sys.exit(1)
                logger.warning(
                    f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_round_started: {exc} - FL continues normally"
                )
                if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                    logger.critical(
                        f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_round_started exception: {exc}"
                    )
                    sys.exit(1)

        # Strong Current-Round Off-Chain Barrier (Phase B & K)
        try:
            all_updates = wait_for_all_round_updates(
                redis_client, round_n, active_agents, timeout=600
            )
            offchain_barrier_ok = True
        except Exception as barrier_err:
            offchain_barrier_ok = False
            logger.error(
                f"[aggregator] [ROUND-BARRIER] Failed off-chain update barrier for round {round_n}: {barrier_err}"
            )
            if shadow_adapter is not None:
                shadow_adapter._mark_desynchronized(
                    round_n, f"Off-chain round barrier timeout/failure: {barrier_err}"
                )
            if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                logger.critical(
                    f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to barrier failure: {barrier_err}"
                )
                sys.exit(1)
            raise barrier_err

        # [BLOCKCHAIN-SHADOW] Hook B: All Local Updates Ready (startVotingPhase on-chain)
        # Sent ONLY after every active agent's model hash is confirmed on-chain AND off-chain barrier succeeded
        if shadow_adapter is not None and offchain_barrier_ok:
            try:
                res = shadow_adapter.on_voting_started(
                    round_n, expected_agents=active_agents
                )
                if res.get("blockchain_ok"):
                    logger.info(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] voting phase started on-chain (r{round_n})"
                    )
                else:
                    logger.warning(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_voting_started: {res.get('error')} - FL continues normally"
                    )
                    if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                        logger.critical(
                            f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_voting_started failure: {res.get('error')}"
                        )
                        if shadow_adapter:
                            shadow_adapter._mark_desynchronized(round_n, str(res.get("error")))
                        sys.exit(1)
            except Exception as exc:
                logger.warning(
                    f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_voting_started: {exc} - FL continues normally"
                )
                if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                    logger.critical(
                        f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_voting_started exception: {exc}"
                    )
                    if shadow_adapter:
                        shadow_adapter._mark_desynchronized(round_n, str(exc))
                    sys.exit(1)

        all_votes_data = wait_for_all_votes(
            redis_client, round_n, active_agents
        )
        all_votes = {
            voter: all_votes_data[voter]["votes"]
            for voter in active_agents
        }

        # [BLOCKCHAIN-SHADOW] Hook C: Voting Completed (finalizeVoting on-chain)
        # Only AFTER the existing complete vote matrix has been collected
        if shadow_adapter is not None:
            try:
                res = shadow_adapter.on_voting_completed(round_n)
                if res.get("blockchain_ok"):
                    logger.info(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] voting finalized on-chain (r{round_n})"
                    )
                else:
                    logger.warning(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_voting_completed: {res.get('error')} - FL continues normally"
                    )
                    if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                        logger.critical(
                            f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_voting_completed failure: {res.get('error')}"
                        )
                        if shadow_adapter:
                            shadow_adapter._mark_desynchronized(round_n, str(res.get("error")))
                        sys.exit(1)
            except Exception as exc:
                logger.warning(
                    f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_voting_completed: {exc} - FL continues normally"
                )
                if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                    logger.critical(
                        f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_voting_completed exception: {exc}"
                    )
                    if shadow_adapter:
                        shadow_adapter._mark_desynchronized(round_n, str(exc))
                    sys.exit(1)

        # Le résultat est calculé par la même fonction déterministe que chez les agents.
        consensus = vote_contract.compute_consensus(
            all_votes, active_agents
        )
        accepted = [
            name for name in active_agents if consensus[name] == "ACCEPTED"
        ]
        rejected = [
            name for name in active_agents if consensus[name] == "REJECTED"
        ]
        accept_vote_counts = {
            candidate: sum(
                all_votes.get(voter, {}).get(candidate) == "ACCEPT"
                for voter in active_agents
                if voter != candidate
            )
            for candidate in active_agents
        }
        trust_scores = trust_contract.update_scores(trust_scores, consensus)
        excluded.update(trust_contract.check_exclusion(trust_scores))

        if accepted:
            global_state, normalized_weights = weighted_aggregate(
                accepted,
                all_updates,
                trust_scores,
                accept_vote_counts,
            )
        else:
            global_state = {
                key: tensor.detach().cpu().clone()
                for key, tensor in last_global_state.items()
            }
            normalized_weights = {}
            emit_event(
                redis_client,
                "NO_ACCEPTED_UPDATE",
                "aggregator",
                round_n,
                {"action": "reuse_previous_global_model"},
            )

        global_hash = model_state_hash(global_state)
        publish_global_model(
            redis_client, round_n, global_state, global_hash
        )
        emit_event(
            redis_client,
            "GLOBAL_MODEL_PUBLISHED",
            "aggregator",
            round_n,
            {
                "accepted_agents": accepted,
                "model_hash": global_hash,
                "trust_scores": trust_scores,
                "weights": normalized_weights,
                "accept_vote_counts": accept_vote_counts,
            },
        )

        # [BLOCKCHAIN-SHADOW] Hook D: Global Model Created (caches SHA-256 hash in memory)
        # Note: This only caches the hash and does NOT register it on-chain yet
        if shadow_adapter is not None:
            try:
                res = shadow_adapter.on_global_model_ready(
                    round_n, global_state
                )
                if res.get("blockchain_ok"):
                    logger.info(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] global model hash cached (r{round_n})"
                    )
                else:
                    logger.warning(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_global_model_ready: {res.get('error')} - FL continues normally"
                    )
            except Exception as exc:
                logger.warning(
                    f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_global_model_ready: {exc} - FL continues normally"
                )

        # [BLOCKCHAIN-SHADOW] Hook E: Global Consensus Merkle Root Ready (registers global hash + consensus root on-chain)
        # Computes the deterministic canonical consensus Merkle root from shared round state
        if shadow_adapter is not None:
            try:
                canonical_consensus_merkle_root = calculate_canonical_consensus_merkle_root(
                    all_votes, consensus, trust_scores
                )
                res = shadow_adapter.on_merkle_root_ready(
                    round_n, canonical_consensus_merkle_root
                )
                if res.get("blockchain_ok"):
                    logger.info(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] global model & canonical consensus merkle root recorded on-chain (r{round_n})"
                    )
                else:
                    logger.warning(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_merkle_root_ready: {res.get('error')} - FL continues normally"
                    )
                    if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                        logger.critical(
                            f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_merkle_root_ready failure: {res.get('error')}"
                        )
                        if shadow_adapter:
                            shadow_adapter._mark_desynchronized(round_n, str(res.get("error")))
                        sys.exit(1)
            except Exception as exc:
                logger.warning(
                    f"[aggregator] [BLOCKCHAIN-SHADOW] failure calculating/registering consensus Merkle root: {exc} - FL continues normally"
                )
                if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                    logger.critical(
                        f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_merkle_root_ready exception: {exc}"
                    )
                    if shadow_adapter:
                        shadow_adapter._mark_desynchronized(round_n, str(exc))
                    sys.exit(1)

        round_log.append(
            {
                "round": round_n,
                "active_agents": active_agents,
                "accepted": accepted,
                "rejected": rejected,
                "excluded": sorted(excluded),
                "consensus": consensus,
                "trust_scores": dict(trust_scores),
                "aggregation_weights": normalized_weights,
                "accept_vote_counts": accept_vote_counts,
                "model_hash": global_hash,
            }
        )
        last_global_state = global_state

        # [BLOCKCHAIN-SHADOW] Hook F: Round Completion (finalizeRound on-chain & export metrics)
        if shadow_adapter is not None:
            try:
                res = shadow_adapter.on_round_completed(round_n)
                if res.get("blockchain_ok"):
                    logger.info(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] round {round_n} finalized on-chain"
                    )
                else:
                    logger.warning(
                        f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_round_completed: {res.get('error')} - FL continues normally"
                    )
                    if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                        logger.critical(
                            f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_round_completed failure: {res.get('error')}"
                        )
                        if shadow_adapter:
                            shadow_adapter._mark_desynchronized(round_n, str(res.get("error")))
                        sys.exit(1)
                shadow_adapter.export_metrics()
            except Exception as exc:
                logger.warning(
                    f"[aggregator] [BLOCKCHAIN-SHADOW] failure in on_round_completed / export_metrics: {exc} - FL continues normally"
                )
                if os.getenv("BESU_SHADOW_STRICT_RUN", "false").lower() in ("true", "1", "yes"):
                    logger.critical(
                        f"[aggregator] [BESU_SHADOW_STRICT_RUN] Terminating validation run due to on_round_completed exception: {exc}"
                    )
                    if shadow_adapter:
                        shadow_adapter._mark_desynchronized(round_n, str(exc))
                    sys.exit(1)

    with open("/output/aggregator_log.json", "w", encoding="utf-8") as handle:
        json.dump(round_log, handle, indent=2, sort_keys=True)
    torch.save(last_global_state, "/output/final_global_model.pth")
    emit_event(
        redis_client, "AGGREGATOR_COMPLETED", "aggregator", n_rounds, {}
    )

    # Final metrics export if shadow mode is active
    if shadow_adapter is not None:
        try:
            shadow_adapter.export_metrics()
        except Exception as exc:
            logger.warning(
                f"[aggregator] [BLOCKCHAIN-SHADOW] failure in final export_metrics: {exc} - FL continues normally"
            )


if __name__ == "__main__":
    main()
