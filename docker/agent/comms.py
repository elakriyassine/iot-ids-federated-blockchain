"""Transport Redis entre conteneurs, sans mémoire Python partagée."""

import json
import logging
import pickle
import time

import redis

logger = logging.getLogger("comms")


def connect_redis(host, port, max_retries=30):
    last_error = None
    for _ in range(max_retries):
        try:
            client = redis.Redis(host=host, port=port, decode_responses=False)
            client.ping()
            return client
        except redis.RedisError as exc:
            last_error = exc
            time.sleep(2)
    raise ConnectionError(
        f"Redis indisponible sur {host}:{port} après {max_retries} essais"
    ) from last_error


def _wait_for_keys(redis_client, keys, timeout, poll_interval=0.5):
    deadline = time.monotonic() + timeout
    missing = list(keys)
    while time.monotonic() < deadline:
        missing = [key for key in keys if not redis_client.exists(key)]
        if not missing:
            return
        time.sleep(poll_interval)
    raise TimeoutError(f"Clés Redis manquantes après {timeout}s: {missing}")


def clean_stale_redis_keys(redis_client, pattern_prefix=""):
    """
    Remove any leftover keys from prior runs to ensure pristine barrier evaluation.
    Cleans agent:ready:*, round:*, and any namespaced keys.
    """
    patterns = ["agent:ready:*", "round:*", "blockchain:status:*"]
    if pattern_prefix:
        patterns.append(f"{pattern_prefix}*")
    count = 0
    for pat in patterns:
        try:
            for key in redis_client.scan_iter(match=pat):
                redis_client.delete(key)
                count += 1
        except Exception as exc:
            logger.warning(f"Error cleaning stale Redis keys for {pat}: {exc}")
    logger.info(f"[ROUND-BARRIER] Cleaned {count} stale Redis keys before run")
    return count


def publish_state_dict(redis_client, round_n, agent_id, state_dict, metadata):
    meta = dict(metadata) if metadata else {}
    meta["round"] = round_n
    meta["agent_id"] = agent_id
    key = f"round:{round_n}:update:{agent_id}"
    payload = pickle.dumps(
        {"state_dict": state_dict, "metadata": meta},
        protocol=pickle.HIGHEST_PROTOCOL,
    )
    redis_client.set(key, payload)
    redis_client.publish(f"round:{round_n}:new_update", agent_id)


def get_state_dict(redis_client, round_n, agent_id, timeout=300):
    key = f"round:{round_n}:update:{agent_id}"
    _wait_for_keys(redis_client, [key], timeout)
    return pickle.loads(redis_client.get(key))


def wait_for_all_round_updates(
    redis_client,
    round_id: int,
    expected_agents: list,
    timeout: float = 600.0,
    poll_interval: float = 0.5,
):
    """
    Authoritative Current-Round Off-Chain Barrier (Phase B & K).
    Requires valid current-round updates from every expected active agent.
    Rejects stale previous-round updates, unknown agents, and missing data.
    """
    if not expected_agents:
        raise ValueError(f"expected_agents cannot be empty for round {round_id}")

    sorted_expected = sorted(list(expected_agents))
    deadline = time.monotonic() + timeout
    last_reported_count = -1

    while time.monotonic() < deadline:
        received = {}
        for agent_id in sorted_expected:
            key = f"round:{round_id}:update:{agent_id}"
            raw = redis_client.get(key)
            if raw is None:
                continue
            try:
                data = pickle.loads(raw)
                meta = data.get("metadata", {})
                if meta.get("round") == round_id:
                    received[agent_id] = data
                else:
                    logger.warning(
                        f"[ROUND-BARRIER] Stale update rejected for {agent_id}: "
                        f"payload round={meta.get('round')} != expected round={round_id}"
                    )
            except Exception as e:
                logger.warning(f"[ROUND-BARRIER] Failed to deserialize update for {agent_id}: {e}")

        count = len(received)
        if count != last_reported_count:
            logger.info(f"[ROUND-BARRIER] waiting r{round_id}: received {count}/{len(sorted_expected)}")
            last_reported_count = count

        if count == len(sorted_expected):
            logger.info(f"[ROUND-BARRIER] complete r{round_id}: {count}/{len(sorted_expected)}")
            return received

        time.sleep(poll_interval)

    missing = [a for a in sorted_expected if a not in received]
    raise TimeoutError(
        f"[ROUND-BARRIER] Timeout waiting for round {round_id} updates after {timeout}s. "
        f"Missing {len(missing)}/{len(sorted_expected)} agents: {missing}"
    )


def wait_for_all_updates(redis_client, round_n, expected_agents, timeout=600):
    return wait_for_all_round_updates(
        redis_client, round_n, expected_agents, timeout=timeout
    )


