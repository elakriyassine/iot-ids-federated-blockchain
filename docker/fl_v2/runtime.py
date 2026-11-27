"""Processus agent et agregateur du run Docker v2 (un round = celui de src_fl/simulation.py, Vote_Confiance_v2).

Deroulement d'un round r (Redis = messages signes ; chaine = FLTrustRegistry) :
  agregateur : openRound(r) -> message 'ouverture' (actifs, hash du global d'entree)
  agents actifs : entrainement + attaque eventuelle -> submitModelHash(r) -> message 'update' (safetensors signe)
  agregateur : tous les hashes on-chain -> startVotingPhase(r)
  agents actifs : evaluation croisee -> votes (contrat) -> submitVote(r, candidat) x (actifs - 1) -> message 'vote'
  tous : decision locale (src_fl.defenses.VoteConfiance.decider) a partir des votes signes
  agregateur : finalizeVoting(r), controle on-chain = off-chain, agregation, F1 VAL -> message 'global'
  agents : recalcul et verification de l'agregation (refus si ecart), bloc canonique -> message 'bloc'
  agregateur : blocs des 5 agents identiques au sien -> registerGlobalModelHash(r, global, Merkle) -> finalizeRound(r)
"""
import dataclasses
import json
import os
import threading
import time
import traceback
from pathlib import Path

import numpy as np
import torch
from safetensors.numpy import load_file as charger_npz

from src_fl import simulation

from . import protocole as P
from .chaine import PHASES, ChaineBesu, ChaineNulle
from .identites import AGREGATEUR, NOMS, NOM_PAR_SERVICE, adresses as lire_adresses, ordre_canonique
from .securite import Signataire, charger_cle, deserialiser, hash_modele, serialiser, sha256_hex
from .transport import Canal, StockageFichiers


# L'entrainement local fixe la graine du generateur aleatoire GLOBAL de torch (dropout) : un seul entrainement a la
# fois par processus. Sans effet en Docker (un agent par processus) ; necessaire au test d'integration (threads).
VERROU_ENTRAINEMENT = threading.Lock()
ESSAIS_REGISTRE, PAUSE_REGISTRE_S = 10, 0.2     # remplacement de registre.json : 2 s au plus si un lecteur le bloque
# Mode round par round (lancer_systeme_reel.ps1 -RoundParRound) : fichiers du dossier de l'agregateur, ecrits par le lanceur et
# par la console. Les agents attendent l'ouverture DELAI_S (3600 s) : la pause reste en dessous, puis le run reprend seul.
DRAPEAU_PAUSE, CONTINUER_TOUS, PAUSE_MAX_S, PAUSE_LECTURE_S = "round_par_round", "continuer_tous", 3000.0, 0.5
# run pre-demarre (lancer_systeme_reel.ps1 -PreDemarrage) : tout le demarrage est fait, puis la meme attente avant openRound du R1
# (continuer_R01, ecrit par la console au clic). Meme borne PAUSE_MAX_S, sous l'attente des agents (DELAI_S = 3600 s) ; au-dela, le run
# s'arrete sans ouvrir de round (la console le remplace avant : demo_lab/core/live_launch.py, RENEW_S).
DRAPEAU_PRE_DEMARRAGE = "pre_demarrage"


class Contexte:
    """Ce qui differe entre Docker (Redis, Besu, fichiers montes) et le test d'integration (memoire, sans chaine)."""

    def __init__(self, run_id, scenario, donnees, client, cle_privee, adresses, sortie, chaine=None, delai_s=3600,
                 fabrique_canal=None):
        """fabrique_canal(processus) : canal des messages (defaut : Canal sur listes Redis ; SPADE : CanalXMPP)."""
        self.run_id, self.sc, self.donnees, self.client = run_id, scenario, Path(donnees), client
        self.fabrique_canal = fabrique_canal
        self.cle_privee, self.adresses, self.delai_s = cle_privee, adresses, delai_s
        self.sortie = Path(sortie)
        self.sortie.mkdir(parents=True, exist_ok=True)
        self.chaine = chaine or ChaineNulle()
        self.manifeste = json.loads((self.donnees / "manifeste.json").read_text(encoding="utf-8"))


