"""Publication temps réel et persistance bornée des événements SOC."""

import json
from datetime import datetime, timezone


EVENT_CHANNEL = "dashboard:events"
EVENT_HISTORY_KEY = "dashboard:events:history"
LLM_TRIGGER_CHANNEL = "llm:trigger"
LLM_TRIGGER_HISTORY_KEY = "llm:triggers:history"
LLM_TRIGGER_TYPES = {
    "BYZANTINE_DETECTED",
    "AGENT_EXCLUDED",
    "BLOCKCHAIN_DIVERGENCE",
    "BLOCKCHAIN_VERIFIED",
    "ROUND_START",
    "AGENT_COMPLETED",
    "NETWORK_ATTACK_DETECTED",
}


def emit_event(redis_client, event_type, agent_id, round_n, payload):
    event = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "type": event_type,
        "agent_id": agent_id,
        "round": int(round_n),
        "payload": payload,
    }
    encoded = json.dumps(event, sort_keys=True, default=str)
    redis_client.publish(EVENT_CHANNEL, encoded)
    redis_client.rpush(EVENT_HISTORY_KEY, encoded)
    redis_client.ltrim(EVENT_HISTORY_KEY, -2000, -1)
    if event_type in LLM_TRIGGER_TYPES:
        # The bounded list makes alerts durable while TinyLlama is loading.
        redis_client.rpush(LLM_TRIGGER_HISTORY_KEY, encoded)
        redis_client.ltrim(LLM_TRIGGER_HISTORY_KEY, -500, -1)
        redis_client.publish(LLM_TRIGGER_CHANNEL, encoded)
    return event
