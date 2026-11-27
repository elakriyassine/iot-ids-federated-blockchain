"""Simulation de reference sous Linux (critere (a') de docker/PROTOCOLE_FIX3.md).

Lancee par docker/v2_sim_linux.ps1 dans l'image du runtime (conteneur v2-sim-linux, sans reseau) :
    python -B -m fl_v2.sim_linux
Meme code que NB07 v2 (src_fl/simulation.py, monte en lecture seule), memes donnees et parametres (cellules
'parametres' et 'donnees' de NB07 v2 ; parametres lus dans le JSON de simulation via shared_v2/scenarios), meme
configuration torch que les agents Docker (protocole.regler_torch : TORCH_THREADS threads, 1 thread inter-op).
Avant tout calcul : indices locaux de chaque agent = empreintes de shared_v2/manifeste.json (donnees des agents
Docker), modele de depart = main_model.pth (SHA-256 de 05_fl_config.json, hash du modele initial Docker).

Entrees (variables d'environnement) : DONNEES (shared_v2), V2_DATA (data/processed), V2_MODELS (models),
SORTIE, SCENARIOS (liste separee par des virgules), TORCH_THREADS ; N_ROUNDS reserve aux tests.
Sorties dans SORTIE (results/byzantin_v2_linux/, jamais results/byzantin_v2/) : runs/<id>.json (format NB07 v2 ;
une configuration interrompue reprend au dernier round termine, une terminee est relue), environnement.json,
journal.log.
"""
import hashlib
import json
import os
import pickle
import platform
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
import sklearn
import torch

from src_fl import partitions, simulation
from src_fl.modele import MSCNN_BiLSTM_Attention, N_PARAMETRES

from . import protocole as P
from .identites import NOMS
from .securite import hash_modele

SCENARIOS_FIX3 = ("1att_bruit_gaussien_r1", "2att_collusion_r1", "1att_sign_flip_r1")
GRAINE = 42


def charger(chemin):
    with open(chemin, "rb") as h:
        return pickle.load(h)


def sha256_fichier(chemin):
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()


def config_torch():
    """Configuration numerique du processus (comparee a la ligne 'torch ...' du journal de chaque agent)."""
    return {"torch": torch.__version__, "numpy": np.__version__, "scikit_learn": sklearn.__version__,
            "threads": torch.get_num_threads(), "interop": torch.get_num_interop_threads(),
            "mkl": torch.backends.mkl.is_available(), "onednn": torch.backends.mkldnn.is_available(),
            "cpu_capability": torch.backends.cpu.get_cpu_capability(), "plateforme": sys.platform,
            "machine": platform.machine(), "python": platform.python_version()}


def verifier_sortie(sortie):
    """Les resultats de NB07 v2 (results/byzantin_v2/) sont en lecture seule : jamais une sortie."""
    sortie = Path(sortie).resolve()
    if sortie.name == "byzantin_v2" and sortie.parent.name == "results":
        raise PermissionError(f"{sortie} : resultats de NB07 v2 (lecture seule)")
    return sortie


def params_nb07(fl, scenarios):
    """Parametres de NB07 v2 (cellule 'parametres'), identiques pour les 3 scenarios et au protocole de NB05."""
    p = simulation.Params(**scenarios[0]["params"])
    assert all(simulation.Params(**s["params"]) == p for s in scenarios), "parametres differents entre scenarios"
    attendu = simulation.Params(n_rounds=fl["n_rounds"], local_epochs=fl["local_epochs"],
                                local_batch=fl["local_batch"], lr=fl["local_lr"],
                                weight_decay=fl["local_weight_decay"], clip=fl["gradient_clip"],
                                fraction_donnees=p.fraction_donnees)
    assert p == attendu, f"parametres du JSON de simulation {p} != protocole de NB05 {attendu}"
    return p


def donnees_nb07(proc, models, p, fl, manifeste):
    """Cellule 'donnees' de NB07 v2 ; indices locaux verifies contre ceux des agents Docker (manifeste)."""
    X_train = np.asarray(charger(proc / "X_train.pkl"), dtype=np.float32)
    y_train = np.asarray(charger(proc / "y_train.pkl"), dtype=np.int64).ravel()
    X_val = np.asarray(charger(proc / "X_val.pkl"), dtype=np.float32)
    y_val = np.asarray(charger(proc / "y_val.pkl"), dtype=np.int64).ravel()
    X_test = np.asarray(charger(proc / "X_test.pkl"), dtype=np.float32)
    y_test = np.asarray(charger(proc / "y_test.pkl"), dtype=np.int64).ravel()
    label_encoder = charger(models / "label_encoder.pkl")
    class_weights = np.asarray(charger(models / "class_weights_normalized.pkl"), dtype=np.float32)
    n_classes = len(label_encoder.classes_)
    assert X_train.shape[1:] == X_val.shape[1:] == X_test.shape[1:] == (15, 39) and n_classes == 34
    parts = partitions.partitions_nb05(y_train, charger(proc / "partitions_fl.pkl"), label_encoder.classes_,
                                       seed=fl["seed"])
    locales = partitions.separer_val_locale(parts, p.fraction_val_locale, p.graine_donnees)
    locales = simulation.sous_echantillonner(locales, p.fraction_donnees, p.graine_donnees)
    assert tuple(partitions.CLIENTS) == NOMS
    for nom, (tr, va) in zip(NOMS, locales):
        assert P.empreinte_indices(tr, va) == manifeste["agents"][nom]["empreinte_indices"], \
            f"{nom} : indices locaux differents de ceux de l'agent Docker (shared_v2/manifeste.json)"
    return simulation.Donnees(X_train, y_train, X_val, y_val, X_test, y_test, class_weights, n_classes, locales)


