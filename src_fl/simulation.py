"""Moteur de simulation FL byzantine de NB07 v2 (5 clients, protocole local de NB05, defenses de src_fl.defenses).

Un round r (comme dans Docker) :
  1. agents actifs = non exclus (defenses de vote) ou tous (autres defenses) ;
  2. chaque agent actif s'entraine localement depuis le modele global (NB05 : AdamW, CE ponderee, clip) ;
     un attaquant actif corrompt ce qu'il envoie (src_fl.attaques) ;
  3. defenses de vote : chaque agent evalue les modeles des autres sur SA validation locale, vote (VoteContract),
     consensus, confiance, exclusion (TrustContract), agregation (weighted_aggregate de l'agregateur Docker
     ou mediane des ACCEPTED) ; autres defenses : agregation robuste directe ;
  4. F1-macro du modele global sur VAL (commune) ; TEST une seule fois, a la fin.

Reprise : chaque configuration terminee est ecrite dans runs/<id>.json ; une configuration interrompue reprend
au dernier round termine (runs/<id>.partiel.pt). Les deux fichiers enregistrent les parametres du calcul
(parametres_reprise : fraction des donnees, graine des donnees, n_rounds, protocole local) ; un fichier calcule
avec d'autres parametres, ou sans parametres enregistres, est refuse (RepriseIncompatible) au lieu d'etre melange
avec le nouveau calcul. Cache exact des rounds pre-attaque : avant le debut de
l'attaque, tous les agents sont honnetes, donc les rounds 1..debut-1 ne dependent que de (defense, graine, f) ;
ils sont calcules une fois et reutilises.
"""
import copy
import hashlib
import json
import os
import random
import time
from dataclasses import dataclass, field, asdict

import numpy as np
import torch
import torch.nn as nn
from sklearn.metrics import accuracy_score, f1_score

from . import attaques, defenses
from .modele import MSCNN_BiLSTM_Attention
from .partitions import CLIENTS

GRAINES = (42, 123, 2026)
DEBUTS = (1, 4)
ATTAQUES_1 = ("sign_flip", "bruit_gaussien", "inversion_etiquettes", "on_off", "alie")
ATTAQUES_2 = ("sign_flip", "collusion", "alie")
ROUND_PREFIXE = DEBUTS[-1] - 1   # rounds 1..3 communs a toutes les attaques qui debutent au round 4


@dataclass(frozen=True)
class Params:
    """Protocole local de NB05 (models/05_fl_config.json) + parametres propres a NB07 v2."""
    n_rounds: int = 10
    local_epochs: int = 3
    local_batch: int = 32
    lr: float = 1e-4
    weight_decay: float = 1e-4
    clip: float = 0.5
    fraction_val_locale: float = 0.2
    fraction_donnees: float = 1.0
    graine_donnees: int = 42
    eval_batch: int = 1024

    def empreinte(self):
        return hashlib.sha256(json.dumps(asdict(self), sort_keys=True).encode()).hexdigest()[:12]


@dataclass(frozen=True)
class Scenario:
    n_attaquants: int
    attaque: str
    debut: int

    @property
    def id(self):
        if self.n_attaquants == 0:
            return "0att"
        return f"{self.n_attaquants}att_{self.attaque}_r{self.debut}"


def scenarios_complets():
    liste = [Scenario(0, "aucune", 10 ** 6)]
    for debut in DEBUTS:
        liste += [Scenario(1, a, debut) for a in ATTAQUES_1]
        liste += [Scenario(2, a, debut) for a in ATTAQUES_2]
    return liste


def tirer_attaquants(graine, n_attaquants, n_clients=len(CLIENTS)):
    if n_attaquants == 0:
        return []
    rng = np.random.default_rng(int(graine) + 7919 * int(n_attaquants))
    return sorted(int(i) for i in rng.choice(n_clients, size=n_attaquants, replace=False))


def config_id(scenario, defense, graine):
    return f"{scenario.id}__{defense}__s{graine}"


class RepriseIncompatible(RuntimeError):
    """Fichier de reprise (.partiel.pt) ou resultat (.json) calcule avec d'autres parametres."""


