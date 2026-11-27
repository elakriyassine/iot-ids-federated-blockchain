"""Tests : run pre-demarre, attente de l'agregateur avant openRound du R1.

Lancement depuis la racine (env_v2) : python -B -m unittest tests.test_fix16_predemarrage -v
Sans le drapeau pre_demarrage : exactement le chemin d'avant (aucune attente au R1, aucune ligne, duree du round inchangee ; pause round par round
inchangee). Avec le drapeau : attente avant openRound du R1, levee par continuer_R01 (ou continuer_tous), bornee sous l'attente des agents ;
sans clic a la borne, arret sans ouvrir de round.
"""
import ast
import inspect
import re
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


class PreDemarrage(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="fix16_"))
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.a = Stand(self.d)

    def pause(self, r):
        RT.Aggregateur.pause_avant_ouverture(self.a, r)

    def drapeau(self, nom):
        (self.d / nom).write_bytes(b"")

    def attendre_fin(self, r, ecrit, delai=5.0):
        fil = threading.Thread(target=self.pause, args=(r,), daemon=True)
        fil.start()
        time.sleep(0.2)
        self.assertTrue(fil.is_alive(), "le round doit attendre")
        self.drapeau(ecrit)
        fil.join(delai)
        self.assertFalse(fil.is_alive(), "le round doit repartir")

    def test_sans_drapeau_le_chemin_d_avant(self):
        """Sans pre_demarrage : aucun round n'attend, avec ou sans le mode round par round au R1, aucune horloge lue, aucune ligne."""
        for drapeaux in ((), (RT.DRAPEAU_PAUSE,)):
            for nom in drapeaux:
                self.drapeau(nom)
            with mock.patch.object(RT.time, "sleep") as dort, mock.patch.object(RT.time, "monotonic") as horloge:
                self.pause(1)
                if not drapeaux:
                    for r in (2, 3, 10):
                        self.pause(r)
            dort.assert_not_called()
            horloge.assert_not_called()
            self.assertEqual(self.a.lignes, [])
            self.assertEqual(self.a.t0, 123.0)

    def test_sans_drapeau_continuer_r01_ne_fait_rien(self):
        self.drapeau("continuer_R01")
        self.pause(1)
        self.assertEqual(self.a.lignes, [])
        self.assertEqual(self.a.t0, 123.0)

    def test_attend_continuer_r01_avant_le_premier_round(self):
        self.drapeau(RT.DRAPEAU_PRE_DEMARRAGE)
        self.drapeau("continuer_R02")                               # le fichier d'un autre round ne compte pas
        debut = time.time()
        self.attendre_fin(1, "continuer_R01")
        self.assertEqual(self.a.lignes[0], "R01 pause : attente de continuer_R01")
        self.assertRegex(self.a.lignes[1], r"^R01 pause levee apres \d+ s$")
        self.assertGreater(self.a.t0, debut, "la duree du R1 repart du clic")

    def test_lancer_en_automatique_apres_le_clic(self):
        """Clic « Lancer en automatique » : continuer_R01 seul ; les rounds suivants s'enchainent sans attendre."""
        self.drapeau(RT.DRAPEAU_PRE_DEMARRAGE)
        self.attendre_fin(1, "continuer_R01")
        self.a.lignes.clear()
        with mock.patch.object(RT.time, "sleep") as dort, mock.patch.object(RT, "PAUSE_MAX_S", 0.2):   # an attente would end at once
            for r in (2, 3):
                try:
                    self.pause(r)
                except RuntimeError as ex:
                    self.fail(f"R{r} : {ex}")
        dort.assert_not_called()
        self.assertEqual(self.a.lignes, [])

    def test_lancer_round_par_round_apres_le_clic(self):
        """Clic « Lancer round par round » : la console ecrit round_par_round puis continuer_R01 ; le R2 attend son propre fichier."""
        self.drapeau(RT.DRAPEAU_PRE_DEMARRAGE)
        self.drapeau(RT.DRAPEAU_PAUSE)
        self.attendre_fin(1, "continuer_R01")
        self.attendre_fin(2, "continuer_R02")
        self.assertEqual(self.a.lignes[2], "R02 pause : attente de continuer_R02")

    def test_le_drapeau_ne_touche_que_le_premier_round(self):
        self.drapeau(RT.DRAPEAU_PRE_DEMARRAGE)
        with mock.patch.object(RT, "PAUSE_MAX_S", 0.2), mock.patch.object(RT, "PAUSE_LECTURE_S", 0.01):   # an attente would end at once
            for r in (2, 5, 10):
                try:
                    self.pause(r)
                except RuntimeError as ex:
                    self.fail(f"R{r} : {ex}")
        self.assertEqual(self.a.lignes, [])
        self.assertEqual(self.a.t0, 123.0)

    def test_borne_sans_clic_arret_sans_ouvrir_de_round(self):
        self.drapeau(RT.DRAPEAU_PRE_DEMARRAGE)
        with mock.patch.object(RT, "PAUSE_MAX_S", 0.2), mock.patch.object(RT, "PAUSE_LECTURE_S", 0.01):
            with self.assertRaisesRegex(RuntimeError, r"^R01 pre-demarrage : aucun lancement apres \d+ s, run arrete sans ouvrir de round$"):
                self.pause(1)
        self.assertEqual(self.a.lignes, ["R01 pause : attente de continuer_R01"])
        self.assertEqual(self.a.t0, 123.0)

    def test_la_pause_du_fix14_reprend_toujours_seule_a_sa_borne(self):
        self.drapeau(RT.DRAPEAU_PAUSE)
        with mock.patch.object(RT, "PAUSE_MAX_S", 0.2), mock.patch.object(RT, "PAUSE_LECTURE_S", 0.01):
            self.pause(2)
        self.assertRegex(self.a.lignes[-1], r"^R02 pause levee apres \d+ s$")

    def test_borne_sous_le_plus_court_delai(self):
        """Delais etudies : agents qui attendent l'ouverture DELAI_S = 3600 s (le plus court) ; PRESENCE_S = 300 s ne court qu'apres la pause ;
        Redis sans delai d'inactivite (redis-server sans --timeout), socket_timeout 120 s seulement pendant une commande ; Prosody sans
        delai d'inactivite c2s (mod_ping repond, presence des agents toutes les 15 s). La console remplace le run avant la borne."""
        compose = (ROOT / "docker" / "docker-compose-fix3.yml").read_text(encoding="utf-8")
        self.assertEqual(set(re.findall(r'DELAI_S: "(\d+)"', compose)), {"3600"})
        self.assertNotIn("--timeout", compose)
        prosody = (ROOT / "docker" / "prosody_v2" / "prosody.cfg.lua").read_text(encoding="utf-8")
        self.assertNotRegex(prosody, r"c2s_timeout|c2s_close_timeout")
        self.assertLess(RT.PAUSE_MAX_S, 3600)
        sys.path.insert(0, str(ROOT))
        launch = (ROOT / "demo_lab" / "core" / "live_launch.py").read_text(encoding="utf-8")
        renew = float(re.search(r"^RENEW_S = ([\d.]+)", launch, re.M).group(1))
        self.assertLess(renew, RT.PAUSE_MAX_S, "la console remplace le run pre-demarre avant la borne du runtime")

    def test_structure_le_test_d_avant_garde_en_tete(self):
        corps = ast.parse(inspect.getsource(RT.Aggregateur.pause_avant_ouverture).replace("    def", "def", 1).replace("\n    ", "\n")).body[0].body
        self.assertEqual(ast.unparse(corps[1]), "pre = r == 1 and (self.ctx.sortie / DRAPEAU_PRE_DEMARRAGE).exists()")
        self.assertEqual(ast.unparse(corps[2].test), "not pre and (r < 2 or not (self.ctx.sortie / DRAPEAU_PAUSE).exists())")
        self.assertIsInstance(corps[2].body[0], ast.Return)

    def test_aucun_calcul_dans_la_pause(self):
        source = inspect.getsource(RT.Aggregateur.pause_avant_ouverture)
        for mot in ("chaine", "canal", "global_state", "vc.", "rc[", "historique", "registre", "precedent"):
            self.assertNotIn(mot, source)

    def test_le_lanceur_ecrit_le_drapeau(self):
        lanceur = (ROOT / "demo" / "lancer_systeme_reel.ps1").read_text(encoding="utf-8")
        self.assertIn("[switch]$PreDemarrage", lanceur)
        self.assertIn("if ($PreDemarrage) { Set-Content -Path (Join-Path $Sortie 'aggregateur\\pre_demarrage')", lanceur)
        self.assertIn("if ($PreDemarrage -and $RoundParRound) { throw", lanceur)
        self.assertEqual(RT.DRAPEAU_PRE_DEMARRAGE, "pre_demarrage")


