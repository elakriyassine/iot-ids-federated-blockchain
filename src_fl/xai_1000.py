"""XAI-1000 : complement de robustesse de l'explicabilite (notebooks/08f_xai_1000.ipynb, docs/PROTOCOLE_XAI1000.md).

NB08a v2 et ses sorties results/metrics/08v2_* restent les resultats principaux, en lecture seule. Ce module reprend le
code de NB08a v2 a l'identique la ou il le controle (PFI : cellule 12, fidelite globale : cellule 16) et ajoute :
  - SHAP (protocole de src_fl/xai.py inchange) sur les 1000 fenetres PFI de NB08a v2, par lots avec reprise ;
  - bootstrap apparie sur les fenetres (F1 macro pondere par les comptes de tirage, Spearman vectorise) ;
  - groupes d'attaques explicites (DDOS-SLOWLORIS dans DDoS seulement) ; attention par classe ; Wilson ;
  - bonus exploratoire GradientExplainer (module enveloppe softmax, modele non modifie).
  python -B -m src_fl.xai_1000 shap      (env_v2, depuis la racine) : calcul SHAP seul, avec reprise (~1 h 30 a 2 h 30)
"""
import hashlib
import json
import math
import os
import time
from pathlib import Path

import numpy as np
import torch
from scipy.stats import binomtest, rankdata
from sklearn.metrics import f1_score

from . import xai

ROOT = xai.ROOT
SORTIE = ROOT / "results" / "xai_1000"
SORTIE_ESSAI = ROOT / ".tmp_tests" / "xai_1000_essai"
DOC = ROOT / "docs" / "RESULTATS_XAI1000.md"
M08, F08 = ROOT / "results" / "metrics", ROOT / "results" / "figures"

# --------------------------------------------------------------------- parametres (docs/PROTOCOLE_XAI1000.md)
N_ECHANTILLON = 1000
GRAINE_ECHANTILLON = 44            # echantillon PFI de NB08a v2 (SEED + 2)
GRAINE_PFI, N_REPET_PFI, LOT_PRED = 42, 5, 128
GRAINE_FIDELITE, KS_GLOBAL, N_ALEA_GLOBAL = 142, (5, 10, 15, 20), 5
TAILLE_LOT, GRAINE_SHAP = 50, 42   # graine du lot b = GRAINE_SHAP + b
N_DETERMINISME = 3
B_BOOT, GRAINE_BOOT, NIVEAU = 2000, 42, 0.95
KS_LOCAL, N_ALEA_LOCAL, GRAINE_LOCALE = (1, 3, 5, 10), 5, 42
N_GRAD, NSAMPLES_GRAD, GRAINE_GRAD = 300, 200, 42
SEUIL_P, SEUIL_WILSON, SEUIL_ENTROPIE, SEUIL_FREQ_TOPK, N_MIN_CLASSE = 0.05, 0.5, 0.95, 0.9, 5
TOL_PFI, TOL_ATTENTION, TOL_F1 = 1e-6, 1e-5, 1e-12
ESSAI = {"n_shap": 5, "taille_lot": 3, "b_boot": 50, "n_grad": 2}

# groupes corriges : table explicite, chaque classe dans exactement un groupe
GROUPES = {
    "BENIGN": ["BENIGN"],
    "DDoS": ["DDOS-ACK_FRAGMENTATION", "DDOS-HTTP_FLOOD", "DDOS-ICMP_FLOOD", "DDOS-ICMP_FRAGMENTATION",
             "DDOS-PSHACK_FLOOD", "DDOS-RSTFINFLOOD", "DDOS-SLOWLORIS", "DDOS-SYNONYMOUSIP_FLOOD", "DDOS-SYN_FLOOD",
             "DDOS-TCP_FLOOD", "DDOS-UDP_FLOOD", "DDOS-UDP_FRAGMENTATION"],
    "DoS": ["DOS-HTTP_FLOOD", "DOS-SYN_FLOOD", "DOS-TCP_FLOOD", "DOS-UDP_FLOOD"],
    "Mirai": ["MIRAI-GREETH_FLOOD", "MIRAI-GREIP_FLOOD", "MIRAI-UDPPLAIN"],
    "Recon": ["RECON-HOSTDISCOVERY", "RECON-OSSCAN", "RECON-PINGSWEEP", "RECON-PORTSCAN"],
    "Injection": ["SQLINJECTION", "COMMANDINJECTION", "XSS", "BROWSERHIJACKING", "BACKDOOR_MALWARE"],
    "Other": ["DNS_SPOOFING", "MITM-ARPSPOOFING", "VULNERABILITYSCAN", "DICTIONARYBRUTEFORCE", "UPLOADING_ATTACK"],
}


