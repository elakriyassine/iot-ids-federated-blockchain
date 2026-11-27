"""Isolation de la v2 vis-a-vis de la v1 (pfe_iot_besu_test) et de l'ancienne version STABLE (C:\\PFE_IOT\\pfe_iot).

unittest, sans reseau ni Docker : analyse de fichiers uniquement (les fichiers secrets ne sont jamais ouverts).
    python -B -m unittest tests.test_v2_isolation -v      (depuis la racine de la v2)
"""
import fnmatch
import json
import os
import re
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from config import paths  # noqa: E402

FORBIDDEN_PATH = re.compile(r"pfe_iot_besu_test|PFE_IOT[\\/]+pfe_iot(?![\w-])", re.I)

# Dossiers exclus du test 1 : historique (legacy, audits, doc d'explication, journaux de runs) et donnees/sorties
SKIP_DIRS = {".git", "legacy", "audit_v2", "data", "results", "explication", "deployments", "output",
             "__pycache__", ".tmp_tests", ".ipynb_checkpoints", "llm_adapter"}
TEXT_EXT = {".py", ".ipynb", ".yml", ".yaml", ".ps1", ".sh", ".bat", ".toml", ".cfg", ".ini", ".lua", ".json", ".txt",
            ".example", ".sol", ".js", ".html", ".css"}
TEXT_NAMES = {"Dockerfile", ".gitignore", "README.md"}
# Fichiers qui contiennent ces chemins A DESSEIN, comme garde (refus d'ecriture ou de lecture)
GUARD_FILES = {"config/paths.py", "tests/test_v2_isolation.py", "demo_lab/check_demo_lab.py"}

COMPOSE_FILES = ["docker/docker-compose.yml", "docker/docker-compose-besu-shadow.override.yml",
                 "docker/docker-compose-besu-shadow-smoke.override.yml", "docker/docker-compose-besu-final.override.yml",
                 "docker/besu/docker-compose-besu.yml", "docker/docker-compose-sim-linux.yml"]
PUBLIC_IMAGES = {"redis:7-alpine", "hyperledger/besu:24.12.2"}       # images publiques, jamais construites par la v2
V1_HOST_PORTS = {8545, 30303, 6379, 5222, 8501, 8502, 8503, 8504}
V1_NAMES = re.compile(r"pfe-besu-test|10\.77\.0\.|pfe-fl-shadow-")

SECRET_FILE_GLOBS = [".env", "*.key", "test_accounts.json", ".env.besu"]


def walk(root, skip=SKIP_DIRS):
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in skip]
        for fn in fns:
            yield Path(dp) / fn


def rel(p):
    return p.relative_to(ROOT).as_posix()


def load_compose(relpath):
    return yaml.safe_load((ROOT / relpath).read_text(encoding="utf-8")) or {}


class TestNoV1Paths(unittest.TestCase):
    """1. aucun fichier texte de la v2 ne cite la v1 ni STABLE (hors legacy/, .git, audit_v2/, docs d'historique)."""

    def test_no_absolute_v1_or_stable_path(self):
        hits = []
        for p in walk(ROOT):
            r = rel(p)
            if r in GUARD_FILES:
                continue
            if p.name.startswith(".env") and p.suffix != ".example":
                continue                                   # secrets : jamais ouverts (voir test 4)
            if not (p.suffix.lower() in TEXT_EXT or p.name in TEXT_NAMES):
                continue
            if p.suffix == ".md" and p.name != "README.md":
                continue
            if p.stat().st_size > 5_000_000:
                continue
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if p.suffix == ".ipynb":                       # source des cellules seulement (sorties = historique)
                txt = "\n".join("".join(c["source"]) for c in json.loads(txt)["cells"])
            for m in FORBIDDEN_PATH.finditer(txt):
                hits.append(f"{r}:{txt.count(chr(10), 0, m.start()) + 1}: {m.group(0)}")
        self.assertEqual(hits, [], "chemins v1 / STABLE restants :\n" + "\n".join(hits))


