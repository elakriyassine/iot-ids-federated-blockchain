"""Baselines ML sur les memes fenetres que le DL (notebooks/03b_baselines_ml_fenetres.ipynb).

Protocole : docs/PROTOCOLE_FIX10.md (ecrit et commite avant execution). Ce module ne contient que l'outillage :
  - empreintes SHA-256 attendues (entrees NB02 / NB04, fichiers de reference NB03 / NB04) et instantanes ;
  - dossiers de sortie (mode essai : .tmp_tests/fix10_essai/, jamais results/ ni models/) ;
  - aplatissement (N, 15, 39) -> (N, 585) et noms t{t:02d}__{feature} ;
  - reprise : ecriture atomique (JSON, joblib) et journal des entrainements / evaluations TEST ;
  - chargement des lignes de NB03 (copie de sa cellule 4, sans aucun fit) pour le modele complementaire ;
  - F1 par classe du DL de reference en inference seule (repli si 04_main_mscnn_test_metrics.json manque).
Les hyperparametres des modeles sont ecrits dans le notebook (copie de NB03, cellule 8).
"""
import datetime
import gc
import hashlib
import json
import os
import pickle

import numpy as np

from config import paths as v2paths

ROOT = v2paths.ROOT
SEED = 42
N_CLASSES = 34
SEQ_LEN = 15
N_FEATURES = 39
N_PLAT = SEQ_LEN * N_FEATURES
TAILLES_FENETRES = {"train": 107956, "val": 23136, "test": 23136}
TAILLES_LIGNES = {"train": 757437, "val": 162308, "test": 162309}

# ------------------------------------------------------------------------------ empreintes (protocole 1 et 5)
EMPREINTES_FENETRES = {
    "data/processed/X_train.pkl": "ef1438321b7c82ad3aa55aeb160dc331916ae56e131a8e2e027e7da7a8ae1bcc",
    "data/processed/X_val.pkl": "9fffd449f00e3dd18ec7f08a8990ca224bbad0a002eee5b483ea7072ee4bdad0",
    "data/processed/X_test.pkl": "57a25d74693903e4abd8fe27dae21cf565dd87bd5b6127cd098cfdb4dd88d98e",
    "data/processed/y_train.pkl": "0974178e0192678c4b79c2ec71c88644df5289ac8fee5fd42fe5161b184bbd14",
    "data/processed/y_val.pkl": "7c029c8769194be03a63e5988fd87970c1d5ea9125fe5a5539e109fe89bff65d",
    "data/processed/y_test.pkl": "3054b5b31f8a4abafc9fc291257a72c9b0bf6b671eda36a05686b51d68dec5af",
    "models/class_weights_normalized.pkl": "496c4367fe462d84817a77920488dede464cf931581a9c89231eaca777ae85bd",
    "models/feature_names.pkl": "76cce89972b9ee57cc2a1a61634841e76f0425af1084e5e5b0f7fdf0fd37b94a",
    "models/label_encoder.pkl": "d8e579adb0703206a45b8a573de16167fc741f34e7bab9c37d5ecedfdd335f2c",
}
EMPREINTES_LIGNES = {
    "data/processed/dataset_complet.csv": "3b0b75b4d59fbbb3a47c23a41bfb829a13c1e9fd24f7c79dd5a88a82faf9f719",
    "data/processed/split_indices.pkl": "83602bc73cc50f0680ed98c091b5a4398c221d2c646f80a417f032f72bf8ba02",
    "data/processed/preprocessing_manifest.pkl": "977fefbaadeae996b77134b219d47b8b6a2f3c60443bc9c4ff663c4cfdeeafcf",
    "models/scaler.pkl": "572fbad9e93b3615721198dbe36415f49f695fd143a006a3779d082143636172",
    "models/feature_names.pkl": "76cce89972b9ee57cc2a1a61634841e76f0425af1084e5e5b0f7fdf0fd37b94a",
    "models/label_encoder.pkl": "d8e579adb0703206a45b8a573de16167fc741f34e7bab9c37d5ecedfdd335f2c",
}
EMPREINTES_REFERENCE = {
    "results/metrics/03_baselines_ml.csv": "a065a40701262d63a4d902d6624584cdf75babb58951f546c946b8553745d8fb",
    "models/04_best_main_config.json": "756524be0862bb22f61a879a6383b5ab8bb1bd4f6b0adc252626e6f1d21e70d0",
    "results/metrics/04_main_mscnn_test_metrics.json": "eabaae6ed80abe7494f23644d73986a248f8f4f89f75bcc4164e509800c30a63",
    "results/metrics/04_multiseed_runs.csv": "fd377b0dd55605ca4916b74c8fae437cf1f3c89985dee3c9dac2bbda0e3221f4",
    "results/metrics/04_tableau_global.csv": "65217c71f640b02d724dc073b8b56cc77407b674322572d9e0b5f14a4c690595",
    "models/main_model.pth": "2b4e31284edc653af718428856c0a043b68c9677a34f403140f8abe32eba231d",
}
# Fichiers existants empreintes au debut et a la fin (aucun ne doit changer)
MOTIFS_PROTEGES = (
    "results/metrics/03_*", "results/metrics/04_*", "results/figures/03_*", "results/figures/04_*",
    "models/04_*.json", "models/main_model.pth", "models/class_weights_normalized.pkl",
)

