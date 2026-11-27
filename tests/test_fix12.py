"""Tests : registre.json ecrit de facon atomique a la fin de chaque round, aucun autre changement.

Lancement depuis la racine (env_v2) : python -B -m unittest tests.test_fix12 -v
Integration (3 rounds de 2att_collusion_r1, donnees reelles, Redis en memoire, sans chaine, environ 2 min) :
  FIX12_INTEGRATION=1 python -B -m unittest tests.test_fix12.PlusieursRounds -v   (apres docker/v2_prepare_data.py)
Votes groupes du mode de demonstration, 2 rounds sur EVM locale, comparaison a NB07 v2 (environ 1 min 30) :
  FIX12_INTEGRATION=1 FIX3_INTEGRATION=1 python -B -m unittest tests.test_fix12.IntegrationVotesGroupes -v
"""
import dataclasses
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docker"))
sys.path.insert(0, str(ROOT / "docker" / "agent"))

from eth_account import Account  # noqa: E402

from tests import test_fix3  # noqa: E402
from fl_v2 import protocole as P, runtime  # noqa: E402
from fl_v2.chaine import ChaineBesu  # noqa: E402
from fl_v2.identites import AGREGATEUR, NOMS  # noqa: E402
from fl_v2.runtime import Agent, Aggregateur, Contexte, Processus  # noqa: E402
from fl_v2.transport import MemoireRedis  # noqa: E402
from v2_verify_onchain import dossier_processus, verifier_registres  # noqa: E402

SHARED = ROOT / "docker" / "shared_v2"


class Bouchon(Processus):
    """Seules les ecritures du processus sont testees : ni cle, ni donnees, ni canal."""

    def __init__(self, sortie, registre):
        self.ctx = SimpleNamespace(sortie=Path(sortie))
        self.registre, self.r, self.lignes, self.mesures = registre, 1, [], []
        self.signataire = SimpleNamespace(durees_ms=[])
        self.canal = SimpleNamespace(durees_verif_ms=[], octets_emis={})

    def log(self, texte):
        self.lignes.append(texte)


def contenu(registre):
    return json.dumps(registre, indent=1).encode("utf-8")


