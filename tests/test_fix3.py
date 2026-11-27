"""Tests : modele unique, protocole partage, securite des echanges, contrat aligne, integration hors Docker.

Lancement depuis la racine (env_v2) : python -B -m unittest tests.test_fix3 -v
Integration (2 rounds de 2att_collusion_r1, donnees reelles, Redis en memoire, sans chaine, ~1 min 30) :
  FIX3_INTEGRATION=1 python -B -m unittest tests.test_fix3.Integration -v   (apres docker/v2_prepare_data.py)
Pilote de la simulation Linux, 1 round sur l'hote compare a NB07 v2 bit a bit (~1 min) :
  FIX3_INTEGRATION=1 python -B -m unittest tests.test_fix3.SimulationLinux -v
"""
import ast
import dataclasses
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docker"))
sys.path.insert(0, str(ROOT / "docker" / "agent"))

from eth_account import Account  # noqa: E402

from src_fl import defenses  # noqa: E402
from src_fl.modele import MSCNN_BiLSTM_Attention, N_PARAMETRES  # noqa: E402
from fl_v2 import protocole as P  # noqa: E402
from fl_v2.identites import AGREGATEUR, NOMS, ordre_canonique  # noqa: E402
from fl_v2.securite import (Signataire, deserialiser, hash_modele, json_canonique, serialiser,  # noqa: E402
                            signature_valide)
from fl_v2.transport import Canal, MemoireRedis  # noqa: E402

SHARED = ROOT / "docker" / "shared_v2"


def comptes():
    """Cles de test generees en memoire (jamais les cles du reseau v2)."""
    cles = {n: Account.create() for n in (*NOMS, AGREGATEUR)}
    return {n: c.key.hex() for n, c in cles.items()}, {n: c.address for n, c in cles.items()}


class Modele(unittest.TestCase):
    def test_copie_conforme_et_sorties(self):
        import model as modele_docker
        self.assertEqual((ROOT / "docker/agent/model.py").read_bytes(), (ROOT / "src_fl/modele.py").read_bytes())
        a, b = MSCNN_BiLSTM_Attention(), modele_docker.MSCNN_BiLSTM_Attention()
        self.assertEqual(sum(p.numel() for p in b.parameters()), N_PARAMETRES)
        b.load_state_dict(a.state_dict(), strict=True)
        a.eval(), b.eval()
        x = torch.as_tensor(np.random.default_rng(0).normal(size=(8, 15, 39)), dtype=torch.float32)
        self.assertTrue(torch.equal(a(x), b(x)))

    @unittest.skipUnless((ROOT / "models/main_model.pth").exists(), "models/main_model.pth absent")
    def test_modele_initial_strict(self):
        import model as modele_docker
        modele_docker.MSCNN_BiLSTM_Attention().load_state_dict(
            torch.load(ROOT / "models/main_model.pth", map_location="cpu"), strict=True)


class SourceUnique(unittest.TestCase):
    def test_copies_identiques(self):
        for f in ("contracts.py", "voter.py"):
            self.assertEqual((ROOT / f"docker/agent/{f}").read_bytes(), (ROOT / f"docker/aggregator/{f}").read_bytes())
        self.assertEqual(Path(defenses.contrats.__file__).resolve(), (ROOT / "docker/agent/contracts.py").resolve())

    def test_voter_redirige_majorite_relative(self):
        import voter
        votes = {v: {c: "ACCEPT" for c in "abc" if c != v} for v in "abc"}
        self.assertEqual(set(voter.compute_consensus(votes, list("abc"), majority=3).values()), {"ACCEPTED"})
        self.assertEqual(voter.compute_consensus({"a": {"b": "ACCEPT"}, "b": {"a": "ACCEPT"}}, ["a", "b"]),
                         {"a": "ABSTAIN", "b": "ABSTAIN"})
        source = (ROOT / "docker/agent/voter.py").read_text(encoding="utf-8")
        self.assertNotIn(">= majority", source)

    def test_protocole_v2(self):
        vc = P.nouvelle_confiance()
        self.assertEqual((vc.vote.majority_mode, vc.controle_direction), ("relative", False))

    def test_detection_calculee(self):
        source = (ROOT / "docker/agent/agent.py").read_text(encoding="utf-8")
        self.assertNotIn('"jetson" in rejected', source)
        self.assertNotIn('"attack_type": "signflip"', source)

    def test_decider_identique_a_round(self):
        rng = np.random.default_rng(5)
        scores = {v: {c: float(rng.uniform(0.1, 0.9)) for c in NOMS if c != v} for v in NOMS}
        propres = {v: 0.8 for v in NOMS}
        a, b = P.nouvelle_confiance(), P.nouvelle_confiance()
        for _ in range(8):
            d1 = a.round(scores, propres)
            votes = {v: b.vote.cast_votes({c: scores[v][c] for c in b.actifs() if c != v}, propres[v])
                     for v in b.actifs()}
            d2 = b.decider(votes)
            self.assertEqual(json_canonique(d1), json_canonique(d2))


