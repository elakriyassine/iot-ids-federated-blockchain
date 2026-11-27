"""Redis transport and durable publication for generated SOC reports."""

import json
import os
import time
from datetime import datetime, timezone

import redis


REPORTS_KEY = "dashboard:reports"
REPORTS_CHANNEL = "dashboard:reports"
TRIGGER_CHANNEL = "llm:trigger"
TRIGGER_HISTORY_KEY = "llm:triggers:history"
EVENT_CHANNEL = "dashboard:events"
EVENT_HISTORY_KEY = "dashboard:events:history"


def connect_redis(host, port, max_retries=60):
    last_error = None
    for _ in range(max_retries):
        try:
            client = redis.Redis(
                host=host,
                port=port,
                decode_responses=True,
            )
            client.ping()
            return client
        except redis.RedisError as exc:
            last_error = exc
            time.sleep(2)
    raise ConnectionError(
        f"Redis unavailable on {host}:{port} after {max_retries} attempts"
    ) from last_error


def publish_report(
    redis_client,
    report_id,
    event_type,
    round_n,
    agent_id,
    report_text,
    mitre_id,
):
    payload = {
        "report_id": report_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "round": int(round_n),
        "agent_id": agent_id,
        "report": report_text,
        "mitre_id": mitre_id,
        "status": "ok",
    }
    encoded = json.dumps(payload, sort_keys=True, default=str)
    redis_client.rpush(REPORTS_KEY, encoded)
    redis_client.ltrim(REPORTS_KEY, -50, -1)
    redis_client.publish(REPORTS_CHANNEL, encoded)

    output_path = f"/output/report_{report_id}.json"
    temporary_path = f"{output_path}.tmp"
    with open(temporary_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
    os.replace(temporary_path, output_path)
    return payload


def publish_dashboard_event(
    redis_client,
    event_type,
    round_n,
    payload,
):
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "type": event_type,
        "agent_id": "llm-reporter",
        "round": int(round_n),
        "payload": payload,
    }
    encoded = json.dumps(event, sort_keys=True, default=str)
    redis_client.publish(EVENT_CHANNEL, encoded)
    redis_client.rpush(EVENT_HISTORY_KEY, encoded)
    redis_client.ltrim(EVENT_HISTORY_KEY, -2000, -1)
    return event


def subscribe_triggers(redis_client):
    pubsub = redis_client.pubsub(ignore_subscribe_messages=True)
    pubsub.subscribe(TRIGGER_CHANNEL)
    return pubsub


def get_trigger_history(redis_client, limit=500):
    triggers = []
    for raw in redis_client.lrange(TRIGGER_HISTORY_KEY, -limit, -1):
        try:
            triggers.append(json.loads(raw))
        except (TypeError, json.JSONDecodeError):
            continue
    return triggers