class Processus:
    role = None

    def __init__(self, nom, ctx):
        self.nom, self.ctx, self.sc, self.p = nom, ctx, ctx.sc, ctx.sc["p"]
        self.signataire = Signataire(ctx.cle_privee)
        assert self.signataire.adresse.lower() == ctx.adresses[nom].lower(), f"cle de {nom} differente de son adresse"
        self.canal = (ctx.fabrique_canal(self) if ctx.fabrique_canal
                      else Canal(ctx.client, ctx.run_id, self.signataire, nom, ctx.adresses, self._rejet))
        self.vc = P.nouvelle_confiance()
        self.global_state = P.charger_modele_initial(ctx.donnees)
        assert hash_modele(self.global_state) == ctx.manifeste["modele_initial_hash"], "modele initial altere"
        self.modele = P.nouveau_modele()
        self.precedent, self.registre, self.mesures = P.GENESE, [], []
        self.chaine = ctx.chaine

    def _rejet(self, rejet):
        with open(self.ctx.sortie / "rejets.jsonl", "a", encoding="utf-8") as h:
            h.write(json.dumps(rejet) + "\n")
        self.log(f"MESSAGE REFUSE {rejet['type']} R{rejet['round']} de {rejet['emetteur_annonce']} : {rejet['raison']}")

    def log(self, texte):
        ligne = f"[{time.strftime('%H:%M:%S')}] {self.nom} | {texte}"
        print(ligne, flush=True)
        with open(self.ctx.sortie / "journal.log", "a", encoding="utf-8") as h:
            h.write(ligne + "\n")

    def attendre(self, type_, r, attendus):
        return self.canal.attendre(type_, r, attendus, self.ctx.delai_s)

    def recevoir_updates(self, r, actifs):
        etats, hashes = {}, {}
        self.blobs_round = []
        for a, (entete, blob) in self.attendre("update", r, actifs).items():
            self.blobs_round.append(entete["blob_sha256"])
            etat = deserialiser(blob)
            if hash_modele(etat) != entete["model_hash"]:
                raise RuntimeError(f"R{r} : hash du modele de {a} different de l'en-tete signe")
            etats[a], hashes[a] = etat, entete["model_hash"]
        return etats, hashes

    def recevoir_votes(self, r, actifs):
        votes, scores, propres = {}, {}, {}
        for v, (entete, _) in self.attendre("vote", r, actifs).items():
            attendus = set(actifs) - {v}
            if set(entete["votes"]) != attendus or not set(entete["votes"].values()) <= set(P.CODES_VOTE):
                raise RuntimeError(f"R{r} : votes signes de {v} incomplets ou invalides")
            votes[v], scores[v], propres[v] = entete["votes"], entete["scores"], entete["f1_propre"]
        return votes, scores, propres

    def ecrire(self, nom, objet):
        (self.ctx.sortie / nom).write_text(json.dumps(objet, indent=1), encoding="utf-8")

    def ecrire_registre(self):
        """registre.json complet, de facon atomique (fichier temporaire puis os.replace) : un lecteur voit l'ancien ou le
        nouveau contenu, jamais un fichier a moitie ecrit. Sous Docker Desktop, un lecteur Windows qui tient le fichier
        ouvert peut refuser le remplacement : nouvelles tentatives bornees. Retourne le SHA-256 du contenu."""
        octets = json.dumps(self.registre, indent=1).encode("utf-8")
        chemin, tmp = self.ctx.sortie / "registre.json", self.ctx.sortie / "registre.json.tmp"
        tmp.write_bytes(octets)
        for essai in range(ESSAIS_REGISTRE):
            try:
                os.replace(tmp, chemin)
                break
            except OSError:
                if essai == ESSAIS_REGISTRE - 1:
                    raise
                time.sleep(PAUSE_REGISTRE_S)
        return sha256_hex(octets)

    def registre_du_round(self):
        """Fin de round : le registre devient lisible pendant le run. Un echec d'ecriture est journalise et n'arrete pas
        le round : le registre reste en memoire et terminer() le reecrit."""
        try:
            sha = self.ecrire_registre()
            self.log(f"R{self.r:02d} registre.json ecrit : {len(self.registre)} bloc(s), sha256 {sha}")
        except OSError as e:
            self.log(f"R{self.r:02d} registre.json non ecrit : {type(e).__name__} {e}")

    def terminer(self):
        try:
            self.ecrire_registre()
        except OSError as e:
            self.log(f"registre.json non ecrit en fin de run : {type(e).__name__} {e}")
        self.ecrire("mesures.json", {"rounds": self.mesures, "signature_ms": self.signataire.durees_ms,
                                     "verification_ms": self.canal.durees_verif_ms,
                                     "octets_emis": {f"{t}:{r}": o for (t, r), o in self.canal.octets_emis.items()},
                                     "xmpp": {str(r): c for r, c in getattr(self.canal, "compteurs", {}).items()}})


