"""Agent FL-Chain-MAS autonome : entraînement, évaluation, vote et blockchain.

Deux modes d'exécution partagent EXACTEMENT la même logique FL :

  * USE_SPADE=true  (défaut) : le cycle de vie de l'agent est géré par SPADE
    (behaviours + coordination FIPA-ACL/XMPP légère).
  * USE_SPADE=false          : boucle `for round_n in range(...)` historique.

Chaque phase d'un round est encapsulée dans une closure construite par
`build_round_functions()`. Les deux modes appellent LES MÊMES closures :
seule la GESTION du cycle de vie change (boucle vs behaviours SPADE).
Redis reste le backbone de communication (state_dicts, votes, block hashes).
"""

import asyncio
import hashlib
import logging
import os
import pickle
import time

import torch

from blockchain import Block, Blockchain
from comms import (
    connect_redis,
    publish_block_hash,
    publish_state_dict,
    publish_votes,
    wait_for_all_updates,
    wait_for_all_votes,
    wait_for_block_hashes,
    wait_for_global_model,
)
from contracts import ExclusionContract, TrustContract, VoteContract
from evaluator import cross_evaluate, evaluate_state_dict
from events import emit_event
from model import MSCNN_BiLSTM_Attention
from trainer import train_local
from trust import check_exclusion, update_trust_scores
from voter import cast_votes, compute_consensus


ALL_AGENTS = ["esp32", "rpizero", "rpi3", "jetson", "gateway"]

logger = logging.getLogger("agent")


def model_state_hash(state_dict):
    digest = hashlib.sha256()
    for key in sorted(state_dict):
        tensor = state_dict[key].detach().cpu().contiguous()
        digest.update(key.encode("utf-8"))
        digest.update(str(tensor.dtype).encode("ascii"))
        digest.update(str(tuple(tensor.shape)).encode("ascii"))
        digest.update(tensor.numpy().tobytes())
    return digest.hexdigest()


def load_configuration():
    return {
        "agent_id": os.environ["AGENT_ID"],
        "device_type": os.environ["DEVICE_TYPE"],
        "data_partition": int(os.environ["DATA_PARTITION"]),
        "local_epochs": int(os.environ["LOCAL_EPOCHS"]),
        "batch_size": int(os.environ["BATCH_SIZE"]),
        "is_byzantine": os.environ["IS_BYZANTINE"].lower() == "true",
        "byzantine_type": os.environ.get("BYZANTINE_TYPE", "none"),
        "byzantine_start": int(os.environ["BYZANTINE_START_ROUND"]),
        "network_delay_ms": int(os.environ["NETWORK_DELAY_MS"]),
        "n_rounds": int(os.environ["N_ROUNDS"]),
        "trust_threshold": float(os.environ["TRUST_THRESHOLD"]),
        "trust_reward": float(os.environ["TRUST_REWARD"]),
        "trust_penalty": float(os.environ["TRUST_PENALTY"]),
        "vote_accept": float(os.environ["VOTE_ACCEPT_RATIO"]),
        "vote_reject": float(os.environ["VOTE_REJECT_RATIO"]),
        "consensus_majority": int(os.environ["CONSENSUS_MAJORITY"]),
        "learning_rate": float(os.environ["LEARNING_RATE"]),
        "weight_decay": float(os.environ["WEIGHT_DECAY"]),
        "grad_clip": float(os.environ["GRAD_CLIP"]),
        "seed": int(os.environ["SEED"]),
    }


class AgentRuntime:
    """État partagé entre les phases d'un round (identique dans les 2 modes).

    Les closures de `build_round_functions()` lisent et écrivent cet état :
    il remplace exactement les variables locales de l'ancienne boucle `for`.
    """

    def __init__(
        self,
        cfg,
        seed_offset,
        model,
        redis_client,
        chain,
        vote_contract,
        trust_contract,
        exclusion_contract,
        shadow_adapter=None,
    ):
        self.cfg = cfg
        self.agent_id = cfg["agent_id"]
        self.seed_offset = seed_offset
        self.model = model
        self.redis_client = redis_client
        self.chain = chain
        self.vote_contract = vote_contract
        self.trust_contract = trust_contract
        self.exclusion_contract = exclusion_contract
        self.shadow_adapter = shadow_adapter

        # État persistant entre les rounds
        self.trust_scores = {name: 1.0 for name in ALL_AGENTS}
        self.excluded = set()

        # État du round courant
        self.active_agents = list(ALL_AGENTS)
        self.is_active = True
        self.my_f1 = 0.0
        self.all_updates = {}
        self.evaluation_scores = {}


