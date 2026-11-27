"""Prepare docker/shared_v2/ pour le run Docker v2 (hote, env_v2) : memes donnees, modele et scenarios que NB07 v2.

  python -B docker/v2_prepare_data.py            (depuis la racine de la v2 ; quelques secondes)

Ecrit (sans rien lire de secret) :
  shared_v2/agents/<nom>.safetensors  : X/y train et validation locale (15 %, graine 42) + indices + poids de classes
  shared_v2/commun_val.safetensors, commun_test.safetensors : VAL et TEST communes (agregateur)
  shared_v2/modele_initial.safetensors : models/main_model.pth (SHA-256 verifie contre 05_fl_config.json)
  shared_v2/scenarios/<scenario>.json : attaquants, attaque, debut, parametres lus dans le JSON de simulation
  shared_v2/manifeste.json : empreintes des indices de chaque agent et hash du modele initial
Les sous-echantillons sont construits par le code de la simulation (partitions_nb05, separer_val_locale,
sous_echantillonner) avec les parametres enregistres dans les JSON de NB07 v2.
"""
import hashlib
import json
import pickle
import sys
from pathlib import Path

import numpy as np
import torch
from safetensors.numpy import save_file as save_npz

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "docker"))
from config.paths import assert_inside_v2  # noqa: E402
from src_fl import partitions, simulation  # noqa: E402
from fl_v2 import protocole as P  # noqa: E402
from fl_v2.identites import NOMS  # noqa: E402
from fl_v2.securite import hash_modele, serialiser  # noqa: E402

SCENARIOS_FIX3 = ("1att_bruit_gaussien_r1", "2att_collusion_r1", "1att_sign_flip_r1")
GRAINE = 42
RUNS = ROOT / "results" / "byzantin_v2" / "runs"
SORTIE = ROOT / "docker" / "shared_v2"


def charger(chemin):
    with open(chemin, "rb") as h:
        return pickle.load(h)


def sha256_fichier(chemin):
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()


def defense_retenue():
    """Defense du run Docker lue dans les criteres pre-enregistres de NB07 v2 (jamais ecrite a la main)."""
    metrics = ROOT / "results" / "metrics"
    v2 = json.loads((metrics / "07v2_critere_vote_v2.json").read_text(encoding="utf-8"))["defense_vote_retenue"]
    v4 = json.loads((metrics / "07v2_critere_vote_v4.json").read_text(encoding="utf-8"))["defense_vote_retenue"]
    assert v2 == v4, f"criteres incoherents : v2 -> {v2}, v4 -> {v4}"
    assert v4 == P.DEFENSE, f"defense retenue {v4} differente de celle du runtime ({P.DEFENSE})"
    return v4


def json_simulation(scenario):
    return RUNS / f"{scenario}__{defense_retenue()}__s{GRAINE}.json"


def scenario_depuis_simulation(scenario):
    chemin = json_simulation(scenario)
    r = json.loads(chemin.read_text(encoding="utf-8"))
    assert r["defense"] == defense_retenue() and r["graine"] == GRAINE and r["scenario"] == scenario
    return {"scenario": scenario, "attaque": r["attaque"], "n_attaquants": r["n_attaquants"],
            "debut": r["debut"] if r["debut"] is not None else 10 ** 6, "attaquants": r["attaquants"],
            "graine": GRAINE, "defense": defense_retenue(), "params": r["params"],
            "source": chemin.relative_to(ROOT).as_posix(), "source_sha256": sha256_fichier(chemin)}


def sous_echantillons(params):
    """Indices locaux de chaque agent, par le code de la simulation (identique a NB07 v2, cellule 'donnees')."""
    proc, models = ROOT / "data" / "processed", ROOT / "models"
    fl = json.loads((models / "05_fl_config.json").read_text(encoding="utf-8"))
    y_train = np.asarray(charger(proc / "y_train.pkl"), dtype=np.int64).ravel()
    le = charger(models / "label_encoder.pkl")
    parts = partitions.partitions_nb05(y_train, charger(proc / "partitions_fl.pkl"), le.classes_, seed=fl["seed"])
    locales = partitions.separer_val_locale(parts, params.fraction_val_locale, params.graine_donnees)
    return simulation.sous_echantillonner(locales, params.fraction_donnees, params.graine_donnees), fl


def main():
    assert_inside_v2(SORTIE)
    scenarios = [scenario_depuis_simulation(s) for s in SCENARIOS_FIX3]
    params = simulation.Params(**scenarios[0]["params"])
    assert all(s["params"] == scenarios[0]["params"] for s in scenarios)
    locales, fl = sous_echantillons(params)
    proc, models = ROOT / "data" / "processed", ROOT / "models"
    X_train = np.asarray(charger(proc / "X_train.pkl"), dtype=np.float32)
    y_train = np.asarray(charger(proc / "y_train.pkl"), dtype=np.int64).ravel()
    poids = np.asarray(charger(models / "class_weights_normalized.pkl"), dtype=np.float32)
    depart = models / "main_model.pth"
    assert sha256_fichier(depart) == fl["warm_start_checkpoint_sha256"], "main_model.pth different de NB05"
    etat_depart = torch.load(depart, map_location="cpu")

    (SORTIE / "agents").mkdir(parents=True, exist_ok=True)
    (SORTIE / "scenarios").mkdir(exist_ok=True)
    manifeste = {"modele_initial": "models/main_model.pth", "main_model_sha256": sha256_fichier(depart),
                 "modele_initial_hash": hash_modele(etat_depart), "params": scenarios[0]["params"], "agents": {}}
    for nom, (tr, va) in zip(NOMS, locales):
        tr, va = np.asarray(tr, dtype=np.int64), np.asarray(va, dtype=np.int64)
        save_npz({"X_train": np.ascontiguousarray(X_train[tr]), "y_train": np.ascontiguousarray(y_train[tr]),
                  "X_val": np.ascontiguousarray(X_train[va]), "y_val": np.ascontiguousarray(y_train[va]),
                  "idx_train": tr, "idx_val": va, "class_weights": poids},
                 str(assert_inside_v2(SORTIE / "agents" / f"{nom}.safetensors")))
        manifeste["agents"][nom] = {"n_train": int(len(tr)), "n_val": int(len(va)),
                                    "empreinte_indices": P.empreinte_indices(tr, va)}
    for k in ("val", "test"):
        X = np.asarray(charger(proc / f"X_{k}.pkl"), dtype=np.float32)
        y = np.asarray(charger(proc / f"y_{k}.pkl"), dtype=np.int64).ravel()
        save_npz({f"X_{k}": np.ascontiguousarray(X), f"y_{k}": np.ascontiguousarray(y)},
                 str(assert_inside_v2(SORTIE / f"commun_{k}.safetensors")))
    (assert_inside_v2(SORTIE / "modele_initial.safetensors")).write_bytes(serialiser(etat_depart))
    for s in scenarios:
        (assert_inside_v2(SORTIE / "scenarios" / f"{s['scenario']}.json")).write_text(
            json.dumps(s, indent=1), encoding="utf-8")
    (assert_inside_v2(SORTIE / "manifeste.json")).write_text(json.dumps(manifeste, indent=1), encoding="utf-8")
    print(f"OK - {SORTIE} : {len(NOMS)} agents "
          f"({', '.join(n + ' ' + str(v['n_train']) + '/' + str(v['n_val']) for n, v in manifeste['agents'].items())}), "
          f"{len(scenarios)} scenarios, modele initial {manifeste['modele_initial_hash'][:16]}")


if __name__ == "__main__":
    main()