class Agent(Processus):
    """Agent IoT. Un round = 8 etapes, executees en sequence par executer() (processus local) ou une par etat du
    FSMBehaviour SPADE (fl_v2/sma.py) : ATTENTE_ROUND, ENTRAINEMENT, PUBLICATION, EVALUATION_PAIRS, VOTE, CONSENSUS,
    VERIFICATION_GLOBAL, REGISTRE."""
    role = "agent"
    ETAPES = ("attente_round", "entrainement", "publication", "evaluation_pairs", "vote", "consensus",
              "verification_global", "registre")

    def __init__(self, nom, ctx):
        super().__init__(nom, ctx)
        self.donnees = P.charger_donnees_agent(ctx.donnees, nom)
        attendu = ctx.manifeste["agents"][nom]["empreinte_indices"]
        assert P.empreinte_indices(self.donnees["idx_train"], self.donnees["idx_val"]) == attendu, \
            f"{nom} : sous-echantillon different de la simulation"
        poids = charger_npz(str(ctx.donnees / "agents" / f"{nom}.safetensors"))["class_weights"]
        self.poids_classes = torch.as_tensor(np.asarray(poids, dtype=np.float32))

    def executer(self):
        for r in range(1, self.p.n_rounds + 1):
            self.round(r)
        self.terminer()
        self.log("termine")

    def round(self, r):
        self.debut_round(r)
        for etape in self.ETAPES:
            getattr(self, f"etape_{etape}")()

    def debut_round(self, r):
        self.r, self.t0, self.rc = r, time.time(), {}

    def etape_attente_round(self):
        r = self.r
        ouverture = self.attendre("ouverture", r, [AGREGATEUR])[AGREGATEUR][0]
        actifs = ordre_canonique(self.vc.actifs())
        if ouverture["actifs"] != actifs or ouverture["global_hash_entree"] != hash_modele(self.global_state):
            raise RuntimeError(f"R{r} : etat local different de l'ouverture signee de l'agregateur")
        self.rc.update(actifs=actifs, actif=self.nom in actifs)

    def etape_entrainement(self):
        if self.rc["actif"]:
            with VERROU_ENTRAINEMENT:
                self.rc["w"] = P.mise_a_jour_locale(self.nom, self.r, self.sc, self.global_state, self.donnees,
                                                    self.modele, self.poids_classes)

    def etape_publication(self):
        if self.rc["actif"]:
            w = self.rc.pop("w")
            h = hash_modele(w)
            self.chaine.soumettre_hash(self.r, h)
            self.canal.publier("update", self.r, {"model_hash": h}, serialiser(w))
        self.rc["t_entrainement"] = time.time() - self.t0

    def etape_evaluation_pairs(self):
        self.rc["etats"], self.rc["hashes"] = self.recevoir_updates(self.r, self.rc["actifs"])
        if self.rc["actif"]:
            self.rc["scores"], self.rc["propre"] = P.evaluation_croisee(self.nom, self.rc["etats"], self.donnees,
                                                                       self.modele, self.p.eval_batch)

    def etape_vote(self):
        r, actifs = self.r, self.rc["actifs"]
        if self.rc["actif"]:
            mes_votes = P.voter(self.vc, self.nom, self.sc, actifs, r, self.rc["scores"], self.rc["propre"])
            if self.chaine.actif and len(actifs) > 1:
                self.chaine.attendre_phase(r, PHASES["VOTING"])
                if os.environ.get("VOTES_GROUPES") == "1":       # mode de demonstration (docker-compose-fix12-demo.yml)
                    self.chaine.voter_groupe(r, [(self.ctx.adresses[c], P.CODES_VOTE[mes_votes[c]])
                                                 for c in ordre_canonique(mes_votes)])
                else:
                    for c in ordre_canonique(mes_votes):
                        self.chaine.voter(r, self.ctx.adresses[c], P.CODES_VOTE[mes_votes[c]])
            self.canal.publier("vote", r, {"votes": mes_votes, "scores": self.rc["scores"],
                                          "f1_propre": self.rc["propre"]})

    def etape_consensus(self):
        self.rc["votes"], self.rc["scores_tous"], self.rc["propres"] = self.recevoir_votes(self.r, self.rc["actifs"])
        self.rc["decision"] = P.decider(self.vc, self.rc["votes"])

    def etape_verification_global(self):
        entete, blob = self.attendre("global", self.r, [AGREGATEUR])[AGREGATEUR]
        try:
            self.rc["nouveau"], self.rc["resume"] = P.verifier_global(self.rc["decision"], self.rc["etats"],
                                                                       self.global_state, entete, blob)
        except P.AgregationRefusee as e:
            self.log(f"MODELE GLOBAL REFUSE : {e}")
            raise
        self.rc["racine_publiee"] = entete["racine_merkle"]

    def etape_registre(self):
        r, rc = self.r, self.rc
        decision = rc["decision"]
        bloc = P.construire_bloc(P.contenu_bloc(r, rc["actifs"], rc["hashes"], rc["votes"], rc["scores_tous"],
                                                rc["propres"], decision, rc["resume"]), self.precedent)
        if bloc["racine_merkle"] != rc["racine_publiee"]:
            raise RuntimeError(f"R{r} : racine de Merkle differente de celle de l'agregateur")
        self.global_state, self.precedent = rc["nouveau"], bloc["hash_bloc"]
        self.registre.append(bloc)
        self.canal.publier("bloc", r, {"hash_bloc": bloc["hash_bloc"], "racine_merkle": bloc["racine_merkle"]})
        if decision["nouveaux_exclus"]:
            annonce = self.attendre("exclusion", r, [AGREGATEUR])[AGREGATEUR][0]
            if annonce["exclus"] != ordre_canonique(decision["nouveaux_exclus"]):
                raise RuntimeError(f"R{r} : exclusion annoncee {annonce['exclus']} differente de la decision locale")
        self.mesures.append({"round": r, "t_round_s": time.time() - self.t0, "t_entrainement_s": rc["t_entrainement"],
                             "t_blockchain_cumul_s": self.chaine.duree_s, "actif": rc["actif"],
                             "octets_update": self.canal.octets_emis.get(("update", r), 0),
                             "octets_vote": self.canal.octets_emis.get(("vote", r), 0)})
        self.registre_du_round()
        self.log(f"R{r:02d} | consensus={decision['consensus']} | exclus={sorted(self.vc.exclus)} | "
                 f"bloc {bloc['hash_bloc'][:12]}")


