"""Generate real-time expert SOC reports from durable Redis alerts."""

import json
import os
import pickle
import uuid

import numpy as np

from comms import (
    connect_redis,
    get_trigger_history,
    publish_dashboard_event,
    publish_report,
    subscribe_triggers,
)
from generator import LLMGenerator
from prompts import (
    SYSTEM_PROMPT,
    build_network_attack_prompt,
    build_user_prompt,
    mitre_for_class,
    mitre_for_event,
)


ADAPTER_PATH = "/shared/llm_adapter"
XAI_PATH = "/shared/xai/artifacts.pkl"
REPORTABLE_TYPES = {
    "BYZANTINE_DETECTED",
    "AGENT_EXCLUDED",
    "BLOCKCHAIN_DIVERGENCE",
    "BLOCKCHAIN_VERIFIED",
    "NETWORK_ATTACK_DETECTED",
}
PROCESSED_EVENTS_KEY = "llm:processed_events"


def load_xai_evidence(path):
    with open(path, "rb") as handle:
        artifacts = pickle.load(handle)
    feature_names = list(artifacts["feature_names"])
    importance = np.asarray(
        artifacts["feature_importance_shap"],
        dtype=np.float64,
    ).reshape(-1)
    if len(feature_names) != len(importance):
        raise ValueError(
            "NB08a SHAP importance and feature_names have different lengths"
        )
    ranking = np.argsort(-importance)[:5]
    return "; ".join(
        f"{rank + 1}. {feature_names[index]} "
        f"(mean absolute SHAP={importance[index]:.8g})"
        for rank, index in enumerate(ranking)
    )


def should_generate(event, n_rounds):
    event_type = event.get("type")
    if event_type not in REPORTABLE_TYPES:
        return False
    if event_type != "BLOCKCHAIN_VERIFIED":
        return True
    return (
        event.get("agent_id") == "gateway"
        and int(event.get("round", 0)) == n_rounds
        and event.get("payload", {}).get("status") == "CONSENSUS_OK"
    )


def event_subject(event):
    payload = event.get("payload", {})
    return (
        payload.get("detected_agent")
        or payload.get("excluded_agent")
        or payload.get("detecting_agent")
        or event.get("agent_id", "system")
    )


def deduplication_key(event):
    event_type = event["type"]
    payload = event.get("payload", {})
    if event_type == "BYZANTINE_DETECTED":
        return f"{event_type}:{payload.get('detected_agent')}"
    if event_type == "AGENT_EXCLUDED":
        return f"{event_type}:{payload.get('excluded_agent')}"
    if event_type == "BLOCKCHAIN_DIVERGENCE":
        return (
            f"{event_type}:{event.get('round')}:"
            f"{payload.get('reason', 'unknown')}"
        )
    if event_type == "NETWORK_ATTACK_DETECTED":
        return (
            f"{event_type}:{payload.get('class_name')}:"
            f"{event.get('agent_id')}:{event.get('round')}"
        )
    return "BLOCKCHAIN_VERIFIED:FINAL_COMPLIANCE"


def main():
    redis_client = connect_redis(
        os.environ["REDIS_HOST"],
        int(os.environ["REDIS_PORT"]),
    )
    # Subscribe before model loading; pub/sub messages queue while CPU setup runs.
    pubsub = subscribe_triggers(redis_client)
    publish_dashboard_event(
        redis_client,
        "LLM_REPORTER_LOADING",
        0,
        {
            "model": os.environ["LLM_MODEL_NAME"],
            "adapter_path": ADAPTER_PATH,
            "device": "cpu",
            "quantization": "dynamic_qint8",
        },
    )

    xai_evidence = load_xai_evidence(XAI_PATH)
    generator = LLMGenerator(
        os.environ["LLM_MODEL_NAME"],
        ADAPTER_PATH,
        seed=int(os.environ["SEED"]),
    )
    n_rounds = int(os.environ["N_ROUNDS"])
    max_new_tokens = int(os.environ["LLM_MAX_NEW_TOKENS"])
    temperature = float(os.environ["LLM_TEMPERATURE"])
    top_p = float(os.environ["LLM_TOP_P"])

    publish_dashboard_event(
        redis_client,
        "LLM_REPORTER_READY",
        0,
        {
            "model": os.environ["LLM_MODEL_NAME"],
            "adapter": "tinyllama_ids_adapter_v2",
            "device": "cpu",
            "quantization": "dynamic_qint8",
        },
    )
    print("LLM reporter connected to Redis and ready.")

    def process_event(event):
        if not should_generate(event, n_rounds):
            return
        event_type = event["type"]
        dedup_key = deduplication_key(event)
        if redis_client.sadd(PROCESSED_EVENTS_KEY, dedup_key) != 1:
            return

        payload = event.get("payload", {})
        subject = event_subject(event)

        if event_type == "NETWORK_ATTACK_DETECTED":
            class_name = payload.get("class_name", "UNKNOWN")
            confidence = payload.get("confidence", 0.0)
            # aucune feature ni technique par defaut (table unique config/mitre_mapping.json)
            shap_features = payload.get("shap_features") or []
            mitre = mitre_for_class(class_name)
            prompt = build_network_attack_prompt(
                class_name,
                confidence,
                subject,
                int(event.get("round", 0)),
                shap_features,
            )
        else:
            mitre = mitre_for_event(event_type)
            prompt = build_user_prompt(
                event_type,
                int(event.get("round", 0)),
                subject,
                payload,
                xai_evidence,
                *((mitre["id"], mitre["name"], mitre["tactic"], mitre["url"]) if mitre
                  else (None, None, None, None)),
            )
        print(
            f"Generating {event_type} report for {subject} "
            f"at round {event.get('round', 0)}"
        )
        try:
            report_text = generator.generate(
                SYSTEM_PROMPT,
                prompt,
                max_new_tokens=max_new_tokens,
                temperature=temperature,
                top_p=top_p,
            )
        except Exception as exc:
            redis_client.srem(PROCESSED_EVENTS_KEY, dedup_key)
            publish_dashboard_event(
                redis_client,
                "LLM_REPORT_ERROR",
                int(event.get("round", 0)),
                {
                    "event_type": event_type,
                    "subject": subject,
                    "error": str(exc),
                },
            )
            print(f"LLM generation failed: {exc}")
            return

        report_id = str(uuid.uuid4())[:8]
        publish_report(
            redis_client,
            report_id,
            event_type,
            int(event.get("round", 0)),
            subject,
            report_text,
            mitre["id"] if mitre else None,
        )
        publish_dashboard_event(
            redis_client,
            "LLM_REPORT_GENERATED",
            int(event.get("round", 0)),
            {
                "report_id": report_id,
                "event_type": event_type,
                "subject": subject,
                "characters": len(report_text),
                "mitre_id": mitre["id"] if mitre else None,
            },
        )
        print(f"Report {report_id} published ({len(report_text)} chars).")

    # Replay durable alerts first; pub/sub duplicates are ignored atomically.
    for historical_event in get_trigger_history(redis_client):
        process_event(historical_event)

    for message in pubsub.listen():
        if message.get("type") != "message":
            continue
        try:
            event = json.loads(message["data"])
        except (TypeError, json.JSONDecodeError):
            continue
        process_event(event)


if __name__ == "__main__":
    main()
