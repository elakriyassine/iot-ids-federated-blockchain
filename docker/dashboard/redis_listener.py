"""Lecture des événements Redis et snapshot durable pour l'export post-exécution."""

import json
import os
import time

import redis


def get_redis_client(max_retries=30):
    host = os.environ.get("REDIS_HOST", "redis")
    port = int(os.environ.get("REDIS_PORT", 6379))
    for _ in range(max_retries):
        try:
            client = redis.Redis(
                host=host, port=port, decode_responses=True
            )
            client.ping()
            return client
        except redis.RedisError:
            time.sleep(2)
    return None


def get_all_events(redis_client, limit=1000):
    raw_events = redis_client.lrange(
        "dashboard:events:history", -limit, -1
    )
    events = []
    for raw_event in raw_events:
        try:
            events.append(json.loads(raw_event))
        except (TypeError, json.JSONDecodeError):
            continue
    return events


def get_llm_reports(redis_client, limit=20):
    reports = []
    for raw_report in redis_client.lrange(
        "dashboard:reports", -limit, -1
    ):
        try:
            reports.append(json.loads(raw_report))
        except (TypeError, json.JSONDecodeError):
            continue
    return reports


def get_llm_status(events):
    ready = any(
        event.get("type") == "LLM_REPORTER_READY"
        for event in events
    )
    return "READY" if ready else "LOADING"


def persist_events_snapshot(events, path="/output/events_history.json"):
    temporary_path = f"{path}.tmp"
    with open(temporary_path, "w", encoding="utf-8") as handle:
        json.dump(events, handle, indent=2, sort_keys=True, default=str)
    os.replace(temporary_path, path)


def get_events_by_type(events, type_filter):
    return [event for event in events if event.get("type") == type_filter]


def get_current_round(events):
    round_starts = [
        event for event in events if event.get("type") == "ROUND_START"
    ]
    if not round_starts:
        return 0
    return max(int(event.get("round", 0)) for event in round_starts)


def get_latest_trust_scores(events):
    trust_events = [
        event
        for event in events
        if event.get("type") == "TRUST_UPDATED"
        and event.get("agent_id") == "gateway"
    ]
    if not trust_events:
        trust_events = [
            event
            for event in events
            if event.get("type") == "TRUST_UPDATED"
        ]
    if not trust_events:
        return {}
    latest = max(
        trust_events,
        key=lambda event: (event.get("round", 0), event.get("timestamp", "")),
    )
    return latest.get("payload", {}).get("trust_scores", {})


def get_agent_status(events, agent_id):
    agent_events = [
        event for event in events if event.get("agent_id") == agent_id
    ]
    if not agent_events:
        return "WAITING"
    event_types = {event.get("type") for event in agent_events}
    excluded_by_consensus = any(
        event.get("type") == "AGENT_EXCLUDED"
        and event.get("payload", {}).get("excluded_agent") == agent_id
        for event in events
    )
    if "AGENT_SKIP_EXCLUDED" in event_types or excluded_by_consensus:
        return "EXCLUDED"
    if "AGENT_COMPLETED" in event_types:
        return "DONE"
    latest = max(agent_events, key=lambda event: event.get("timestamp", ""))
    type_map = {
        "AGENT_READY": "READY",
        "ROUND_START": "ACTIVE",
        "TRAIN_START": "TRAINING",
        "TRAIN_COMPLETE": "TRAINED",
        "UPDATE_PUBLISHED": "WAITING_PEERS",
        "EVALUATION_COMPLETE": "EVALUATING",
        "VOTE_CAST": "VOTED",
        "CONSENSUS_COMPUTED": "CONSENSUS",
        "GLOBAL_MODEL_RECEIVED": "SYNCED",
        "BLOCK_CREATED": "BLOCK_ADDED",
        "BLOCKCHAIN_VERIFIED": "BLOCK_ADDED",
    }
    return type_map.get(latest.get("type"), "UNKNOWN")