class Securite(unittest.TestCase):
    def setUp(self):
        self.cles, self.adresses = comptes()
        self.redis = MemoireRedis()
        self.rejets = []
        self.canaux = {n: Canal(self.redis, "test", Signataire(self.cles[n]), n, self.adresses, self.rejets.append,
                                attente_s=0.01) for n in self.cles}

    def test_safetensors_sans_pickle(self):
        etat = MSCNN_BiLSTM_Attention().state_dict()
        octets = serialiser(etat)
        self.assertNotIn(b"\x80\x04", octets[:8])                         # pas d'en-tete pickle
        recu = deserialiser(octets)
        self.assertTrue(all(torch.equal(etat[k], recu[k]) for k in etat))
        self.assertEqual(hash_modele(etat), hash_modele(recu))

    def test_message_valide(self):
        blob = serialiser(MSCNN_BiLSTM_Attention().state_dict())
        self.canaux["ESP32"].publier("update", 1, {"model_hash": "h"}, blob)
        recus = self.canaux[AGREGATEUR].attendre("update", 1, ["ESP32"], 1)
        self.assertEqual(recus["ESP32"][1], blob)
        self.assertEqual(self.rejets, [])

    def test_message_falsifie_refuse(self):
        self.canaux["ESP32"].publier("vote", 1, {"votes": {"RPi_3": "ACCEPT"}})
        cle = "fix3:test:vote:1"
        message = json.loads(self.redis.lrange(cle, 0, -1)[0])
        message["entete"]["votes"]["RPi_3"] = "REJECT"                  # contenu modifie apres signature
        self.redis._listes[cle] = [json.dumps(message).encode()]
        with self.assertRaises(TimeoutError):
            self.canaux[AGREGATEUR].attendre("vote", 1, ["ESP32"], 0.2)
        self.assertEqual(self.rejets[0]["raison"], "signature absente ou invalide")

    def test_signature_d_un_autre_agent_refusee(self):
        usurpateur = Canal(self.redis, "test", Signataire(self.cles["Gateway"]), "ESP32", self.adresses,
                           attente_s=0.01)                               # se presente comme ESP32, signe en Gateway
        usurpateur.publier("vote", 1, {"votes": {}})
        self.canaux["ESP32"].publier("vote", 1, {"votes": {}})          # le vrai message arrive ensuite
        recus = self.canaux[AGREGATEUR].attendre("vote", 1, ["ESP32"], 1)
        self.assertIn("ESP32", recus)
        self.assertEqual([r["raison"] for r in self.rejets], ["signature absente ou invalide"])

    def test_message_non_signe_refuse(self):
        entete = {"run": "test", "type": "vote", "round": 1, "emetteur": "ESP32", "votes": {}}
        self.redis.rpush("fix3:test:vote:1", json.dumps({"entete": entete, "signature": ""}))
        with self.assertRaises(TimeoutError):
            self.canaux[AGREGATEUR].attendre("vote", 1, ["ESP32"], 0.2)
        self.assertEqual(len(self.rejets), 1)

    def test_rejeu_round_precedent_refuse(self):
        self.canaux["ESP32"].publier("vote", 1, {"votes": {}})
        ancien = self.redis.lrange("fix3:test:vote:1", 0, -1)[0]
        self.redis.rpush("fix3:test:vote:2", ancien)                     # rejeu du message du round 1 au round 2
        with self.assertRaises(TimeoutError):
            self.canaux[AGREGATEUR].attendre("vote", 2, ["ESP32"], 0.2)
        self.assertEqual(self.rejets[0]["raison"], "run, type ou round different (rejeu)")

    def test_blob_altere_et_doublon(self):
        blob = serialiser({"w": torch.zeros(3)})
        entete = self.canaux["ESP32"].publier("update", 1, {"model_hash": "h"}, blob)
        self.canaux["ESP32"].publier("update", 1, {"model_hash": "h"}, blob)       # doublon
        recus = self.canaux[AGREGATEUR].attendre("update", 1, ["ESP32"], 1)
        self.assertIn("ESP32", recus)
        self.redis.set(f"fix3:test:blob:{entete['blob_sha256']}", b"altere")
        with self.assertRaises(TimeoutError):
            self.canaux["RPi_3"].attendre("update", 1, ["ESP32"], 0.2)
        raisons = [r["raison"] for r in self.rejets]
        self.assertIn("doublon", raisons)
        self.assertIn("blob absent ou altere", raisons)

    def test_signature_eth(self):
        s = Signataire(self.cles["ESP32"])
        entete = {"round": 3, "model_hash": "ab"}
        sig = s.signer(entete)
        self.assertTrue(signature_valide(entete, sig, self.adresses["ESP32"]))
        self.assertFalse(signature_valide(entete, sig, self.adresses["RPi_3"]))
        self.assertFalse(signature_valide(dict(entete, round=4), sig, self.adresses["ESP32"]))


