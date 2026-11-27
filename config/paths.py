"""Chemins de la v2 : point d'entree unique.

ROOT est la racine de la v2, deduite de l'emplacement de ce fichier (config/paths.py -> ..),
ou imposee par la variable d'environnement PFE_V2_ROOT.
LLM_CACHE est une ressource partagee en LECTURE SEULE (surcharge : PFE_LLM_CACHE).

Toute ecriture de fichier passe par assert_inside_v2(path) : refus si le chemin sort de ROOT,
ou s'il designe la v1 (pfe_iot_besu_test) ou l'ancienne version STABLE (C:\\PFE_IOT\\pfe_iot).
"""
import os
from pathlib import Path

ROOT = Path(os.environ.get("PFE_V2_ROOT") or Path(__file__).resolve().parent.parent).resolve()

DATA_RAW = ROOT / "data" / "raw"
DATA_PROCESSED = ROOT / "data" / "processed"
MODELS = ROOT / "models"
RESULTS = ROOT / "results"
METRICS = RESULTS / "metrics"
FIGURES = RESULTS / "figures"
RESULTS_DATASET = RESULTS / "dataset"
DOCKER_OUTPUT = ROOT / "docker" / "output"
LLM_CACHE = Path(os.environ.get("PFE_LLM_CACHE") or r"C:\PFE_IOT\llm_cache")

# Projets voisins interdits en ecriture (jamais lus par ce module)
_PFE_IOT_DIR = Path(r"C:\PFE_IOT")
FORBIDDEN_ROOTS = (
    _PFE_IOT_DIR / "pfe_iot_besu_test",   # v1
    _PFE_IOT_DIR / "pfe_iot",             # ancienne version STABLE
)


def _norm(p):
    return os.path.normcase(os.path.abspath(os.path.realpath(str(p))))


def _is_within(path, parent):
    path, parent = _norm(path), _norm(parent)
    return path == parent or path.startswith(parent.rstrip("\\/") + os.sep)


def assert_inside_v2(path):
    """Retourne `path` (inchange) s'il est dans ROOT ; sinon leve PermissionError."""
    for forbidden in FORBIDDEN_ROOTS:
        if _is_within(path, forbidden):
            raise PermissionError(f"ecriture refusee : {path} est dans {forbidden} (hors v2)")
    if not _is_within(path, ROOT):
        raise PermissionError(f"ecriture refusee : {path} est hors de la v2 ({ROOT})")
    return path


def ensure_dir(path):
    """Cree un dossier de sortie apres verification (equivalent de os.makedirs(..., exist_ok=True))."""
    assert_inside_v2(path)
    os.makedirs(path, exist_ok=True)
    return path