def modele_depart(models, fl, manifeste):
    chemin = models / "main_model.pth"
    assert sha256_fichier(chemin) == fl["warm_start_checkpoint_sha256"], "main_model.pth different de NB05"
    etat = torch.load(chemin, map_location="cpu")
    m = MSCNN_BiLSTM_Attention()
    m.load_state_dict(etat, strict=True)
    assert sum(x.numel() for x in m.parameters()) == N_PARAMETRES
    assert hash_modele(etat) == manifeste["modele_initial_hash"], "modele de depart different de celui des agents"
    return etat


def main():
    P.regler_torch(os.environ.get("TORCH_THREADS", "4"))       # avant tout calcul (threads inter-op fixes une fois)
    donnees_dir = Path(os.environ.get("DONNEES", "/donnees"))
    proc = Path(os.environ.get("V2_DATA", "/v2/data/processed"))
    models = Path(os.environ.get("V2_MODELS", "/v2/models"))
    sortie = verifier_sortie(os.environ.get("SORTIE", "/sortie"))
    noms = [s for s in os.environ.get("SCENARIOS", ",".join(SCENARIOS_FIX3)).split(",") if s]
    assert noms and set(noms) <= set(SCENARIOS_FIX3), noms
    (sortie / "runs").mkdir(parents=True, exist_ok=True)

    def journal(message):
        ligne = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {message}"
        print(ligne, flush=True)
        with open(sortie / "journal.log", "a", encoding="utf-8") as h:
            h.write(ligne + "\n")

    env = config_torch()
    journal(f"torch {env['torch']} | threads {env['threads']} (interop {env['interop']}) | MKL {env['mkl']} | "
            f"oneDNN {env['onednn']} | {env['cpu_capability']} | {env['plateforme']} {env['machine']}")
    fl = json.loads((models / "05_fl_config.json").read_text(encoding="utf-8"))
    manifeste = json.loads((donnees_dir / "manifeste.json").read_text(encoding="utf-8"))
    scenarios = [json.loads((donnees_dir / "scenarios" / f"{n}.json").read_text(encoding="utf-8")) for n in noms]
    p = params_nb07(fl, scenarios)
    n_rounds = int(os.environ.get("N_ROUNDS", p.n_rounds))
    t0 = time.perf_counter()
    donnees = donnees_nb07(proc, models, p, fl, manifeste)
    etat_depart = modele_depart(models, fl, manifeste)
    journal(f"donnees et modele de depart de NB07 v2 verifies contre shared_v2 ({time.perf_counter() - t0:.0f} s) ; "
            f"{p}")

    chemin_env = sortie / "environnement.json"
    resume = json.loads(chemin_env.read_text(encoding="utf-8")) if chemin_env.exists() else {"scenarios": {}}
    for sc in scenarios:
        scenario = simulation.Scenario(sc["n_attaquants"], sc["attaque"], sc["debut"])
        assert scenario.id == sc["scenario"] and sc["defense"] == P.DEFENSE and sc["graine"] == GRAINE, sc["scenario"]
        t1 = time.perf_counter()
        r = simulation.executer_config(scenario, P.DEFENSE, GRAINE, donnees, etat_depart, p, str(sortie),
                                       journal=journal, n_rounds=n_rounds)
        assert r["attaquants"] == sc["attaquants"], (r["attaquants"], sc["attaquants"])
        fichier = sortie / "runs" / f"{r['config']}.json"
        resume["scenarios"][sc["scenario"]] = {
            "json": f"runs/{fichier.name}", "sha256": sha256_fichier(fichier), "n_rounds": r["n_rounds"],
            "val_f1_final": r["val_f1_final"], "test_f1": r["test_f1"], "duree_s": round(time.perf_counter() - t1, 1),
            "source_nb07": sc["source"], "source_nb07_sha256": sc["source_sha256"]}
        journal(f"{r['config']} termine : VAL F1 final {r['val_f1_final']:.6f}, TEST F1 {r['test_f1']:.6f}")
        resume.update({"environnement": env, "date": f"{datetime.now():%Y-%m-%d %H:%M:%S}",
                       "manifeste_modele_initial_hash": manifeste["modele_initial_hash"]})
        chemin_env.write_text(json.dumps(resume, indent=1), encoding="utf-8")
    journal(f"OK - simulation Linux : {len(scenarios)} scenario(s) en {(time.perf_counter() - t0) / 60:.1f} min")


if __name__ == "__main__":
    main()
