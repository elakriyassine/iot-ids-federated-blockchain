"""Dossier temporaire des tests Besu : jamais results/ ni un fichier suivi par git.

Importer ce module AVANT de creer un FLBlockchainShadowAdapter : il fixe FL_SHADOW_RESULTS_DIR vers
<v2>/.tmp_tests/besu_xxxx (dans la v2, donc accepte par config.paths.assert_inside_v2 ; ignore par git),
supprime a la fin du processus.
"""
import atexit
import os
import shutil
import tempfile
from pathlib import Path

_TMP_ROOT = Path(__file__).resolve().parents[2] / ".tmp_tests"
_TMP_ROOT.mkdir(exist_ok=True)
TMP_DIR = tempfile.mkdtemp(prefix="besu_", dir=_TMP_ROOT)
os.environ["FL_SHADOW_RESULTS_DIR"] = TMP_DIR
atexit.register(shutil.rmtree, TMP_DIR, True)
