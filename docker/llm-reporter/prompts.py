"""Expert SOC prompts aligned with the NB08b v2 fine-tuning format."""

import json
import os


SYSTEM_PROMPT = (
    "You are a senior SOC analyst specialized in IoT intrusion detection. "
    "Write for an expert audience. Follow the NIST SP 800-61 Rev.2 incident "
    "response structure. Reference the supplied MITRE ATT&CK technique, and "
    "use only the supplied event measurements and SHAP evidence. Never "
    "invent confidence scores, experimental metrics, hosts, or indicators. "
    "Clearly label unavailable evidence. The response must be structured, "
    "technical, concise, and actionable."
)


def _event_context(event_type, round_n, agent_id, payload):
    if event_type == "BYZANTINE_DETECTED":
        subject = payload.get("detected_agent", agent_id)
        return (
            f"During federated learning round {round_n}, peer "
            f"cross-evaluation and decentralized voting classified agent "
            f"'{subject}' as REJECTED. The declared attack mode is "
            f"{payload.get('attack_type', 'unavailable')}. Reject votes: "
            f"{payload.get('reject_votes', 'unavailable')} of "
            f"{payload.get('eligible_peer_votes', 'unavailable')} eligible "
            f"peer votes. Trust before this round's update: "
            f"{payload.get('trust_score_before_update', 'unavailable')}."
        )
    if event_type == "AGENT_EXCLUDED":
        subject = payload.get("excluded_agent", agent_id)
        return (
            f"During federated learning round {round_n}, agent '{subject}' "
            f"was automatically excluded after the independently reproduced "
            f"trust update. Observed trust score: "
            f"{payload.get('trust_score', 'unavailable')}; configured "
            f"threshold: {payload.get('trust_threshold', 'unavailable')}."
        )
    if event_type == "BLOCKCHAIN_DIVERGENCE":
        return (
            f"During round {round_n}, the five application-blockchain "
            f"replicas did not agree on an integrity value. Reported reason: "
            f"{payload.get('reason', 'unavailable')}."
        )
    if event_type == "BLOCKCHAIN_VERIFIED":
        return (
            f"At the end of round {round_n}, the gateway replica reported "
            f"application-chain status "
            f"{payload.get('status', 'unavailable')}. This is a compliance "
            f"verification report, not evidence that an attack occurred."
        )
    return f"System event {event_type} observed during round {round_n}."


def build_user_prompt(
    event_type,
    round_n,
    agent_id,
    payload,
    xai_evidence,
    mitre_id,
    mitre_name,
    mitre_tactic,
    mitre_url,
):
    context = _event_context(event_type, round_n, agent_id, payload)
    payload_json = json.dumps(payload, sort_keys=True, default=str)
    if mitre_id:
        mitre_block = (f"MITRE ATT&CK technique (context, not attribution): {mitre_id} - {mitre_name}\n"
                       f"MITRE tactic: {mitre_tactic}\nMITRE reference: {mitre_url}")
    else:
        mitre_block = "MITRE ATT&CK technique: not associated (no reliable mapping in the project table)"
    return f"""Generate an expert SOC report for this observed event.

Event type: {event_type}
Round: {round_n}
Agent or replica: {agent_id}
Context: {context}
Observed event payload: {payload_json}

{mitre_block}

XAI evidence from the existing NB08a artifact:
{xai_evidence}

Detection model: FL-IDS-IoT (MSCNN + BiLSTM + Attention)

Use these NIST SP 800-61 Rev.2 sections:
1. Preparation
2. Detection & Analysis
3. Containment, Eradication & Recovery
4. Post-Incident Activity

Separate observed facts from analyst interpretation. Cite the MITRE technique
only if one is supplied, preserve numeric values exactly as supplied, and do
not infer a model confidence value.
"""


# table MITRE unique de la v2, config/mitre_mapping.json, montee en lecture seule dans le conteneur
# (docker-compose.yml). Plus aucune table ici. Une classe sans correspondance fiable et les evenements du systeme
# FL (BYZANTINE_DETECTED, AGENT_EXCLUDED, BLOCKCHAIN_*) n'ont pas de technique : « not associated ».
MITRE_MAPPING = os.environ.get("MITRE_MAPPING", "/config/mitre_mapping.json")


def _table():
    with open(MITRE_MAPPING, encoding="utf-8") as handle:
        return json.load(handle)


def mitre_for_class(class_name):
    """{'id', 'name', 'tactic', 'url'} from the single table, or None (not associated / unknown class)."""
    classes = _table()["classes"]

    def norm(name):
        return str(name).upper().replace("_", "").replace("-", "")

    entry = classes.get(class_name) or next(
        (e for c, e in classes.items() if norm(c) == norm(class_name)), None)
    if entry is None or entry["technique_id"] is None:
        return None
    return {"id": entry["technique_id"], "name": entry["technique_nom"],
            "tactic": ", ".join(entry["tactiques"]), "url": entry["url"]}


def mitre_for_event(event_type):
    """FL system events are not CICIoT2023 classes: no technique in the project table."""
    return None


def build_network_attack_prompt(class_name, confidence,
                                agent_id, round_n,
                                shap_features):
    mitre = mitre_for_class(class_name)
    features_str = ', '.join(shap_features) if shap_features else 'not available'
    if mitre:
        mitre_block = (f"MITRE ATT&CK Technique (context, not attribution): {mitre['id']} - {mitre['name']}\n"
                       f"MITRE Tactic: {mitre['tactic']}\nReference: {mitre['url']}")
    else:
        mitre_block = "MITRE ATT&CK Technique: not associated (no reliable mapping in the project table)"

    return f"""Generate a SOC incident report for the following network intrusion detected by the FL-IDS-IoT system.

Classification: {class_name}
{mitre_block}

Detection Model: FL-IDS-IoT (MSCNN+BiLSTM+Attention)
Model Confidence: {confidence:.1%}
Detecting Agent: {agent_id}
FL Round: {round_n}

Top Decisive Features (SHAP):
  {features_str}

Provide a structured incident report following NIST SP 800-61 Rev.2:
1. Preparation
2. Detection & Analysis
3. Containment, Eradication & Recovery
4. Post-Incident Activity

Cite the MITRE technique only if one is supplied. Include the SHAP feature evidence. Be specific and actionable."""