class EtatDuRun(unittest.TestCase):
    """Vu sur 2 pre-demarrages : le lanceur s'arretait sur « Cannot create a file when that file already exists » en ecrivant en_cours.json
    pendant que la console le lisait (Windows refuse le remplacement d'un fichier ouvert sans partage de suppression)."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp(prefix="fix16_etat_"))
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        source = (ROOT / "demo" / "lancer_systeme_reel.ps1").read_text(encoding="utf-8")
        self.fonction = re.search(r"^function Write-TexteUtf8.*?^}\r?$", source, re.M | re.S).group(0)

    def ecrire(self, texte):
        commande = f"$ErrorActionPreference = 'Stop'; $EssaisEtat = 30; {self.fonction}; Write-TexteUtf8 '{self.d / 'en_cours.json'}' '{texte}'"
        import subprocess
        return subprocess.run(["powershell", "-NoProfile", "-Command", commande], capture_output=True, text=True, timeout=60)

    @unittest.skipUnless(sys.platform == "win32", "partage de fichier propre a Windows")
    def test_un_lecteur_qui_tient_le_fichier_ne_fait_plus_echouer_le_lanceur(self):
        cible = self.d / "en_cours.json"
        cible.write_text("ancien", encoding="utf-8")
        h = open(cible, "rb")                                  # la console : open() de Python, sans partage de suppression
        threading.Timer(1.0, h.close).start()
        r = self.ecrire("nouveau")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(cible.read_text(encoding="utf-8"), "nouveau")
        self.assertFalse((self.d / "en_cours.json.tmp").exists())

    @unittest.skipUnless(sys.platform == "win32", "partage de fichier propre a Windows")
    def test_au_dela_de_3_s_l_erreur_reste_visible(self):
        cible = self.d / "en_cours.json"
        cible.write_text("ancien", encoding="utf-8")
        with open(cible, "rb"):
            r = self.ecrire("nouveau")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(cible.read_text(encoding="utf-8"), "ancien")

    def test_l_arret_ecrit_aussi_avec_nouveaux_essais(self):
        arret = (ROOT / "demo" / "arreter_systeme_reel.ps1").read_text(encoding="utf-8")
        self.assertIn("try { Move-Item -Force $tmp $EtatRun -ErrorAction Stop; break }", arret)
        self.assertIn("catch { if ($essai -ge 30) { throw } ; Start-Sleep -Milliseconds 100 }", arret)


if __name__ == "__main__":
    unittest.main()