# ------------------------------------------------------------------------------ reference DL (protocole 5 et 6)
REF_DL = {
    "modele": "MSCNN_BiLSTM_Attention",
    "graine": 42,
    "checkpoint": "models/main_model.pth",
    "checkpoint_sha256": EMPREINTES_REFERENCE["models/main_model.pth"],
    "val_f1_macro_arrondi": 0.8564,
    "test_f1_macro_arrondi": 0.8245,
}
MARGE_EGALITE = 0.01
JUSTIFICATION_MODELE_SYSTEME = (
    "Le modele du systeme reste MSCNN-BiLSTM-Attention : le systeme repose sur l'apprentissage federe "
    "(FedAvg / FedProx, NB05), la confidentialite differentielle (DP-SGD, NB06) et les defenses byzantines sur "
    "les poids (NB07 v2), qui supposent un modele differentiable dont on agrege des mises a jour de parametres ; "
    "les arbres, KNN et Naive_Bayes ne s'inserent pas dans cette chaine sans changer de protocole. FIX10 mesure "
    "le cout ou le gain de performance de ce choix a unite egale ; il ne le remet pas en cause. "
    "(Justification ecrite avant les resultats, docs/PROTOCOLE_FIX10.md section 6.)"
)

# ------------------------------------------------------------------------------ mode essai (protocole 10)
ESSAI = {
    "n_train": 2000, "n_val": 500, "n_test": 500,
    "modeles": ("Decision_Tree", "Naive_Bayes"),
    "n_lignes_train": 2000, "n_lignes_val": 500, "n_lignes_test": 500,
}
SORTIE_ESSAI = ROOT / ".tmp_tests" / "fix10_essai"


def dossiers(essai):
    """Dossiers de sortie de 03b ; en essai, tout est sous .tmp_tests/fix10_essai/."""
    if essai:
        d = {
            "models": SORTIE_ESSAI / "models" / "ml_fenetres",
            "metrics": SORTIE_ESSAI / "metrics",
            "figures": SORTIE_ESSAI / "figures",
        }
    else:
        d = {
            "models": v2paths.MODELS / "ml_fenetres",
            "metrics": v2paths.METRICS,
            "figures": v2paths.FIGURES,
        }
    d["partiel"] = d["metrics"] / "03b_partiel"
    for chemin in d.values():
        v2paths.ensure_dir(chemin)
    return d


# ------------------------------------------------------------------------------ empreintes
def sha256_fichier(chemin, taille_bloc=8 * 1024 * 1024):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(taille_bloc), b""):
            h.update(bloc)
    return h.hexdigest()


def sha256_tableau(a):
    a = np.ascontiguousarray(a)
    return hashlib.sha256(str((a.dtype.str, a.shape)).encode() + a.tobytes()).hexdigest()


def verifier_empreintes(attendues):
    """Retourne la liste (fichier, attendu, obtenu, conforme) ; aucune desserialisation."""
    lignes = []
    for rel, sha in attendues.items():
        obtenu = sha256_fichier(ROOT / rel)
        lignes.append((rel, sha, obtenu, obtenu == sha))
    return lignes