def make_begin_round_fn(ctx):
    """Ouvre le round : ROUND_START, agents actifs, mode réplique passive."""

    def begin_round_fn(round_n):
        emit_event(ctx.redis_client, "ROUND_START", ctx.agent_id, round_n, {})
        ctx.active_agents = [
            name for name in ALL_AGENTS if name not in ctx.excluded
        ]
        ctx.is_active = ctx.agent_id in ctx.active_agents
        if not ctx.is_active:
            emit_event(
                ctx.redis_client,
                "AGENT_SKIP_EXCLUDED",
                ctx.agent_id,
                round_n,
                {"mode": "passive_blockchain_replica"},
            )
        return ctx.is_active

    return begin_round_fn


def make_train_fn(model, X_train, y_train, class_weights, ctx):
    """Entraînement local (latence réseau + TRAIN_START + train_local)."""

    def train_local_fn(round_n):
        cfg = ctx.cfg
        # Communication latency only; heterogeneous compute comes from Docker limits.
        time.sleep(cfg["network_delay_ms"] / 1000.0)
        emit_event(
            ctx.redis_client,
            "TRAIN_START",
            ctx.agent_id,
            round_n,
            {"epochs": cfg["local_epochs"], "batch": cfg["batch_size"]},
        )
        state_dict, avg_loss, train_time = train_local(
            model,
            X_train,
            y_train,
            cfg["local_epochs"],
            cfg["batch_size"],
            class_weights,
            cfg["is_byzantine"],
            cfg["byzantine_type"],
            round_n,
            cfg["byzantine_start"],
            cfg["learning_rate"],
            cfg["weight_decay"],
            cfg["grad_clip"],
            cfg["seed"],
            ctx.seed_offset,
        )
        return state_dict, avg_loss, train_time

    return train_local_fn


def make_evaluate_fn(X_val, y_val, ctx):
    """Évaluation du state_dict local sur la partition de validation."""

    def evaluate_fn(state_dict):
        my_metrics = evaluate_state_dict(
            state_dict, X_val, y_val, ctx.cfg["batch_size"]
        )
        ctx.my_f1 = my_metrics["f1_macro"]
        return my_metrics

    return evaluate_fn


def make_detect_attacks_fn(model, X_val, ctx):
    """Détection d'attaques réseau pour les rapports LLM (rounds 1 à 3)."""

    def detect_attacks_fn(round_n):
        agent_id = ctx.agent_id
        redis_client = ctx.redis_client
        # --- NETWORK ATTACK DETECTION FOR LLM ---
        if round_n <= 3:
            try:
                import pickle as _pkl
                _le = _pkl.load(open('/shared/data/label_encoder.pkl', 'rb'))
                _xai_features = ['Tot sum', 'Number', 'ack_flag_number', 'AVG', 'Protocol Type']
                try:
                    _xai = _pkl.load(open('/shared/xai/artifacts.pkl', 'rb'))
                    if isinstance(_xai, dict):
                        for _key in ['top_features_shap', 'top_5_features', 'feature_names_top']:
                            if _key in _xai:
                                _xai_features = list(_xai[_key])[:5]
                                break
                except Exception:
                    pass

                _rng = __import__('numpy').random.default_rng(42 + round_n)
                _n_check = min(10, len(X_val))
                _check_idx = _rng.choice(len(X_val), _n_check, replace=False)
                _seen_classes = set()

                model.eval()
                for _ci in _check_idx:
                    _sample_t = torch.FloatTensor(X_val[_ci:_ci+1])
                    with torch.no_grad():
                        _logits = model(_sample_t)
                        _probs = torch.softmax(_logits, dim=1)
                        _conf_val, _pred_val = _probs.max(dim=1)
                    _pred_name = _le.inverse_transform([_pred_val.item()])[0]
                    _conf_float = _conf_val.item()

                    if (_pred_name.upper() != 'BENIGN' and
                        _conf_float > 0.90 and
                        _pred_name not in _seen_classes):
                        _seen_classes.add(_pred_name)
                        emit_event(redis_client, 'NETWORK_ATTACK_DETECTED',
                            agent_id, round_n, {
                                'class_name': _pred_name,
                                'confidence': float(_conf_float),
                                'shap_features': _xai_features,
                                'detecting_agent': agent_id
                            })
                        print(f'[{agent_id}] Network attack: '
                              f'{_pred_name} ({_conf_float:.1%})')
            except Exception as _e:
                print(f'[{agent_id}] Network detection error: {_e}')
        # --- END NETWORK ATTACK DETECTION ---

    return detect_attacks_fn


