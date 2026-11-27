"""Jeu d'affinage du LLM v2 (docs/PROTOCOLE_FIX4C.md § 3) : alertes TRAIN (entrainement) et VAL (selection).

  C:\\PFE_IOT\\env_v2\\Scripts\\python.exe -B -m src_fl.llm_donnees_v2        (depuis la racine ; reprise automatique)

- Modele de demonstration (config/modele_demo.json, SHA-256 verifie) ; predictions sur TRAIN et VAL.
- TRAIN : par classe predite, N_PAR_CLASSE fenetres (graine 42) : d'abord les scores faibles (< seuil des playbooks),
  puis des erreurs du modele (classe predite != classe reelle), puis le reste tire au hasard ; une classe qui a moins
  de fenetres predites les garde toutes.
- VAL : N_VAL fenetres, une par classe predite a tour de role (ordre des classes et fenetres tires, graine 43).
- Agrandissement (modification declaree du 10/10/2026, docs/PROTOCOLE_FIX4C.md) : la selection initiale
  (N_PAR_CLASSE_INITIAL, N_VAL_INITIAL) est un prefixe de la selection agrandie (verifie) ; les exemples deja
  calcules gardent leurs identifiants et les nouveaux sont ajoutes a la suite (reprise).
- TEST n'est jamais utilise pour construire ni choisir : ses fenetres ne sont lues que pour leur empreinte
  (SHA-256 des octets), afin d'exclure toute fenetre TRAIN / VAL identique a une fenetre TEST.
- Chaque exemple : explication xai.expliquer_instance (nsamples = NSAMPLES, reduit par rapport aux 500 de NB08a v2,
  ecart declare), entree rapports.construire_entree, cible rapports_v2.cible (entree, glossaire, playbooks).
- Sorties (results/llm_v2/affinage/) : train.jsonl, val.jsonl (une ligne par exemple, ecrite des qu'elle est
  calculee : reprise apres interruption), manifeste.json, stats_classes.csv, fix4c_colab.zip (a televerser sur Colab).
"""
import argparse
import csv
import hashlib
import json
import pickle
import time
import zipfile
from pathlib import Path

import numpy as np
import torch

from . import modele_demo, rapports, rapports_v2, xai

ROOT = Path(__file__).resolve().parents[1]
SORTIE = ROOT / "results" / "llm_v2" / "affinage"
N_PAR_CLASSE_INITIAL, N_VAL_INITIAL = 18, 90          # premiere construction (526 TRAIN, 90 VAL)
N_PAR_CLASSE, N_VAL = 36, 150                          # agrandissement declare : environ 1000 TRAIN, 150 VAL
N_FAIBLES, N_ERREURS = 5, 4
NSAMPLES = 100
GRAINE_TRAIN, GRAINE_VAL = 42, 43
FICHIERS_COLAB = ["src_fl/__init__.py", "src_fl/mitre.py", "src_fl/rapports.py", "src_fl/rapports_v2.py",
                  "src_fl/llm_v2_colab.py", "config/mitre_mapping.json", "config/glossaire_features.json",
                  "config/playbooks.json"]


def lire_pkl(nom):
    with open(ROOT / "data" / "processed" / f"{nom}.pkl", "rb") as h:
        return pickle.load(h)


def empreinte_fenetre(x):
    return hashlib.sha256(np.ascontiguousarray(x, dtype=np.float32).tobytes()).hexdigest()


def sha256_fichier(chemin):
    return hashlib.sha256(Path(chemin).read_bytes()).hexdigest()


def choisir_train(pred, vrai, score, seuil, exclus, n=N_PAR_CLASSE, graine=GRAINE_TRAIN):
    """Indices TRAIN : par classe predite, scores faibles, puis erreurs, puis reste (chaque groupe tire au hasard)."""
    rng = np.random.default_rng(graine)
    choisis = []
    for c in sorted(int(x) for x in np.unique(pred)):
        idx = np.array([i for i in np.flatnonzero(pred == c) if int(i) not in exclus], dtype=np.int64)
        faibles = idx[score[idx] < seuil]
        erreurs = idx[(score[idx] >= seuil) & (vrai[idx] != c)]
        pris = list(rng.permutation(faibles)[:N_FAIBLES]) + list(rng.permutation(erreurs)[:N_ERREURS])
        reste = np.array([i for i in idx if i not in set(pris)], dtype=np.int64)
        pris += list(rng.permutation(reste)[:max(0, n - len(pris))])
        choisis += [int(i) for i in pris]
    return choisis


def choisir_val(pred, exclus, n=N_VAL, graine=GRAINE_VAL):
    """Indices VAL : une fenetre par classe predite a tour de role (ordre des classes tire)."""
    rng = np.random.default_rng(graine)
    classes = rng.permutation(sorted(int(c) for c in np.unique(pred)))
    restants = {int(c): [int(i) for i in np.flatnonzero(pred == c) if int(i) not in exclus] for c in classes}
    choisis = []
    while len(choisis) < n and any(restants.values()):
        for c in classes:
            if len(choisis) < n and restants[int(c)]:
                choisis.append(restants[int(c)].pop(int(rng.integers(len(restants[int(c)])))))
    return choisis