class Merkle(unittest.TestCase):
    def contenu(self, r=1, vote="ACCEPT", global_hash="g" * 64):
        decision = {"consensus": {a: "ACCEPTED" for a in NOMS}, "confiance": {a: 1.0 for a in NOMS},
                    "nouveaux_exclus": [], "votants_insuffisants": []}
        votes = {v: {c: vote for c in NOMS if c != v} for v in NOMS}
        scores = {v: {c: 0.5 for c in NOMS if c != v} for v in NOMS}
        resume = {"acceptes": list(NOMS), "poids": {a: 0.2 for a in NOMS}, "aucun_accepte": False,
                  "global_hash": global_hash}
        return P.contenu_bloc(r, list(reversed(NOMS)), {a: "h" for a in NOMS}, votes, scores,
                              {v: 0.9 for v in NOMS}, decision, resume)

    def test_racine_canonique(self):
        a = P.construire_bloc(self.contenu(), P.GENESE)
        self.assertEqual(a, P.construire_bloc(self.contenu(), P.GENESE))           # deterministe
        self.assertEqual(a["contenu"]["actifs"], list(NOMS))                       # ordre canonique
        for autre in (self.contenu(r=2), self.contenu(vote="REJECT"), self.contenu(global_hash="f" * 64)):
            self.assertNotEqual(P.construire_bloc(autre, P.GENESE)["racine_merkle"], a["racine_merkle"])
        self.assertNotEqual(P.construire_bloc(self.contenu(), "1" * 64)["hash_bloc"], a["hash_bloc"])
        self.assertEqual(len(a["racine_merkle"]), 64)


class VerificationAgregation(unittest.TestCase):
    def test_refus_si_ecart(self):
        g = {"w": torch.zeros(2)}
        etats = {"ESP32": {"w": torch.ones(2)}, "RPi_3": {"w": torch.full((2,), 3.0)}}
        decision = {"acceptes": ["ESP32", "RPi_3"], "confiance": {"ESP32": 1.0, "RPi_3": 1.0},
                    "nb_accept": {"ESP32": 3, "RPi_3": 3}}
        global_, resume = P.agreger(decision, etats, g)
        P.verifier_global(decision, etats, g, dict(resume, round=1), serialiser(global_))
        with self.assertRaises(P.AgregationRefusee):
            P.verifier_global(decision, etats, g, dict(resume, poids={"ESP32": 0.9, "RPi_3": 0.1}), None)
        with self.assertRaises(P.AgregationRefusee):
            P.verifier_global(decision, etats, g, dict(resume, global_hash="0" * 64), None)
        with self.assertRaises(P.AgregationRefusee):
            P.verifier_global(decision, etats, g, resume, serialiser({"w": torch.ones(2)}))


