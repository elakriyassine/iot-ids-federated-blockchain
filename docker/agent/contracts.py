"""
Smart Contracts formalisés pour le système FL-Chain-MAS.

Trois contrats autonomes encapsulent la logique métier du vote,
de la confiance et de l'exclusion, avec journalisation cryptographique
de chaque exécution.

Référence : Blanchard et al. (2017), "Machine Learning with Adversaries:
Byzantine Tolerant Gradient Descent."
"""

import hashlib
import json
from datetime import datetime
from typing import Dict, List, Optional


class SmartContract:
    """Classe de base pour les Smart Contracts FL-Chain-MAS."""

    def __init__(self, contract_id: str, version: str = "1.0"):
        self.contract_id = contract_id
        self.version = version
        self.created_at = datetime.utcnow().isoformat()
        self.execution_log = []

    def _log_execution(self, action: str, params: dict, result: dict):
        entry = {
            "timestamp": datetime.utcnow().isoformat(),
            "contract": self.contract_id,
            "action": action,
            "params_hash": hashlib.sha256(
                json.dumps(params, sort_keys=True, default=str).encode()
            ).hexdigest(),
            "result": result,
        }
        self.execution_log.append(entry)
        return entry

    def get_log(self) -> List[dict]:
        return self.execution_log


class VoteContract(SmartContract):
    """
    Smart Contract pour le vote multi-agent décentralisé.

    Implémente un consensus par vote majoritaire (Byzantine Fault Tolerant)
    où chaque agent évalue ses pairs et vote de manière autonome.

    Paramètres :
        majority_threshold : nombre minimum de votes ACCEPT (défaut: 3/5)
        majority_mode : "absolue" (défaut, v1) = majority_threshold fixe ;
                        "relative" (vote v2) = floor(votants / 2) + 1, où votants = agents
                        actifs autres que le candidat ; aucune décision (ABSTAIN) si votants < 2
        direction_control : False (défaut, v1/v2). True (vote v3) : REJECT si le cosinus
                        entre la mise à jour du candidat et la médiane des mises à jour
                        des autres agents (direction_cosines) est < direction_threshold,
                        sinon vote de qualité
        direction_threshold : seuil tau du contrôle de direction (0 = mise à jour opposée)
        direction_reference : "mediane_autres" (défaut, vote v3) = cosinus de direction_cosines ;
                        "personnelle" (vote v4) = cosinus avec la propre mise à jour du votant
                        (personal_direction_cosines)
        accept_ratio : seuil relatif pour ACCEPT (score >= ratio * my_f1)
        reject_ratio : seuil relatif pour REJECT (score <= ratio * my_f1)

    Référence : Blanchard et al. (2017), "Machine Learning with Adversaries"
    """

    def __init__(
        self,
        majority_threshold: int = 3,
        accept_ratio: float = 0.5,
        reject_ratio: float = 0.3,
        majority_mode: str = "absolue",
        direction_control: bool = False,
        direction_threshold: float = 0.0,
        direction_reference: str = "mediane_autres",
    ):
        super().__init__("VOTE_CONTRACT_v1")
        if majority_mode not in ("absolue", "relative"):
            raise ValueError(f"majority_mode inconnu : {majority_mode}")
        self.majority_threshold = majority_threshold
        self.accept_ratio = accept_ratio
        self.reject_ratio = reject_ratio
        self.majority_mode = majority_mode
        self.direction_control = bool(direction_control)
        self.direction_threshold = float(direction_threshold)
        if direction_reference not in ("mediane_autres", "personnelle"):
            raise ValueError(f"direction_reference inconnue : {direction_reference}")
        self.direction_reference = direction_reference

    def required_majority(self, n_voters: int) -> Optional[int]:
        """Votes requis pour décider un candidat qui a n_voters votants éligibles ;
        None = pas de décision possible (mode relatif, moins de 2 votants)."""
        if self.majority_mode == "absolue":
            return self.majority_threshold
        if n_voters < 2:
            return None
        return n_voters // 2 + 1

    def cast_votes(
        self,
        evaluation_scores: Dict[str, float],
        my_local_f1: float,
        direction_scores: Optional[Dict[str, float]] = None,
    ) -> Dict[str, str]:
        """
        Agent individuel vote pour chaque pair.

        Args:
            evaluation_scores: {agent_id: f1_score} scores d'évaluation croisée
            my_local_f1: F1 local de l'agent votant
            direction_scores: {agent_id: cosinus} (direction_control seulement)

        Returns:
            {agent_id: 'ACCEPT' | 'REJECT' | 'ABSTAIN'}
        """
        votes = {}
        thresh_accept = self.accept_ratio * my_local_f1
        thresh_reject = self.reject_ratio * my_local_f1

        for neighbor_id in sorted(evaluation_scores):
            score = evaluation_scores[neighbor_id]
            if score >= thresh_accept:
                votes[neighbor_id] = "ACCEPT"
            elif score <= thresh_reject:
                votes[neighbor_id] = "REJECT"
            else:
                votes[neighbor_id] = "ABSTAIN"
            # v3 : REJECT si qualité REJECT ou cos < tau ; ACCEPT si qualité ACCEPT et cos >= tau
            if (
                self.direction_control
                and direction_scores[neighbor_id] < self.direction_threshold
            ):
                votes[neighbor_id] = "REJECT"

        params = {
            "n_neighbors": len(evaluation_scores),
            "my_f1": my_local_f1,
            "thresh_accept": thresh_accept,
            "thresh_reject": thresh_reject,
        }
        if self.direction_control:
            params["direction_threshold"] = self.direction_threshold
        self._log_execution("cast_votes", params, {"votes": votes})

        return votes

    def compute_consensus(
        self,
        all_votes: Dict[str, Dict[str, str]],
        active_agents: List[str],
    ) -> Dict[str, str]:
        """
        Calcul DÉTERMINISTE du consensus (même résultat sur tous les agents).

        Args:
            all_votes: {voter_id: {candidate_id: decision}}
            active_agents: liste des agents actifs

        Returns:
            {candidate_id: 'ACCEPTED' | 'REJECTED' | 'ABSTAIN'}
        """
        consensus = {}
        details = {}

        for candidate in active_agents:
            majority = self.required_majority(
                sum(1 for voter in active_agents if voter != candidate)
            )
            accept_count = 0
            reject_count = 0
            for voter in active_agents:
                if voter == candidate:
                    continue
                decision = all_votes.get(voter, {}).get(candidate, "ABSTAIN")
                if decision == "ACCEPT":
                    accept_count += 1
                elif decision == "REJECT":
                    reject_count += 1

            if majority is not None and accept_count >= majority:
                consensus[candidate] = "ACCEPTED"
            elif majority is not None and reject_count >= majority:
                consensus[candidate] = "REJECTED"
            else:
                consensus[candidate] = "ABSTAIN"

            details[candidate] = {
                "accept": accept_count,
                "reject": reject_count,
                "decision": consensus[candidate],
            }
            if self.majority_mode == "relative":
                details[candidate]["majority"] = majority

        params = {"n_agents": len(active_agents), "majority": self.majority_threshold}
        if self.majority_mode == "relative":
            params = {"n_agents": len(active_agents), "majority_mode": "relative"}
        self._log_execution(
            "compute_consensus",
            params,
            {"consensus": consensus, "details": details},
        )

        return consensus

    def to_dict(self) -> dict:
        return {
            "contract_id": self.contract_id,
            "version": self.version,
            "majority_threshold": self.majority_threshold,
            "accept_ratio": self.accept_ratio,
            "reject_ratio": self.reject_ratio,
            "executions": len(self.execution_log),
            **({"majority_mode": "relative"} if self.majority_mode == "relative" else {}),
            **(
                {"direction_threshold": self.direction_threshold}
                if self.direction_control
                else {}
            ),
            **(
                {"direction_reference": "personnelle"}
                if self.direction_control and self.direction_reference == "personnelle"
                else {}
            ),
        }