class EcritureAtomique(unittest.TestCase):
    def setUp(self):
        self.dossier = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, self.dossier, ignore_errors=True)
        self.fichier = self.dossier / "registre.json"

    def test_memes_octets_que_l_ancienne_ecriture(self):
        """Le fichier final garde exactement le format d'avant (json.dumps, indent=1), lu par tous les outils du run."""
        reg = [{"index": 1, "contenu": {"a": 0.5367666205352231}, "hash_bloc": "ab"}]
        sha = Bouchon(self.dossier, reg).ecrire_registre()
        self.assertEqual(self.fichier.read_bytes(), contenu(reg))
        self.assertEqual(sha, hashlib.sha256(contenu(reg)).hexdigest())
        self.assertEqual([p.name for p in self.dossier.iterdir()], ["registre.json"])

    def test_journal_de_fin_de_round(self):
        b = Bouchon(self.dossier, [{"index": 1}, {"index": 2}])
        b.r = 2
        b.registre_du_round()
        self.assertEqual(b.lignes, [f"R02 registre.json ecrit : 2 bloc(s), sha256 "
                                    f"{hashlib.sha256(self.fichier.read_bytes()).hexdigest()}"])

    def test_terminer_ecrit_le_meme_fichier(self):
        reg = [{"index": 1}]
        b = Bouchon(self.dossier, reg)
        b.registre_du_round()
        avant = self.fichier.read_bytes()
        b.terminer()
        self.assertEqual(self.fichier.read_bytes(), avant)
        self.assertTrue((self.dossier / "mesures.json").exists())
        self.assertEqual(b.lignes[1:], [])                            # terminer() n'ajoute pas de ligne de round

    def test_nouvelles_tentatives_si_le_remplacement_est_refuse(self):
        reel = os.replace
        erreurs = [PermissionError("lecteur"), OSError("occupe")]

        def replace(a, b):
            if erreurs:
                raise erreurs.pop(0)
            reel(a, b)
        reg = [{"index": 1}]
        with mock.patch.object(runtime.os, "replace", replace), mock.patch.object(runtime, "PAUSE_REGISTRE_S", 0):
            Bouchon(self.dossier, reg).ecrire_registre()
        self.assertEqual(self.fichier.read_bytes(), contenu(reg))

    def test_un_echec_n_arrete_jamais_ni_le_round_ni_la_fin_du_run(self):
        """Fin de round et fin de run : ligne de journal, ancien fichier intact (decision du 01/11/2026 pour terminer())."""
        ancien = [{"index": 1}]
        b = Bouchon(self.dossier, ancien)
        b.ecrire_registre()
        b.registre = [{"index": 1}, {"index": 2}]
        with mock.patch.object(runtime.os, "replace", side_effect=PermissionError("lecteur")), \
                mock.patch.object(runtime, "PAUSE_REGISTRE_S", 0):
            b.r = 2
            b.registre_du_round()
            self.assertIn("R02 registre.json non ecrit : PermissionError", b.lignes[-1])
            self.assertEqual(self.fichier.read_bytes(), contenu(ancien))
            b.terminer()
            self.assertEqual(b.lignes[-1], "registre.json non ecrit en fin de run : PermissionError lecteur")
            self.assertEqual(self.fichier.read_bytes(), contenu(ancien))

    def test_fin_de_run_un_echec_d_ecriture_est_journalise_et_mesures_ecrites(self):
        b = Bouchon(self.dossier, [{"index": 1}])
        with mock.patch("os.replace", side_effect=PermissionError("refus")), mock.patch.object(runtime, "PAUSE_REGISTRE_S", 0):
            b.terminer()
        self.assertEqual(b.lignes, ["registre.json non ecrit en fin de run : PermissionError refus"])
        self.assertTrue((Path(self.dossier) / "mesures.json").exists())

    def test_fin_de_run_sans_echec_ecrit_le_registre_sans_rien_journaliser(self):
        b = Bouchon(self.dossier, [{"index": 1}])
        b.terminer()
        self.assertEqual(b.lignes, [])
        self.assertEqual(self.fichier.read_bytes(), contenu([{"index": 1}]))

    def test_lecteur_en_continu_jamais_de_fichier_a_moitie_ecrit(self):
        """Un lecteur tourne pendant 200 reecritures d'un registre qui grandit : JSON toujours complet, et blocs lus jamais
        en recul (ancien ou nouveau contenu seulement). Un refus d'ouverture du lecteur est compte, jamais un contenu. Sur
        NTFS, ce lecteur en boucle serree peut epuiser les essais de os.replace (2 executions sur 60, jamais dans un vrai
        run) : l'echec est compte et borne ; dans le runtime, registre_du_round() le journalise."""
        bloc = {"index": 0, "contenu": {"x": "y" * 4000}}
        reg, fini, lus, incomplets, refus = [], threading.Event(), [], [], [0]
        ecritures_refusees = 0

        def lecteur():
            while not fini.is_set():
                try:
                    brut = self.fichier.read_bytes()
                except FileNotFoundError:
                    continue
                except OSError:
                    refus[0] += 1
                    continue
                try:
                    lus.append(len(json.loads(brut)))
                except ValueError:
                    incomplets.append(len(brut))
        t = threading.Thread(target=lecteur)
        t.start()
        b = Bouchon(self.dossier, reg)
        try:
            for i in range(200):
                reg.append({**bloc, "index": i})
                try:
                    b.ecrire_registre()
                except PermissionError:
                    ecritures_refusees += 1
        finally:
            fini.set()
            t.join(30)
        self.assertEqual(incomplets, [])
        self.assertGreater(len(lus), 0)
        self.assertEqual(lus, sorted(lus))
        self.assertLess(ecritures_refusees, 10)
        print(f"\n200 reecritures : {len(lus)} lectures completes, 0 incomplete, {refus[0]} refus d'ouverture, {ecritures_refusees} ecriture(s) refusee(s)")

    @unittest.skipUnless(sys.platform == "win32", "partage de fichier propre a Windows")
    def test_fichier_tenu_ouvert_par_un_lecteur_windows(self):
        """Le cas reel : la console Windows tient registre.json ouvert au moment du remplacement."""
        ancien, nouveau = [{"index": 1}], [{"index": 1}, {"index": 2}]
        b = Bouchon(self.dossier, ancien)
        b.ecrire_registre()
        b.registre = nouveau
        h = open(self.fichier, "rb")
        threading.Timer(0.5, h.close).start()
        b.ecrire_registre()
        self.assertEqual(self.fichier.read_bytes(), contenu(nouveau))