def make_publish_update_fn(model, X_val, ctx):
    """Publication de l'update sur Redis (state_dicts trop lourds pour XMPP)."""

    detect_attacks_fn = make_detect_attacks_fn(model, X_val, ctx)

    def publish_update_fn(round_n, state_dict, avg_loss, train_time, my_f1):
        # Conserve l'ordre historique : évaluation -> détection réseau -> publication.
        detect_attacks_fn(round_n)

        update_hash = model_state_hash(state_dict)
        emit_event(
            ctx.redis_client,
            "TRAIN_COMPLETE",
            ctx.agent_id,
            round_n,
            {
                "avg_loss": avg_loss,
                "train_time_s": train_time,
                "local_f1": my_f1,
                "model_hash": update_hash,
            },
        )
        # Non-blocking Blockchain Shadow Mode Hook (Local Model Ready) - Phase C Ordering
        # In Shadow mode, submit model hash on-chain and await receipt BEFORE publishing off-chain
        if ctx.shadow_adapter is not None:
            try:
                res = ctx.shadow_adapter.on_local_model_ready(
                    ctx.agent_id, round_n, state_dict
                )
                if res.get("blockchain_ok") and res.get("confirmed_on_chain", True):
                    logger.info(
                        f"[{ctx.agent_id}] [BLOCKCHAIN-SHADOW] model hash recorded on-chain: {ctx.agent_id} (r{round_n})"
                    )
                else:
                    logger.warning(
                        f"[{ctx.agent_id}] [BLOCKCHAIN-SHADOW] model hash NOT recorded on-chain (r{round_n}) - FL continues normally"
                    )
            except Exception as exc:
                logger.warning(
                    f"[{ctx.agent_id}] [BLOCKCHAIN-SHADOW] model hash NOT recorded on-chain (r{round_n}) - FL continues normally"
                )

        # Off-chain publication (Fail-Open Guaranteed)
        publish_state_dict(
            ctx.redis_client,
            round_n,
            ctx.agent_id,
            state_dict,
            {
                "avg_loss": avg_loss,
                "train_time_s": train_time,
                "local_f1": my_f1,
                "device_type": ctx.cfg["device_type"],
                "model_hash": update_hash,
            },
        )
        emit_event(
            ctx.redis_client,
            "UPDATE_PUBLISHED",
            ctx.agent_id,
            round_n,
            {"model_hash": update_hash},
        )

        return update_hash

    return publish_update_fn


def make_wait_updates_fn(ctx):
    """Attente des updates de tous les agents actifs (via Redis)."""

    def wait_updates_fn(round_n):
        ctx.all_updates = wait_for_all_updates(
            ctx.redis_client, round_n, ctx.active_agents
        )
        return ctx.all_updates

    return wait_updates_fn