def _deltas(global_state, local_states):
    """Noms triés et mises à jour delta_i = w_i - g (tenseurs flottants aplatis, float64)."""
    import torch

    noms = sorted(local_states)
    cles = [k for k, v in global_state.items() if v.is_floating_point()]
    deltas = torch.stack([
        torch.cat([
            (local_states[n][k].double() - global_state[k].double()).reshape(-1)
            for k in cles
        ])
        for n in noms
    ])
    return noms, deltas


def _cosinus(a, b):
    denominateur = float(a.norm()) * float(b.norm())
    return float(a @ b) / denominateur if denominateur > 0 else 0.0


def direction_cosines(global_state, local_states):
    """Contrôle de direction (vote v3), identique chez tous les votants.

    delta_i = w_i - g sur les tenseurs flottants du state_dict (aplatis) ;
    r_i = médiane coordonnée par coordonnée des delta des AUTRES agents actifs
    (le candidat n'influence pas sa propre référence ; torch.median : médiane
    basse si leur nombre est pair) ;
    c_i = cos(delta_i, r_i), calculé en float64 ; 0 si une norme est nulle ou
    s'il n'y a aucun autre agent.
    """
    import torch

    if not local_states:
        return {}
    noms, deltas = _deltas(global_state, local_states)
    cosinus = {}
    for i, (nom, delta) in enumerate(zip(noms, deltas)):
        autres = torch.cat([deltas[:i], deltas[i + 1:]])
        if len(autres) == 0:
            cosinus[nom] = 0.0
            continue
        cosinus[nom] = _cosinus(delta, autres.median(dim=0).values)
    return cosinus