def parametres_reprise(p, n_rounds):
    """Parametres qui determinent le resultat d'une configuration (eval_batch exclu : sans effet sur les mesures)."""
    d = asdict(p)
    d.pop("eval_batch")
    d["n_rounds"] = int(n_rounds)
    return d


def _charger_verifie(chemin, attendus):
    if chemin.endswith(".json"):
        with open(chemin, encoding="utf-8") as h:
            objet = json.load(h)
    else:
        objet = torch.load(chemin, map_location="cpu", weights_only=False)
    enregistres = objet.get("parametres")
    if enregistres is None:
        raise RepriseIncompatible(
            f"{chemin} : aucun parametre enregistre (fichier anterieur a cette verification), compatibilite "
            f"impossible a verifier. Supprimer ou deplacer ce fichier, ou choisir un autre DOSSIER_RUNS.")
    ecarts = [f"{k} : fichier={enregistres.get(k)!r}, demande={v!r}" for k, v in attendus.items()
              if enregistres.get(k) != v]
    ecarts += [f"{k} : fichier={v!r}, absent de la demande" for k, v in enregistres.items() if k not in attendus]
    if ecarts:
        raise RepriseIncompatible(
            f"{chemin} : calcule avec d'autres parametres ({' ; '.join(ecarts)}). Reprise refusee pour ne pas "
            f"melanger deux calculs : supprimer ou deplacer ce fichier, ou choisir un autre DOSSIER_RUNS.")
    return objet


# ---------------------------------------------------------------------------------------------- donnees
@dataclass
class Donnees:
    X_train: np.ndarray
    y_train: np.ndarray
    X_val: np.ndarray
    y_val: np.ndarray
    X_test: np.ndarray
    y_test: np.ndarray
    class_weights: np.ndarray
    n_classes: int
    locales: list = field(default_factory=list)   # [(idx_train_local, idx_val_locale)] par client


def sous_echantillonner(locales, fraction, graine):
    if fraction >= 1.0:
        return locales
    rng = np.random.default_rng(graine)
    return [(np.sort(rng.choice(tr, max(1, int(round(fraction * len(tr)))), replace=False)),
             np.sort(rng.choice(va, max(1, int(round(fraction * len(va)))), replace=False)))
            for tr, va in locales]


# --------------------------------------------------------------------------------------- entrainement
def _graines(seed):
    random.seed(seed)
    np.random.seed(seed % (2 ** 32))
    torch.manual_seed(seed)


def entrainer_local(modele, global_state, X, y, poids_classes, seed, p):
    """Entrainement local de NB05 (train_local_fedprox, mu = 0) : AdamW, CE ponderee normalisee, clip."""
    _graines(seed)
    modele.load_state_dict(global_state, strict=True)
    modele.train()
    opt = torch.optim.AdamW(modele.parameters(), lr=p.lr, weight_decay=p.weight_decay)
    critere = nn.CrossEntropyLoss(weight=poids_classes, reduction="none")
    Xt = torch.as_tensor(X, dtype=torch.float32)
    yt = torch.as_tensor(y, dtype=torch.long)
    gen = torch.Generator().manual_seed(seed)
    for _ in range(p.local_epochs):
        ordre = torch.randperm(len(yt), generator=gen)
        for s in range(0, len(ordre), p.local_batch):
            b = ordre[s:s + p.local_batch]
            opt.zero_grad(set_to_none=True)
            perte = critere(modele(Xt[b]), yt[b]).sum() / poids_classes[yt[b]].sum()
            perte.backward()
            nn.utils.clip_grad_norm_(modele.parameters(), p.clip)
            opt.step()
    return {k: v.detach().clone() for k, v in modele.state_dict().items()}


def predire(modele, etat, X, batch):
    modele.load_state_dict(etat, strict=True)
    modele.eval()
    sorties = []
    with torch.no_grad():
        for s in range(0, len(X), batch):
            sorties.append(modele(torch.as_tensor(X[s:s + batch], dtype=torch.float32)).argmax(dim=1).numpy())
    return np.concatenate(sorties)