# ---------------------------------------------------------------------------------- contrat (EVM local)
def compiler_contrat():
    from solcx import compile_standard
    source = (ROOT / "docker/besu/contracts/FLTrustRegistry.sol").read_text(encoding="utf-8")
    sortie = compile_standard({"language": "Solidity", "sources": {"FLTrustRegistry.sol": {"content": source}},
                               "settings": {"outputSelection": {"*": {"*": ["abi", "evm.bytecode"]}}}},
                              solc_version="0.8.19")
    c = sortie["contracts"]["FLTrustRegistry.sol"]["FLTrustRegistry"]
    return c["abi"], c["evm"]["bytecode"]["object"]


class ContratAligne(unittest.TestCase):
    """Decisions off-chain (VoteContract relatif + TrustContract, src_fl) = on-chain (FLTrustRegistry) round par round,
    avec 5, 4, 3 puis 2 actifs (exclusions provoquees) et des votes varies."""

    @classmethod
    def setUpClass(cls):
        from eth_tester import EthereumTester, PyEVMBackend
        from web3 import EthereumTesterProvider, Web3
        cls.abi, cls.bytecode = compiler_contrat()
        cls.w3 = Web3(EthereumTesterProvider(EthereumTester(PyEVMBackend())))

    def deployer(self):
        comptes_ = self.w3.eth.accounts
        self.agg, self.agents = comptes_[0], dict(zip(NOMS, comptes_[1:6]))
        Contrat = self.w3.eth.contract(abi=self.abi, bytecode=self.bytecode)
        tx = Contrat.constructor(list(self.agents.values()), list(NOMS), self.agg).transact({"from": self.agg})
        adresse = self.w3.eth.get_transaction_receipt(tx).contractAddress
        return self.w3.eth.contract(address=adresse, abi=self.abi)

    def jouer_round(self, contrat, r, actifs, votes):
        f = contrat.functions
        f.openRound(r).transact({"from": self.agg})
        for a in actifs:
            f.submitModelHash(r, bytes([1] * 32)).transact({"from": self.agents[a]})
        f.startVotingPhase(r).transact({"from": self.agg})
        for v in actifs:
            for c, d in votes[v].items():
                f.submitVote(r, self.agents[c], P.CODES_VOTE[d]).transact({"from": self.agents[v]})
        f.finalizeVoting(r).transact({"from": self.agg})
        f.registerGlobalModelHash(r, bytes([2] * 32), bytes([3] * 32)).transact({"from": self.agg})
        f.finalizeRound(r).transact({"from": self.agg})

    def test_table_de_cas(self):
        contrat = self.deployer()
        vc = P.nouvelle_confiance()
        rng = np.random.default_rng(11)
        cibles = ["Gateway", "Jetson_Nano", "RPi_3"]       # exclues successivement : 5 -> 4 -> 3 -> 2 actifs
        vus = set()
        r = 0
        while len(vc.actifs()) >= 2 and r < 40:
            r += 1
            actifs = vc.actifs()
            vus.add(len(actifs))
            cible = next((c for c in cibles if c in actifs), None)
            votes = {}
            for v in actifs:
                votes[v] = {}
                for c in actifs:
                    if c == v:
                        continue
                    if c == cible and len(actifs) >= 3:
                        votes[v][c] = "REJECT" if rng.random() < 0.85 else str(rng.choice(["ACCEPT", "ABSTAIN"]))
                    else:
                        votes[v][c] = str(rng.choice(["ACCEPT", "ACCEPT", "ABSTAIN", "REJECT"]))
            decision = vc.decider(votes)
            self.jouer_round(contrat, r, actifs, votes)
            for a in actifs:
                self.assertEqual(contrat.functions.getRoundDecision(r, self.agents[a]).call(),
                                 P.CODES_DECISION[decision["consensus"][a]], f"R{r} decision {a} ({len(actifs)} actifs)")
            for a in NOMS:
                self.assertAlmostEqual(contrat.functions.getTrust(self.agents[a]).call() / 1000.0,
                                       decision["confiance"][a], places=9, msg=f"R{r} confiance {a}")
                self.assertEqual(contrat.functions.isExcluded(self.agents[a]).call(), a in vc.exclus, f"R{r} {a}")
            if len(actifs) == 2:
                break
        self.assertEqual(vus, {5, 4, 3, 2})

    def test_moins_de_trois_actifs_sans_decision(self):
        """2 actifs : aucune decision ni changement de confiance, finalisation possible (round non bloque)."""
        contrat = self.deployer()
        vc = P.nouvelle_confiance()
        vc.exclus = {"RPi_Zero", "RPi_3", "Jetson_Nano"}
        f = contrat.functions
        r = 0
        for _ in range(6):                                  # exclure 3 agents on-chain (6 rejets chacun)
            for cibles in (["RPi_Zero", "RPi_3", "Jetson_Nano"],):
                r += 1
                actifs = [a for a in NOMS if not f.isExcluded(self.agents[a]).call()]
                votes = {v: {c: ("REJECT" if c in cibles else "ACCEPT") for c in actifs if c != v} for v in actifs}
                self.jouer_round(contrat, r, actifs, votes)
        actifs = [a for a in NOMS if not f.isExcluded(self.agents[a]).call()]
        self.assertEqual(actifs, ["ESP32", "Gateway"])
        r += 1
        votes = {"ESP32": {"Gateway": "REJECT"}, "Gateway": {"ESP32": "ACCEPT"}}
        decision = vc.decider(votes)
        avant = [f.getTrust(self.agents[a]).call() for a in actifs]
        self.jouer_round(contrat, r, actifs, votes)
        self.assertEqual(f.getRoundPhase(r).call(), 5)                       # FINALIZED
        self.assertEqual({a: f.getRoundDecision(r, self.agents[a]).call() for a in actifs},
                         {a: P.CODES_DECISION[decision["consensus"][a]] for a in actifs})
        self.assertEqual(set(decision["consensus"].values()), {"ABSTAIN"})
        self.assertEqual([f.getTrust(self.agents[a]).call() for a in actifs], avant)

    def test_limite_de_confiance_declaree(self):
        """Ecart connu : confiance flottante (Python) contre entiere (contrat) quand elle vaut exactement 0,2."""
        tc = defenses.contrats.TrustContract(0.05, 0.15, 0.2)
        t, entier = 1.0, 1000
        for d in "RAARRRRR":
            t = tc.update_scores({"x": t}, {"x": "ACCEPTED" if d == "A" else "REJECTED"})["x"]
            entier = min(1000, entier + 50) if d == "A" else max(0, entier - 150)
        self.assertEqual(entier, 200)
        self.assertLess(t, 0.2)                     # Python exclut (0,19999999999999998), le contrat non (200)

    def test_scenarios_fix3_hors_limite(self):
        for s in ("1att_bruit_gaussien_r1", "2att_collusion_r1", "1att_sign_flip_r1"):
            r = json.loads((ROOT / f"results/byzantin_v2/runs/{s}__Vote_Confiance_v2__s42.json")
                           .read_text(encoding="utf-8"))
            valeurs = {v for h in r["historique"] for v in h["confiance"].values()}
            self.assertFalse(any(abs(v - 0.2) < 1e-6 for v in valeurs), s)