def personal_direction_cosines(global_state, local_states):
    """Contrôle de direction à référence personnelle (vote v4).

    c[j][i] = cos(delta_i, delta_j) : le votant j compare la mise à jour du
    candidat i à sa propre mise à jour (delta = w - g, tenseurs flottants
    aplatis, float64 ; 0 si une norme est nulle). Matrice symétrique.
    """
    if not local_states:
        return {}
    noms, deltas = _deltas(global_state, local_states)
    return {
        votant: {
            candidat: _cosinus(deltas[i], deltas[j])
            for i, candidat in enumerate(noms)
            if i != j
        }
        for j, votant in enumerate(noms)
    }


class TrustContract(SmartContract):
    """
    Smart Contract pour le scoring PoS-IDS (Proof-of-Stake for IDS).

    Chaque agent accumule un trust score basé sur l'historique des votes.
    Les agents avec un trust inférieur au seuil sont automatiquement exclus.

    Paramètres :
        reward : incrément pour les agents ACCEPTED (+0.05)
        penalty : décrément pour les agents REJECTED (-0.15)
        threshold : seuil d'exclusion automatique (0.2)

    Référence : Adapté de Proof-of-Stake (Ethereum 2.0)
    pour le contexte FL-IDS-IoT.
    """

    def __init__(
        self,
        reward: float = 0.05,
        penalty: float = 0.15,
        threshold: float = 0.2,
    ):
        super().__init__("TRUST_CONTRACT_v1")
        self.reward = reward
        self.penalty = penalty
        self.threshold = threshold

    def update_scores(
        self,
        trust_scores: Dict[str, float],
        consensus: Dict[str, str],
    ) -> Dict[str, float]:
        """Met à jour les trust scores selon le consensus."""
        new_scores = dict(trust_scores)
        changes = {}

        for agent_id, decision in consensus.items():
            old = new_scores.get(agent_id, 1.0)
            if decision == "ACCEPTED":
                new_scores[agent_id] = min(1.0, old + self.reward)
            elif decision == "REJECTED":
                new_scores[agent_id] = max(0.0, old - self.penalty)
            changes[agent_id] = {
                "old": old,
                "new": new_scores[agent_id],
                "delta": new_scores[agent_id] - old,
            }

        self._log_execution(
            "update_scores", {"n_agents": len(consensus)}, {"changes": changes}
        )

        return new_scores

    def check_exclusion(self, trust_scores: Dict[str, float]) -> List[str]:
        """Retourne la liste des agents à exclure (trust < threshold)."""
        excluded = sorted(
            aid for aid, t in trust_scores.items() if t < self.threshold
        )

        if excluded:
            self._log_execution(
                "check_exclusion",
                {"threshold": self.threshold},
                {
                    "excluded": excluded,
                    "scores": {a: trust_scores[a] for a in excluded},
                },
            )

        return excluded

    def to_dict(self) -> dict:
        return {
            "contract_id": self.contract_id,
            "version": self.version,
            "reward": self.reward,
            "penalty": self.penalty,
            "threshold": self.threshold,
            "executions": len(self.execution_log),
        }


class ExclusionContract(SmartContract):
    """
    Smart Contract pour l'exclusion automatique des agents byzantins.

    Enregistre formellement l'exclusion d'un agent avec :
    - Raison (trust score, historique des votes)
    - Preuve cryptographique (hash des votes)
    - Irréversibilité (une fois exclu, ne peut pas revenir)
    """

    def __init__(self):
        super().__init__("EXCLUSION_CONTRACT_v1")
        self.exclusion_registry = {}

    def execute_exclusion(
        self,
        agent_id: str,
        trust_score: float,
        round_n: int,
        vote_history: List[str],
    ) -> dict:
        """Exécute formellement l'exclusion d'un agent."""
        proof = hashlib.sha256(
            json.dumps(
                {
                    "agent": agent_id,
                    "trust": trust_score,
                    "round": round_n,
                    "votes": vote_history,
                },
                sort_keys=True,
            ).encode()
        ).hexdigest()

        record = {
            "action": "EXCLUDE",
            "agent_id": agent_id,
            "trust_score": trust_score,
            "round": round_n,
            "reason": f"Trust {trust_score:.3f} < threshold {self.threshold:.1f}",
            "proof_hash": proof,
            "irreversible": True,
            "timestamp": datetime.utcnow().isoformat(),
        }

        self.exclusion_registry[agent_id] = record
        self._log_execution(
            "execute_exclusion", {"agent": agent_id, "round": round_n}, record
        )

        return record

    @property
    def threshold(self):
        """Threshold is shared from TrustContract; use default 0.2."""
        return 0.2

    def is_excluded(self, agent_id: str) -> bool:
        return agent_id in self.exclusion_registry

    def get_exclusion_record(self, agent_id: str) -> Optional[dict]:
        return self.exclusion_registry.get(agent_id)

    def to_dict(self) -> dict:
        return {
            "contract_id": self.contract_id,
            "version": self.version,
            "exclusions": self.exclusion_registry,
        }
