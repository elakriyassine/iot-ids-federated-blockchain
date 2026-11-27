"""Implementation unique des defenses (NB07 v2).

FedAvg, Krum, mediane coordonnee par coordonnee, moyenne tronquee, vote + confiance, vote + confiance + mediane,
vote v2 (vote + confiance avec majorite relative au nombre de votants, seule difference avec Vote_Confiance),
vote v3 (vote v2 + controle de direction des mises a jour, seule difference avec Vote_Confiance_v2),
vote v4 (vote v3 avec reference personnelle : chaque votant compare la mise a jour du candidat a la sienne).

Vote + confiance reutilise le CODE MEME des agents Docker, sans copie :
  - VoteContract et TrustContract sont importes depuis docker/agent/contracts.py ;
  - weighted_aggregate (poids = confiance x nombre de votes ACCEPT) est extrait du source de
    docker/aggregator/aggregator.py (ce module importe Redis : seule la fonction est compilee).
Le deroulement d'un round suit agent.py / aggregator.py : consensus, mise a jour de la confiance,
exclusion (irreversible), puis agregation des agents ACCEPTED avec la confiance mise a jour.
"""
import ast
import copy
import importlib.util
from pathlib import Path

import torch

from . import attaques

ROOT = Path(__file__).resolve().parent.parent
CONTRATS_PATH = ROOT / "docker" / "agent" / "contracts.py"
AGREGATEUR_PATH = ROOT / "docker" / "aggregator" / "aggregator.py"
PROTOCOLE = attaques.CONFIG["protocole_agents"]

DEFENSES = ("FedAvg", "Krum", "Mediane", "TrimmedMean", "Vote_Confiance", "Vote_Confiance_Mediane",
            "Vote_Confiance_v2", "Vote_Confiance_v3", "Vote_Confiance_v4")
DEFENSES_VOTE = ("Vote_Confiance", "Vote_Confiance_Mediane", "Vote_Confiance_v2", "Vote_Confiance_v3",
                 "Vote_Confiance_v4")
DEFENSES_V1 = DEFENSES[:6]   # matrice de NB07 v2 avant le vote v2 (306 configurations)


def mode_majorite(defense):
    """Vote v2, v3 et v4 : majorite relative ; autres defenses de vote : cle mode_majorite de la config (absolue)."""
    if defense in ("Vote_Confiance_v2", "Vote_Confiance_v3", "Vote_Confiance_v4"):
        return "relative"
    return PROTOCOLE.get("mode_majorite", "absolue")


def controle_direction(defense):
    """Vote v3 et v4 : controle de direction actif ; autres defenses de vote : cle controle_direction (false)."""
    if defense in ("Vote_Confiance_v3", "Vote_Confiance_v4"):
        return True
    return bool(PROTOCOLE.get("controle_direction", False))


def reference_direction(defense):
    """Vote v4 : reference personnelle ; autres defenses : cle reference_direction (mediane_autres)."""
    return "personnelle" if defense == "Vote_Confiance_v4" else PROTOCOLE.get("reference_direction", "mediane_autres")


