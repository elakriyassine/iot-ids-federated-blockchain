"""Runtime multi-agents de la v2 : 5 agents + agregateur, Redis protege, poids safetensors signes, Besu.

Le protocole d'un round est celui de src_fl/simulation.py (Vote_Confiance_v2) : memes fonctions d'entrainement,
d'attaque, d'evaluation croisee, de vote (docker/agent/contracts.py), de decision (src_fl/defenses.VoteConfiance)
et d'agregation (weighted_aggregate de docker/aggregator/aggregator.py).
"""