def ordre_train(pred, vrai, score, seuil, exclus):
    """Selection initiale (N_PAR_CLASSE_INITIAL par classe) puis complement jusqu'a N_PAR_CLASSE : la selection
    initiale de chaque classe est un prefixe de la selection agrandie (memes tirages ; verifie)."""
    initiale = choisir_train(pred, vrai, score, seuil, exclus, n=N_PAR_CLASSE_INITIAL)
    agrandie = choisir_train(pred, vrai, score, seuil, exclus, n=N_PAR_CLASSE)
    for c in np.unique(pred):
        a = [i for i in initiale if pred[i] == c]
        b = [i for i in agrandie if pred[i] == c]
        assert b[:len(a)] == a, f"classe {c} : la selection initiale n'est pas un prefixe de la selection agrandie"
    deja = set(initiale)
    return initiale + [i for i in agrandie if i not in deja]


def ordre_val(pred, exclus):
    """Tirage a tour de role : les N_VAL_INITIAL premiers indices de N_VAL sont la selection initiale (verifie)."""
    agrandie = choisir_val(pred, exclus, n=N_VAL)
    assert agrandie[:N_VAL_INITIAL] == choisir_val(pred, exclus, n=N_VAL_INITIAL), "VAL initiale non prefixe"
    return agrandie


def ids_faits(chemin):
    if not chemin.exists():
        return set()
    return {json.loads(l)["id"] for l in chemin.read_text(encoding="utf-8").splitlines() if l.strip()}


def construire(split, indices, X, y, pred, score, ctx, modele_cfg, sortie, prefixe, journal):
    chemin = sortie / f"{split}.jsonl"
    deja = ids_faits(chemin)
    if chemin.exists():                     # reprise : chaque exemple deja calcule doit etre celui de la selection
        for l in chemin.read_text(encoding="utf-8").splitlines():
            if l.strip():
                d = json.loads(l)
                k = int(d["id"][len(prefixe):]) - 1
                assert k < len(indices) and indices[k] == d["indice"], f"{d['id']} : autre fenetre que la selection"
    t0, n_faits = time.perf_counter(), 0
    with open(chemin, "a", encoding="utf-8") as h:
        for k, i in enumerate(indices, 1):
            ident = f"{prefixe}{k:04d}"
            if ident in deja:
                continue
            e = xai.expliquer_instance(X[i], ctx, k=5, graine=xai.SEED)
            assert e["classe_predite"] == ctx.classes[pred[i]], (ident, e["classe_predite"])
            entree = rapports.construire_entree(ident, e, modele_cfg, classe_reelle=ctx.classes[y[i]])
            sections = rapports_v2.cible(entree)
            h.write(json.dumps({"id": ident, "split": split, "indice": int(i),
                                "empreinte_fenetre": empreinte_fenetre(X[i]),
                                "classe_predite": e["classe_predite"], "classe_reelle": ctx.classes[y[i]],
                                "score": e["score"], "erreur_modele": e["classe_predite"] != ctx.classes[y[i]],
                                "temps_shap_s": e["temps_shap_s"], "entree": entree, "system": rapports_v2.SYSTEME_V2,
                                "user": rapports_v2.prompt_utilisateur_v2(entree),
                                "assistant": rapports_v2.texte_assistant(sections)}, ensure_ascii=False) + "\n")
            h.flush()
            n_faits += 1
            if n_faits % 25 == 0:
                ecoule = time.perf_counter() - t0
                journal(f"  {split} : {k}/{len(indices)} ({ecoule / n_faits:.1f} s par exemple, "
                        f"reste ~{ecoule / n_faits * (len(indices) - k) / 60:.0f} min)")
    return n_faits