def groupes_08v2(classes):
    """Groupes de NB08a v2 (cellule 10), a l'identique : DDOS-SLOWLORIS y est dans DDoS ET dans Other."""
    g = {"BENIGN": [c for c in classes if c == "BENIGN"], "DDoS": [c for c in classes if c.startswith("DDOS-")],
         "DoS": [c for c in classes if c.startswith("DOS-")], "Mirai": [c for c in classes if c.startswith("MIRAI-")],
         "Recon": [c for c in classes if c.startswith("RECON-")],
         "Injection": ["SQLINJECTION", "COMMANDINJECTION", "XSS", "BROWSERHIJACKING", "BACKDOOR_MALWARE"],
         "Other": ["DNS_SPOOFING", "MITM-ARPSPOOFING", "VULNERABILITYSCAN", "DICTIONARYBRUTEFORCE", "UPLOADING_ATTACK",
                   "DDOS-SLOWLORIS"]}
    g["Other"].extend(sorted(set(classes) - {c for cl in g.values() for c in cl}))
    return g


def table_groupes(classes):
    """[(classe, groupe)] dans l'ordre des classes ; assert : 34 classes, chacune dans exactement un groupe."""
    membres = [c for cl in GROUPES.values() for c in cl]
    assert len(membres) == len(set(membres)), "classe dans plusieurs groupes"
    assert set(membres) == set(classes) and len(classes) == 34, "classe oubliee ou inconnue"
    de = {c: g for g, cl in GROUPES.items() for c in cl}
    return [(c, de[c]) for c in classes]


def dossier_sortie(essai):
    return SORTIE_ESSAI if essai else SORTIE


def doc_sortie(essai):
    return SORTIE_ESSAI / "RESULTATS_XAI1000.md" if essai else DOC


# ---------------------------------------------------------------------------------------- empreintes
def sha256_fichier(chemin):
    h = hashlib.sha256()
    with open(chemin, "rb") as f:
        for bloc in iter(lambda: f.read(1 << 20), b""):
            h.update(bloc)
    return h.hexdigest()


def sha256_tableau(a):
    a = np.ascontiguousarray(a)
    return hashlib.sha256(str((a.dtype.str, a.shape)).encode() + a.tobytes()).hexdigest()


def empreintes_08v2():
    """SHA-256 des sorties de NB08a v2 (results/metrics/08v2_*, results/figures/08v2_*), lecture seule."""
    fichiers = sorted(list(M08.glob("08v2_*")) + list(F08.glob("08v2_*")))
    return {p.relative_to(ROOT).as_posix(): sha256_fichier(p) for p in fichiers}


def empreinte_modele(modele):
    h = hashlib.sha256()
    for k, v in modele.state_dict().items():
        h.update(k.encode())
        h.update(v.detach().cpu().numpy().tobytes())
    return h.hexdigest()


# ------------------------------------------------------------------------------ PFI et fidelite (NB08a v2)
def predictions(modele, X, lot=LOT_PRED):
    """predict_f1 de NB08a v2 sans le F1 : argmax par lots de 128."""
    preds = []
    with torch.no_grad():
        for i in range(0, len(X), lot):
            preds.extend(modele(torch.FloatTensor(X[i:i + lot])).argmax(1).numpy())
    return np.asarray(preds, dtype=np.int64)


def f1_macro(y, p):
    return f1_score(y, p, average="macro", zero_division=0)


