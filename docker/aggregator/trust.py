"""Mécanisme de réputation PoS-IDS."""


def update_trust_scores(trust_scores, consensus, reward, penalty):
    updated = dict(trust_scores)
    for agent_id, decision in consensus.items():
        if decision == "ACCEPTED":
            updated[agent_id] = min(
                1.0, updated.get(agent_id, 1.0) + reward
            )
        elif decision == "REJECTED":
            updated[agent_id] = max(
                0.0, updated.get(agent_id, 1.0) - penalty
            )
    return updated


def check_exclusion(trust_scores, threshold):
    return sorted(
        agent_id
        for agent_id, score in trust_scores.items()
        if score < threshold
    )