# ------------------------------------------------------------------------- integration hors Docker
def chaine_locale():
    """EVM local (py-evm) partage par les 6 processus du test, acces serialise par un verrou."""
    from eth_tester import EthereumTester, PyEVMBackend
    from web3 import EthereumTesterProvider, Web3

    class ProviderVerrouille(EthereumTesterProvider):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self._verrou = threading.RLock()

        def make_request(self, method, params):
            with self._verrou:
                return super().make_request(method, params)

    provider = ProviderVerrouille(EthereumTester(PyEVMBackend()))
    return provider, (lambda: Web3(provider))


@unittest.skipUnless(os.environ.get("FIX3_INTEGRATION") == "1" and (SHARED / "manifeste.json").exists(),
                     "integration : FIX3_INTEGRATION=1 et docker/shared_v2 (v2_prepare_data.py)")
class Integration(unittest.TestCase):
    """5 agents + agregateur en threads, Redis en memoire, contrat FLTrustRegistry sur EVM local (py-evm) :
    2 rounds de 2att_collusion_r1 (graine 42). Decisions, scores et F1 VAL compares au JSON de simulation ;
    verification on-chain (v2_verify_onchain) et couts (v2_compare_sim) sur les sorties ; un message falsifie est
    injecte et doit etre refuse par les 6 processus."""
    SCENARIO, N_ROUNDS = "2att_collusion_r1", 2

    def test_deux_rounds_identiques_a_la_simulation(self):
        from fl_v2.chaine import ChaineBesu
        from fl_v2.runtime import Agent, Aggregateur, Contexte
        from v2_compare_sim import couts
        from v2_verify_onchain import dossier_processus, verifier_registres, verifier_scenario
        P.regler_torch(4)
        cles, adresses = comptes()
        redis = MemoireRedis()
        sc = P.charger_scenario(SHARED / "scenarios" / f"{self.SCENARIO}.json")
        sc["p"] = dataclasses.replace(sc["p"], n_rounds=self.N_ROUNDS)
        (ROOT / ".tmp_tests").mkdir(exist_ok=True)
        run = Path(tempfile.mkdtemp(dir=ROOT / ".tmp_tests"))     # dans la v2 (garde d'ecriture), ignore par git
        erreurs = []
        try:
            provider, nouveau_w3 = chaine_locale()
            w3 = nouveau_w3()
            for n in adresses:                                       # gas des comptes de test
                w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": adresses[n], "value": 10 ** 20})
            abi, bytecode = compiler_contrat()
            tx = w3.eth.contract(abi=abi, bytecode=bytecode).constructor(
                [adresses[n] for n in NOMS], list(NOMS), adresses[AGREGATEUR]).transact({"from": w3.eth.accounts[0]})
            contrat = {"contract_address": w3.eth.get_transaction_receipt(tx).contractAddress, "abi": abi}
            (run / "contract_deployed.json").write_text(json.dumps(contrat), encoding="utf-8")
            prix = 10 * w3.eth.gas_price

            def ctx(nom):
                sortie = run / dossier_processus(nom)
                sortie.mkdir(parents=True, exist_ok=True)
                chaine = ChaineBesu(None, run / "contract_deployed.json", cles[nom], nom, sortie / "transactions.jsonl",
                                    delai_s=600, w3=nouveau_w3(), prix_gaz=prix)
                return Contexte("integration", sc, SHARED, redis, cles[nom], adresses, sortie, chaine, delai_s=600)

            processus = [Aggregateur(ctx(AGREGATEUR))] + [Agent(n, ctx(n)) for n in NOMS]
            # message falsifie : se presente comme ESP32 au round 1, signe avec une cle inconnue
            faux = Canal(redis, "integration", Signataire(Account.create().key.hex()), "ESP32", adresses)
            faux.publier("update", 1, {"model_hash": "0" * 64}, serialiser({"w": torch.zeros(1)}))

            def lancer(p):
                try:
                    p.executer()
                except Exception as e:      # remonte dans le thread principal
                    erreurs.append(repr(e))
            threads = [threading.Thread(target=lancer, args=(p,)) for p in processus]
            for t in threads:
                t.start()
            for t in threads:
                t.join(900)
            self.assertEqual(erreurs, [])
            res = json.loads((run / "aggregateur" / "resultat.json").read_text(encoding="utf-8"))
            sim = json.loads((ROOT / sc["source"]).read_text(encoding="utf-8"))
            for h, s in zip(res["historique"], sim["historique"][:self.N_ROUNDS], strict=True):
                for cle in ("actifs", "malveillants", "consensus", "confiance", "exclus", "nouveaux_exclus",
                            "scores", "f1_propres", "val_f1"):
                    self.assertEqual(h[cle], s[cle], f"R{h['round']} {cle}")
                self.assertEqual(h["blocs_divergents"], [])
                self.assertEqual(h["controle_onchain"], {"verifie": True, "ecarts": []})
            registres = {n: json.loads((run / dossier_processus(n) / "registre.json").read_text(encoding="utf-8"))
                         for n in (*NOMS, AGREGATEUR)}
            self.assertEqual(len({json_canonique(r) for r in registres.values()}), 1)   # registres identiques
            self.assertEqual(verifier_registres(registres), (True, True))               # chainage, Merkle, hash
            import warnings
            with warnings.catch_warnings(record=True) as avertissements:
                warnings.simplefilter("always")
                verif = verifier_scenario(self.SCENARIO, run=run, w3=nouveau_w3(), adresses=adresses)
            self.assertEqual([str(w.message)[:80] for w in avertissements if "MismatchedABI" in str(w.message)
                              or "MismatchedABI" in w.category.__name__], [])
            self.assertTrue(verif["ok"], verif)
            lignes_tx, lignes_rounds, _ = couts(self.SCENARIO, run, res)
            par_type = {(l["round"], l["type_transaction"]): l["n_transactions"] for l in lignes_tx}
            for r in (1, 2):
                self.assertEqual({t: n for (rr, t), n in par_type.items() if rr == r},
                                 {"openRound": 1, "submitModelHash": 5, "startVotingPhase": 1, "submitVote": 20,
                                  "finalizeVoting": 1, "registerGlobalModelHash": 1, "finalizeRound": 1})
            self.assertTrue(all(l["octets_update"] > 0 for l in lignes_rounds))
            blobs_restants = [k for k in redis._donnees if ":blob:" in k]
            self.assertEqual(len(blobs_restants), 1)        # seul le blob du message falsifie (jamais accepte) reste
            rejets = [json.loads(l) for n in (*NOMS, AGREGATEUR)
                      if (run / dossier_processus(n) / "rejets.jsonl").exists()
                      for l in (run / dossier_processus(n) / "rejets.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertTrue(rejets and all(r["raison"] == "signature absente ou invalide" for r in rejets))
            print(f"integration : {len(rejets)} refus du message falsifie ; VAL R1-R2 = "
                  f"{[round(h['val_f1'], 4) for h in res['historique']]} ; {len(lignes_tx)} lignes de cout ; "
                  f"verification on-chain {verif['ok']}")
        finally:
            shutil.rmtree(run, ignore_errors=True)


class SimulationLinux(unittest.TestCase):
    """Reference de simulation sous Linux (docker/v2_sim_linux.ps1, fl_v2/sim_linux.py) et critere (a')."""

    SCENARIO = "2att_collusion_r1"

    def sim_nb07(self):
        chemin = ROOT / "results" / "byzantin_v2" / "runs" / f"{self.SCENARIO}__{P.DEFENSE}__s42.json"
        if not chemin.exists():
            self.skipTest(f"{chemin.name} absent")
        return json.loads(chemin.read_text(encoding="utf-8"))

    def test_compose_lecture_seule_sans_reseau(self):
        import yaml
        compose = yaml.safe_load((ROOT / "docker" / "docker-compose-sim-linux.yml").read_text(encoding="utf-8"))
        s = compose["services"]["sim-linux"]
        self.assertEqual((compose["name"], s["image"], s["network_mode"]),
                         ("pfe-v2-sim-linux", "pfe-v2-fix3-runtime:latest", "none"))
        agents = yaml.safe_load((ROOT / "docker" / "docker-compose-fix3.yml").read_text(encoding="utf-8"))
        self.assertEqual(s["environment"]["TORCH_THREADS"],
                         agents["services"]["agent-esp32"]["environment"]["TORCH_THREADS"])
        ecriture = [v for v in s["volumes"] if not v.endswith(":ro")]
        self.assertEqual(ecriture, ["../results/byzantin_v2_linux:/sortie"])        # seule sortie, jamais byzantin_v2
        self.assertFalse([v for v in s["volumes"] if "secrets" in v or ".key" in v or ".env" in v])

    def test_sortie_nb07_refusee(self):
        from fl_v2.sim_linux import verifier_sortie
        with self.assertRaises(PermissionError):
            verifier_sortie(ROOT / "results" / "byzantin_v2")
        self.assertEqual(verifier_sortie(ROOT / "results" / "byzantin_v2_linux").name, "byzantin_v2_linux")

    def test_critere_a_prime(self):
        import copy
        from v2_compare_sim import critere_a_prime
        sim = self.sim_nb07()
        docker = copy.deepcopy(sim)
        ok, lignes, motif = critere_a_prime(sim, copy.deepcopy(sim), docker)
        self.assertTrue(ok, motif)
        self.assertEqual(len(lignes), len(sim["historique"]))
        self.assertFalse(critere_a_prime(sim, None, docker)[0])                       # simulation Linux absente
        for modifier in (
                lambda l: l["historique"][4].update(val_f1=float(np.nextafter(l["historique"][4]["val_f1"], 1.0))),
                lambda l: l["historique"][0]["consensus"].update(ESP32="REJECTED" if l["historique"][0]["consensus"]
                                                                 ["ESP32"] != "REJECTED" else "ACCEPTED"),
                lambda l: l["historique"].pop(),
                lambda l: l.update(round_exclusion_tous=99),
                lambda l: l["parametres"].update(n_rounds=2)):
            linux = copy.deepcopy(sim)
            modifier(linux)
            self.assertFalse(critere_a_prime(sim, linux, docker)[0])                  # 1 ulp suffit a echouer

    @unittest.skipUnless(os.environ.get("FIX3_INTEGRATION") == "1" and (SHARED / "manifeste.json").exists(),
                         "integration : FIX3_INTEGRATION=1, apres docker/v2_prepare_data.py")
    def test_un_round_hote_identique_nb07(self):
        """Pilote de la simulation Linux execute sur l'hote (Windows, comme NB07 v2) : round 1 identique bit a bit
        au JSON de NB07 v2, indices et modele de depart verifies contre shared_v2 ; N_ROUNDS=1 (reserve aux tests)
        donne d'autres parametres, que le critere (a') refuse."""
        import subprocess
        from v2_compare_sim import critere_a_prime
        sim = self.sim_nb07()
        (ROOT / ".tmp_tests").mkdir(exist_ok=True)
        sortie = Path(tempfile.mkdtemp(dir=ROOT / ".tmp_tests"))
        try:
            env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(ROOT), str(ROOT / "docker")]),
                       DONNEES=str(SHARED), V2_DATA=str(ROOT / "data" / "processed"), V2_MODELS=str(ROOT / "models"),
                       SORTIE=str(sortie), SCENARIOS=self.SCENARIO, TORCH_THREADS="4", N_ROUNDS="1")
            p = subprocess.run([sys.executable, "-B", "-m", "fl_v2.sim_linux"], env=env, cwd=ROOT,
                               capture_output=True, text=True, timeout=900)
            self.assertEqual(p.returncode, 0, p.stdout[-2000:] + p.stderr[-3000:])
            self.assertIn("| threads 4 (interop 1)", p.stdout)
            r = json.loads((sortie / "runs" / f"{self.SCENARIO}__{P.DEFENSE}__s42.json").read_text(encoding="utf-8"))
            h, h_sim = r["historique"][0], sim["historique"][0]
            for cle in ("consensus", "confiance", "exclus", "nouveaux_exclus", "scores", "f1_propres", "val_f1",
                        "actifs", "malveillants"):
                self.assertEqual(h[cle], h_sim[cle], cle)
            self.assertEqual(r["attaquants"], sim["attaquants"])
            environnement = json.loads((sortie / "environnement.json").read_text(encoding="utf-8"))
            self.assertEqual(environnement["environnement"]["threads"], 4)
            self.assertFalse(critere_a_prime(sim, r, sim)[0])                            # n_rounds = 1 : refuse
        finally:
            shutil.rmtree(sortie, ignore_errors=True)