def pfi(modele, X, y, noms_features, n_repet=N_REPET_PFI, graine=GRAINE_PFI):
    """PFI de NB08a v2 (cellule 12) a l'identique, en gardant les predictions de chaque fenetre.
    Retour : lignes (valeurs non arrondies et arrondies a 6 decimales comme 08v2), F1 de reference,
    predictions de reference (n,), predictions permutees (39, n_repet, n)."""
    p_ref = predictions(modele, X)
    f1_ref = f1_macro(y, p_ref)
    rng = np.random.RandomState(graine)
    p_perm = np.zeros((X.shape[2], n_repet, len(X)), dtype=np.int64)
    lignes = []
    for j in range(X.shape[2]):
        drops = []
        for r in range(n_repet):
            X_perm = X.copy()
            X_perm[:, :, j] = X[rng.permutation(len(X_perm)), :, j]
            p_perm[j, r] = predictions(modele, X_perm)
            drops.append(f1_ref - f1_macro(y, p_perm[j, r]))
        lignes.append({"Feature": noms_features[j], "Feature_idx": j, "PFI_mean_drop": float(np.mean(drops)),
                       "PFI_std_drop": float(np.std(drops)), "PFI_mean_drop_arrondi": round(float(np.mean(drops)), 6),
                       "PFI_std_drop_arrondi": round(float(np.std(drops)), 6)})
    return lignes, f1_ref, p_ref, p_perm


def fidelite_globale(modele, X, y, classement, valeur_fond, ks=KS_GLOBAL, graine=GRAINE_FIDELITE, n_alea=N_ALEA_GLOBAL):
    """Fidelite globale de NB08a v2 (cellule 16) a l'identique, plus ratio = SHAP_drop / Random_drop (non arrondis)."""
    def masque(indices):
        X_m = X.copy()
        for j in indices:
            X_m[:, :, j] = valeur_fond[j]
        return f1_macro(y, predictions(modele, X_m))
    f1_0 = f1_macro(y, predictions(modele, X))
    rng = np.random.RandomState(graine)
    lignes = []
    for k in ks:
        f1_s = masque(classement[:k])
        f1_r = [masque(rng.choice(X.shape[2], k, replace=False)) for _ in range(n_alea)]
        d_s, d_r = f1_0 - f1_s, f1_0 - float(np.mean(f1_r))
        lignes.append({"K": k, "F1_no_mask": round(f1_0, 4), "F1_SHAP_mask": round(f1_s, 4),
                       "F1_random_mask": round(float(np.mean(f1_r)), 4), "F1_random_std": round(float(np.std(f1_r)), 4),
                       "SHAP_drop": round(d_s, 4), "Random_drop": round(d_r, 4),
                       "ratio": round(d_s / d_r, 4) if d_r != 0 else float("nan")})
    return lignes


def classement(importance):
    """Indices des features par importance decroissante, tri stable (egalite : plus petit indice d'abord)."""
    return np.argsort(-np.asarray(importance, dtype=np.float64), kind="stable")


# ------------------------------------------------------------------------------------- SHAP par lots
def _ecrire_npz(chemin, **tableaux):
    tmp = chemin.with_suffix(".tmp")
    with open(tmp, "wb") as h:
        np.savez(h, **tableaux)
    os.replace(tmp, chemin)


