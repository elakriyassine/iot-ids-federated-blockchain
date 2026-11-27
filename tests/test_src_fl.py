"""Tests de src_fl (attaques, defenses, protocole des agents Docker, simulation NB07 v2).

Lancement depuis la racine : python -B -m unittest tests.test_src_fl -v
"""
import importlib.util
import os
import pickle
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src_fl import attaques, defenses, simulation  # noqa: E402
from src_fl.modele import MSCNN_BiLSTM_Attention, N_PARAMETRES  # noqa: E402
from src_fl.partitions import CLIENTS  # noqa: E402


def etat(*valeurs):
    return {"w": torch.tensor(valeurs, dtype=torch.float32), "n": torch.tensor(3, dtype=torch.long)}


class Attaques(unittest.TestCase):
    def test_config_unique(self):
        self.assertEqual(attaques.SIGN_FLIP_FACTEUR, 5.0)
        self.assertEqual(attaques.CONFIG_PATH.name, "config_byzantin.json")

    def test_sign_flip_dict_et_tenseur(self):
        g, w = etat(1.0, 2.0), etat(2.0, 0.0)
        r = attaques.sign_flip(g, w)
        self.assertTrue(torch.allclose(r["w"], torch.tensor([1.0 - 5.0, 2.0 + 10.0])))
        self.assertEqual(int(r["n"]), 3)
        self.assertTrue(torch.allclose(attaques.sign_flip(g["w"], w["w"], facteur=1.0), torch.tensor([0.0, 4.0])))

    def test_bruit_gaussien(self):
        g = {"w": torch.zeros(200_000)}
        a = attaques.bruit_gaussien(g, generator=torch.Generator().manual_seed(1))
        b = attaques.bruit_gaussien(g, generator=torch.Generator().manual_seed(1))
        self.assertTrue(torch.equal(a["w"], b["w"]))
        self.assertAlmostEqual(float(a["w"].std()), attaques.BRUIT_SIGMA, places=2)

    def test_inversion_etiquettes(self):
        y = np.arange(34)
        self.assertTrue(np.array_equal(attaques.inverser_etiquettes(y, 34), y[::-1]))
        self.assertTrue(np.array_equal(attaques.inverser_etiquettes(attaques.inverser_etiquettes(y, 34), 34), y))

    def test_on_off(self):
        motif = [attaques.on_off_malveillant(r, 4, 2) for r in range(1, 11)]
        self.assertEqual(motif, [False, False, False, True, True, False, False, True, True, False])
        self.assertTrue(attaques.attaque_active("sign_flip", 7, 4))
        self.assertFalse(attaques.attaque_active("on_off", 7, 4))

    def test_alie(self):
        self.assertAlmostEqual(attaques.alie_z(5, 1), 0.2533, places=4)
        self.assertAlmostEqual(attaques.alie_z(5, 2), 0.8416, places=4)
        honnetes = [etat(1.0, 0.0), etat(3.0, 0.0)]
        r = attaques.alie(honnetes, 5, 1, z=1.0)
        self.assertTrue(torch.allclose(r["w"], torch.tensor([2.0 - 1.0, 0.0])))
        with self.assertRaises(ValueError):
            attaques.alie([etat(1.0)], 5, 1)

    def test_votes_collusion(self):
        v = attaques.votes_collusion("a", ["a", "b", "c", "d"], {"a", "b"})
        self.assertEqual(v, {"b": "ACCEPT", "c": "REJECT", "d": "REJECT"})