def metriques(modele, etat, X, y, n_classes, batch):
    """Mesures globales (VAL, TEST) : F1-macro sur les 34 classes fixes, comme NB04 / NB05."""
    pred = predire(modele, etat, X, batch)
    return {"F1_macro": float(f1_score(y, pred, labels=np.arange(n_classes), average="macro", zero_division=0)),
            "Accuracy": float(accuracy_score(y, pred) * 100.0)}


def f1_vote(modele, etat, X, y, batch):
    """F1 de l'evaluation croisee : definition de docker/agent/evaluator.py (evaluate_state_dict), soit
    f1_score(average="macro", zero_division=0) sur les classes presentes, sans liste fixe de 34 classes."""
    pred = predire(modele, etat, X, batch)
    return float(f1_score(y, pred, average="macro", zero_division=0))


# ---------------------------------------------------------------------------------------------- un run
def _ecrire_json(chemin, objet):
    tmp = chemin + ".tmp"
    with open(tmp, "w", encoding="utf-8") as h:
        json.dump(objet, h, indent=1)
    os.replace(tmp, chemin)


def executer_config(scenario, defense, graine, donnees, etat_initial, p, dossier, journal=print,
                    n_rounds=None, arret_apres=None):
    """Execute (ou reprend) une configuration et retourne son resultat (dict JSON).
    arret_apres=k : s'arrete apres le round k en laissant le point de reprise (mesure du cout d'un round)."""
    n_rounds = p.n_rounds if n_rounds is None else n_rounds
    cid = config_id(scenario, defense, graine)
    runs = os.path.join(dossier, "runs")
    cache = os.path.join(dossier, "_cache")
    os.makedirs(runs, exist_ok=True)
    os.makedirs(cache, exist_ok=True)
    final = os.path.join(runs, cid + ".json")
    partiel = os.path.join(runs, cid + ".partiel.pt")
    parametres = parametres_reprise(p, n_rounds)
    if os.path.exists(final):
        return _charger_verifie(final, parametres)

    n = len(CLIENTS)
    attaquants = tirer_attaquants(graine, scenario.n_attaquants, n)
    f = defenses.f_suppose(scenario.n_attaquants)
    vote = defense in defenses.DEFENSES_VOTE
    vc = (defenses.VoteConfiance(CLIENTS, mode_majorite=defenses.mode_majorite(defense),
                                 controle_direction=defenses.controle_direction(defense),
                                 reference_direction=defenses.reference_direction(defense)) if vote else None)
    poids_classes = torch.as_tensor(donnees.class_weights, dtype=torch.float32)
    modele = MSCNN_BiLSTM_Attention(donnees.X_train.shape[2], donnees.n_classes)
    cle_prefixe = f"{defense}__s{graine}__f{f}__{p.empreinte()}"

    global_state, historique, debut_round, origine = copy.deepcopy(etat_initial), [], 1, "depart"
    if os.path.exists(partiel):
        sauve = _charger_verifie(partiel, parametres)
        global_state, historique, debut_round = sauve["global"], sauve["historique"], sauve["round"] + 1
        if vc:
            vc.restaurer(sauve["vote"])
        origine = f"reprise apres le round {sauve['round']}"
    elif scenario.debut - 1 == ROUND_PREFIXE and ROUND_PREFIXE < n_rounds:
        r_pref = ROUND_PREFIXE
        fichier = os.path.join(cache, f"{cle_prefixe}__r{r_pref}.pt")
        if os.path.exists(fichier):
            sauve = torch.load(fichier, map_location="cpu", weights_only=False)
            global_state, historique, debut_round = sauve["global"], copy.deepcopy(sauve["historique"]), r_pref + 1
            if vc:
                vc.restaurer(sauve["vote"])
            origine = f"rounds 1-{r_pref} repris du cache pre-attaque"
    journal(f"{cid} | attaquants={[CLIENTS[i] for i in attaquants]} | {origine}")
    if arret_apres is not None and debut_round > arret_apres:
        return {"config": cid, "interrompu": True, "historique": historique}

    for r in range(debut_round, n_rounds + 1):
        t0 = time.perf_counter()
        actifs = [CLIENTS.index(a) for a in vc.actifs()] if vc else list(range(n))
        malveillants = [i for i in actifs if i in attaquants
                        and attaques.attaque_active(scenario.attaque, r, scenario.debut)]
        etats, tailles = {}, {}
        for i in actifs:
            tr, _ = donnees.locales[i]
            tailles[i] = len(tr)
            mal = i in malveillants
            if mal and scenario.attaque in attaques.SANS_ENTRAINEMENT:
                continue
            y_loc = donnees.y_train[tr]
            if mal and scenario.attaque == "inversion_etiquettes":
                y_loc = attaques.inverser_etiquettes(y_loc, donnees.n_classes)
            w = entrainer_local(modele, global_state, donnees.X_train[tr], y_loc, poids_classes,
                                int(graine) + 10_000 * r + i, p)
            if mal and scenario.attaque in ("sign_flip", "on_off", "collusion"):
                w = attaques.sign_flip(global_state, w)
            etats[i] = w
        for i in malveillants:
            if scenario.attaque == "bruit_gaussien":
                gen = torch.Generator().manual_seed(int(graine) * 1_000_003 + 97 * r + i)
                etats[i] = attaques.bruit_gaussien(global_state, generator=gen)
            elif scenario.attaque == "alie":
                honnetes = [etats[j] for j in actifs if j not in malveillants]
                etats[i] = attaques.alie(honnetes, len(actifs), len(malveillants))
        t_train = time.perf_counter() - t0

        info, ligne_vote = {}, {}
        if vote and not actifs:
            # federation vide (tous les agents exclus) : aucune decision, modele global garde
            t_eval = 0.0
            info = {"federation_vide": True}
            ligne_vote = {"consensus": {}, "confiance": vc.etat()["confiance"], "nouveaux_exclus": [],
                          "exclus": vc.etat()["exclus"], "scores": {}, "f1_propres": {}, "votants_insuffisants": [],
                          "federation_vide": True}
        elif vote:
            noms = {i: CLIENTS[i] for i in actifs}
            scores, propres = {}, {}
            for v in actifs:
                _, va = donnees.locales[v]
                Xv, yv = donnees.X_train[va], donnees.y_train[va]
                scores[noms[v]] = {}
                for c in actifs:
                    m = f1_vote(modele, etats[c], Xv, yv, p.eval_batch)
                    if c == v:
                        propres[noms[v]] = m
                    else:
                        scores[noms[v]][noms[c]] = m
            forces = None
            if scenario.attaque == "collusion":
                colluders = {noms[i] for i in malveillants}
                forces = {nm: attaques.votes_collusion(nm, list(noms.values()), colluders) for nm in colluders}
            directions = None
            if vc.controle_direction:
                cosinus = (defenses.contrats.personal_direction_cosines
                           if vc.vote.direction_reference == "personnelle" else defenses.contrats.direction_cosines)
                directions = cosinus(global_state, {noms[i]: etats[i] for i in actifs})
            decision = vc.round(scores, propres, forces, directions)
            t_eval = time.perf_counter() - t0 - t_train
            global_state, info = defenses.agreger_vote(defense, decision, {noms[i]: etats[i] for i in actifs},
                                                       global_state)
            ligne_vote = {"consensus": decision["consensus"], "confiance": decision["confiance"],
                          "nouveaux_exclus": decision["nouveaux_exclus"], "exclus": vc.etat()["exclus"],
                          "scores": scores, "f1_propres": propres,
                          "votants_insuffisants": decision["votants_insuffisants"]}
            if vc.controle_direction:
                ligne_vote.update({"cos_direction": decision["cos_direction"], "votes": decision["votes"],
                                   "rejets_direction": decision["rejets_direction"],
                                   "votants_forces": decision["votants_forces"]})
        else:
            t_eval = 0.0
            global_state, info = defenses.agreger_robuste(defense, [etats[i] for i in actifs],
                                                          [tailles[i] for i in actifs], f)
            if "krum_choisi" in info:
                info["krum_choisi"] = CLIENTS[actifs[info["krum_choisi"]]]
        m_val = metriques(modele, global_state, donnees.X_val, donnees.y_val, donnees.n_classes, p.eval_batch)
        duree = time.perf_counter() - t0
        historique.append({"round": r, "val_f1": m_val["F1_macro"], "val_acc": m_val["Accuracy"],
                           "actifs": [CLIENTS[i] for i in actifs], "malveillants": [CLIENTS[i] for i in malveillants],
                           "t_round_s": duree, "t_entrainement_s": t_train, "t_eval_croisee_s": t_eval,
                           "info": info, **ligne_vote})
        journal(f"  R{r:02d} | Val F1={m_val['F1_macro']:.4f} | {duree:.1f}s"
                + (f" | exclus={vc.etat()['exclus']}" if vc else ""))
        etat_vote = vc.etat() if vc else None
        torch.save({"global": global_state, "historique": historique, "round": r, "vote": etat_vote,
                    "parametres": parametres}, partiel)
        if r == ROUND_PREFIXE and not any(h["malveillants"] for h in historique):
            fichier = os.path.join(cache, f"{cle_prefixe}__r{r}.pt")
            if not os.path.exists(fichier):
                torch.save({"global": global_state, "historique": historique, "vote": etat_vote}, fichier)
        if arret_apres is not None and r >= arret_apres:
            return {"config": cid, "interrompu": True, "historique": historique}

    m_test = metriques(modele, global_state, donnees.X_test, donnees.y_test, donnees.n_classes, p.eval_batch)
    resultat = {"config": cid, "scenario": scenario.id, "n_attaquants": scenario.n_attaquants,
                "attaque": scenario.attaque, "debut": scenario.debut if scenario.n_attaquants else None,
                "defense": defense, "graine": int(graine), "attaquants": [CLIENTS[i] for i in attaquants],
                "f_suppose": f, "params": asdict(p), "n_rounds": n_rounds, "parametres": parametres,
                "test_f1": m_test["F1_macro"], "test_acc": m_test["Accuracy"],
                "historique": historique, **resume(historique, attaquants, scenario, vote)}
    _ecrire_json(final, resultat)
    if os.path.exists(partiel):
        os.remove(partiel)
    return resultat