def shap_par_lots(ctx, X_seq, indices_test, dossier, taille_lot=TAILLE_LOT, graine0=GRAINE_SHAP, journal=print):
    """KernelSHAP (ctx.explainer, protocole de xai.py) des fenetres X_seq, par lots avec reprise.
    Avant le lot b : np.random.seed(graine0 + b). Retour : valeurs (34, n, 39), valeur de reference (34,), infos."""
    dossier = Path(dossier)
    dossier.mkdir(parents=True, exist_ok=True)
    n = len(X_seq)
    params = {"n": n, "indices_sha256": sha256_tableau(np.asarray(indices_test, dtype=np.int64)),
              "fond_sha256": sha256_tableau(ctx.fond_seq), "nsamples": ctx.nsamples, "taille_lot": taille_lot,
              "graine_lot_0": graine0, "regle_graine": "graine du lot b = graine_lot_0 + b"}
    fp = dossier / "parametres.json"
    if fp.exists():
        ancien = json.loads(fp.read_text(encoding="utf-8"))
        if ancien != params:
            raise RuntimeError(f"{fp} : parametres differents de ceux des lots deja calcules ; reprise refusee "
                               f"(vider le dossier pour recommencer)")
    else:
        fp.write_text(json.dumps(params, indent=1), encoding="utf-8")
    n_lots = math.ceil(n / taille_lot)
    infos_explainer = None
    for b in range(n_lots):
        f = dossier / f"lot_{b:03d}.npz"
        if f.exists():
            continue
        debut, fin = b * taille_lot, min(n, (b + 1) * taille_lot)
        np.random.seed(graine0 + b)
        t0 = time.perf_counter()
        v = ctx.explainer.shap_values(np.asarray(X_seq[debut:fin], dtype=np.float32).mean(axis=1),
                                      nsamples=ctx.nsamples, silent=True)
        duree = time.perf_counter() - t0
        v = np.stack([np.asarray(x) for x in v]) if isinstance(v, list) else np.moveaxis(np.asarray(v), -1, 0)
        e = ctx.explainer
        infos_explainer = {"l1_reg": str(getattr(e, "l1_reg", None)), "nsamples": int(getattr(e, "nsamples", -1)),
                           "max_samples": int(getattr(e, "max_samples", -1)), "M": int(getattr(e, "M", -1))}
        _ecrire_npz(f, positions=np.arange(debut, fin), indices_test=np.asarray(indices_test[debut:fin]),
                    valeurs=v, valeur_reference=np.asarray(e.expected_value, dtype=np.float64),
                    graine=np.int64(graine0 + b), duree_s=np.float64(duree),
                    infos=np.array(json.dumps(infos_explainer)))
        journal(f"  lot {b + 1}/{n_lots} : fenetres {debut}-{fin - 1}, graine {graine0 + b}, {duree:.0f} s")
    valeurs, positions, durees, refs, infos = [], [], [], [], []
    for b in range(n_lots):
        with np.load(dossier / f"lot_{b:03d}.npz") as z:
            debut, fin = b * taille_lot, min(n, (b + 1) * taille_lot)
            assert np.array_equal(z["positions"], np.arange(debut, fin)), f"lot {b} : positions"
            assert np.array_equal(z["indices_test"], np.asarray(indices_test[debut:fin])), f"lot {b} : indices"
            assert int(z["graine"]) == graine0 + b, f"lot {b} : graine"
            valeurs.append(z["valeurs"])
            positions.append(z["positions"])
            durees.append(float(z["duree_s"]))
            refs.append(z["valeur_reference"])
            infos.append(json.loads(str(z["infos"])))
    positions = np.concatenate(positions)
    assert np.array_equal(positions, np.arange(n)), "fenetres SHAP : trou ou doublon"
    assert all(np.array_equal(r, refs[0]) for r in refs), "valeur de reference differente entre lots"
    assert all(i == infos[0] for i in infos), "parametres de l'explainer differents entre lots"
    valeurs = np.concatenate(valeurs, axis=1)
    return valeurs, refs[0], {"durees_lots_s": durees, "duree_s": float(sum(durees)), "n_lots": n_lots,
                              "explainer": infos[0]}


# ---------------------------------------------------------------------------------- bootstrap apparie
class F1Pondere:
    """F1 macro (definition scikit-learn, zero_division=0) de V vecteurs de prediction, pondere par des comptes de
    tirage W (k, n) : classes retenues = presentes dans y ou dans la prediction (poids > 0)."""

    def __init__(self, y, preds, n_classes):
        y, preds = np.asarray(y), np.asarray(preds)
        self.V, self.C = preds.shape[0], n_classes
        Y = np.eye(n_classes, dtype=np.float32)[y]                                   # (n, C)
        P = np.eye(n_classes, dtype=np.float32)[preds]                               # (V, n, C)
        TP = Y[None] * P
        n = len(y)
        self.A = np.concatenate([TP.transpose(1, 0, 2).reshape(n, -1), P.transpose(1, 0, 2).reshape(n, -1), Y], axis=1)

    def __call__(self, W):
        S = (np.asarray(W, dtype=np.float32) @ self.A).astype(np.float64)       # comptes entiers < 2^24 : exacts
        VC = self.V * self.C
        tp = S[:, :VC].reshape(-1, self.V, self.C)
        pp = S[:, VC:2 * VC].reshape(-1, self.V, self.C)
        yy = S[:, 2 * VC:][:, None, :]
        den = pp + yy
        present = den > 0
        f1 = np.where(present, 2 * tp / np.where(present, den, 1.0), 0.0)
        return f1.sum(-1) / present.sum(-1)                                          # (k, V)