class VotesGroupes(unittest.TestCase):
    """Meme etat de contrat et memes transactions que voter() appele vote par vote : seule l'attente des recus change."""

    def monde(self):
        from web3 import EthereumTesterProvider, Web3
        w3 = Web3(EthereumTesterProvider())
        for n, c in self.comptes.items():
            w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": c.address, "value": 10 ** 20})
        art = json.loads((ROOT / "demo_lab" / "assets" / "FLTrustRegistry_session.json").read_text(encoding="utf-8"))
        tx = w3.eth.contract(abi=art["abi"], bytecode=art["bytecode"]).constructor(
            [self.comptes[n].address for n in NOMS], list(NOMS), self.comptes[AGREGATEUR].address).transact({"from": w3.eth.accounts[0]})
        adresse = w3.eth.get_transaction_receipt(tx).contractAddress
        dossier = Path(tempfile.mkdtemp(prefix="fix12_"))
        self.addCleanup(shutil.rmtree, dossier, ignore_errors=True)
        (dossier / "contrat.json").write_text(json.dumps({"contract_address": adresse, "abi": art["abi"]}), encoding="utf-8")
        chaines = {n: ChaineBesu(None, dossier / "contrat.json", self.comptes[n].key.hex(), n, dossier / f"{n}.jsonl", delai_s=60, w3=w3,
                                 prix_gaz=10 * w3.eth.gas_price) for n in (*NOMS, AGREGATEUR)}
        chaines[AGREGATEUR].ouvrir_round(1)
        for i, n in enumerate(NOMS):
            chaines[n].soumettre_hash(1, f"{i + 1:064x}")
        chaines[AGREGATEUR].ouvrir_vote(1)
        return w3, chaines, dossier

    def votes_de(self, n):
        return [(self.comptes[c].address, P.CODES_VOTE["ACCEPT" if i % 2 else "REJECT"]) for i, c in enumerate(NOMS) if c != n]

    def setUp(self):
        self.comptes = {n: Account.create() for n in (*NOMS, AGREGATEUR)}

    def test_memes_transactions_meme_etat_que_vote_par_vote(self):
        w3a, a, da = self.monde()
        w3b, b, db = self.monde()
        for n in NOMS:
            for adresse, code in self.votes_de(n):
                a[n].voter(1, adresse, code)
            b[n].voter_groupe(1, self.votes_de(n))
        for n in NOMS:
            lignes_a = [json.loads(x) for x in (da / f"{n}.jsonl").read_text(encoding="utf-8").splitlines()]
            lignes_b = [json.loads(x) for x in (db / f"{n}.jsonl").read_text(encoding="utf-8").splitlines()]
            self.assertEqual([sorted(x) for x in lignes_a], [sorted(x) for x in lignes_b])
            self.assertEqual(len(lignes_b), 5)                          # le hash du modele, puis 4 votes
            champs = ("type", "round", "emetteur", "gas_utilise", "statut", "octets_calldata")
            self.assertEqual([[x[k] for k in champs] for x in lignes_a], [[x[k] for k in champs] for x in lignes_b])
            txa = [w3a.eth.get_transaction(x["tx_hash"]) for x in lignes_a]
            txb = [w3b.eth.get_transaction(x["tx_hash"]) for x in lignes_b]
            for k in ("input", "nonce", "gas", "gasPrice", "from"):
                self.assertEqual([x[k] for x in txa], [x[k] for x in txb], f"{n} {k}")
            self.assertEqual([x["nonce"] for x in txb], list(range(txb[0]["nonce"], txb[0]["nonce"] + len(txb))))
            self.assertGreater(b[n].duree_s, 0)
        fa, fb = a[NOMS[0]].contrat.functions, b[NOMS[0]].contrat.functions
        self.assertEqual(fa.roundVoteCount(1).call(), fb.roundVoteCount(1).call())
        for v in NOMS:
            for c in NOMS:
                if v != c:
                    self.assertEqual(fa.getVote(1, self.comptes[v].address, self.comptes[c].address).call(),
                                     fb.getVote(1, self.comptes[v].address, self.comptes[c].address).call())
        a[AGREGATEUR].finaliser_vote(1)
        b[AGREGATEUR].finaliser_vote(1)
        for n in NOMS:
            self.assertEqual(fa.getRoundDecision(1, self.comptes[n].address).call(), fb.getRoundDecision(1, self.comptes[n].address).call())
            self.assertEqual(fa.getTrust(self.comptes[n].address).call(), fb.getTrust(self.comptes[n].address).call())

    def test_tous_les_envois_avant_le_premier_recu(self):
        _, chaines, _ = self.monde()
        c = chaines["ESP32"]
        ordre, envoi, attente = [], c.w3.eth.send_raw_transaction, c.w3.eth.wait_for_transaction_receipt

        def envoyer(*a, **k):
            ordre.append("envoi")
            return envoi(*a, **k)

        def attendre(*a, **k):
            ordre.append("recu")
            return attente(*a, **k)
        with mock.patch.object(c.w3.eth, "send_raw_transaction", envoyer), mock.patch.object(c.w3.eth, "wait_for_transaction_receipt", attendre):
            c.voter_groupe(1, self.votes_de("ESP32"))
        self.assertEqual(ordre, ["envoi"] * 4 + ["recu"] * 4)

    def test_recu_annule_arrete_comme_vote_par_vote(self):
        _, chaines, _ = self.monde()
        c = chaines["ESP32"]
        faux = SimpleNamespace(blockNumber=1, gasUsed=1, status=0)
        with mock.patch.object(c.w3.eth, "wait_for_transaction_receipt", return_value=faux), self.assertRaises(RuntimeError):
            c.voter_groupe(1, self.votes_de("ESP32"))

    def test_une_seule_adresse_rpc(self):
        """L'envoi aux RPC des 4 validateurs a ete retire (aucun gain mesure) : les transactions ne partent que vers BESU_RPC_URL."""
        texte = (ROOT / "docker" / "fl_v2" / "chaine.py").read_text(encoding="utf-8")
        self.assertEqual(texte.count("send_raw_transaction"), 2)
        self.assertNotIn("SUPPLEMENTAIRES", (ROOT / "docker" / "fl_v2" / "runtime.py").read_text(encoding="utf-8"))

    def test_description_de_la_bibliotheque_openmp(self):
        with mock.patch.dict(os.environ, {"OMP_WAIT_POLICY": "PASSIVE", "GOMP_SPINCOUNT": "0", "KMP_BLOCKTIME": "0"}):
            texte = P.description_parallele()
        self.assertIn("OMP_WAIT_POLICY=PASSIVE GOMP_SPINCOUNT=0 KMP_BLOCKTIME=0", texte)
        self.assertRegex(texte, r"^parallele \| OpenMP \[.*\] \| .* \| \d+ threads$")

    def test_le_chemin_par_defaut_ne_change_pas(self):
        """Sans VOTES_GROUPES (run normal, compose du runtime v2) : voter() pour chaque vote, jamais voter_groupe()."""
        votes = {"RPi_Zero": "ACCEPT", "RPi_3": "REJECT", "Jetson_Nano": "ACCEPT", "Gateway": "ABSTAIN"}
        for valeur, groupe in (({}, False), ({"VOTES_GROUPES": "0"}, False), ({"VOTES_GROUPES": "1"}, True)):
            a = Agent.__new__(Agent)
            a.r, a.nom, a.vc, a.sc = 1, "ESP32", None, None
            a.rc = {"actif": True, "actifs": list(NOMS), "scores": {}, "propre": 0.5}
            a.ctx = SimpleNamespace(adresses={n: f"adr-{n}" for n in NOMS})
            a.chaine = mock.MagicMock(actif=True)
            a.canal = mock.MagicMock()
            env = {k: v for k, v in os.environ.items() if k != "VOTES_GROUPES"}
            with mock.patch.dict(os.environ, {**env, **valeur}, clear=True), mock.patch.object(P, "voter", return_value=votes):
                a.etape_vote()
            attendu = [("adr-RPi_Zero", 1), ("adr-RPi_3", 2), ("adr-Jetson_Nano", 1), ("adr-Gateway", 3)]
            if groupe:
                a.chaine.voter_groupe.assert_called_once_with(1, attendu)
                a.chaine.voter.assert_not_called()
            else:
                self.assertEqual([c.args for c in a.chaine.voter.call_args_list], [(1, *x) for x in attendu])
                a.chaine.voter_groupe.assert_not_called()
            a.canal.publier.assert_called_once()