def temps_premier_round(scenario, defense, graine, donnees, etat_initial, p, dossier, journal=print):
    """Cout mesure du round 1 (s) : relu du .json ou du .partiel.pt s'ils ont les memes parametres (sinon
    RepriseIncompatible), calcule sinon en s'arretant apres le round 1 (point de reprise conserve)."""
    r = executer_config(scenario, defense, graine, donnees, etat_initial, p, dossier, journal, arret_apres=1)
    return r["historique"][0]["t_round_s"]


def resume(historique, attaquants, scenario, vote):
    """Round de detection (1er REJECTED d'un attaquant a partir du debut), round d'exclusion, honnetes exclus."""
    noms_att = {CLIENTS[i] for i in attaquants}
    detection, exclusion_par_att, honnetes_exclus, honnetes_rejets = None, {}, [], 0
    for h in historique:
        if not vote:
            continue
        for agent, dec in h["consensus"].items():
            if agent in noms_att and dec == "REJECTED" and h["round"] >= scenario.debut and detection is None:
                detection = h["round"]
            if agent not in noms_att and dec == "REJECTED":
                honnetes_rejets += 1
        for agent in h["nouveaux_exclus"]:
            if agent in noms_att:
                exclusion_par_att[agent] = h["round"]
            else:
                honnetes_exclus.append({"agent": agent, "round": h["round"]})
    tous_exclus = (max(exclusion_par_att.values()) if noms_att and set(exclusion_par_att) == noms_att else None)
    krum_att = krum_rounds_attaque(historique)
    sans_accepte = sum(1 for h in historique if h["info"].get("aucun_accepte"))
    insuffisants = sum(1 for h in historique if h.get("votants_insuffisants"))
    federation_vide = sum(1 for h in historique if h.get("federation_vide"))
    return {"round_detection": detection, "round_exclusion_par_attaquant": exclusion_par_att,
            "round_exclusion_tous": tous_exclus, "honnetes_exclus_a_tort": honnetes_exclus,
            "n_honnetes_exclus_a_tort": len(honnetes_exclus), "n_rejets_honnetes": honnetes_rejets,
            "krum_rounds_attaquant_choisi": krum_att, "n_rounds_aucun_accepte": sans_accepte,
            "n_rounds_votants_insuffisants": insuffisants, "n_rounds_federation_vide": federation_vide,
            "t_round_moyen_s": float(np.mean([h["t_round_s"] for h in historique])) if historique else None,
            "val_f1_final": historique[-1]["val_f1"] if historique else None}