def make_cross_evaluate_fn(X_val, y_val, ctx):
    """Évaluation croisée des modèles des pairs sur ses propres données."""

    def cross_evaluate_fn(all_updates, round_n):
        evaluation_scores = cross_evaluate(
            all_updates, X_val, y_val, ctx.agent_id, ctx.cfg["batch_size"]
        )
        emit_event(
            ctx.redis_client,
            "EVALUATION_COMPLETE",
            ctx.agent_id,
            round_n,
            {"scores": evaluation_scores, "my_f1": ctx.my_f1},
        )
        ctx.evaluation_scores = evaluation_scores
        return evaluation_scores

    return cross_evaluate_fn


def make_vote_fn(vote_contract, ctx):
    """Vote autonome de l'agent via le VoteContract (Smart Contract)."""

    def vote_fn(eval_scores, my_f1, round_n):
        return vote_contract.cast_votes(eval_scores, my_f1)

    return vote_fn


def make_publish_votes_fn(ctx):
    """Publication des votes sur Redis + événement VOTE_CAST."""

    def publish_votes_fn(round_n, my_votes, eval_scores, my_f1):
        publish_votes(
            ctx.redis_client,
            round_n,
            ctx.agent_id,
            my_votes,
            eval_scores,
            my_f1,
        )
        emit_event(
            ctx.redis_client,
            "VOTE_CAST",
            ctx.agent_id,
            round_n,
            {"votes": my_votes},
        )

        # Non-blocking Blockchain Shadow Mode Hook (Votes Decided)
        if ctx.shadow_adapter is not None:
            try:
                succ_votes = 0
                total_votes = len(my_votes)
                for candidate, decision in my_votes.items():
                    res = ctx.shadow_adapter.on_vote_decided(
                        ctx.agent_id, candidate, round_n, decision
                    )
                    if res.get("blockchain_ok"):
                        succ_votes += 1
                if succ_votes == total_votes and total_votes > 0:
                    logger.info(
                        f"[{ctx.agent_id}] [BLOCKCHAIN-SHADOW] all {total_votes} votes recorded on-chain (r{round_n})"
                    )
                else:
                    logger.warning(
                        f"[{ctx.agent_id}] [BLOCKCHAIN-SHADOW] on-chain vote submission incomplete: "
                        f"{succ_votes}/{total_votes} succeeded (r{round_n}) - FL continues normally"
                    )
            except Exception as exc:
                logger.warning(
                    f"[{ctx.agent_id}] [BLOCKCHAIN-SHADOW] failure in on_vote_decided: {exc} - FL continues normally"
                )

        return my_votes

    return publish_votes_fn