class Defenses(unittest.TestCase):
    def test_code_docker(self):
        self.assertEqual(Path(defenses.contrats.__file__).resolve(), (ROOT / "docker/agent/contracts.py").resolve())
        self.assertIn("trust_scores[agent_id]", defenses.WEIGHTED_AGGREGATE_SOURCE)
        self.assertIn("accept_vote_counts[agent_id]", defenses.WEIGHTED_AGGREGATE_SOURCE)
        p = attaques.CONFIG["protocole_agents"]
        self.assertEqual((p["recompense"], p["penalite"], p["seuil_exclusion"]), (0.05, 0.15, 0.2))

    def test_fedavg(self):
        r, _ = defenses.fedavg([etat(0.0), etat(4.0)], [3, 1])
        self.assertTrue(torch.allclose(r["w"], torch.tensor([1.0])))

    def test_krum(self):
        etats = [etat(0.0, 0.0), etat(0.1, 0.0), etat(0.0, 0.1), etat(0.1, 0.1), etat(50.0, 50.0)]
        r, info = defenses.krum(etats, 1)
        self.assertTrue(info["krum_valide"])
        self.assertNotEqual(info["krum_choisi"], 4)
        _, info2 = defenses.krum(etats, 2)
        self.assertFalse(info2["krum_valide"])
        self.assertIn("hors garantie", info2["avertissement"])

    def test_mediane_et_tronquee(self):
        etats = [etat(float(v)) for v in (1, 2, 3, 4, 100)]
        self.assertEqual(float(defenses.mediane(etats)[0]["w"]), 3.0)
        self.assertAlmostEqual(float(defenses.moyenne_tronquee(etats, 1)[0]["w"]), 3.0)
        r, info = defenses.moyenne_tronquee(etats, 2)
        self.assertEqual(float(r["w"]), 3.0)
        self.assertIsNotNone(info["avertissement"])
        with self.assertRaises(ValueError):
            defenses.moyenne_tronquee(etats, 3)

    @staticmethod
    def _scores(rng, attaquants=(), f1_att=0.05):
        scores, propres = {}, {}
        for v in CLIENTS:
            propres[v] = f1_att if v in attaquants else 0.75 + 0.1 * rng.random()
            scores[v] = {c: (f1_att if c in attaquants else 0.6 + 0.3 * rng.random()) for c in CLIENTS if c != v}
        return scores, propres

    def test_zero_attaquant_aucune_exclusion(self):
        rng = np.random.default_rng(0)
        vc = defenses.VoteConfiance(CLIENTS)
        for _ in range(30):
            d = vc.round(*self._scores(rng))
            self.assertEqual(sorted(d["acceptes"]), sorted(CLIENTS))
        self.assertEqual(vc.exclus, set())
        self.assertTrue(all(t == 1.0 for t in vc.confiance.values()))

    def test_attaquant_exclu_apres_six_rejets(self):
        rng = np.random.default_rng(1)
        vc = defenses.VoteConfiance(CLIENTS)
        rounds_exclusion = []
        for r in range(1, 11):
            d = vc.round(*self._scores(rng, attaquants=("Jetson_Nano",)))
            if d["nouveaux_exclus"]:
                rounds_exclusion.append((r, d["nouveaux_exclus"]))
        self.assertEqual(rounds_exclusion, [(6, ["Jetson_Nano"])])   # 1 - 6 x 0,15 = 0,10 < 0,20

    def test_collusion_bloque_les_honnetes(self):
        rng = np.random.default_rng(2)
        vc = defenses.VoteConfiance(CLIENTS)
        coll = {"ESP32", "RPi_Zero"}
        forces = {c: attaques.votes_collusion(c, CLIENTS, coll) for c in coll}
        d = vc.round(*self._scores(rng, attaquants=tuple(coll)), votes_forces=forces)
        self.assertEqual(set(d["rejetes"]), coll)
        self.assertEqual(d["acceptes"], [])                         # honnetes : 2 ACCEPT, 2 REJECT -> ABSTAIN
        g = {"w": torch.zeros(2)}
        r, info = defenses.agreger_vote("Vote_Confiance", d, {c: g for c in CLIENTS}, g)
        self.assertTrue(info["aucun_accepte"])

    def test_majorite_absolue_et_relative(self):
        absolue = defenses.contrats.VoteContract()
        relative = defenses.contrats.VoteContract(majority_mode="relative")
        # actifs -> votants eligibles par candidat -> votes requis
        for actifs, votants, requis in ((5, 4, 3), (4, 3, 2), (3, 2, 2), (2, 1, None)):
            self.assertEqual(relative.required_majority(votants), requis, actifs)
            self.assertEqual(absolue.required_majority(votants), 3)
        with self.assertRaises(ValueError):
            defenses.contrats.VoteContract(majority_mode="autre")
        # 2 actifs (1 votant chacun) : aucune decision en relatif, meme avec un ACCEPT
        votes = {"a": {"b": "ACCEPT"}, "b": {"a": "ACCEPT"}}
        self.assertEqual(relative.compute_consensus(votes, ["a", "b"]), {"a": "ABSTAIN", "b": "ABSTAIN"})
        # 3 actifs : 2 ACCEPT sur 2 votants -> ACCEPTED en relatif, ABSTAIN en absolu (majorite 3)
        votes = {v: {c: "ACCEPT" for c in "abc" if c != v} for v in "abc"}
        self.assertEqual(set(relative.compute_consensus(votes, list("abc")).values()), {"ACCEPTED"})
        self.assertEqual(set(absolue.compute_consensus(votes, list("abc")).values()), {"ABSTAIN"})
        vc = defenses.VoteConfiance(["a", "b"], mode_majorite="relative")
        d = vc.round({"a": {"b": 0.9}, "b": {"a": 0.9}}, {"a": 0.9, "b": 0.9})
        self.assertEqual((d["acceptes"], d["votants_insuffisants"]), ([], ["a", "b"]))

    def test_defaut_inchange_v1(self):
        self.assertEqual(attaques.CONFIG["protocole_agents"]["mode_majorite"], "absolue")
        self.assertEqual(defenses.mode_majorite("Vote_Confiance"), "absolue")
        self.assertEqual(defenses.mode_majorite("Vote_Confiance_Mediane"), "absolue")
        self.assertEqual(defenses.mode_majorite("Vote_Confiance_v2"), "relative")
        self.assertEqual(defenses.VoteConfiance(CLIENTS).vote.majority_mode, "absolue")
        self.assertIs(attaques.CONFIG["protocole_agents"]["controle_direction"], False)
        self.assertEqual(attaques.CONFIG["protocole_agents"]["seuil_direction"], 0.0)
        for d in ("Vote_Confiance", "Vote_Confiance_Mediane", "Vote_Confiance_v2"):
            self.assertFalse(defenses.controle_direction(d))
        self.assertTrue(defenses.controle_direction("Vote_Confiance_v3"))
        self.assertEqual(defenses.mode_majorite("Vote_Confiance_v3"), "relative")
        self.assertFalse(defenses.VoteConfiance(CLIENTS).vote.direction_control)
        self.assertNotIn("direction_threshold", defenses.contrats.VoteContract().to_dict())
        self.assertEqual(attaques.CONFIG["protocole_agents"]["reference_direction"], "mediane_autres")
        self.assertEqual(defenses.contrats.VoteContract().direction_reference, "mediane_autres")
        for d in ("Vote_Confiance", "Vote_Confiance_v2", "Vote_Confiance_v3"):
            self.assertEqual(defenses.reference_direction(d), "mediane_autres")
        self.assertEqual(defenses.reference_direction("Vote_Confiance_v4"), "personnelle")
        self.assertTrue(defenses.controle_direction("Vote_Confiance_v4"))
        self.assertEqual(defenses.mode_majorite("Vote_Confiance_v4"), "relative")
        self.assertNotIn("direction_reference", defenses.contrats.VoteContract(direction_control=True).to_dict())
        with self.assertRaises(ValueError):
            defenses.contrats.VoteContract(direction_reference="autre")
        c = defenses.contrats.VoteContract()
        self.assertNotIn("majority_mode", c.to_dict())
        c.compute_consensus({}, ["a", "b"])
        self.assertEqual(sorted(c.get_log()[-1]["result"]["details"]["a"]), ["accept", "decision", "reject"])
        # le conteneur aggregator embarque une copie de contracts.py : elle doit rester identique
        self.assertEqual((ROOT / "docker/agent/contracts.py").read_bytes(),
                         (ROOT / "docker/aggregator/contracts.py").read_bytes())

    def test_collusion_debloquee_par_le_vote_v2(self):
        """Mini-essai : 2 colluders ; v1 reste sans ACCEPTED apres leur exclusion, v2 accepte les 3 honnetes."""
        coll = {"ESP32", "RPi_Zero"}
        resultats = {}
        for mode in ("absolue", "relative"):
            rng = np.random.default_rng(2)
            vc = defenses.VoteConfiance(CLIENTS, mode_majorite=mode)
            acceptes = []
            for _ in range(10):
                actifs = vc.actifs()
                scores, propres = self._scores(rng, attaquants=tuple(coll))
                scores = {v: {c: x for c, x in sc.items() if c in actifs} for v, sc in scores.items() if v in actifs}
                forces = {c: attaques.votes_collusion(c, actifs, coll & set(actifs)) for c in coll if c in actifs}
                acceptes.append(sorted(vc.round(scores, propres, votes_forces=forces)["acceptes"]))
            resultats[mode] = (acceptes, set(vc.exclus))
        honnetes = sorted(set(CLIENTS) - coll)
        for mode in resultats:
            self.assertEqual(resultats[mode][1], coll)                     # colluders exclus au round 6
            self.assertEqual(resultats[mode][0][:6], [[]] * 6)             # 5 actifs : v2 = v1 (majorite 3)
        self.assertEqual(resultats["absolue"][0][6:], [[]] * 4)            # v1 : fige jusqu'a la fin
        self.assertEqual(resultats["relative"][0][6:], [honnetes] * 4)     # v2 : 3 actifs, majorite 2

    def test_cosinus_direction(self):
        cos = defenses.contrats.direction_cosines
        g = etat(0.0, 0.0, 0.0)
        self.assertAlmostEqual(cos(g, {"a": etat(1.0, 2.0, 3.0), "b": etat(1.0, 2.0, 3.0)})["a"], 1.0)  # identiques
        etats = {"a": etat(1.0, 2.0, 3.0), "b": etat(1.0, 2.0, 3.0), "c": etat(1.0, 2.0, 3.0),
                 "d": etat(-1.0, -2.0, -3.0)}
        c = cos(g, etats)                         # r_a = mediane(b, c, d) = (1, 2, 3) ; r_d = mediane(a, b, c)
        self.assertAlmostEqual(c["a"], 1.0)
        self.assertAlmostEqual(c["d"], -1.0)                                          # opposes
        self.assertEqual(cos(g, {"a": etat(1.0, 2.0, 3.0)})["a"], 0.0)                # aucun autre agent -> 0
        self.assertEqual(cos(g, {"a": g, "b": etat(1.0, 0.0, 0.0)}), {"a": 0.0, "b": 0.0})   # norme nulle -> 0
        # le candidat est exclu de sa reference : un attaquant extreme ne tire pas sa propre mediane
        extreme = {"a": etat(1.0, 1.0, 0.0), "b": etat(1.0, 0.5, 0.0), "c": etat(1.0, 0.0, 0.0),
                   "x": etat(-50.0, -50.0, 0.0)}
        self.assertLess(cos(g, extreme)["x"], 0)
        # mediane coordonnee par coordonnee, basse si pair, independante de l'ordre des agents
        quatre = {"a": etat(1.0, 0.0, 0.0), "b": etat(2.0, 0.0, 0.0), "c": etat(3.0, 1.0, 0.0),
                  "d": etat(4.0, 1.0, 1.0)}
        inverse = {k: quatre[k] for k in reversed(list(quatre))}
        self.assertEqual(cos(g, quatre), cos(g, inverse))
        self.assertAlmostEqual(cos(g, quatre)["b"], 3.0 / 10.0 ** 0.5)               # r_b = mediane(a, c, d) = (3, 1, 0)
        cinq = dict(quatre, e=etat(5.0, 5.0, 5.0))                                     # 4 autres : mediane basse
        self.assertAlmostEqual(cos(g, cinq)["e"], 10.0 / (75.0 ** 0.5 * 2.0))          # r_e = (2, 0, 0)
        # tenseurs non flottants ignores (etat() porte un compteur entier "n")
        un = etat(1.0, 1.0, 1.0)
        self.assertAlmostEqual(cos(un, {"a": etat(2.0, 1.0, 1.0), "b": etat(3.0, 1.0, 1.0)})["a"], 1.0)

    def test_cosinus_personnels(self):
        cos = defenses.contrats.personal_direction_cosines
        g = etat(0.0, 0.0, 0.0)
        m = cos(g, {"a": etat(1.0, 2.0, 3.0), "b": etat(2.0, 4.0, 6.0), "c": etat(-1.0, -2.0, -3.0),
                    "z": g})
        self.assertAlmostEqual(m["a"]["b"], 1.0)                    # meme direction
        self.assertAlmostEqual(m["a"]["c"], -1.0)                   # opposes
        self.assertEqual(m["a"]["z"], 0.0)                          # norme nulle -> 0
        self.assertNotIn("a", m["a"])                               # pas de vote sur soi
        for v in m:                                                 # symetrique
            for c in m[v]:
                self.assertEqual(m[v][c], m[c][v])
        self.assertEqual(cos(g, {}), {})
        self.assertEqual(defenses.contrats.direction_cosines(g, {}), {})

    def test_contamination_v3_et_reference_personnelle_v4(self):
        """2 sign-flip parmi 5 : la mediane des autres (v3) est contaminee et fait rejeter les honnetes ;
        avec la reference personnelle (v4), seuls les attaquants sont rejetes. Les honnetes recoivent 2 ACCEPT
        (honnetes) et 2 REJECT par direction (attaquants) : ni ACCEPTED ni REJECTED (majorite 3), donc aucun
        agent accepte a ce round (modele garde), comme en collusion."""
        rng = np.random.default_rng(4)
        g = {"w": torch.zeros(200)}
        commun = torch.as_tensor(rng.normal(size=200), dtype=torch.float32)
        etats = {c: {"w": commun + 0.5 * torch.as_tensor(rng.normal(size=200), dtype=torch.float32)} for c in CLIENTS}
        attaquants = ["RPi_3", "Gateway"]
        for a in attaquants:
            etats[a] = attaques.sign_flip(g, etats[a])
        honnetes = sorted(set(CLIENTS) - set(attaquants))
        scores = {v: {c: 0.8 for c in CLIENTS if c != v} for v in CLIENTS}
        propres = {v: 0.8 for v in CLIENTS}
        v3 = defenses.VoteConfiance(CLIENTS, mode_majorite="relative", controle_direction=True).round(
            scores, propres, directions=defenses.contrats.direction_cosines(g, etats))
        self.assertTrue(set(v3["rejetes"]) & set(honnetes))
        v4 = defenses.VoteConfiance(CLIENTS, mode_majorite="relative", controle_direction=True,
                                    reference_direction="personnelle")
        d = v4.round(scores, propres, directions=defenses.contrats.personal_direction_cosines(g, etats))
        self.assertEqual(sorted(d["rejetes"]), sorted(attaquants))
        self.assertEqual(d["acceptes"], [])
        self.assertEqual({d["consensus"][c] for c in honnetes}, {"ABSTAIN"})
        self.assertEqual(sorted(d["cos_direction"]), sorted(CLIENTS))           # matrice votant -> candidat
        for a in attaquants:                                                     # les attaquants rejettent les honnetes
            self.assertEqual(sorted(set(d["rejets_direction"][a]) & set(honnetes)), honnetes)
        h = [dict(d, round=1)]
        self.assertEqual(simulation.rejets_direction_honnetes(h, attaquants, votants_honnetes=True), (0, 6))
        self.assertEqual(simulation.rejets_direction_honnetes(h, attaquants), (6, 12))

    def test_vote_direction_contrat(self):
        v3 = defenses.contrats.VoteContract(direction_control=True, direction_threshold=0.0)
        scores = {"a": 0.9, "b": 0.9, "c": 0.1, "d": 0.4}        # qualite (F1 propre 1.0) : ACCEPT, ACCEPT, REJECT, ABSTAIN
        cos = {"a": 0.4, "b": -0.2, "c": 0.9, "d": -0.01}
        self.assertEqual(v3.cast_votes(scores, 1.0, cos), {"a": "ACCEPT", "b": "REJECT", "c": "REJECT", "d": "REJECT"})
        self.assertEqual(v3.cast_votes(scores, 1.0, {k: 0.0 for k in scores}),     # cos = tau : pas de rejet
                         defenses.contrats.VoteContract().cast_votes(scores, 1.0))
        self.assertEqual(defenses.contrats.VoteContract().cast_votes(scores, 1.0, cos),  # controle desactive
                         {"a": "ACCEPT", "b": "ACCEPT", "c": "REJECT", "d": "ABSTAIN"})
        self.assertEqual(v3.to_dict()["direction_threshold"], 0.0)

    def test_sign_flip_rejete_par_direction(self):
        """Mini-essai synthetique : mises a jour honnetes proches, un sign-flip (facteur 5) ; qualite identique."""
        rng = np.random.default_rng(3)
        g = {"w": torch.zeros(200)}
        commun = torch.as_tensor(rng.normal(size=200), dtype=torch.float32)
        etats = {c: {"w": commun + 0.5 * torch.as_tensor(rng.normal(size=200), dtype=torch.float32)} for c in CLIENTS}
        attaquant = "RPi_3"
        etats[attaquant] = attaques.sign_flip(g, etats[attaquant])
        directions = defenses.contrats.direction_cosines(g, etats)
        self.assertLess(directions[attaquant], 0)
        self.assertTrue(all(directions[c] > 0 for c in CLIENTS if c != attaquant))
        scores = {v: {c: 0.8 for c in CLIENTS if c != v} for v in CLIENTS}
        propres = {v: 0.8 for v in CLIENTS}
        d = defenses.VoteConfiance(CLIENTS, mode_majorite="relative", controle_direction=True).round(
            scores, propres, directions=directions)
        self.assertEqual(d["rejetes"], [attaquant])
        self.assertEqual(sorted(d["acceptes"]), sorted(c for c in CLIENTS if c != attaquant))
        self.assertEqual(simulation.rejets_direction_honnetes([dict(d, round=1)], [attaquant]), (0, 16))
        v2 = defenses.VoteConfiance(CLIENTS, mode_majorite="relative").round(scores, propres)
        self.assertEqual(sorted(v2["acceptes"]), sorted(CLIENTS))                  # v2 : sign-flip accepte
        with self.assertRaises(ValueError):
            defenses.VoteConfiance(CLIENTS, controle_direction=True).round(scores, propres)

    def test_agregation_docker(self):
        decision = {"acceptes": ["a", "b"], "confiance": {"a": 1.0, "b": 0.5}, "nb_accept": {"a": 2, "b": 4}}
        r, info = defenses.agreger_vote("Vote_Confiance", decision, {"a": etat(0.0), "b": etat(3.0)}, etat(9.0))
        self.assertAlmostEqual(info["poids"]["a"], 0.5)
        self.assertTrue(torch.allclose(r["w"], torch.tensor([1.5])))