class TestDockerNames(unittest.TestCase):
    """2. conteneurs / reseaux / images / projets compose de la v2 : prefixe v2- ou pfe-v2 ; 3. aucun port hote v1."""

    def test_project_names(self):
        for f in ("docker/docker-compose.yml", "docker/besu/docker-compose-besu.yml"):
            self.assertTrue(str(load_compose(f).get("name", "")).startswith("pfe-v2"), f"{f}: name: absent ou hors pfe-v2")
        for f in COMPOSE_FILES:
            name = load_compose(f).get("name")
            self.assertTrue(name is None or str(name).startswith("pfe-v2"), f"{f}: name: {name}")

    def test_containers_images_networks_volumes(self):
        bad = []
        for f in COMPOSE_FILES:
            c = load_compose(f)
            for svc, s in (c.get("services") or {}).items():
                s = s or {}
                cn = s.get("container_name")
                if cn is not None and not (cn.startswith("v2-") or cn.startswith("pfe-v2")):
                    bad.append(f"{f}:{svc}: container_name {cn}")
                img = s.get("image")
                if img is not None and img not in PUBLIC_IMAGES and not img.startswith("pfe-v2-"):
                    bad.append(f"{f}:{svc}: image {img}")
                if "build" in s and img is None and f == "docker/docker-compose.yml":
                    bad.append(f"{f}:{svc}: build sans image pfe-v2-*")
            for key, n in (c.get("networks") or {}).items():
                nm = (n or {}).get("name")            # sans name:, compose prefixe par le projet (pfe-v2 / pfe-v2-besu)
                if nm is None and ((n or {}).get("external") or c.get("name") is None):
                    bad.append(f"{f}: reseau {key} sans name: (externe ou projet non nomme)")
                elif nm is not None and not nm.startswith("pfe-v2"):
                    bad.append(f"{f}: reseau {key} -> {nm}")
            for key, v in (c.get("volumes") or {}).items():
                nm = (v or {}).get("name", key)
                if not str(nm).startswith("pfe-v2-"):
                    bad.append(f"{f}: volume {nm}")
            parsed = json.dumps(c)                    # contenu interprete (les commentaires peuvent citer la v1)
            bad += [f"{f}: reference v1 {m.group(0)}" for m in V1_NAMES.finditer(parsed)]
        self.assertEqual(bad, [], "\n".join(bad))

    def test_main_network_named(self):
        nets = load_compose("docker/docker-compose.yml").get("networks") or {}
        self.assertIn("pfe-v2-net", [(n or {}).get("name") for n in nets.values()])

    def test_no_v1_host_port(self):
        bad = []
        for f in COMPOSE_FILES:
            for svc, s in (load_compose(f).get("services") or {}).items():
                for port in (s or {}).get("ports") or []:
                    host = port.get("published") if isinstance(port, dict) else str(port).rsplit(":", 1)[0].split(":")[-1]
                    if host is not None and int(str(host).split("-")[0]) in V1_HOST_PORTS:
                        bad.append(f"{f}:{svc}: {port}")
        for toml in ("demo_lab/.streamlit/config.toml", "demo_soc/.streamlit/config.toml"):
            m = re.search(r"^port\s*=\s*(\d+)", (ROOT / toml).read_text(encoding="utf-8"), re.M)
            if m is None or int(m.group(1)) in V1_HOST_PORTS:
                bad.append(f"{toml}: port {m and m.group(1)}")
        self.assertEqual(bad, [], "\n".join(bad))


class TestNoSecrets(unittest.TestCase):
    """4. aucun fichier secret commitable dans la v2 (verifie par le NOM, sans ouvrir les fichiers).

    Depuis l'initialisation de la chaine v2 (v2_besu_init.ps1), les cles et .env de la v2 existent legitimement :
    chacun doit etre ignore par git et absent de l'index (git check-ignore / git ls-files)."""

    def test_no_secret_files(self):
        import subprocess
        trouves = self.fichiers_secrets()
        exposes = [f for f in trouves
                   if subprocess.run(["git", "check-ignore", "-q", f.rstrip("/")], cwd=ROOT).returncode != 0
                   or subprocess.run(["git", "ls-files", "--error-unmatch", f.rstrip("/")], cwd=ROOT,
                                     capture_output=True).returncode == 0]
        self.assertEqual(exposes, [], "secrets non ignores ou suivis par git : " + ", ".join(exposes))

    def fichiers_secrets(self):
        found = []
        for dp, dns, fns in os.walk(ROOT):
            dns[:] = [d for d in dns if d != ".git"]
            for d in dns:
                if d == "runtime_keys" or d == "secrets" and os.listdir(os.path.join(dp, d)):
                    found.append(rel(Path(dp) / d) + "/")
            for fn in fns:
                if any(fnmatch.fnmatch(fn, g) for g in SECRET_FILE_GLOBS) or \
                        fn == "key" and fnmatch.fnmatch(os.path.basename(dp), "validator*"):
                    found.append(rel(Path(dp) / fn))
        return found

    def test_env_example_has_no_values(self):
        for f in ("docker/.env.example", "docker/besu/.env.example"):
            for line in (ROOT / f).read_text(encoding="utf-8").splitlines():
                if line.strip() and not line.lstrip().startswith("#"):
                    self.assertTrue(line.split("=", 1)[1].strip() == "CHANGE_ME", f"{f}: {line}")


class TestAssertInsideV2(unittest.TestCase):
    """5. assert_inside_v2 refuse la v1, STABLE et tout chemin hors de la v2."""

    def test_refuses_v1_and_stable(self):
        for p in (r"C:\PFE_IOT\pfe_iot_besu_test", r"C:\PFE_IOT\pfe_iot_besu_test\results\x.csv",
                  r"C:\PFE_IOT\pfe_iot", r"C:\PFE_IOT\pfe_iot\models\main_model.pth", "c:/pfe_iot/PFE_IOT_x", "c:/PFE_IOT/PFE_IOT/data",
                  str(paths.ROOT / ".." / "pfe_iot" / "x"), r"C:\PFE_IOT\llm_cache\x", r"C:\Windows\Temp\x"):
            with self.assertRaises(PermissionError, msg=p):
                paths.assert_inside_v2(p)

    def test_accepts_v2(self):
        for p in (paths.MODELS / "m.pth", paths.METRICS / "a.csv", paths.DATA_PROCESSED, paths.ROOT):
            self.assertEqual(paths.assert_inside_v2(p), p)

    def test_paths_point_inside_v2(self):
        for name in ("DATA_RAW", "DATA_PROCESSED", "MODELS", "RESULTS", "DOCKER_OUTPUT"):
            paths.assert_inside_v2(getattr(paths, name))
        self.assertEqual(paths.ROOT, ROOT)


if __name__ == "__main__":
    unittest.main()