def make_consensus_and_blockchain_fn(ctx):
    """Consensus, trust, exclusion, modèle global, bloc et vérification SHA-256."""

    vote_contract = ctx.vote_contract
    trust_contract = ctx.trust_contract
    exclusion_contract = ctx.exclusion_contract

    def consensus_and_blockchain_fn(round_n):
        cfg = ctx.cfg
        agent_id = ctx.agent_id
        redis_client = ctx.redis_client
        active_agents = ctx.active_agents
        chain = ctx.chain

        all_votes_data = wait_for_all_votes(
            redis_client, round_n, active_agents
        )
        all_votes = {
            voter: all_votes_data[voter]["votes"]
            for voter in active_agents
        }
        consensus = vote_contract.compute_consensus(all_votes, active_agents)
        accepted = [
            name for name in active_agents if consensus[name] == "ACCEPTED"
        ]
        rejected = [
            name for name in active_agents if consensus[name] == "REJECTED"
        ]
        emit_event(
            redis_client,
            "CONSENSUS_COMPUTED",
            agent_id,
            round_n,
            {
                "consensus": consensus,
                "accepted": accepted,
                "rejected": rejected,
            },
        )

        # Detection calculee a partir des votes : un evenement par agent REJECTED par le consensus,
        # sans agent ni type d'attaque ecrit en dur.
        for detected in rejected:
            reject_votes = sum(
                all_votes.get(voter, {}).get(detected) == "REJECT"
                for voter in active_agents
                if voter != detected
            )
            peer_scores = [
                all_votes_data[voter]["scores"][detected]
                for voter in active_agents
                if voter != detected
                and detected in all_votes_data[voter]["scores"]
            ]
            emit_event(
                redis_client,
                "BYZANTINE_DETECTED",
                agent_id,
                round_n,
                {
                    "detected_agent": detected,
                    "reject_votes": reject_votes,
                    "eligible_peer_votes": max(0, len(active_agents) - 1),
                    "peer_f1_macro": peer_scores,
                    "consensus_decision": consensus[detected],
                    "trust_score_before_update": ctx.trust_scores[detected],
                },
            )

        ctx.trust_scores = trust_contract.update_scores(
            ctx.trust_scores, consensus
        )
        trust_scores = ctx.trust_scores
        below_threshold = set(trust_contract.check_exclusion(trust_scores))
        for newly_excluded in sorted(below_threshold - ctx.excluded):
            exclusion_contract.execute_exclusion(
                newly_excluded,
                trust_scores[newly_excluded],
                round_n,
                [all_votes.get(v, {}).get(newly_excluded, "NONE")
                 for v in active_agents],
            )
            emit_event(
                redis_client,
                "AGENT_EXCLUDED",
                agent_id,
                round_n,
                {
                    "excluded_agent": newly_excluded,
                    "trust_score": trust_scores[newly_excluded],
                    "trust_threshold": cfg["trust_threshold"],
                    "reason": "trust below threshold",
                },
            )
        # Mise à jour EN PLACE : le set est partagé avec l'agent SPADE.
        ctx.excluded.update(below_threshold)
        emit_event(
            redis_client,
            "TRUST_UPDATED",
            agent_id,
            round_n,
            {"trust_scores": trust_scores},
        )

        global_state, global_hash = wait_for_global_model(
            redis_client, round_n
        )
        calculated_global_hash = model_state_hash(global_state)
        if calculated_global_hash != global_hash:
            emit_event(
                redis_client,
                "BLOCKCHAIN_DIVERGENCE",
                agent_id,
                round_n,
                {
                    "reason": "global_model_hash_mismatch",
                    "published_hash": global_hash,
                    "calculated_hash": calculated_global_hash,
                },
            )
            raise RuntimeError("Hash du modèle global incohérent")
        ctx.model.load_state_dict(global_state, strict=True)
        emit_event(
            redis_client,
            "GLOBAL_MODEL_RECEIVED",
            agent_id,
            round_n,
            {
                "model_hash": global_hash,
                "accepted_agents": accepted,
            },
        )

        # Collect contract execution logs for this round
        all_logs = (
            vote_contract.get_log()
            + trust_contract.get_log()
            + exclusion_contract.get_log()
        )

        evaluation_matrix = {
            voter: all_votes_data[voter]["scores"]
            for voter in active_agents
        }
        block = Block(
            index=round_n,
            previous_hash=chain.get_last_hash(),
            round_id=round_n,
            evaluation_matrix=evaluation_matrix,
            votes=all_votes,
            consensus=consensus,
            trust_scores=dict(trust_scores),
            accepted_agents=accepted,
            rejected_agents=rejected,
            excluded_agents=sorted(ctx.excluded),
            model_global_hash=global_hash,
            timestamp=1735689600.0 + round_n * 60,
            contract_logs=all_logs[-10:],
        )
        chain.add_block(block)
        emit_event(
            redis_client,
            "BLOCK_CREATED",
            agent_id,
            round_n,
            {
                "block_index": block.index,
                "block_hash": block.hash,
                "previous_hash": block.previous_hash,
                "merkle_root": block.merkle_root,
            },
        )
        publish_block_hash(redis_client, round_n, agent_id, block.hash)
        hashes = wait_for_block_hashes(
            redis_client, round_n, ALL_AGENTS
        )
        if len(set(hashes.values())) == 1:
            integrity_ok, invalid_index = chain.verify_integrity()
            emit_event(
                redis_client,
                "BLOCKCHAIN_VERIFIED",
                agent_id,
                round_n,
                {
                    "status": "CONSENSUS_OK" if integrity_ok else "INVALID_CHAIN",
                    "block_hash": block.hash,
                    "invalid_index": invalid_index,
                },
            )
        else:
            emit_event(
                redis_client,
                "BLOCKCHAIN_VERIFIED",
                agent_id,
                round_n,
                {"status": "DIVERGENCE", "hashes": hashes},
            )
            emit_event(
                redis_client,
                "BLOCKCHAIN_DIVERGENCE",
                agent_id,
                round_n,
                {
                    "reason": "replica_hash_mismatch",
                    "hashes": hashes,
                },
            )

    return consensus_and_blockchain_fn