class Aggregateur(Processus):
    """Agregateur. Un round = 6 etapes (sequence dans executer() ou etats du FSMBehaviour SPADE) : OUVERTURE_ROUND,
    COLLECTE, CONSENSUS, AGREGATION, PUBLICATION_GLOBAL, BLOCKCHAIN."""
    role = "aggregateur"
    ETAPES = ("ouverture_round", "collecte", "consensus", "agregation", "publication_global", "blockchain")

    def __init__(self, ctx):
        super().__init__(AGREGATEUR, ctx)
        commun = charger_npz(str(ctx.donnees / "commun_val.safetensors"))
        self.X_val, self.y_val = commun["X_val"], commun["y_val"]
        self.historique = []
        self.avant_ouverture = None          # point d'accroche SPADE : attente de la presence XMPP des agents

    def executer(self):
        for r in range(1, self.p.n_rounds + 1):
            self.round(r)
        self.finir()

    def finir(self):
        test = charger_npz(str(self.ctx.donnees / "commun_test.safetensors"))
        m_test = simulation.metriques(self.modele, self.global_state, test["X_test"], test["y_test"], 34,
                                      self.p.eval_batch)
        with open(self.ctx.sortie / "modele_final.safetensors", "wb") as h:
            h.write(serialiser(self.global_state))
        attaquants = [NOMS.index(a) for a in self.sc["attaquants"]]
        resultat = {"config": f"{self.sc['scenario']}__{P.DEFENSE}__s{self.sc['graine']}__docker",
                    "scenario": self.sc["scenario"], "run_id": self.ctx.run_id, "graine": self.sc["graine"],
                    "attaquants": self.sc["attaquants"], "test_f1": m_test["F1_macro"],
                    "test_acc": m_test["Accuracy"], "global_hash_final": hash_modele(self.global_state),
                    "n_rounds": self.p.n_rounds, "historique": self.historique,
                    **simulation.resume(self.historique, attaquants, self.sc["scenario_obj"], True)}
        self.ecrire("resultat.json", resultat)
        self.terminer()
        self.log(f"termine | TEST F1={m_test['F1_macro']:.4f}")

    def controle_onchain(self, r, decision):
        """Decisions, confiance et exclusions lues sur la chaine apres finalizeVoting = calcul off-chain."""
        if not self.chaine.actif:
            return {"verifie": False}
        ecarts = []
        for a in decision["actifs"]:
            adresse = self.ctx.adresses[a]
            if self.chaine.decision(r, adresse) != P.CODES_DECISION[decision["consensus"][a]]:
                ecarts.append(f"decision {a}")
        for a in NOMS:
            adresse = self.ctx.adresses[a]
            if abs(self.chaine.confiance(adresse) / 1000.0 - decision["confiance"][a]) > 1e-9:
                ecarts.append(f"confiance {a}")
            if self.chaine.exclu(adresse) != (a in self.vc.exclus):
                ecarts.append(f"exclusion {a}")
        return {"verifie": True, "ecarts": ecarts}

    def round(self, r):
        self.debut_round(r)
        for etape in self.ETAPES:
            getattr(self, f"etape_{etape}")()

    def debut_round(self, r):
        self.r, self.t0, self.chaine_avant, self.rc = r, time.time(), self.chaine.duree_s, {}

    def pause_avant_ouverture(self, r):
        """Mode round par round seulement : avant openRound du round r >= 2, attend continuer_R<r> ou continuer_tous. Run
        pre-demarre (drapeau pre_demarrage), la meme attente avant openRound du R1 ; sans clic avant PAUSE_MAX_S, arret sans ouvrir de round.
        Sans les drapeaux, rien d'autre que ces tests. Aucun calcul ne change ; la duree du round repart de la fin de la pause."""
        pre = r == 1 and (self.ctx.sortie / DRAPEAU_PRE_DEMARRAGE).exists()
        if not pre and (r < 2 or not (self.ctx.sortie / DRAPEAU_PAUSE).exists()):
            return
        suite, tous = self.ctx.sortie / f"continuer_R{r:02d}", self.ctx.sortie / CONTINUER_TOUS
        if tous.exists():
            return
        self.log(f"R{r:02d} pause : attente de {suite.name}")
        debut = time.monotonic()
        while not suite.exists() and not tous.exists() and time.monotonic() - debut < PAUSE_MAX_S:
            time.sleep(PAUSE_LECTURE_S)
        if pre and not suite.exists() and not tous.exists():
            raise RuntimeError(f"R01 pre-demarrage : aucun lancement apres {time.monotonic() - debut:.0f} s, run arrete sans ouvrir de round")
        self.log(f"R{r:02d} pause levee apres {time.monotonic() - debut:.0f} s")
        self.t0 = time.time()

    def etape_ouverture_round(self):
        r = self.r
        self.pause_avant_ouverture(r)
        self.rc["actifs"] = actifs = ordre_canonique(self.vc.actifs())
        if self.avant_ouverture:
            self.rc["presence"] = self.avant_ouverture(r)
        self.chaine.ouvrir_round(r)
        self.canal.publier("ouverture", r, {"actifs": actifs, "global_hash_entree": hash_modele(self.global_state)})

    def etape_collecte(self):
        r, actifs = self.r, self.rc["actifs"]
        self.rc["etats"], self.rc["hashes"] = self.recevoir_updates(r, actifs)
        if self.chaine.actif:
            self.chaine.attendre(lambda: self.chaine.tous_hashes_soumis(r, [self.ctx.adresses[a] for a in actifs]),
                                 f"hashes du round {r}")
        self.chaine.ouvrir_vote(r)
        self.rc["votes"], self.rc["scores"], self.rc["propres"] = self.recevoir_votes(r, actifs)
        if self.chaine.actif:
            self.chaine.attendre(lambda: (lambda n: n[0] == n[1])(self.chaine.nb_votes(r)), f"votes du round {r}")

    def etape_consensus(self):
        self.rc["decision"] = P.decider(self.vc, self.rc["votes"])
        self.chaine.finaliser_vote(self.r)
        self.rc["controle"] = self.controle_onchain(self.r, self.rc["decision"])

    def etape_agregation(self):
        rc = self.rc
        rc["nouveau"], rc["resume"] = P.agreger(rc["decision"], rc["etats"], self.global_state)
        rc["m_val"] = simulation.metriques(self.modele, rc["nouveau"], self.X_val, self.y_val, 34, self.p.eval_batch)
        rc["bloc"] = P.construire_bloc(P.contenu_bloc(self.r, rc["actifs"], rc["hashes"], rc["votes"], rc["scores"],
                                                      rc["propres"], rc["decision"], rc["resume"]), self.precedent)

    def etape_publication_global(self):
        r, rc = self.r, self.rc
        entete_global = self.canal.publier("global", r, dict(rc["resume"], racine_merkle=rc["bloc"]["racine_merkle"]),
                                           serialiser(rc["nouveau"]))
        blocs = self.attendre("bloc", r, NOMS)
        self.canal.supprimer_blobs(self.blobs_round + [entete_global["blob_sha256"]])
        rc["divergents"] = sorted(a for a, (e, _) in blocs.items() if e["hash_bloc"] != rc["bloc"]["hash_bloc"])

    def etape_blockchain(self):
        r, rc = self.r, self.rc
        resume, bloc, decision = rc["resume"], rc["bloc"], rc["decision"]
        self.chaine.enregistrer_global(r, resume["global_hash"], bloc["racine_merkle"])
        self.chaine.finaliser_round(r)
        if decision["nouveaux_exclus"]:
            self.canal.publier("exclusion", r, {"exclus": ordre_canonique(decision["nouveaux_exclus"])})
        self.global_state, self.precedent = rc["nouveau"], bloc["hash_bloc"]
        self.registre.append(bloc)
        duree = time.time() - self.t0
        info = {"aucun_accepte": True} if resume["aucun_accepte"] else {"poids": resume["poids"]}
        self.historique.append({
            "round": r, "val_f1": rc["m_val"]["F1_macro"], "val_acc": rc["m_val"]["Accuracy"], "actifs": rc["actifs"],
            "malveillants": P.malveillants(self.sc, rc["actifs"], r), "t_round_s": duree,
            "t_blockchain_s": self.chaine.duree_s - self.chaine_avant, "info": info,
            "consensus": decision["consensus"], "confiance": decision["confiance"],
            "nouveaux_exclus": decision["nouveaux_exclus"], "exclus": sorted(self.vc.exclus),
            "scores": rc["scores"], "f1_propres": rc["propres"], "votants_insuffisants": decision["votants_insuffisants"],
            "global_hash": resume["global_hash"], "hash_bloc": bloc["hash_bloc"],
            "racine_merkle": bloc["racine_merkle"], "blocs_divergents": rc["divergents"],
            "controle_onchain": rc["controle"], "presence": rc.get("presence")})
        self.mesures.append({"round": r, "t_round_s": duree, "t_blockchain_s": self.chaine.duree_s - self.chaine_avant,
                             "octets_global": self.canal.octets_emis.get(("global", r), 0)})
        self.registre_du_round()
        self.ecrire("historique.json", self.historique)
        self.log(f"R{r:02d} | Val F1={rc['m_val']['F1_macro']:.4f} | consensus={decision['consensus']} | "
                 f"exclus={sorted(self.vc.exclus)} | blocs divergents={rc['divergents']} | onchain={rc['controle']} | "
                 f"{duree:.0f}s")