def _charger_contrats():
    spec = importlib.util.spec_from_file_location("docker_agent_contracts", CONTRATS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _charger_weighted_aggregate():
    source = AGREGATEUR_PATH.read_text(encoding="utf-8")
    arbre = ast.parse(source)
    noeud = next(n for n in arbre.body if isinstance(n, ast.FunctionDef) and n.name == "weighted_aggregate")
    module = ast.Module(body=[noeud], type_ignores=[])
    espace = {"torch": torch}
    exec(compile(module, str(AGREGATEUR_PATH), "exec"), espace)
    return espace["weighted_aggregate"], ast.get_source_segment(source, noeud)


contrats = _charger_contrats()
weighted_aggregate, WEIGHTED_AGGREGATE_SOURCE = _charger_weighted_aggregate()


def f_suppose(n_attaquants):
    return max(1, int(n_attaquants))


# ------------------------------------------------------------------------------------------- agregations
def _flottants(etat):
    return [k for k, v in etat.items() if v.is_floating_point()]


def fedavg(etats, tailles):
    """Moyenne ponderee par la taille des donnees locales (NB05)."""
    total = float(sum(tailles))
    poids = [t / total for t in tailles]
    resultat = {}
    for cle, ref in etats[0].items():
        if ref.is_floating_point():
            valeur = torch.zeros_like(ref)
            for p, etat in zip(poids, etats):
                valeur.add_(etat[cle].to(valeur.dtype), alpha=p)
            resultat[cle] = valeur
        else:
            resultat[cle] = ref.clone()
    return resultat, {}


def _aplatir(etat):
    return torch.cat([etat[k].float().reshape(-1) for k in _flottants(etat)])


def krum(etats, f):
    """Krum : modele dont la somme des n - f - 2 plus petites distances au carre est minimale."""
    n = len(etats)
    valide = n > 2 * f + 2
    k = max(1, n - f - 2)
    vecteurs = torch.stack([_aplatir(e) for e in etats])
    distances = torch.cdist(vecteurs, vecteurs) ** 2
    scores = []
    for i in range(n):
        autres = torch.cat([distances[i, :i], distances[i, i + 1:]])
        scores.append(float(torch.sort(autres).values[:k].sum()))
    choisi = int(min(range(n), key=lambda i: (scores[i], i)))
    return copy.deepcopy(etats[choisi]), {
        "krum_choisi": choisi, "krum_valide": valide, "krum_k": k,
        "avertissement": None if valide else f"Krum hors garantie : n = {n} <= 2f + 2 = {2 * f + 2}",
    }


def mediane(etats):
    resultat = {}
    for cle, ref in etats[0].items():
        if ref.is_floating_point():
            resultat[cle] = torch.stack([e[cle] for e in etats]).median(dim=0).values
        else:
            resultat[cle] = ref.clone()
    return resultat, {}


def moyenne_tronquee(etats, beta):
    n = len(etats)
    if n - 2 * beta < 1:
        raise ValueError(f"moyenne tronquee impossible : n = {n}, beta = {beta}")
    resultat = {}
    for cle, ref in etats[0].items():
        if ref.is_floating_point():
            tri = torch.sort(torch.stack([e[cle] for e in etats]), dim=0).values
            resultat[cle] = tri[beta:n - beta].mean(dim=0)
        else:
            resultat[cle] = ref.clone()
    return resultat, {"tm_beta": beta,
                      "avertissement": "moyenne tronquee = mediane (n - 2 beta = 1)" if n - 2 * beta == 1 else None}


def agreger_robuste(defense, etats, tailles, f):
    """Defenses sans vote. etats et tailles dans l'ordre des agents actifs."""
    if defense == "FedAvg":
        return fedavg(etats, tailles)
    if defense == "Krum":
        return krum(etats, f)
    if defense == "Mediane":
        return mediane(etats)
    if defense == "TrimmedMean":
        return moyenne_tronquee(etats, f)
    raise ValueError(f"defense inconnue : {defense}")


# ------------------------------------------------------------------------------------- vote + confiance
class VoteConfiance:
    """Etat du protocole des agents (confiance, exclusions) et execution d'un round, comme dans Docker."""

    def __init__(self, agents, protocole=None, mode_majorite=None, controle_direction=None,
                 reference_direction=None):
        p = dict(PROTOCOLE if protocole is None else protocole)
        self.agents = list(agents)
        self.controle_direction = (bool(p.get("controle_direction", False)) if controle_direction is None
                                   else bool(controle_direction))
        self.vote = contrats.VoteContract(majority_threshold=int(p["majorite"]),
                                          accept_ratio=float(p["accept_ratio"]),
                                          reject_ratio=float(p["reject_ratio"]),
                                          majority_mode=mode_majorite or p.get("mode_majorite", "absolue"),
                                          direction_control=self.controle_direction,
                                          direction_threshold=float(p.get("seuil_direction", 0.0)),
                                          direction_reference=(reference_direction
                                                               or p.get("reference_direction", "mediane_autres")))
        self.confiance_contrat = contrats.TrustContract(reward=float(p["recompense"]),
                                                        penalty=float(p["penalite"]),
                                                        threshold=float(p["seuil_exclusion"]))
        self.confiance = {a: 1.0 for a in self.agents}
        self.exclus = set()

    def actifs(self):
        return [a for a in self.agents if a not in self.exclus]

    def etat(self):
        return {"confiance": dict(self.confiance), "exclus": sorted(self.exclus)}

    def restaurer(self, etat):
        self.confiance = dict(etat["confiance"])
        self.exclus = set(etat["exclus"])

    def round(self, scores, f1_propres, votes_forces=None, directions=None):
        """scores[votant][candidat] = F1 du modele du candidat sur la VAL locale du votant ;
        f1_propres[votant] = F1 du modele ENVOYE par le votant sur sa VAL locale (agent.py, evaluate_fn) ;
        votes_forces[votant] = votes imposes (collusion), sinon vote du contrat ;
        directions[candidat] = cosinus de contracts.direction_cosines (controle de direction, reference
        mediane_autres) ; directions[votant][candidat] = contracts.personal_direction_cosines (reference
        personnelle)."""
        actifs = self.actifs()
        if self.controle_direction and directions is None:
            raise ValueError("controle de direction actif : directions requises")
        votes, rejets_direction = {}, {}
        for votant in actifs:
            if votes_forces and votant in votes_forces:
                votes[votant] = dict(votes_forces[votant])
            elif self.controle_direction:
                vue = directions[votant] if self.vote.direction_reference == "personnelle" else directions
                cos_votant = {c: vue[c] for c in actifs if c != votant}
                votes[votant] = self.vote.cast_votes(
                    {c: scores[votant][c] for c in actifs if c != votant}, f1_propres[votant], cos_votant)
                rejets_direction[votant] = [c for c in actifs if c != votant
                                            and cos_votant[c] < self.vote.direction_threshold]
            else:
                votes[votant] = self.vote.cast_votes(
                    {c: scores[votant][c] for c in actifs if c != votant}, f1_propres[votant])
        decision = self.decider(votes)
        if self.controle_direction:
            decision.update({"cos_direction": ({v: dict(directions[v]) for v in actifs}
                                               if self.vote.direction_reference == "personnelle"
                                               else {c: directions[c] for c in actifs}),
                             "rejets_direction": rejets_direction,
                             "votants_forces": sorted(votes_forces or {})})
        return decision

    def decider(self, votes):
        """Consensus, confiance et exclusion a partir des votes de tous les actifs (votes[votant][candidat]).
        Appele par round() en simulation et par chaque agent Docker avec les votes signes recus."""
        actifs = self.actifs()
        consensus = self.vote.compute_consensus(votes, actifs)
        # votants eligibles d'un candidat = actifs autres que lui ; trop peu -> aucune decision (mode relatif)
        insuffisants = actifs if self.vote.required_majority(len(actifs) - 1) is None else []
        acceptes = [a for a in actifs if consensus[a] == "ACCEPTED"]
        rejetes = [a for a in actifs if consensus[a] == "REJECTED"]
        nb_accept = {c: sum(votes.get(v, {}).get(c) == "ACCEPT" for v in actifs if v != c) for c in actifs}
        self.confiance = self.confiance_contrat.update_scores(self.confiance, consensus)
        sous_seuil = set(self.confiance_contrat.check_exclusion(self.confiance))
        nouveaux = sorted(sous_seuil - self.exclus)
        self.exclus.update(sous_seuil)
        return {"actifs": actifs, "votes": votes, "consensus": consensus, "acceptes": acceptes,
                "rejetes": rejetes, "nb_accept": nb_accept, "confiance": dict(self.confiance),
                "nouveaux_exclus": nouveaux, "votants_insuffisants": list(insuffisants)}


def agreger_vote(defense, decision, etats_par_agent, global_state):
    """Agregation apres le vote : Docker (weighted_aggregate) ou mediane des ACCEPTED.
    Aucun ACCEPTED : le modele global precedent est conserve (aggregator.py, NO_ACCEPTED_UPDATE)."""
    acceptes = decision["acceptes"]
    if not acceptes:
        return copy.deepcopy(global_state), {"aucun_accepte": True}
    if defense in ("Vote_Confiance", "Vote_Confiance_v2", "Vote_Confiance_v3", "Vote_Confiance_v4"):
        maj = {a: {"state_dict": etats_par_agent[a]} for a in acceptes}
        etat, poids = weighted_aggregate(acceptes, maj, decision["confiance"], decision["nb_accept"])
        return etat, {"poids": poids}
    if defense == "Vote_Confiance_Mediane":
        etat, _ = mediane([etats_par_agent[a] for a in acceptes])
        return etat, {}
    raise ValueError(f"defense de vote inconnue : {defense}")