def spearman_lignes(A, B):
    """Spearman ligne par ligne (rangs moyens en cas d'egalite, comme scipy.stats.spearmanr)."""
    ra, rb = rankdata(A, axis=-1), rankdata(B, axis=-1)
    ra = ra - ra.mean(-1, keepdims=True)
    rb = rb - rb.mean(-1, keepdims=True)
    return (ra * rb).sum(-1) / np.sqrt((ra ** 2).sum(-1) * (rb ** 2).sum(-1))


def comptes(I, n):
    """Comptes de tirage (k, n) a partir d'indices (k, m)."""
    I = np.atleast_2d(I)
    W = np.zeros((I.shape[0], n), dtype=np.float32)
    np.add.at(W, (np.repeat(np.arange(I.shape[0]), I.shape[1]), I.ravel()), 1)
    return W


class StatistiqueECS:
    """Statistique du bootstrap apparie : pour des comptes W (k, n), importances SHAP (moyenne ponderee des |SHAP|
    par fenetre) et PFI (F1 ref - moyenne des F1 permutes), puis ECS globale et par groupe."""

    def __init__(self, shap_vals, y, p_ref, p_perm, n_classes, groupes_idx):
        a = np.abs(shap_vals)                                                         # (34, n, 39)
        self.imp_fenetre = a.mean(axis=0)                                             # (n, 39)
        self.imp_groupe = [a[idx].mean(axis=0) for idx in groupes_idx]               # [(n, 39)]
        self.D, self.R = p_perm.shape[0], p_perm.shape[1]
        self.f1 = F1Pondere(y, np.concatenate([p_ref[None], p_perm.reshape(-1, p_perm.shape[-1])]), n_classes)
        self.n = len(y)

    def importances(self, W):
        m = W.sum(axis=1, keepdims=True).astype(np.float64)
        Wd = W.astype(np.float64)
        shap_imp = Wd @ self.imp_fenetre / m
        grp = [Wd @ g / m for g in self.imp_groupe]
        f = self.f1(W)
        pfi_imp = f[:, :1] - f[:, 1:].reshape(-1, self.D, self.R).mean(-1)
        return shap_imp, grp, pfi_imp

    def ecs(self, W):
        shap_imp, grp, pfi_imp = self.importances(W)
        return np.stack([spearman_lignes(shap_imp, pfi_imp)] + [spearman_lignes(g, pfi_imp) for g in grp], axis=0)


def bootstrap_apparie(stat, B, graine, lot=100, ks=(10, 20)):
    """B reechantillonnages avec remise des n fenetres (np.random.default_rng(graine)), memes indices pour SHAP et
    PFI. Retour : ECS (B, 1 + groupes), frequences Top-k (dict k -> (freq SHAP (39,), freq PFI (39,)))."""
    rng = np.random.default_rng(graine)
    ecs, freq = [], {k: [np.zeros(stat.D), np.zeros(stat.D)] for k in ks}
    fait = 0
    while fait < B:
        k_lot = min(lot, B - fait)
        W = comptes(rng.integers(0, stat.n, size=(k_lot, stat.n)), stat.n)
        shap_imp, grp, pfi_imp = stat.importances(W)
        ecs.append(np.stack([spearman_lignes(shap_imp, pfi_imp)] + [spearman_lignes(g, pfi_imp) for g in grp], axis=1))
        for k in ks:
            for i, imp in enumerate((shap_imp, pfi_imp)):
                top = np.argsort(-imp, axis=1, kind="stable")[:, :k]
                freq[k][i] += np.bincount(top.ravel(), minlength=stat.D)
        fait += k_lot
    return np.concatenate(ecs), {k: (v[0] / B, v[1] / B) for k, v in freq.items()}


def bca_scipy(stat, B, graine, niveau=NIVEAU):
    """IC BCa de scipy.stats.bootstrap sur la meme statistique (tirages et jackknife propres a scipy)."""
    import warnings
    from scipy.stats import bootstrap

    def f(i, axis=-1):
        i = np.asarray(i)
        forme = i.shape[:-1]
        W = comptes(i.reshape(-1, i.shape[-1]), stat.n)
        return stat.ecs(W).reshape((-1,) + forme)
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        res = bootstrap((np.arange(stat.n),), f, vectorized=True, method="BCa", n_resamples=B,
                        rng=np.random.default_rng(graine), batch=100, confidence_level=niveau)
    return (np.asarray(res.confidence_interval.low), np.asarray(res.confidence_interval.high),
            [str(x.message) for x in w])


