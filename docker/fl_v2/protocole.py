"""Logique d'un round, identique a src_fl/simulation.py (Vote_Confiance_v2), partagee par les agents et l'agregateur.

Toutes les fonctions sont deterministes et parcourent les agents dans l'ordre canonique de la simulation
(identites.ordre_canonique), quel que soit l'ordre d'arrivee des messages.
"""
import copy
import hashlib
import json
import os
from pathlib import Path

import numpy as np
import torch
from safetensors.numpy import load_file as charger_npz

from src_fl import attaques, defenses, simulation
from src_fl.modele import MSCNN_BiLSTM_Attention

from .identites import INDEX, NOMS, ordre_canonique
from .securite import deserialiser, hash_modele, json_canonique

DEFENSE = "Vote_Confiance_v2"
CODES_VOTE = {"ACCEPT": 1, "REJECT": 2, "ABSTAIN": 3}              # enum VoteDecision du contrat
CODES_DECISION = {"ACCEPTED": 1, "REJECTED": 2, "ABSTAIN": 3}


class AgregationRefusee(RuntimeError):
    """Le modele global publie ne correspond pas au recalcul local (acceptes, poids ou hash)."""


# ------------------------------------------------------------------------------------------- configuration
def charger_scenario(chemin):
    """Scenario extrait du JSON de simulation par v2_prepare_data.py (attaquants lus, jamais ecrits a la main)."""
    sc = json.loads(Path(chemin).read_text(encoding="utf-8"))
    assert sc["defense"] == DEFENSE, sc["defense"]
    sc["scenario_obj"] = simulation.Scenario(sc["n_attaquants"], sc["attaque"], sc["debut"])
    sc["p"] = simulation.Params(**sc["params"])
    return sc


def regler_torch(n_threads):
    torch.set_num_threads(int(n_threads))
    torch.set_num_interop_threads(1)


def description_parallele():
    """Mode de demonstration, preuve : bibliotheque OpenMP chargee dans le processus et reglage d'attente des threads."""
    try:
        cartes = Path("/proc/self/maps").read_text(encoding="utf-8", errors="replace")
    except OSError:
        cartes = ""
    bibliotheques = sorted({Path(l.split()[-1]).name for l in cartes.splitlines()
                            if l.split()[-1:] and any(x in Path(l.split()[-1]).name for x in ("libgomp", "libiomp", "libomp"))})
    reglages = " ".join(f"{k}={os.environ.get(k)}" for k in ("OMP_WAIT_POLICY", "GOMP_SPINCOUNT", "KMP_BLOCKTIME"))
    return f"parallele | OpenMP {bibliotheques} | {reglages} | {torch.get_num_threads()} threads"


def charger_donnees_agent(dossier, nom):
    d = charger_npz(str(Path(dossier) / "agents" / f"{nom}.safetensors"))
    return {k: d[k] for k in ("X_train", "y_train", "X_val", "y_val", "idx_train", "idx_val")}


def empreinte_indices(idx_train, idx_val):
    return hashlib.sha256(np.ascontiguousarray(idx_train, dtype=np.int64).tobytes()
                          + b"|" + np.ascontiguousarray(idx_val, dtype=np.int64).tobytes()).hexdigest()


def charger_modele_initial(dossier):
    with open(Path(dossier) / "modele_initial.safetensors", "rb") as h:
        return deserialiser(h.read())


def nouveau_modele():
    return MSCNN_BiLSTM_Attention(39, 34)


def nouvelle_confiance():
    """Etat vote + confiance de la v2 (majorite relative, sans controle de direction) : src_fl.defenses."""
    vc = defenses.VoteConfiance(list(NOMS), mode_majorite=defenses.mode_majorite(DEFENSE),
                                controle_direction=defenses.controle_direction(DEFENSE))
    assert vc.vote.majority_mode == "relative" and not vc.controle_direction
    return vc


# --------------------------------------------------------------------------------------------- un round
def malveillants(sc, actifs, r):
    return [a for a in ordre_canonique(actifs)
            if a in sc["attaquants"] and attaques.attaque_active(sc["attaque"], r, sc["debut"])]


def ordre_module(etat, modele):
    """state_dict dans l'ordre du module (celui de src_fl/simulation.py), valeurs inchangees : un blob safetensors
    est relu dans un autre ordre de cles, et le bruit gaussien est tire tenseur par tenseur dans l'ordre des cles
    (correction pour les runs futurs, docker/PROTOCOLE_FIX3.md). Copie : jamais liee aux poids du modele."""
    modele.load_state_dict(etat, strict=True)
    return {k: v.detach().clone() for k, v in modele.state_dict().items()}


def mise_a_jour_locale(nom, r, sc, global_state, donnees, modele, poids_classes):
    """Modele envoye par l'agent au round r : entrainement local de NB05 puis attaque eventuelle (simulation.py)."""
    global_state = ordre_module(global_state, modele)
    i, graine, attaque = INDEX[nom], int(sc["graine"]), sc["attaque"]
    mal = nom in malveillants(sc, [nom], r)
    if mal and attaque == "bruit_gaussien":
        gen = torch.Generator().manual_seed(graine * 1_000_003 + 97 * r + i)
        return attaques.bruit_gaussien(global_state, generator=gen)
    if mal and attaque == "alie":
        raise NotImplementedError("ALIE (variante omnisciente) n'est pas executee dans Docker")
    y = donnees["y_train"]
    if mal and attaque == "inversion_etiquettes":
        y = attaques.inverser_etiquettes(y, 34)
    w = simulation.entrainer_local(modele, global_state, donnees["X_train"], y, poids_classes,
                                   graine + 10_000 * r + i, sc["p"])
    if mal and attaque in ("sign_flip", "on_off", "collusion"):
        w = attaques.sign_flip(global_state, w)
    return w