# ------------------------------------------------------------------------------------------ point d'entree
def client_stockage():
    """Redis protege (Docker) ou, pour le test multi-processus hors Docker, STOCKAGE=fichiers:<dossier>."""
    stockage = os.environ.get("STOCKAGE", "redis")
    if stockage.startswith("fichiers:"):
        return StockageFichiers(stockage.split(":", 1)[1])
    import redis
    client = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]),
                         password=os.environ["REDIS_PASSWORD"], socket_timeout=120)
    client.ping()
    return client


def contexte_depuis_env(fabrique_canal=None):
    run_id, scenario = os.environ["RUN_ID"], os.environ["SCENARIO"]
    donnees = Path(os.environ.get("DONNEES", "/donnees"))
    P.regler_torch(os.environ.get("TORCH_THREADS", "4"))
    client = client_stockage()
    cle = charger_cle(os.environ.get("CLE", "/run/secrets/besu_key"))
    adresses = lire_adresses(os.environ.get("RESEAU", "/config/network_config.json"))
    sortie = Path(os.environ.get("SORTIE", "/output"))
    chaine = None
    if os.environ.get("CHAINE_ACTIVE", "true").lower() == "true":
        chaine = ChaineBesu(os.environ["BESU_RPC_URL"], os.environ.get("CONTRAT", "/config/contract_deployed.json"),
                            cle, os.environ.get("ROLE_NOM", "?"), sortie / "transactions.jsonl")
    sc = P.charger_scenario(donnees / "scenarios" / f"{scenario}.json")
    if os.environ.get("N_ROUNDS_MAX"):                       # run de fumee (v2_run_scenario.ps1 -Rounds 2)
        sc["p"] = dataclasses.replace(sc["p"], n_rounds=min(sc["p"].n_rounds, int(os.environ["N_ROUNDS_MAX"])))
    return Contexte(run_id, sc, donnees, client, cle, adresses, sortie, chaine,
                    float(os.environ.get("DELAI_S", "3600")), fabrique_canal)


def main(role):
    service = os.environ.get("AGENT", "")
    os.environ["ROLE_NOM"] = AGREGATEUR if role == "aggregateur" else NOM_PAR_SERVICE[service]
    ctx = contexte_depuis_env()
    processus = Aggregateur(ctx) if role == "aggregateur" else Agent(NOM_PAR_SERVICE[service], ctx)
    try:
        processus.executer()
    except Exception:
        processus.log("ARRET SUR ERREUR\n" + traceback.format_exc())
        processus.terminer()
        raise