def make_finalize_fn(ctx):
    """Clôture : blockchain JSON, agent:completed et AGENT_COMPLETED."""

    def finalize_fn():
        ctx.chain.to_json(f"/output/blockchain_{ctx.agent_id}.json")
        ctx.redis_client.rpush("agent:completed", ctx.agent_id)
        emit_event(
            ctx.redis_client,
            "AGENT_COMPLETED",
            ctx.agent_id,
            ctx.cfg["n_rounds"],
            {
                "final_trust": ctx.trust_scores,
                "excluded_final": sorted(ctx.excluded),
            },
        )

    return finalize_fn


def build_runtime():
    """Setup commun aux deux modes : config, données, modèle, contrats, Redis."""
    cfg = load_configuration()
    agent_id = cfg["agent_id"]
    if agent_id not in ALL_AGENTS:
        raise ValueError(f"AGENT_ID inconnu: {agent_id}")
    seed_offset = ALL_AGENTS.index(agent_id)
    if cfg["data_partition"] != seed_offset:
        raise ValueError(
            f"DATA_PARTITION={cfg['data_partition']} incompatible avec "
            f"AGENT_ID={agent_id} (attendu: {seed_offset})"
        )
    torch.manual_seed(cfg["seed"] + seed_offset)

    with open(f"/shared/data/agent_{agent_id}_train.pkl", "rb") as handle:
        X_train, y_train = pickle.load(handle)
    with open(f"/shared/data/agent_{agent_id}_val.pkl", "rb") as handle:
        X_val, y_val = pickle.load(handle)
    with open("/shared/data/class_weights.pkl", "rb") as handle:
        class_weights = torch.as_tensor(pickle.load(handle), dtype=torch.float32)

    model = MSCNN_BiLSTM_Attention()
    initial_state = torch.load(
        "/shared/initial_model/model.pth", map_location="cpu"
    )
    model.load_state_dict(initial_state, strict=True)

    chain = Blockchain()

    # Smart Contracts initialization
    vote_contract = VoteContract(
        majority_threshold=cfg["consensus_majority"],
        accept_ratio=cfg["vote_accept"],
        reject_ratio=cfg["vote_reject"],
    )
    trust_contract = TrustContract(
        reward=cfg["trust_reward"],
        penalty=cfg["trust_penalty"],
        threshold=cfg["trust_threshold"],
    )
    exclusion_contract = ExclusionContract()

    redis_client = connect_redis(
        os.environ["REDIS_HOST"], int(os.environ["REDIS_PORT"])
    )
    emit_event(
        redis_client,
        "AGENT_READY",
        agent_id,
        0,
        {
            "device_type": cfg["device_type"],
            "is_byzantine": cfg["is_byzantine"],
            "byzantine_type": cfg["byzantine_type"],
            "partition_size_train": len(X_train),
            "partition_size_val": len(X_val),
        },
    )
    # Blockchain Shadow Mode Adapter Initialization (Guarded & Fail-Open)
    shadow_adapter = None
    if os.getenv("BLOCKCHAIN_SHADOW_ENABLED", "false").lower() in ("true", "1", "yes"):
        try:
            try:
                from blockchain.fl_shadow_adapter import FLBlockchainShadowAdapter
            except ImportError:
                from fl_shadow_adapter import FLBlockchainShadowAdapter

            shadow_adapter = FLBlockchainShadowAdapter(redis_client=redis_client)
            logger.info(f"[{agent_id}] [BLOCKCHAIN-SHADOW] initialized")

            # Validate runtime identity matches configured address
            if shadow_adapter.bridge is not None:
                expected_addr = shadow_adapter.bridge._get_expected_address(agent_id)
                if expected_addr:
                    from eth_account import Account
                    signer_key = shadow_adapter.bridge._resolve_private_key(agent_id)
                    signer_addr = Account.from_key(signer_key).address
                    if signer_addr.lower() != expected_addr.lower():
                        raise PermissionError(
                            f"Identity safety violation for {agent_id}: derived {signer_addr} != expected {expected_addr}"
                        )
                    logger.info(f"[{agent_id}] [BLOCKCHAIN-SHADOW] Identity verified: {signer_addr}")
        except Exception as exc:
            logger.warning(
                f"[{agent_id}] [BLOCKCHAIN-SHADOW] initialization failed: {exc} - FL continues normally"
            )
            shadow_adapter = None
    else:
        logger.info(f"[{agent_id}] [BLOCKCHAIN-SHADOW] disabled")

    ctx = AgentRuntime(
        cfg,
        seed_offset,
        model,
        redis_client,
        chain,
        vote_contract,
        trust_contract,
        exclusion_contract,
        shadow_adapter=shadow_adapter,
    )
    ctx.shadow_adapter = shadow_adapter
    data = {
        "X_train": X_train,
        "y_train": y_train,
        "X_val": X_val,
        "y_val": y_val,
        "class_weights": class_weights,
    }
    return ctx, data


