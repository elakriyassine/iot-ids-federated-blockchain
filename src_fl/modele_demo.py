"""Modele de demonstration unique : choix par la regle de docs/PROTOCOLE_FIX4.md, puis lecture verifiee.

  python -B -m src_fl.modele_demo        (env_v2, depuis la racine ; ~3 min : F1 VAL et TEST des 5 candidats)

Regle declaree avant le calcul : le modele retenu est le candidat de plus haut F1 macro sur la VAL commune
(data/processed/X_val, 34 classes, simulation.metriques comme NB07 v2 et le runtime v2) ; egalite exacte : premier candidat
dans l'ordre de CANDIDATS. Le F1 TEST est calcule pour information et n'intervient jamais dans le choix.
Ecrit results/metrics/fix4_choix_modele.csv et config/modele_demo.json (fichier, SHA-256, F1 VAL, F1 TEST, date,
trace du run Docker v2). config/modele_demo.json n'est jamais reecrit : une relance recalcule et verifie que le choix est le meme.
Tous les consommateurs lisent le modele par charger_modele_demo() (assert sur le SHA-256 du fichier).
"""
import argparse
import csv
import hashlib
import json
import pickle
import sys
from datetime import date
from pathlib import Path

import numpy as np
import torch

from . import simulation
from .modele import MSCNN_BiLSTM_Attention, N_PARAMETRES

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "modele_demo.json"
CSV_CHOIX = ROOT / "results" / "metrics" / "fix4_choix_modele.csv"
SCENARIOS_FIX3 = ("1att_bruit_gaussien_r1", "2att_collusion_r1", "1att_sign_flip_r1")
CANDIDATS = [("models/main_model.pth", "modele centralise de reference (NB04)"),
             ("models/05_final_fl_model.pth", "modele federe final de NB05")]
CANDIDATS += [(f"docker/output/run_{s}/aggregateur/modele_final.safetensors",
               f"modele global final du run FIX3 {s} (10 rounds, Vote_Confiance_v2)") for s in SCENARIOS_FIX3]
EVAL_BATCH = 1024                     # simulation.Params.eval_batch (NB07 v2, runtime v2)
REGLE = ("plus haut F1 macro VAL commune (34 classes) ; egalite : premier candidat dans l'ordre declare ; "
         "TEST jamais utilise")


def _hash_modele(etat):
    """Hash canonique d'un state_dict (docker/fl_v2/securite.hash_modele : celui des registres des runs Docker v2)."""
    if str(ROOT / "docker") not in sys.path:
        sys.path.insert(0, str(ROOT / "docker"))
    from fl_v2.securite import hash_modele
    return hash_modele(etat)


