"""Tests : pause entre rounds de l'agregateur (mode round par round).

Lancement depuis la racine (env_v2) : python -B -m unittest tests.test_fix14_pause -v
Sans le drapeau : aucun autre chemin qu'avant (aucune attente, aucune ligne de journal, duree du round inchangee).
Avec le drapeau : attente avant openRound du round r >= 2, jamais au round 1, levee par continuer_R<r> ou continuer_tous, bornee.
"""
import ast
import inspect
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docker"))

from fl_v2 import runtime as RT  # noqa: E402


class Stand:
    """Le strict necessaire de l'agregateur pour sa pause : son dossier de sortie, son journal, son horloge de round."""

    def __init__(self, dossier):
        self.ctx = type("C", (), {"sortie": Path(dossier)})()
        self.lignes, self.t0 = [], 123.0

    def log(self, texte):
        self.lignes.append(texte)


class Pause(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="fix14_"))
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.a = Stand(self.d)

    def pause(self, r):
        RT.Aggregateur.pause_avant_ouverture(self.a, r)

    def attendre_fin(self, r, ecrit, delai=5.0):
        fil = threading.Thread(target=self.pause, args=(r,), daemon=True)
        fil.start()
        time.sleep(0.2)
        self.assertTrue(fil.is_alive(), "le round doit attendre")
        (self.d / ecrit).write_bytes(b"")
        fil.join(delai)
        self.assertFalse(fil.is_alive(), "le round doit repartir")

    def test_sans_drapeau_rien_ne_change(self):
        with mock.patch.object(RT.time, "sleep") as dort, mock.patch.object(RT.time, "monotonic") as horloge:
            for r in (1, 2, 3, 10):
                self.pause(r)
        dort.assert_not_called()
        horloge.assert_not_called()
        self.assertEqual(self.a.lignes, [])
        self.assertEqual(self.a.t0, 123.0)

    def test_sans_drapeau_un_fichier_de_reprise_ne_fait_rien(self):
        (self.d / "continuer_R02").write_bytes(b"")
        self.pause(2)
        self.assertEqual(self.a.lignes, [])
        self.assertEqual(self.a.t0, 123.0)

    def test_jamais_avant_le_premier_round(self):
        (self.d / RT.DRAPEAU_PAUSE).write_bytes(b"")
        with mock.patch.object(RT.time, "sleep") as dort:
            self.pause(1)
        dort.assert_not_called()
        self.assertEqual(self.a.lignes, [])

    def test_attend_son_propre_fichier(self):
        (self.d / RT.DRAPEAU_PAUSE).write_bytes(b"")
        (self.d / "continuer_R03").write_bytes(b"")               # le fichier d'un autre round ne compte pas
        self.attendre_fin(2, "continuer_R02")
        self.assertEqual(self.a.lignes[0], "R02 pause : attente de continuer_R02")
        self.assertRegex(self.a.lignes[1], r"^R02 pause levee apres \d+ s$")

    def test_la_duree_du_round_repart_de_la_fin_de_la_pause(self):
        (self.d / RT.DRAPEAU_PAUSE).write_bytes(b"")
        debut = time.time()
        self.attendre_fin(2, "continuer_R02")
        self.assertGreater(self.a.t0, debut)

    def test_lancer_en_automatique_pendant_une_pause(self):
        (self.d / RT.DRAPEAU_PAUSE).write_bytes(b"")
        self.attendre_fin(2, RT.CONTINUER_TOUS)
        self.a.lignes.clear()
        self.pause(3)                                             # les rounds restants s'enchainent
        self.assertEqual(self.a.lignes, [])

    def test_limite_sous_l_attente_des_agents(self):
        compose = (ROOT / "docker" / "docker-compose-fix3.yml").read_text(encoding="utf-8")
        self.assertEqual(set(__import__("re").findall(r'DELAI_S: "(\d+)"', compose)), {"3600"})
        self.assertLess(RT.PAUSE_MAX_S, 3600)
        (self.d / RT.DRAPEAU_PAUSE).write_bytes(b"")
        with mock.patch.object(RT, "PAUSE_MAX_S", 0.2), mock.patch.object(RT, "PAUSE_LECTURE_S", 0.01):
            self.pause(2)
        self.assertRegex(self.a.lignes[-1], r"^R02 pause levee apres \d+ s$")

    def test_appelee_avant_tout_le_reste_de_l_ouverture(self):
        corps = ast.parse(inspect.getsource(RT.Aggregateur.etape_ouverture_round).replace("    def", "def", 1).replace("\n    ", "\n")).body[0].body
        self.assertEqual(ast.unparse(corps[1]), "self.pause_avant_ouverture(r)")
        lignes = [ast.unparse(x) for x in corps[2:]]
        self.assertTrue(any("self.chaine.ouvrir_round(r)" in x for x in lignes))

    def test_aucun_calcul_dans_la_pause(self):
        source = inspect.getsource(RT.Aggregateur.pause_avant_ouverture)
        for mot in ("chaine", "canal", "global_state", "vc.", "rc[", "historique", "registre", "precedent"):
            self.assertNotIn(mot, source)

    def test_le_journal_est_celui_que_lit_la_console(self):
        sys.path.insert(0, str(ROOT / "demo_lab"))
        os.environ.setdefault("DEMO_LAB_READONLY", "1")
        from demo_lab.core import live_system as LS
        self.assertTrue(LS._PAUSE_START.search("[01:02:03] aggregateur | R02 pause : attente de continuer_R02"))
        self.assertEqual(LS._PAUSE_END.search("[01:02:03] aggregateur | R02 pause levee apres 12 s").groups(), ("02", "12"))
        from demo_lab.core import live_launch as LN
        self.assertEqual((LN.STEP_FLAG, LN.CONTINUE_ALL, LS.STEP_FLAG), (RT.DRAPEAU_PAUSE, RT.CONTINUER_TOUS, RT.DRAPEAU_PAUSE))


if __name__ == "__main__":
    unittest.main()