def publish_votes(redis_client, round_n, agent_id, votes, eval_scores, my_f1):
    key = f"round:{round_n}:votes:{agent_id}"
    payload = {
        "votes": votes,
        "scores": eval_scores,
        "my_f1": float(my_f1),
    }
    redis_client.set(key, json.dumps(payload, sort_keys=True))
    redis_client.publish(f"round:{round_n}:new_vote", agent_id)


def wait_for_all_votes(redis_client, round_n, expected_agents, timeout=300):
    keys = [f"round:{round_n}:votes:{agent_id}" for agent_id in expected_agents]
    _wait_for_keys(redis_client, keys, timeout)
    result = {}
    for agent_id in expected_agents:
        raw = redis_client.get(f"round:{round_n}:votes:{agent_id}")
        result[agent_id] = json.loads(raw.decode("utf-8"))
    return result


def publish_block_hash(redis_client, round_n, agent_id, block_hash):
    redis_client.set(f"round:{round_n}:blockhash:{agent_id}", block_hash)


def wait_for_block_hashes(redis_client, round_n, expected_agents, timeout=120):
    keys = [f"round:{round_n}:blockhash:{agent_id}" for agent_id in expected_agents]
    _wait_for_keys(redis_client, keys, timeout)
    return {
        agent_id: redis_client.get(
            f"round:{round_n}:blockhash:{agent_id}"
        ).decode("utf-8")
        for agent_id in expected_agents
    }


def publish_global_model(redis_client, round_n, state_dict, model_hash):
    redis_client.set(
        f"round:{round_n}:global_model",
        pickle.dumps(state_dict, protocol=pickle.HIGHEST_PROTOCOL),
    )
    redis_client.set(f"round:{round_n}:global_hash", model_hash)


def wait_for_global_model(redis_client, round_n, timeout=300):
    model_key = f"round:{round_n}:global_model"
    hash_key = f"round:{round_n}:global_hash"
    _wait_for_keys(redis_client, [model_key, hash_key], timeout)
    state_dict = pickle.loads(redis_client.get(model_key))
    model_hash = redis_client.get(hash_key).decode("utf-8")
    return state_dict, model_hash


def _is_valid_merkle_root(val):
    if not isinstance(val, str):
        return False
    clean = val.strip()
    if clean.startswith("0x") or clean.startswith("0X"):
        clean = clean[2:]
    return len(clean) == 64 and all(c in "0123456789abcdefABCDEF" for c in clean)


def publish_merkle_root(redis_client, round_n, agent_id, merkle_root):
    root_str = str(merkle_root).strip()
    hash_key = f"round:{round_n}:merkle_root"
    try:
        redis_client.hset(hash_key, agent_id, root_str)
    except Exception:
        pass
    redis_client.set(f"round:{round_n}:merkle_root:{agent_id}", root_str)


def get_canonical_merkle_root(redis_client, round_n, expected_agents=None, timeout=30):
    if not expected_agents:
        logger.warning(
            f"[comms] get_canonical_merkle_root called with no expected_agents for round {round_n}"
        )
        return None

    deadline = time.monotonic() + timeout
    hash_key = f"round:{round_n}:merkle_root"
    collected = {}

    while time.monotonic() < deadline:
        for agent_id in expected_agents:
            if agent_id in collected:
                continue

            raw = None
            try:
                raw = redis_client.hget(hash_key, agent_id)
            except Exception:
                pass
            if raw is None:
                try:
                    raw = redis_client.get(f"round:{round_n}:merkle_root:{agent_id}")
                except Exception:
                    pass

            if raw is not None:
                root_str = raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else str(raw)
                root_str = root_str.strip()
                if _is_valid_merkle_root(root_str):
                    collected[agent_id] = root_str
                else:
                    logger.warning(
                        f"[comms] Invalid Merkle root format from agent '{agent_id}' in round {round_n}: {root_str}"
                    )
                    return None

        if len(collected) == len(expected_agents):
            unique_roots = set(collected.values())
            if len(unique_roots) == 1:
                canonical_root = next(iter(unique_roots))
                logger.info(
                    f"[comms] Canonical Merkle root verified for round {round_n} across all {len(expected_agents)} agents: {canonical_root}"
                )
                return canonical_root
            else:
                logger.warning(
                    f"[comms] Merkle root mismatch among expected agents in round {round_n}: {collected}. Skipping Besu registration."
                )
                return None

        time.sleep(0.5)

    missing = [agent_id for agent_id in expected_agents if agent_id not in collected]
    logger.warning(
        f"[comms] Timed out waiting for Merkle roots in round {round_n} after {timeout}s. Missing agents: {missing}. Skipping Besu registration."
    )
    return None