def instantane(motifs=MOTIFS_PROTEGES):
    """Empreinte de chaque fichier existant correspondant aux motifs (chemins relatifs a la racine v2)."""
    fichiers = sorted({p for motif in motifs for p in ROOT.glob(motif) if p.is_file()})
    return {p.relative_to(ROOT).as_posix(): sha256_fichier(p) for p in fichiers}


# ------------------------------------------------------------------------------ donnees
def charger_pickle(chemin):
    with open(chemin, "rb") as f:
        return pickle.load(f)


def aplatir(X):
    """(N, 15, 39) -> (N, 585), ordre ligne par ligne : colonne t * 39 + f (vue, sans copie)."""
    X = np.ascontiguousarray(X, dtype=np.float32)
    assert X.ndim == 3 and X.shape[1:] == (SEQ_LEN, N_FEATURES), X.shape
    X_plat = X.reshape(len(X), N_PLAT)
    for t in range(SEQ_LEN):
        assert np.array_equal(X_plat[:, t * N_FEATURES:(t + 1) * N_FEATURES], X[:, t, :])
    return X_plat


def noms_aplatis(feature_names):
    assert len(feature_names) == N_FEATURES
    return [f"t{t:02d}__{nom}" for t in range(SEQ_LEN) for nom in feature_names]


def sous_echantillon(y, n, graine=SEED):
    """Indices tries : une position par classe presente, completee au hasard jusqu'a n (mode essai)."""
    rng = np.random.default_rng(graine)
    y = np.asarray(y)
    premiers = np.array([rng.choice(np.flatnonzero(y == c)) for c in np.unique(y)], dtype=np.int64)
    reste = np.setdiff1d(np.arange(len(y)), premiers)
    complement = rng.choice(reste, size=max(0, n - len(premiers)), replace=False)
    return np.sort(np.concatenate([premiers, complement]).astype(np.int64))


def charger_lignes_nb03():
    """Copie de NB03 (cellule 4) : verifie les empreintes NB02 puis applique ses artefacts sans aucun refit.

    Retourne X_train, y_train, X_val, y_val, X_test, y_test (lignes, 39 features normalisees).
    """
    import pandas as pd

    proc, models = str(v2paths.DATA_PROCESSED), str(v2paths.MODELS)
    source_csv = os.path.join(proc, "dataset_complet.csv")
    manifest = charger_pickle(os.path.join(proc, "preprocessing_manifest.pkl"))
    assert sha256_fichier(source_csv) == str(manifest["source_csv_sha256"]).lower()
    assert int(os.path.getsize(source_csv)) == int(manifest["source_csv_bytes"])

    df = pd.read_csv(source_csv, low_memory=False)
    target = "Label"
    df.replace([np.inf, -np.inf], np.nan, inplace=True)
    df.dropna(inplace=True)
    df.drop_duplicates(inplace=True)
    df.reset_index(drop=True, inplace=True)

    row_hashes = pd.util.hash_pandas_object(df, index=False).to_numpy(dtype=np.uint64, copy=False)
    cleaned_rows_sha256 = hashlib.sha256(row_hashes.tobytes(order="C")).hexdigest()
    assert cleaned_rows_sha256 == str(manifest["cleaned_rows_sha256"]).lower()
    assert len(df) == int(manifest["n_rows"])
    assert int(manifest["n_features"]) == N_FEATURES and int(manifest["n_classes"]) == N_CLASSES
    assert int(manifest["seed"]) == SEED
    del row_hashes

    feature_names = [c for c in df.columns if c != target]
    assert charger_pickle(os.path.join(models, "feature_names.pkl")) == feature_names
    X_all = df[feature_names].to_numpy(dtype=np.float32)
    y_text = df[target].astype(str).to_numpy()
    n_rows = len(df)
    del df
    gc.collect()

    label_encoder = charger_pickle(os.path.join(models, "label_encoder.pkl"))
    scaler = charger_pickle(os.path.join(models, "scaler.pkl"))
    split = charger_pickle(os.path.join(proc, "split_indices.pkl"))
    assert set(split) == {"train_idx", "val_idx", "test_idx"}
    idx = {k: np.asarray(split[f"{k}_idx"], dtype=np.int64).ravel() for k in ("train", "val", "test")}
    assert np.array_equal(np.sort(np.concatenate(list(idx.values()))), np.arange(n_rows))
    assert len(label_encoder.classes_) == N_CLASSES
    assert getattr(scaler, "n_features_in_", None) == N_FEATURES

    sortie = {}
    for k, i in idx.items():
        sortie[f"X_{k}"] = scaler.transform(X_all[i]).astype(np.float32)
        sortie[f"y_{k}"] = label_encoder.transform(y_text[i]).astype(np.int64)
        assert len(i) == TAILLES_LIGNES[k]
        assert np.isfinite(sortie[f"X_{k}"]).all()
    assert set(np.unique(sortie["y_train"])) == set(range(N_CLASSES))
    del X_all, y_text
    gc.collect()
    return sortie


