"""XAI-1000 (src_fl/xai_1000.py, docs/resultats_xai1000.py) : tests rapides, sans modele ni donnees.
    python -B -m unittest tests.test_xai_1000 -v      (env_v2, depuis la racine de la v2)
"""
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from scipy.stats import spearmanr
from sklearn.metrics import f1_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docs"))
from src_fl import xai, xai_1000 as X1  # noqa: E402

CLASSES = ['BACKDOOR_MALWARE', 'BENIGN', 'BROWSERHIJACKING', 'COMMANDINJECTION', 'DDOS-ACK_FRAGMENTATION',
           'DDOS-HTTP_FLOOD', 'DDOS-ICMP_FLOOD', 'DDOS-ICMP_FRAGMENTATION', 'DDOS-PSHACK_FLOOD', 'DDOS-RSTFINFLOOD',
           'DDOS-SLOWLORIS', 'DDOS-SYNONYMOUSIP_FLOOD', 'DDOS-SYN_FLOOD', 'DDOS-TCP_FLOOD', 'DDOS-UDP_FLOOD',
           'DDOS-UDP_FRAGMENTATION', 'DICTIONARYBRUTEFORCE', 'DNS_SPOOFING', 'DOS-HTTP_FLOOD', 'DOS-SYN_FLOOD',
           'DOS-TCP_FLOOD', 'DOS-UDP_FLOOD', 'MIRAI-GREETH_FLOOD', 'MIRAI-GREIP_FLOOD', 'MIRAI-UDPPLAIN',
           'MITM-ARPSPOOFING', 'RECON-HOSTDISCOVERY', 'RECON-OSSCAN', 'RECON-PINGSWEEP', 'RECON-PORTSCAN',
           'SQLINJECTION', 'UPLOADING_ATTACK', 'VULNERABILITYSCAN', 'XSS']


class TestGroupes(unittest.TestCase):
    def test_table_explicite(self):
        t = X1.table_groupes(CLASSES)
        self.assertEqual([c for c, _ in t], CLASSES)
        self.assertEqual(dict(t)["DDOS-SLOWLORIS"], "DDoS")
        self.assertNotIn("DDOS-SLOWLORIS", X1.GROUPES["Other"])

    def test_classe_oubliee_refusee(self):
        with self.assertRaises(AssertionError):
            X1.table_groupes(CLASSES[:-1])

    def test_groupes_08v2_double_comptage(self):
        g = X1.groupes_08v2(CLASSES)
        self.assertIn("DDOS-SLOWLORIS", g["DDoS"])
        self.assertIn("DDOS-SLOWLORIS", g["Other"])