def sha256_fichier(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def charger_etat(chemin):
    chemin = Path(chemin)
    if chemin.suffix == ".safetensors":
        from safetensors.torch import load_file
        return dict(load_file(str(chemin)))
    return torch.load(chemin, map_location="cpu", weights_only=True)


def charger_modele(chemin):
    etat = charger_etat(chemin)
    modele = MSCNN_BiLSTM_Attention()
    modele.load_state_dict(etat, strict=True)
    assert sum(p.numel() for p in modele.parameters()) == N_PARAMETRES
    return modele.eval(), etat


def charger_donnees(proc=ROOT / "data" / "processed", limite=None):
    """VAL et TEST communes (NB04 a NB07, runtime v2). limite : sous-ensemble pour les essais seulement."""
    def lire(nom):
        with open(Path(proc) / f"{nom}.pkl", "rb") as h:
            return pickle.load(h)
    d = {}
    for k in ("val", "test"):
        X = np.asarray(lire(f"X_{k}"), dtype=np.float32)
        y = np.asarray(lire(f"y_{k}"), dtype=np.int64).ravel()
        d[k] = (X[:limite], y[:limite]) if limite else (X, y)
    return d


def evaluer(candidats, donnees, racine=ROOT):
    lignes = []
    for rel, provenance in candidats:
        chemin = Path(racine) / rel
        modele, etat = charger_modele(chemin)
        val = simulation.metriques(modele, etat, *donnees["val"], 34, EVAL_BATCH)
        test = simulation.metriques(modele, etat, *donnees["test"], 34, EVAL_BATCH)
        lignes.append({"fichier": rel, "sha256": sha256_fichier(chemin), "hash_modele": _hash_modele(etat),
                       "provenance": provenance, "f1_macro_val": val["F1_macro"], "f1_macro_test": test["F1_macro"],
                       "n_val": len(donnees["val"][1]), "n_test": len(donnees["test"][1])})
    return lignes


def choisir(lignes):
    """Regle declaree : plus haut F1 VAL, egalite -> premier dans l'ordre. Le F1 TEST n'est jamais lu."""
    meilleur = None
    for ligne in lignes:
        if meilleur is None or ligne["f1_macro_val"] > meilleur["f1_macro_val"]:
            meilleur = ligne
    return meilleur


def tracer(hash_etat, racine=ROOT):
    """Trace du run Docker v2 du modele, lue dans les sorties des runs (jamais ecrite a la main) :
    - modele global d'un round d'un run : round, hash du global, hash du bloc du registre, racine de Merkle et
      transaction Besu registerGlobalModelHash (hash et numero de bloc) ;
    - modele d'entree des runs (shared_v2/manifeste.json) : round 1, hash ; non ancre sur Besu (openRound ne porte
      que le numero de round) ;
    - sinon : aucune trace du run Docker v2."""
    sortie = Path(racine) / "docker" / "output"
    for s in SCENARIOS_FIX3:
        hist = sortie / f"run_{s}" / "aggregateur" / "historique.json"
        if not hist.exists():
            continue
        for h in json.loads(hist.read_text(encoding="utf-8")):
            if h.get("global_hash") == hash_etat:
                tx = [json.loads(l) for l in (hist.parent / "transactions.jsonl").read_text(encoding="utf-8")
                      .splitlines() if l.strip()]
                reg = [t for t in tx if t["type"] == "registerGlobalModelHash" and t["round"] == h["round"]]
                return {"type": "modele global d'un run FIX3", "scenario": s, "round": h["round"],
                        "global_hash": h["global_hash"], "hash_bloc": h["hash_bloc"],
                        "racine_merkle": h["racine_merkle"],
                        "besu_tx_register": reg[0]["tx_hash"] if reg else None,
                        "besu_bloc_register": reg[0]["bloc"] if reg else None, "ancre_besu": bool(reg)}
    manifeste = Path(racine) / "docker" / "shared_v2" / "manifeste.json"
    if manifeste.exists() and json.loads(manifeste.read_text(encoding="utf-8")).get("modele_initial_hash") == hash_etat:
        return {"type": "modele d'entree des runs FIX3", "scenario": "|".join(SCENARIOS_FIX3), "round": 1,
                "global_hash": hash_etat, "hash_bloc": None, "racine_merkle": None, "besu_tx_register": None,
                "besu_bloc_register": None, "ancre_besu": False}
    return {"type": "aucune trace FIX3", "scenario": None, "round": None, "global_hash": hash_etat, "hash_bloc": None,
            "racine_merkle": None, "besu_tx_register": None, "besu_bloc_register": None, "ancre_besu": False}


def ecrire_csv(lignes, chemin):
    Path(chemin).parent.mkdir(parents=True, exist_ok=True)
    with open(chemin, "w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=list(lignes[0]))
        w.writeheader()
        w.writerows(lignes)


def config_depuis(retenu, racine=ROOT):
    return {"fichier": retenu["fichier"], "sha256": retenu["sha256"], "hash_modele": retenu["hash_modele"],
            "provenance": retenu["provenance"], "f1_macro_val": retenu["f1_macro_val"],
            "f1_macro_test": retenu["f1_macro_test"], "date": date.today().isoformat(), "regle": REGLE,
            "protocole": "docs/PROTOCOLE_FIX4.md", "candidats": "results/metrics/fix4_choix_modele.csv",
            "trace_fix3": tracer(retenu["hash_modele"], racine)}


def ecrire_config(config, chemin=CONFIG):
    """Ecrit une seule fois ; si le fichier existe, verifie que le choix recalcule est identique (aucune reecriture)."""
    chemin = Path(chemin)
    if chemin.exists():
        ancien = json.loads(chemin.read_text(encoding="utf-8"))
        if (ancien["fichier"], ancien["sha256"]) != (config["fichier"], config["sha256"]):
            raise RuntimeError(f"{chemin} existe avec un autre choix ({ancien['fichier']}) : aucune reecriture")
        return ancien
    chemin.write_text(json.dumps(config, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return config


def lire_config(chemin=CONFIG):
    return json.loads(Path(chemin).read_text(encoding="utf-8"))


def charger_modele_demo(chemin_config=CONFIG, racine=ROOT):
    """(modele en mode eval, config) du modele de demonstration ; AssertionError si le fichier ne correspond plus au
    SHA-256 enregistre dans config/modele_demo.json."""
    config = lire_config(chemin_config)
    fichier = Path(racine) / config["fichier"]
    sha = sha256_fichier(fichier)
    assert sha == config["sha256"], f"{config['fichier']} : SHA-256 {sha[:16]} != {config['sha256'][:16]} (config)"
    modele, _ = charger_modele(fichier)
    return modele, config


def main(argv=None):
    ap = argparse.ArgumentParser(description="Choix du modele de demonstration (FIX 4a)")
    ap.add_argument("--limite", type=int, default=None, help="essai seulement : n premieres fenetres VAL / TEST")
    ap.add_argument("--csv", default=str(CSV_CHOIX))
    ap.add_argument("--config", default=str(CONFIG))
    a = ap.parse_args(argv)
    if a.limite and (Path(a.csv) == CSV_CHOIX or Path(a.config) == CONFIG):
        raise SystemExit("--limite (essai) interdit vers les fichiers officiels : donner --csv et --config")
    torch.set_num_threads(4)
    lignes = evaluer(CANDIDATS, charger_donnees(limite=a.limite))
    retenu = choisir(lignes)
    ecrire_csv([dict(l, retenu=(l is retenu)) for l in lignes], a.csv)
    config = ecrire_config(config_depuis(retenu), a.config)
    for l in lignes:
        print(f"{'->' if l is retenu else '  '} {l['fichier']} : F1 VAL {l['f1_macro_val']:.4f} | "
              f"TEST {l['f1_macro_test']:.4f} (information)")
    print(f"OK — modele retenu par la regle : {config['fichier']} (SHA-256 {config['sha256'][:16]}…), "
          f"trace : {config['trace_fix3']['type']}")


if __name__ == "__main__":
    main()
