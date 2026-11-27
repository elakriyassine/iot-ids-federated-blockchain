"""Vote et consensus : redirection vers contracts.py (source unique).

La majorite fixe historique (argument `majority`) est supprimee : compute_consensus applique la majorite
relative de la v2 (VoteContract(majority_mode="relative") : floor(votants / 2) + 1, aucune decision si moins
de 2 votants), comme src_fl/defenses.py (Vote_Confiance_v2). L'argument `majority` reste accepte pour les appels
existants et n'a plus d'effet.
"""
from contracts import VoteContract


def cast_votes(evaluation_scores, my_local_f1, accept_ratio, reject_ratio):
    contrat = VoteContract(accept_ratio=accept_ratio, reject_ratio=reject_ratio)
    return contrat.cast_votes(evaluation_scores, my_local_f1)


def compute_consensus(all_votes, active_agents, majority=None):
    """Meme resultat chez tous les agents a partir des memes votes (majorite relative)."""
    return VoteContract(majority_mode="relative").compute_consensus(all_votes, active_agents)