@unittest.skipUnless(os.environ.get("FIX12_INTEGRATION") == "1" and (SHARED / "manifeste.json").exists(),
                     "integration : FIX12_INTEGRATION=1 et docker/shared_v2 (v2_prepare_data.py)")
class IntegrationVotesGroupes(test_fix3.Integration):
    """Le test d'integration du runtime v2 tel quel (2 rounds, EVM locale, decisions, scores et F1 VAL = NB07 v2, verification
    on-chain, couts), avec VOTES_GROUPES=1."""

    def setUp(self):
        patch = mock.patch.dict(os.environ, {"VOTES_GROUPES": "1"})
        patch.start()
        self.addCleanup(patch.stop)


@unittest.skipUnless(os.environ.get("FIX12_INTEGRATION") == "1" and (SHARED / "manifeste.json").exists(),
                     "integration : FIX12_INTEGRATION=1 et docker/shared_v2 (v2_prepare_data.py)")
class PlusieursRounds(unittest.TestCase):
    """5 agents + agregateur en threads, le vrai code des rounds, sur 3 rounds de 2att_collusion_r1 (graine 42). Un lecteur
    observe les 6 registre.json pendant le run : chaque etat intermediaire = debut du registre final, avant la fin du
    run. Decisions, scores et F1 VAL = simulation NB07 v2 (meme plateforme) : la modification ne change aucun calcul."""
    SCENARIO, N_ROUNDS = "2att_collusion_r1", 3

    def test_registre_de_chaque_round_pendant_le_run(self):
        P.regler_torch(4)
        comptes = {n: Account.create() for n in (*NOMS, AGREGATEUR)}
        adresses = {n: c.address for n, c in comptes.items()}
        redis = MemoireRedis()
        sc = P.charger_scenario(SHARED / "scenarios" / f"{self.SCENARIO}.json")
        sc["p"] = dataclasses.replace(sc["p"], n_rounds=self.N_ROUNDS)
        (ROOT / ".tmp_tests").mkdir(exist_ok=True)
        run = Path(tempfile.mkdtemp(dir=ROOT / ".tmp_tests"))
        procs = (*NOMS, AGREGATEUR)
        try:
            def ctx(nom):
                sortie = run / dossier_processus(nom)
                sortie.mkdir(parents=True, exist_ok=True)
                return Contexte("integration", sc, SHARED, redis, comptes[nom].key.hex(), adresses, sortie, delai_s=900)

            processus = [Aggregateur(ctx(AGREGATEUR))] + [Agent(n, ctx(n)) for n in NOMS]
            erreurs, fini, vus, incomplets = [], threading.Event(), {}, []

            def observer():
                while not fini.is_set():
                    for p in procs:
                        try:
                            brut = (run / dossier_processus(p) / "registre.json").read_bytes()
                        except OSError:
                            continue
                        try:
                            n = len(json.loads(brut))
                        except ValueError:
                            incomplets.append(p)
                            continue
                        if (p, n) not in vus:
                            vus[(p, n)] = {"brut": brut, "t": time.time(),
                                           "fin_de_run": (run / "aggregateur" / "resultat.json").exists()}
                    time.sleep(0.05)

            def lancer(p):
                try:
                    p.executer()
                except Exception as e:
                    erreurs.append(repr(e))
            threads = [threading.Thread(target=lancer, args=(p,)) for p in processus]
            obs = threading.Thread(target=observer)
            obs.start()
            for t in threads:
                t.start()
            for t in threads:
                t.join(900)
            fini.set()
            obs.join(30)
            self.assertEqual(erreurs, [])
            self.assertEqual(incomplets, [])
            registres = {n: json.loads((run / dossier_processus(n) / "registre.json").read_text(encoding="utf-8"))
                         for n in procs}
            self.assertEqual(verifier_registres(registres), (True, True))
            final = registres[AGREGATEUR]
            self.assertEqual(len(final), self.N_ROUNDS)
            for p in procs:
                journal = (run / dossier_processus(p) / "journal.log").read_text(encoding="utf-8")
                for n in range(1, self.N_ROUNDS + 1):
                    attendu = contenu(final[:n])
                    self.assertEqual(vus[(p, n)]["brut"], attendu, f"{p} : registre vu a {n} bloc(s)")
                    self.assertFalse(vus[(p, n)]["fin_de_run"] and n < self.N_ROUNDS, f"{p} R{n} vu apres la fin du run")
                    self.assertIn(f"R{n:02d} registre.json ecrit : {n} bloc(s), sha256 "
                                  f"{hashlib.sha256(attendu).hexdigest()}", journal)
                self.assertLess(vus[(p, 1)]["t"], vus[(p, 2)]["t"])
                self.assertEqual(sorted(x.name for x in (run / dossier_processus(p)).glob("registre.json*")),
                                 ["registre.json"])
            res = json.loads((run / "aggregateur" / "resultat.json").read_text(encoding="utf-8"))
            sim = json.loads((ROOT / sc["source"]).read_text(encoding="utf-8"))
            for h, s in zip(res["historique"], sim["historique"][:self.N_ROUNDS], strict=True):
                for cle in ("actifs", "malveillants", "consensus", "confiance", "exclus", "nouveaux_exclus",
                            "scores", "f1_propres", "val_f1"):
                    self.assertEqual(h[cle], s[cle], f"R{h['round']} {cle}")
            print(f"\n{self.N_ROUNDS} rounds : {len(vus)} etats de registre observes pendant le run, 0 incomplet ; "
                  f"VAL = NB07 v2 {[round(h['val_f1'], 4) for h in res['historique']]}")
        finally:
            shutil.rmtree(run, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