# ------------------------------------------------------------------------------ reprise
def maintenant():
    return datetime.datetime.now().isoformat(timespec="seconds")


def ecrire_json_atomique(chemin, objet):
    v2paths.assert_inside_v2(chemin)
    tmp = str(chemin) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(objet, f, indent=2, ensure_ascii=False, default=str)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, chemin)


def lire_json(chemin):
    with open(chemin, "r", encoding="utf-8") as f:
        return json.load(f)


def sauver_modele_atomique(modele, chemin, compress=3):
    """joblib.dump dans un fichier temporaire puis renommage ; retourne le SHA-256 du fichier final."""
    import joblib

    v2paths.assert_inside_v2(chemin)
    tmp = str(chemin) + ".tmp"
    joblib.dump(modele, tmp, compress=compress, protocol=pickle.HIGHEST_PROTOCOL)
    os.replace(tmp, chemin)
    return sha256_fichier(chemin)


def parametres_modele(modele):
    """Parametres de l'estimateur, serialises de facon stable (comparaison a la reprise)."""
    return json.loads(json.dumps(modele.get_params(), sort_keys=True, default=str))


class Journal:
    """Journal JSONL : fit_debut, fit_fin, test (une ligne par evenement, ecrite et synchronisee)."""

    def __init__(self, chemin):
        self.chemin = chemin
        v2paths.assert_inside_v2(chemin)

    def ecrire(self, evenement, modele, **details):
        ligne = {"horodatage": maintenant(), "evenement": evenement, "modele": modele, **details}
        with open(self.chemin, "a", encoding="utf-8") as f:
            f.write(json.dumps(ligne, ensure_ascii=False, default=str) + "\n")
            f.flush()
            os.fsync(f.fileno())

    def lire(self):
        if not os.path.exists(self.chemin):
            return []
        with open(self.chemin, "r", encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]

    def compter(self, evenement, modele):
        return sum(1 for e in self.lire() if e["evenement"] == evenement and e["modele"] == modele)


# ------------------------------------------------------------------------------ reference DL par classe (repli)
def f1_par_classe_dl_inference(X_test, y_test, lot=128):
    """F1 TEST par classe du DL de reference, en inference seule (main_model.pth, SHA verifie, aucun entrainement)."""
    import torch
    from sklearn.metrics import f1_score

    from .modele import N_PARAMETRES, MSCNN_BiLSTM_Attention

    chemin = ROOT / REF_DL["checkpoint"]
    assert sha256_fichier(chemin) == REF_DL["checkpoint_sha256"], "main_model.pth different du protocole"
    modele = MSCNN_BiLSTM_Attention(N_FEATURES, N_CLASSES)
    modele.load_state_dict(torch.load(chemin, map_location="cpu", weights_only=True))
    modele.eval()
    assert sum(p.numel() for p in modele.parameters()) == N_PARAMETRES
    preds = []
    with torch.no_grad():
        for debut in range(0, len(X_test), lot):
            preds.append(modele(torch.from_numpy(np.ascontiguousarray(X_test[debut:debut + lot]))).argmax(1).numpy())
    preds = np.concatenate(preds)
    return f1_score(y_test, preds, labels=np.arange(N_CLASSES), average=None, zero_division=0), preds