def main(argv=None):
    ap = argparse.ArgumentParser(description="Jeu d'affinage FIX 4c (TRAIN / VAL)")
    ap.add_argument("--sortie", default=str(SORTIE))
    ap.add_argument("--essai", type=int, default=None, help="essai : n exemples par split, sortie hors officielle")
    a = ap.parse_args(argv)
    sortie = Path(a.sortie).resolve()
    if a.essai and sortie == SORTIE.resolve():
        raise SystemExit("--essai interdit vers results/llm_v2/affinage : donner --sortie")
    sortie.mkdir(parents=True, exist_ok=True)

    def journal(m):
        print(m, flush=True)

    torch.set_num_threads(4)
    t0 = time.perf_counter()
    modele, cfg = modele_demo.charger_modele_demo()
    X_tr = np.asarray(lire_pkl("X_train"), dtype=np.float32)
    y_tr = np.asarray(lire_pkl("y_train"), dtype=np.int64).ravel()
    X_va, y_va = modele_demo.charger_donnees()["val"]
    ctx = xai.ContexteXAI.depuis_donnees(modele, X_va, y_va)       # fond SHAP de NB08a v2 (VAL complete)
    ctx.nsamples = NSAMPLES
    if a.essai:                                                     # essai : sous-ensembles, jamais en officiel
        X_tr, y_tr, X_va, y_va = X_tr[:6000], y_tr[:6000], X_va[:6000], y_va[:6000]
    seuil = float(rapports_v2.playbooks()["seuil_a_confirmer"])
    test = {empreinte_fenetre(x) for x in np.asarray(lire_pkl("X_test"), dtype=np.float32)}   # empreintes seulement
    p_tr, p_va = ctx.proba(X_tr), ctx.proba(X_va)
    pred_tr, score_tr = p_tr.argmax(1), p_tr.max(1)
    pred_va = p_va.argmax(1)
    exclus_tr = {i for i in range(len(X_tr)) if empreinte_fenetre(X_tr[i]) in test}
    exclus_va = {i for i in range(len(X_va)) if empreinte_fenetre(X_va[i]) in test}
    journal(f"OK — modele {cfg['fichier']} (SHA-256 {cfg['sha256'][:16]}…) ; TRAIN {len(X_tr)}, VAL {len(X_va)} ; "
            f"fenetres identiques a une fenetre TEST exclues : TRAIN {len(exclus_tr)}, VAL {len(exclus_va)} "
            f"({time.perf_counter() - t0:.0f} s)")
    i_tr = ordre_train(pred_tr, y_tr, score_tr, seuil, exclus_tr)
    i_va = ordre_val(pred_va, exclus_va)
    if a.essai:
        i_tr, i_va = i_tr[:a.essai], i_va[:a.essai]
    journal(f"Selection : TRAIN {len(i_tr)} exemples, VAL {len(i_va)} exemples ; nsamples SHAP {NSAMPLES}")
    n = construire("train", i_tr, X_tr, y_tr, pred_tr, score_tr, ctx, cfg, sortie, "TR", journal)
    n += construire("val", i_va, X_va, y_va, pred_va, p_va.max(1), ctx, cfg, sortie, "VA", journal)

    lignes = {s: [json.loads(l) for l in (sortie / f"{s}.jsonl").read_text(encoding="utf-8").splitlines() if l]
              for s in ("train", "val")}
    assert not any(l["empreinte_fenetre"] in test for s in lignes for l in lignes[s]), "fenetre TEST dans le jeu"
    stats = []
    for c in ctx.classes:
        for s in ("train", "val"):
            ls = [l for l in lignes[s] if l["classe_predite"] == c]
            stats.append({"classe_predite": c, "split": s, "n": len(ls),
                          "n_score_faible": sum(l["score"] < seuil for l in ls),
                          "n_erreur_modele": sum(l["erreur_modele"] for l in ls),
                          "famille": rapports_v2.famille(c)})
    with open(sortie / "stats_classes.csv", "w", newline="", encoding="utf-8") as h:
        w = csv.DictWriter(h, fieldnames=list(stats[0]))
        w.writeheader()
        w.writerows(stats)
    manifeste = {"protocole": "docs/PROTOCOLE_FIX4C.md", "modele": {k: cfg[k] for k in ("fichier", "sha256")},
                 "nsamples_shap": NSAMPLES, "seuil_a_confirmer": seuil, "graines": {"train": GRAINE_TRAIN,
                                                                                    "val": GRAINE_VAL},
                 "n_par_classe_train": N_PAR_CLASSE, "n_val": N_VAL, "essai": a.essai,
                 "agrandissement": {"initial": {"n_par_classe_train": N_PAR_CLASSE_INITIAL, "n_val": N_VAL_INITIAL},
                                    "declare": "docs/PROTOCOLE_FIX4C.md, modification du 10/10/2026"},
                 "exclus_identiques_test": {"train": len(exclus_tr), "val": len(exclus_va)},
                 "n": {s: len(v) for s, v in lignes.items()},
                 "classes_couvertes": {s: len({l["classe_predite"] for l in v}) for s, v in lignes.items()},
                 "score_faible": {s: sum(l["score"] < seuil for l in v) for s, v in lignes.items()},
                 "erreurs_modele": {s: sum(l["erreur_modele"] for l in v) for s, v in lignes.items()},
                 "sha256": {f"{s}.jsonl": sha256_fichier(sortie / f"{s}.jsonl") for s in lignes} |
                           {f: sha256_fichier(ROOT / f) for f in FICHIERS_COLAB if f.startswith("config/")},
                 "duree_s": round(time.perf_counter() - t0, 1)}
    (sortie / "manifeste.json").write_text(json.dumps(manifeste, indent=1, ensure_ascii=False), encoding="utf-8")
    with zipfile.ZipFile(sortie / "fix4c_colab.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for s in ("train", "val"):
            z.write(sortie / f"{s}.jsonl", f"{s}.jsonl")
        z.write(sortie / "manifeste.json", "manifeste.json")
        for f in FICHIERS_COLAB:
            z.write(ROOT / f, f)
    journal(f"OK — {n} exemple(s) calcules maintenant ; TRAIN {manifeste['n']['train']}, VAL {manifeste['n']['val']} "
            f"({manifeste['classes_couvertes']['train']} classes predites en TRAIN) ; aucune fenetre TEST ; "
            f"{sortie / 'fix4c_colab.zip'} pret pour Colab ({manifeste['duree_s'] / 60:.1f} min)")


if __name__ == "__main__":
    main()