def build_round_functions(ctx, data):
    """Construit les closures d'un round, partagées par les 2 modes."""
    return {
        "begin_round": make_begin_round_fn(ctx),
        "train": make_train_fn(
            ctx.model,
            data["X_train"],
            data["y_train"],
            data["class_weights"],
            ctx,
        ),
        "evaluate": make_evaluate_fn(data["X_val"], data["y_val"], ctx),
        "publish_update": make_publish_update_fn(
            ctx.model, data["X_val"], ctx
        ),
        "wait_updates": make_wait_updates_fn(ctx),
        "cross_evaluate": make_cross_evaluate_fn(
            data["X_val"], data["y_val"], ctx
        ),
        "vote": make_vote_fn(ctx.vote_contract, ctx),
        "publish_votes": make_publish_votes_fn(ctx),
        "consensus_and_blockchain": make_consensus_and_blockchain_fn(ctx),
        "finalize": make_finalize_fn(ctx),
    }


def run_legacy_loop(ctx, fns):
    """Mode legacy : boucle `for` historique sur les rounds FL."""
    logger.info("Mode LEGACY (boucle for) actif pour %s", ctx.agent_id)
    ctx.redis_client.set(f"agent:ready:{ctx.agent_id}", "1")
    for round_n in range(1, ctx.cfg["n_rounds"] + 1):
        is_active = fns["begin_round"](round_n)

        my_f1 = None
        if is_active:
            state_dict, avg_loss, train_time = fns["train"](round_n)
            my_metrics = fns["evaluate"](state_dict)
            my_f1 = my_metrics["f1_macro"]
            fns["publish_update"](
                round_n, state_dict, avg_loss, train_time, my_f1
            )

        all_updates = fns["wait_updates"](round_n)

        if is_active:
            evaluation_scores = fns["cross_evaluate"](all_updates, round_n)
            my_votes = fns["vote"](evaluation_scores, my_f1, round_n)
            fns["publish_votes"](
                round_n, my_votes, evaluation_scores, my_f1
            )

        fns["consensus_and_blockchain"](round_n)

    fns["finalize"]()