def evaluation_croisee(nom, etats, donnees, modele, batch):
    """F1 (definition de docker/agent/evaluator.py) de chaque modele recu sur la VAL locale de l'agent."""
    scores, propre = {}, None
    for c in ordre_canonique(etats):
        f1 = simulation.f1_vote(modele, etats[c], donnees["X_val"], donnees["y_val"], batch)
        if c == nom:
            propre = f1
        else:
            scores[c] = f1
    return scores, propre


def voter(vc, nom, sc, actifs, r, scores, propre):
    """Votes de l'agent : contrat de vote (qualite), ou votes coordonnes si l'agent est un colluder actif."""
    mal = malveillants(sc, actifs, r)
    if sc["attaque"] == "collusion" and nom in mal:
        return attaques.votes_collusion(nom, ordre_canonique(actifs), set(mal))
    return vc.vote.cast_votes({c: scores[c] for c in ordre_canonique(actifs) if c != nom}, propre)


def decider(vc, votes):
    """Consensus, confiance, exclusion : src_fl.defenses.VoteConfiance.decider (code de la simulation)."""
    return vc.decider({v: votes[v] for v in ordre_canonique(votes)})


def agreger(decision, etats, global_state):
    """weighted_aggregate (docker/aggregator/aggregator.py) via src_fl.defenses.agreger_vote."""
    etats_canon = {a: etats[a] for a in ordre_canonique(etats)}
    nouveau, info = defenses.agreger_vote(DEFENSE, decision, etats_canon, global_state)
    return nouveau, {"acceptes": list(decision["acceptes"]), "poids": dict(info.get("poids", {})),
                     "aucun_accepte": bool(info.get("aucun_accepte", False)), "global_hash": hash_modele(nouveau)}


def verifier_global(decision, etats, global_precedent, entete, blob):
    """Recalcule l'agregation a partir des modeles acceptes et refuse le global publie en cas d'ecart."""
    calcule, resume = agreger(decision, etats, global_precedent)
    publie = {k: entete.get(k) for k in resume}
    if json_canonique(publie) != json_canonique(resume):
        raise AgregationRefusee(f"R{entete.get('round')} : publie {publie} != recalcule {resume}")
    if blob is not None and hash_modele(deserialiser(blob)) != resume["global_hash"]:
        raise AgregationRefusee(f"R{entete.get('round')} : blob du global different du recalcul")
    return calcule, resume


def copie_etat(etat):
    return copy.deepcopy(etat)


# ---------------------------------------------------------------------------------------- bloc et Merkle
def racine_merkle(feuilles):
    """Merkle SHA-256 (feuille : 0x00 || donnee, noeud : 0x01 || gauche || droite ; dernier duplique si impair)."""
    niveau = [hashlib.sha256(b"\x00" + f.encode("utf-8")).digest() for f in feuilles] or \
        [hashlib.sha256(b"\x00").digest()]
    while len(niveau) > 1:
        if len(niveau) % 2:
            niveau.append(niveau[-1])
        niveau = [hashlib.sha256(b"\x01" + niveau[k] + niveau[k + 1]).digest() for k in range(0, len(niveau), 2)]
    return niveau[0].hex()


def contenu_bloc(r, actifs, hashes_updates, votes, scores, propres, decision, resume_global):
    """Contenu deterministe d'un round, identique chez les 5 agents et l'agregateur (aucune donnee locale)."""
    actifs = ordre_canonique(actifs)
    return {
        "round": int(r), "actifs": actifs,
        "updates": {a: hashes_updates[a] for a in actifs},
        "votes": {v: {c: votes[v][c] for c in ordre_canonique(votes[v])} for v in ordre_canonique(votes)},
        "scores": {v: {c: scores[v][c] for c in ordre_canonique(scores[v])} for v in ordre_canonique(scores)},
        "f1_propres": {v: propres[v] for v in ordre_canonique(propres)},
        "consensus": {a: decision["consensus"][a] for a in actifs},
        "confiance": {a: decision["confiance"][a] for a in NOMS},
        "nouveaux_exclus": ordre_canonique(decision["nouveaux_exclus"]),
        "votants_insuffisants": ordre_canonique(decision["votants_insuffisants"]),
        "acceptes": resume_global["acceptes"], "poids": resume_global["poids"],
        "aucun_accepte": resume_global["aucun_accepte"], "global_hash": resume_global["global_hash"],
    }


def feuilles(contenu, precedent):
    f = [f"ROUND|{contenu['round']}", f"PRECEDENT|{precedent}", f"ACTIFS|{json_canonique(contenu['actifs'])}"]
    f += [f"UPDATE|{a}|{h}" for a, h in contenu["updates"].items()]
    f += [f"VOTE|{v}|{c}|{d}" for v, vs in contenu["votes"].items() for c, d in vs.items()]
    f += [f"CONSENSUS|{a}|{d}" for a, d in contenu["consensus"].items()]
    f += [f"CONFIANCE|{a}|{json_canonique(t)}" for a, t in contenu["confiance"].items()]
    f += [f"EXCLUS|{json_canonique(contenu['nouveaux_exclus'])}",
          f"POIDS|{json_canonique(contenu['poids'])}", f"GLOBAL|{contenu['global_hash']}"]
    return f


def construire_bloc(contenu, precedent):
    bloc = {"index": contenu["round"], "precedent": precedent, "contenu": contenu,
            "racine_merkle": racine_merkle(feuilles(contenu, precedent))}
    bloc["hash_bloc"] = hashlib.sha256(json_canonique(bloc).encode("utf-8")).hexdigest()
    return bloc


GENESE = "0" * 64