class Modele(unittest.TestCase):
    def test_parametres(self):
        m = MSCNN_BiLSTM_Attention()
        self.assertEqual(sum(p.numel() for p in m.parameters()), N_PARAMETRES)

    @unittest.skipUnless((ROOT / "models/main_model.pth").exists(), "models/main_model.pth absent")
    def test_charge_main_model(self):
        etat_ = torch.load(ROOT / "models/main_model.pth", map_location="cpu")
        MSCNN_BiLSTM_Attention().load_state_dict(etat_, strict=True)


class Partitions(unittest.TestCase):
    @unittest.skipUnless((ROOT / "data/processed/partitions_fl.pkl").exists(), "data/processed absent")
    def test_identiques_nb05(self):
        from src_fl import partitions
        with open(ROOT / "data/processed/y_train.pkl", "rb") as h:
            y = np.asarray(pickle.load(h), dtype=np.int64).ravel()
        with open(ROOT / "data/processed/partitions_fl.pkl", "rb") as h:
            iid = pickle.load(h)
        with open(ROOT / "models/label_encoder.pkl", "rb") as h:
            le = pickle.load(h)
        parts = partitions.partitions_nb05(y, iid, le.classes_)
        ecarts = partitions.verifier_contre_nb05(parts, y, 34, ROOT / "results/metrics/05_partition_diagnostics.csv")
        self.assertEqual(ecarts, [])