class TestBootstrap(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(0)
        self.n, self.C = 200, 6
        self.y = rng.integers(0, self.C, self.n)
        self.P = np.where(rng.random((7, self.n)) < 0.7, self.y, rng.integers(0, self.C, (7, self.n)))

    def test_f1_pondere_egal_sklearn(self):
        F = X1.F1Pondere(self.y, self.P, self.C)
        I = np.random.default_rng(1).integers(0, self.n, (4, self.n))
        f = F(X1.comptes(I, self.n))
        for b in range(4):
            for v in range(7):
                self.assertAlmostEqual(f[b, v], f1_score(self.y[I[b]], self.P[v][I[b]], average="macro",
                                                         zero_division=0), places=12)

    def test_spearman_lignes(self):
        A, B = np.random.default_rng(2).normal(size=(2, 3, 39))
        for i in range(3):
            self.assertAlmostEqual(X1.spearman_lignes(A[i:i + 1], B[i:i + 1])[0], spearmanr(A[i], B[i])[0], places=12)

    def test_bootstrap_apparie_reproductible(self):
        rng = np.random.default_rng(3)
        sv = rng.normal(size=(self.C, self.n, 39))
        pp = np.stack([np.where(rng.random(self.n) < 0.8, self.y, 0) for _ in range(39 * 2)]).reshape(39, 2, self.n)
        st = X1.StatistiqueECS(sv, self.y, self.y, pp, self.C, [[0], [1, 2]])
        a, fa = X1.bootstrap_apparie(st, 30, 42, lot=7)
        b, fb = X1.bootstrap_apparie(st, 30, 42, lot=30)
        np.testing.assert_array_equal(a, b)                     # independant de la taille des lots de calcul
        self.assertEqual(a.shape, (30, 3))
        self.assertTrue(np.allclose(fa[10][0].sum(), 10))


class _Explainer:
    """KernelExplainer factice : valeurs = graine numpy courante (verifie la graine par lot)."""
    expected_value = np.zeros(2)
    l1_reg, nsamples, max_samples, M = "auto", 5, 2 ** 30, 3

    def shap_values(self, X, nsamples, silent):
        g = np.random.randint(0, 10 ** 6)
        return [np.full((len(X), 3), float(g)) + X[:, :1] * 0 for _ in range(2)]


class _Ctx:
    nsamples = 5
    fond_seq = np.zeros((2, 4, 3), np.float32)
    explainer = _Explainer()


class TestLotsShap(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(dir=ROOT / ".tmp_tests" if (ROOT / ".tmp_tests").exists() else None))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def test_reprise_identique(self):
        X = np.random.default_rng(0).normal(size=(7, 4, 3)).astype(np.float32)
        idx = np.arange(100, 107)
        v1, _, i1 = X1.shap_par_lots(_Ctx(), X, idx, self.d / "a", taille_lot=3, journal=lambda s: None)
        self.assertEqual(v1.shape, (2, 7, 3))
        (self.d / "a" / "lot_001.npz").unlink()                                       # interruption simulee
        v2, _, _ = X1.shap_par_lots(_Ctx(), X, idx, self.d / "a", taille_lot=3, journal=lambda s: None)
        np.testing.assert_array_equal(v1, v2)                                         # graine par lot
        np.random.seed(X1.GRAINE_SHAP + 1)
        self.assertEqual(v1[0, 3, 0], float(np.random.randint(0, 10 ** 6)))

    def test_parametres_differents_refuses(self):
        X = np.zeros((4, 4, 3), np.float32)
        X1.shap_par_lots(_Ctx(), X, np.arange(4), self.d / "b", taille_lot=2, journal=lambda s: None)
        with self.assertRaises(RuntimeError):
            X1.shap_par_lots(_Ctx(), X, np.arange(4), self.d / "b", taille_lot=3, journal=lambda s: None)


class TestSortiesEtDocument(unittest.TestCase):
    def test_essai_jamais_vers_officiel(self):
        self.assertNotEqual(X1.dossier_sortie(True), X1.SORTIE)
        self.assertNotEqual(X1.doc_sortie(True), X1.DOC)
        self.assertIn(".tmp_tests", X1.dossier_sortie(True).parts)

    def test_parametres_du_protocole(self):
        self.assertEqual(X1.GRAINE_ECHANTILLON, xai.SEED + 2)                         # echantillon PFI de NB08a v2
        self.assertEqual((X1.B_BOOT, X1.TAILLE_LOT, X1.GRAINE_FIDELITE), (2000, 50, 142))
        self.assertEqual(X1.N_ECHANTILLON % X1.TAILLE_LOT, 0)

    def test_gabarit_sans_chiffre_a_la_main(self):
        import chiffres_v2 as C
        import resultats_xai1000 as RX
        gab = RX.GABARIT.read_text(encoding="utf-8")
        self.assertEqual(C.nombres(C._PLACE.sub(" ", gab)), [])

    def test_notebook_sans_sortie_ni_chiffre_de_resultat(self):
        nb = json.loads((ROOT / "notebooks" / "08f_xai_1000.ipynb").read_text(encoding="utf-8"))
        self.assertTrue(all(not c.get("outputs") for c in nb["cells"] if c["cell_type"] == "code"))
        texte = "".join("".join(c["source"]) for c in nb["cells"])
        for motif in (r"09_", r"report_", r"\.env", r"attempt1", r"events_history"):
            self.assertIsNone(re.search(motif, texte), motif)


if __name__ == "__main__":
    unittest.main()