# --------------------------------------------------------------------------- attention, Wilson, gradient
def attention_par_classe(att, y, noms_classes):
    """Une ligne par classe (ordre des classes) : n, entropies (base 2, +1e-10 comme NB08a v2), pas maximal."""
    from scipy.stats import entropy
    T = att.shape[1]
    lignes, profils = [], np.full((len(noms_classes), T), np.nan)
    for c, nom in enumerate(noms_classes):
        m = y == c
        n = int(m.sum())
        if n == 0:
            lignes.append({"classe_idx": c, "classe": nom, "n": 0})
            continue
        prof = att[m].mean(axis=0)
        profils[c] = prof
        h = float(entropy(prof + 1e-10, base=2))
        lignes.append({"classe_idx": c, "classe": nom, "n": n, "entropie_profil_moyen": h,
                       "entropie_normalisee": h / np.log2(T),
                       "entropie_moyenne_par_fenetre": float(np.mean(entropy(att[m] + 1e-10, base=2, axis=1))),
                       "pas_max": int(np.argmax(prof)), "poids_max": float(prof.max())})
    return lignes, profils


def wilson(k, n, niveau=NIVEAU):
    if n == 0:
        return float("nan"), float("nan")
    ic = binomtest(int(k), int(n)).proportion_ci(confidence_level=niveau, method="wilson")
    return float(ic.low), float(ic.high)


class SortieProba(torch.nn.Module):
    """Enveloppe softmax(modele(x)) : sortie = probabilites, comme le wrapper KernelSHAP ; le modele n'est pas modifie."""

    def __init__(self, modele):
        super().__init__()
        self.modele = modele

    def forward(self, x):
        return torch.softmax(self.modele(x), dim=-1)


def gradient_shap(modele, X_seq, fond_seq, nsamples=NSAMPLES_GRAD, graine=GRAINE_GRAD):
    """GradientExplainer (expected gradients) sur les fenetres (n, 15, 39). Retour : |phi| moyen sur les 34 classes
    (n, 15, 39), signe non garde ; leve une exception si l'explainer echoue."""
    import shap
    h0 = empreinte_modele(modele)
    ge = shap.GradientExplainer(SortieProba(modele), torch.as_tensor(np.asarray(fond_seq, dtype=np.float32)))
    np.random.seed(graine)
    torch.manual_seed(graine)
    v = ge.shap_values(torch.as_tensor(np.asarray(X_seq, dtype=np.float32)), nsamples=nsamples, rseed=graine)
    v = np.stack([np.asarray(x) for x in v]) if isinstance(v, list) else np.moveaxis(np.asarray(v), -1, 0)
    assert empreinte_modele(modele) == h0 and not modele.training, "modele modifie par GradientExplainer"
    return np.abs(v).mean(axis=0)


# ------------------------------------------------------------------------------------- calcul SHAP seul
def main(argv=None):
    """python -B -m src_fl.xai_1000 shap : lots SHAP officiels (results/xai_1000/partiel), avec reprise ; le notebook
    relit ensuite ces lots sans les recalculer."""
    import argparse
    from config import paths as v2paths
    from . import modele_demo
    ap = argparse.ArgumentParser()
    ap.add_argument("commande", choices=["shap"])
    a = ap.parse_args(argv)
    torch.set_num_threads(4)
    X_val, y_val = modele_demo.charger_donnees()["val"]
    X_test, y_test = modele_demo.charger_donnees()["test"]
    modele, _ = modele_demo.charger_modele_demo()
    ctx = xai.ContexteXAI.depuis_donnees(modele, X_val, y_val)
    idx = xai.stratified_sample(X_test, y_test, N_ECHANTILLON, seed=GRAINE_ECHANTILLON)
    assert len(set(idx.tolist())) == N_ECHANTILLON
    dossier = v2paths.ensure_dir(SORTIE / "partiel")
    t0 = time.time()
    _, _, info = shap_par_lots(ctx, X_test[idx], idx, dossier, journal=lambda s: print(s, flush=True))
    print(f"OK — {N_ECHANTILLON} fenetres SHAP dans {dossier} ({info['n_lots']} lots, {time.time() - t0:.0f} s)")


if __name__ == "__main__":
    import sys
    sys.path.insert(0, str(ROOT))
    main()