def run_spade_mode(ctx, fns):
    """Mode SPADE : le cycle de vie est géré par les behaviours FIPA-ACL.

    Retourne True si l'agent SPADE a réellement démarré, False si la stack
    XMPP est indisponible (l'appelant bascule alors sur le mode legacy).
    """
    try:
        import spade
        from spade_agent import IoTAgent
    except ImportError as exc:
        logger.warning(
            "SPADE indisponible (%s) - bascule sur le mode legacy", exc
        )
        return False

    xmpp_domain = os.environ.get("XMPP_DOMAIN", "flchain.local")
    xmpp_password = os.environ.get("XMPP_PASSWORD")
    if not xmpp_password:
        raise RuntimeError("XMPP_PASSWORD absent : le definir dans docker/.env (voir docker/.env.example)")
    jid = f"{ctx.agent_id}@{xmpp_domain}"

    # Defensive validation of SPADE callbacks to fail fast if any factory returned None
    required_callbacks = [
        "begin_round",
        "train",
        "evaluate",
        "publish_update",
        "wait_updates",
        "cross_evaluate",
        "vote",
        "publish_votes",
        "consensus_and_blockchain",
        "finalize",
    ]
    for name in required_callbacks:
        cb = fns.get(name)
        if not callable(cb):
            raise RuntimeError(
                f"Invalid SPADE callback '{name}': expected callable, "
                f"got {type(cb).__name__}"
            )

    agent = IoTAgent(
        jid,
        xmpp_password,
        verify_security=False,
        agent_id=ctx.agent_id,
        xmpp_domain=xmpp_domain,
        all_agents=ALL_AGENTS,
        n_rounds=ctx.cfg["n_rounds"],
        train_local_fn=fns["train"],
        evaluate_fn=fns["evaluate"],
        publish_update_fn=fns["publish_update"],
        wait_updates_fn=fns["wait_updates"],
        cross_evaluate_fn=fns["cross_evaluate"],
        vote_fn=fns["vote"],
        publish_votes_fn=fns["publish_votes"],
        consensus_and_blockchain_fn=fns["consensus_and_blockchain"],
        blockchain=ctx.chain,
        excluded=ctx.excluded,
        begin_round_fn=fns["begin_round"],
        finalize_fn=fns["finalize"],
    )

    state = {"started": False}

    async def connect():
        """Enregistrement in-band puis connexion au serveur XMPP Prosody."""
        last_error = None
        for attempt in range(1, 6):
            for auto_register in (True, False):
                try:
                    await agent.start(auto_register=auto_register)
                    return True
                except Exception as exc:
                    last_error = exc
            logger.warning(
                "Connexion XMPP %s echouee (essai %d/5): %s",
                jid, attempt, last_error,
            )
            await asyncio.sleep(3)
        logger.error("Connexion XMPP impossible pour %s: %s", jid, last_error)
        return False

    async def run_agent():
        if not await connect():
            return
        state["started"] = True
        logger.info("SPADE Agent %s running", ctx.agent_id)
        ctx.redis_client.set(f"agent:ready:{ctx.agent_id}", "1")

        # Attendre que tous les rounds soient finis
        while agent.is_alive():
            await asyncio.sleep(2)
            behaviour = agent.train_behaviour
            if behaviour is not None and behaviour.is_killed():
                break
            # Verifier si tous les rounds sont termines
            completed = ctx.redis_client.llen("agent:completed")
            if completed >= len(ALL_AGENTS):
                break

        await agent.stop()

        # Un behaviour tue par une exception doit faire echouer le conteneur,
        # comme le ferait la boucle legacy.
        behaviour = agent.train_behaviour
        exit_code = getattr(behaviour, "exit_code", None)
        if isinstance(exit_code, BaseException):
            raise exit_code

    runner = getattr(spade, "run", None)
    if callable(runner):
        runner(run_agent())
    else:  # SPADE < 3.3
        asyncio.run(run_agent())

    return state["started"]


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    ctx, data = build_runtime()
    fns = build_round_functions(ctx, data)

    use_spade = os.environ.get("USE_SPADE", "true")
    if use_spade.lower() == "true":
        import time as _time
        logger.info("Waiting 20s for Prosody to register agents...")
        _time.sleep(20)
        if run_spade_mode(ctx, fns):
            return
        # Repli automatique : la stack XMPP n'a jamais demarre, aucun round
        # FL n'a ete joue, on peut donc rejouer le protocole en mode legacy.
        logger.warning(
            "Demarrage SPADE impossible pour %s - repli sur le mode legacy",
            ctx.agent_id,
        )

    run_legacy_loop(ctx, fns)


if __name__ == "__main__":
    main()