def rejets_direction_honnetes(historique, attaquants, votants_honnetes=False):
    """(votes REJECT par direction contre un honnete, votes emis contre un honnete) sur tous les rounds.
    Honnete = agent hors de la liste des attaquants ; votes des colluders (votes forces) exclus des deux comptes ;
    votants_honnetes=True : seuls les votes emis par des honnetes sont comptes (critere (c) du vote v4).
    Un vote compte comme rejet par direction si c < seuil, que la qualite seule ait donne REJECT ou non."""
    att = set(attaquants)
    n_rejets = n_votes = 0
    for h in historique:
        if "rejets_direction" not in h:
            continue
        for votant, rejetes in h["rejets_direction"].items():
            if votants_honnetes and votant in att:
                continue
            n_rejets += sum(1 for c in rejetes if c not in att)
            n_votes += sum(1 for c in h["actifs"] if c != votant and c not in att)
    return n_rejets, n_votes


def krum_rounds_attaque(historique):
    """Rounds d'attaque (attaquant malveillant a ce round) ou Krum a retenu le modele d'un attaquant.
    Les rounds anterieurs au debut de l'attaque (attaquant encore honnete) ne sont pas comptes."""
    return sum(1 for h in historique if h["info"].get("krum_choisi") in h["malveillants"])