class Simulation(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        rng = np.random.default_rng(0)
        n_par_client = 40
        X = rng.normal(size=(5 * n_par_client + 60, 15, 39)).astype(np.float32)
        y = rng.integers(0, 34, size=len(X)).astype(np.int64)
        idx = np.arange(5 * n_par_client)
        locales = [(idx[i * n_par_client: i * n_par_client + 32], idx[i * n_par_client + 32:(i + 1) * n_par_client])
                   for i in range(5)]
        self.donnees = simulation.Donnees(X, y, X[-60:-30], y[-60:-30], X[-30:], y[-30:],
                                          np.ones(34, dtype=np.float32), 34, locales)
        torch.manual_seed(0)
        self.init = MSCNN_BiLSTM_Attention().state_dict()
        self.p = simulation.Params(n_rounds=2, local_epochs=1, local_batch=16)

    def tearDown(self):
        shutil.rmtree(self.dossier, ignore_errors=True)

    def test_f1_vote_definition_docker(self):
        source = (ROOT / "docker/agent/evaluator.py").read_text(encoding="utf-8")
        self.assertIn('f1_score(targets, predictions, average="macro", zero_division=0)', source)
        m = MSCNN_BiLSTM_Attention()
        X, y = self.donnees.X_val, self.donnees.y_val
        from sklearn.metrics import f1_score
        pred = simulation.predire(m, self.init, X, 16)
        self.assertAlmostEqual(simulation.f1_vote(m, self.init, X, y, 16),
                               f1_score(y, pred, average="macro", zero_division=0))

    def test_estimation_rounds(self):
        for m in simulation.MATRICES:
            confs = simulation.configurations(m)
            self.assertGreater(simulation.rounds_a_calculer(confs, 10), 0)
            self.assertEqual(simulation.rounds_a_calculer(confs, 2), 2 * len(confs))
        self.assertEqual(len(simulation.configurations("reduite")), 270)
        self.assertEqual(len(simulation.configurations("complete")), 459)
        self.assertEqual(len(simulation.configurations("complete", defenses.DEFENSES[:7])), 357)
        self.assertEqual(len(simulation.configurations("complete", defenses.DEFENSES[:8])), 408)
        self.assertEqual(len(simulation.configurations("complete", ["Vote_Confiance_v4"])), 51)
        self.assertEqual(len(simulation.configurations("reduite", ["Vote_Confiance_v2", "Vote_Confiance_v4"],
                                                       graines=(7, 99, 314))), 60)
        self.assertEqual(len(simulation.configurations("complete", defenses.DEFENSES_V1)), 306)
        self.assertEqual(len(simulation.configurations("complete", ["Vote_Confiance_v2"])), 51)

    def test_krum_rounds_attaque(self):
        h = [{"info": {"krum_choisi": "a"}, "malveillants": []},          # a encore honnete (avant l'attaque)
             {"info": {"krum_choisi": "a"}, "malveillants": ["a"]},
             {"info": {"krum_choisi": "b"}, "malveillants": ["a"]},
             {"info": {}, "malveillants": ["a"]}]
        self.assertEqual(simulation.krum_rounds_attaque(h), 1)

    def test_matrice_complete(self):
        self.assertEqual(len(simulation.scenarios_complets()), 17)
        self.assertEqual(len(set(simulation.tirer_attaquants(42, 2))), 2)
        self.assertEqual(simulation.tirer_attaquants(42, 1), simulation.tirer_attaquants(42, 1))

    def test_run_vote_et_reprise(self):
        sc = simulation.Scenario(1, "sign_flip", 1)

        def coupe(msg):
            if msg.startswith("  R02"):
                raise KeyboardInterrupt

        with self.assertRaises(KeyboardInterrupt):
            simulation.executer_config(sc, "Vote_Confiance", 42, self.donnees, self.init, self.p, self.dossier, coupe)
        cid = simulation.config_id(sc, "Vote_Confiance", 42)
        self.assertTrue(os.path.exists(os.path.join(self.dossier, "runs", cid + ".partiel.pt")))
        messages = []
        r = simulation.executer_config(sc, "Vote_Confiance", 42, self.donnees, self.init, self.p, self.dossier,
                                       messages.append)
        self.assertIn("reprise apres le round 1", messages[0])
        self.assertEqual([h["round"] for h in r["historique"]], [1, 2])
        self.assertFalse(os.path.exists(os.path.join(self.dossier, "runs", cid + ".partiel.pt")))
        self.assertEqual(simulation.executer_config(sc, "Vote_Confiance", 42, self.donnees, self.init, self.p,
                                                    self.dossier, messages.append)["test_f1"], r["test_f1"])

    def test_reprise_refusee_si_parametres_differents(self):
        sc, d = simulation.Scenario(0, "aucune", 10 ** 6), "FedAvg"
        cid = simulation.config_id(sc, d, 42)
        partiel = os.path.join(self.dossier, "runs", cid + ".partiel.pt")
        final = os.path.join(self.dossier, "runs", cid + ".json")
        t = simulation.temps_premier_round(sc, d, 42, self.donnees, self.init, self.p, self.dossier, lambda m: None)
        self.assertGreater(t, 0)
        self.assertEqual(torch.load(partiel, weights_only=False)["parametres"],
                         simulation.parametres_reprise(self.p, self.p.n_rounds))
        # relecture sans recalcul (meme parametres) ; refus si fraction ou n_rounds differents
        self.assertEqual(simulation.temps_premier_round(sc, d, 42, self.donnees, self.init, self.p, self.dossier,
                                                        lambda m: None), t)
        autre = simulation.Params(n_rounds=2, local_epochs=1, local_batch=16, fraction_donnees=0.5)
        with self.assertRaisesRegex(simulation.RepriseIncompatible, "fraction_donnees"):
            simulation.temps_premier_round(sc, d, 42, self.donnees, self.init, autre, self.dossier, lambda m: None)
        with self.assertRaisesRegex(simulation.RepriseIncompatible, "n_rounds"):
            simulation.executer_config(sc, d, 42, self.donnees, self.init, self.p, self.dossier, lambda m: None,
                                       n_rounds=3)
        r = simulation.executer_config(sc, d, 42, self.donnees, self.init, self.p, self.dossier, lambda m: None)
        self.assertEqual(r["parametres"], simulation.parametres_reprise(self.p, 2))
        self.assertTrue(os.path.exists(final) and not os.path.exists(partiel))
        with self.assertRaisesRegex(simulation.RepriseIncompatible, "fraction_donnees"):
            simulation.executer_config(sc, d, 42, self.donnees, self.init, autre, self.dossier, lambda m: None)
        with self.assertRaisesRegex(simulation.RepriseIncompatible, "lr"):
            simulation.temps_premier_round(sc, d, 42, self.donnees, self.init,
                                           simulation.Params(n_rounds=2, local_epochs=1, local_batch=16, lr=1e-3),
                                           self.dossier, lambda m: None)
        # eval_batch n'influe pas sur les mesures : accepte
        simulation.executer_config(sc, d, 42, self.donnees, self.init,
                                   simulation.Params(n_rounds=2, local_epochs=1, local_batch=16, eval_batch=64),
                                   self.dossier, lambda m: None)
        # fichier sans parametres (ancien format) : refuse
        torch.save({"global": self.init, "historique": [], "round": 1, "vote": None}, partiel)
        os.remove(final)
        with self.assertRaisesRegex(simulation.RepriseIncompatible, "aucun parametre"):
            simulation.executer_config(sc, d, 42, self.donnees, self.init, self.p, self.dossier, lambda m: None)

    def test_vote_v2_dans_la_simulation(self):
        sc = simulation.Scenario(2, "collusion", 1)
        r = simulation.executer_config(sc, "Vote_Confiance_v2", 42, self.donnees, self.init, self.p, self.dossier,
                                       lambda m: None)
        self.assertEqual(r["defense"], "Vote_Confiance_v2")
        for h in r["historique"]:
            self.assertEqual(h["votants_insuffisants"], [])
        for cle in ("n_rounds_aucun_accepte", "n_rounds_votants_insuffisants"):
            self.assertIn(cle, r)

    def test_vote_v3_dans_la_simulation(self):
        sc = simulation.Scenario(2, "collusion", 1)
        r = simulation.executer_config(sc, "Vote_Confiance_v3", 42, self.donnees, self.init, self.p, self.dossier,
                                       lambda m: None)
        for h in r["historique"]:
            self.assertEqual(sorted(h["cos_direction"]), sorted(h["actifs"]))
            self.assertEqual(h["votants_forces"], sorted(r["attaquants"]))      # colluders : votes forces gardes
            self.assertEqual(set(h["rejets_direction"]), set(h["actifs"]) - set(r["attaquants"]))
        n_rej, n_vot = simulation.rejets_direction_honnetes(r["historique"], r["attaquants"])
        self.assertEqual(n_vot, 2 * 3 * 2)                                     # 2 rounds, 3 honnetes x 2 honnetes
        self.assertLessEqual(n_rej, n_vot)
        r2 = simulation.executer_config(sc, "Vote_Confiance_v2", 42, self.donnees, self.init, self.p, self.dossier,
                                        lambda m: None)
        self.assertNotIn("cos_direction", r2["historique"][0])

    def test_federation_vide_et_reprise(self):
        """Tous les agents exclus : aucune decision, modele global garde, round marque federation_vide ;
        la reprise d'une configuration interrompue dans cet etat termine normalement."""
        sc, d = simulation.Scenario(2, "sign_flip", 1), "Vote_Confiance_v3"
        p = simulation.Params(n_rounds=3, local_epochs=1, local_batch=16)
        simulation.executer_config(sc, d, 42, self.donnees, self.init, p, self.dossier, lambda m: None, arret_apres=1)
        partiel = os.path.join(self.dossier, "runs", simulation.config_id(sc, d, 42) + ".partiel.pt")
        sauve = torch.load(partiel, weights_only=False)
        sauve["vote"] = {"confiance": {c: 0.1 for c in CLIENTS}, "exclus": list(CLIENTS)}
        torch.save(sauve, partiel)
        r = simulation.executer_config(sc, d, 42, self.donnees, self.init, p, self.dossier, lambda m: None)
        h1, h2, h3 = r["historique"]
        for h in (h2, h3):
            self.assertTrue(h["federation_vide"] and h["info"]["federation_vide"])
            self.assertEqual((h["actifs"], h["consensus"]), ([], {}))
            self.assertEqual(h["val_f1"], h1["val_f1"])                           # modele global garde
        self.assertEqual(r["n_rounds_federation_vide"], 2)
        self.assertEqual(defenses.VoteConfiance([]).round({}, {})["acceptes"], [])

    def test_vote_v4_dans_la_simulation(self):
        sc = simulation.Scenario(1, "sign_flip", 1)
        r = simulation.executer_config(sc, "Vote_Confiance_v4", 42, self.donnees, self.init, self.p, self.dossier,
                                       lambda m: None)
        for h in r["historique"]:
            self.assertEqual(sorted(h["cos_direction"]), sorted(h["actifs"]))
            for v, ligne in h["cos_direction"].items():
                self.assertEqual(sorted(ligne), sorted(c for c in h["actifs"] if c != v))
                self.assertEqual(sorted(h["rejets_direction"][v]), sorted(c for c, x in ligne.items() if x < 0))

    def test_toutes_attaques_et_defenses(self):
        p = simulation.Params(n_rounds=1, local_epochs=1, local_batch=16)
        for sc in (simulation.Scenario(1, "alie", 1), simulation.Scenario(1, "bruit_gaussien", 1),
                   simulation.Scenario(1, "inversion_etiquettes", 1), simulation.Scenario(2, "collusion", 1)):
            for d in defenses.DEFENSES:
                r = simulation.executer_config(sc, d, 42, self.donnees, self.init, p, self.dossier, lambda m: None)
                self.assertEqual(len(r["historique"]), 1)
                self.assertTrue(np.isfinite(r["test_f1"]))


class TrainerDocker(unittest.TestCase):
    def test_sign_flip_par_le_module(self):
        spec = importlib.util.spec_from_file_location("docker_trainer", ROOT / "docker/agent/trainer.py")
        trainer = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(trainer)
        X = np.random.default_rng(0).normal(size=(64, 6)).astype(np.float32)
        y = np.random.default_rng(1).integers(0, 3, size=64)

        def run(byz):
            torch.manual_seed(0)
            m = nn.Linear(6, 3)
            g = {k: v.detach().clone() for k, v in m.state_dict().items()}
            s, _, _ = trainer.train_local(m, X, y, 1, 16, torch.ones(3), byz, "signflip", 4, 4,
                                          1e-2, 0.0, 1.0, 42, 0)
            return g, s

        g, honnete = run(False)
        _, attaque = run(True)
        attendu = attaques.sign_flip(g, honnete)
        for k in attendu:
            self.assertTrue(torch.allclose(attaque[k], attendu[k]))


if __name__ == "__main__":
    unittest.main()


RUNS = ROOT / "results/byzantin_v2/runs"
TEMPS = {"t_round_s", "t_entrainement_s", "t_eval_croisee_s"}


def donnees_reelles():
    """Donnees, depart et parametres de NB07 v2 (15 % des donnees), comme la cellule 'donnees' du notebook."""
    import json
    from src_fl import partitions

    def charger(nom):
        with open(nom, "rb") as h:
            return pickle.load(h)

    proc, models = ROOT / "data/processed", ROOT / "models"
    fl = json.loads((models / "05_fl_config.json").read_text(encoding="utf-8"))
    p = simulation.Params(**json.loads((RUNS / "0att__Vote_Confiance__s42.json").read_text(encoding="utf-8"))["params"])
    X = {k: np.asarray(charger(proc / f"X_{k}.pkl"), dtype=np.float32) for k in ("train", "val", "test")}
    y = {k: np.asarray(charger(proc / f"y_{k}.pkl"), dtype=np.int64).ravel() for k in ("train", "val", "test")}
    le = charger(models / "label_encoder.pkl")
    parts = partitions.partitions_nb05(y["train"], charger(proc / "partitions_fl.pkl"), le.classes_, seed=fl["seed"])
    locales = partitions.separer_val_locale(parts, p.fraction_val_locale, p.graine_donnees)
    locales = simulation.sous_echantillonner(locales, p.fraction_donnees, p.graine_donnees)
    donnees = simulation.Donnees(X["train"], y["train"], X["val"], y["val"], X["test"], y["test"],
                                 np.asarray(charger(models / "class_weights_normalized.pkl"), dtype=np.float32),
                                 len(le.classes_), locales)
    return donnees, torch.load(models / "main_model.pth", map_location="cpu"), p


class Rejeu(unittest.TestCase):
    """Rejoue 2 rounds de 0att et 2att_collusion_r1 (graine 42) et compare aux .json existants (lecture seule).
    NB07_REJOUER=v1 : Vote_Confiance (majorite absolue) ; NB07_REJOUER=v2 : Vote_Confiance_v2 (controle de
    direction desactive = v2 exacte) ; NB07_REJOUER=v3 : Vote_Confiance_v3 (code de la v4 et correction de la
    federation vide sans effet sur la v3). Environ 2 a 3 min par defense."""
    CONFIGS = (simulation.Scenario(0, "aucune", 10 ** 6), simulation.Scenario(2, "collusion", 1))

    def rejouer(self, defense):
        import json
        donnees, depart, p = donnees_reelles()
        dossier = tempfile.mkdtemp()
        try:
            for sc in self.CONFIGS:
                cid = simulation.config_id(sc, defense, 42)
                ref = json.loads((RUNS / f"{cid}.json").read_text(encoding="utf-8"))["historique"][:2]
                r = simulation.executer_config(sc, defense, 42, donnees, depart, p, dossier, print, n_rounds=2)
                for h_ref, h in zip(ref, r["historique"], strict=True):
                    self.assertEqual(h["votants_insuffisants"], [])
                    self.assertEqual("cos_direction" in h, defense == "Vote_Confiance_v3")
                    for cle in set(h_ref) - TEMPS:
                        self.assertEqual(h[cle], h_ref[cle], f"{cid} R{h_ref['round']} : {cle}")
        finally:
            shutil.rmtree(dossier, ignore_errors=True)

    @unittest.skipUnless(os.environ.get("NB07_REJOUER") == "v1", "rejeu lent : NB07_REJOUER=v1")
    def test_v1_identique(self):
        self.rejouer("Vote_Confiance")

    @unittest.skipUnless(os.environ.get("NB07_REJOUER") == "v2", "rejeu lent : NB07_REJOUER=v2")
    def test_v2_identique(self):
        self.rejouer("Vote_Confiance_v2")

    @unittest.skipUnless(os.environ.get("NB07_REJOUER") == "v3", "rejeu lent : NB07_REJOUER=v3")
    def test_v3_identique(self):
        self.rejouer("Vote_Confiance_v3")


@unittest.skipUnless(os.environ.get("NB07_ESSAI_V3") == "1", "essai sur donnees reelles (~1 min 30) : NB07_ESSAI_V3=1")
class EssaiV3(unittest.TestCase):
    """Mini-essai v3 sur les donnees de NB07 v2, 1 round, graine 42, dossier temporaire. Affiche les cosinus des
    honnetes et de l'attaquant ; verifie seulement la coherence vote / cosinus (rejet par direction <=> c < 0).
    Aucun reglage n'est fait d'apres ces valeurs. Historique : avec la mediane incluant le candidat, l'attaquant avait
    c = +0,105 (07/10/2026) ; d'ou la reference sans le candidat, fixee avant toute execution."""

    def test_un_round(self):
        donnees, depart, p = donnees_reelles()
        dossier = tempfile.mkdtemp()
        try:
            for sc in (simulation.Scenario(0, "aucune", 10 ** 6), simulation.Scenario(1, "sign_flip", 1)):
                r = simulation.executer_config(sc, "Vote_Confiance_v3", 42, donnees, depart, p, dossier, print,
                                               n_rounds=1)
                h = r["historique"][0]
                print(sc.id, {c: round(x, 4) for c, x in h["cos_direction"].items()}, h["consensus"])
                for v, rej in h["rejets_direction"].items():          # coherence : rejet <=> c < 0
                    self.assertEqual(sorted(rej), sorted(c for c in h["actifs"] if c != v and h["cos_direction"][c] < 0))
                print("rejets par direction contre des honnetes :",
                      simulation.rejets_direction_honnetes(r["historique"], r["attaquants"]))
                for a in r["attaquants"]:   # descriptif
                    rejete = all(a in rej for v, rej in h["rejets_direction"].items() if v != a)
                    self.assertEqual(rejete, h["cos_direction"][a] < 0)
                    print(f"attaquant {a} : c = {h['cos_direction'][a]:+.4f}, rejet par direction : {rejete}")
        finally:
            shutil.rmtree(dossier, ignore_errors=True)