# ------------------------------------------------------------------------------------------- matrices
def scenarios_reduits():
    """Proposition de reduction (non appliquee d'office) : debut R4 pour toutes les attaques, R1 garde pour le
    sign-flip a 1 attaquant (comparaison des deux debuts sur l'attaque de reference)."""
    liste = [Scenario(0, "aucune", 10 ** 6), Scenario(1, "sign_flip", 1)]
    liste += [Scenario(1, a, 4) for a in ATTAQUES_1]
    liste += [Scenario(2, a, 4) for a in ATTAQUES_2]
    return liste


MATRICES = {"complete": scenarios_complets, "reduite": scenarios_reduits}


def configurations(matrice, defenses_=None, graines=GRAINES):
    """Liste ordonnee (scenario, defense, graine) : graine, puis scenario, puis defense ; la reference sans
    attaque passe en premier pour alimenter le cache pre-attaque."""
    defs = list(defenses.DEFENSES if defenses_ is None else defenses_)
    return [(sc, d, g) for g in graines for sc in MATRICES[matrice]() for d in defs]


def rounds_a_calculer(configs, n_rounds=10):
    """Nombre de rounds reellement calcules, cache pre-attaque deduit (rounds 1..3 des attaques debutant en R4,
    calcules une seule fois par (defense, graine, f))."""
    total, prefixes = 0, set()
    for sc, d, g in configs:
        total += n_rounds
        if sc.debut - 1 == ROUND_PREFIXE or sc.n_attaquants == 0:
            cle = (d, g, defenses.f_suppose(sc.n_attaquants))
            if cle in prefixes and sc.n_attaquants and ROUND_PREFIXE < n_rounds:
                total -= ROUND_PREFIXE
            prefixes.add(cle)
    return total


def estimer_duree_h(configs, t_round_sans_vote_s, t_round_vote_s, n_rounds=10):
    vote = [c for c in configs if c[1] in defenses.DEFENSES_VOTE]
    autres = [c for c in configs if c[1] not in defenses.DEFENSES_VOTE]
    return (rounds_a_calculer(vote, n_rounds) * t_round_vote_s
            + rounds_a_calculer(autres, n_rounds) * t_round_sans_vote_s) / 3600.0
