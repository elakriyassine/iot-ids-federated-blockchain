"""Explicabilite du modele de demonstration (NB08a v2) : SHAP et attention d'UNE alerte, fidelite.

Protocole repris de NB08a (notebooks/08a_shap_attention.ipynb) :
  - SHAP KernelExplainer sur la moyenne temporelle (15, 39) -> (39,), fond = 100 fenetres VAL tirees par
    stratified_sample(graine 43), nsamples = 500 ; sortie = probabilites ;
  - attention = poids softmax de la couche d'attention du modele (15 pas de temps).
expliquer_instance(fenetre) : SHAP de la classe predite pour cette fenetre, attention de cette fenetre, top-k
features (nom, valeur SHAP, signe, valeur de la feature : moyenne temporelle de la fenetre), temps mesure.
fidelite_instance : suppression des top-k features (remplacees par la valeur de fond) -> baisse de la probabilite
de la classe predite, comparee a k features tirees au hasard (meme graine).
tirer_alertes : alertes TEST tirees par graine (une par classe d'attaque predite, ordre des classes tire).
"""
import pickle
import time
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
SEED = 42
SHAP_BACKGROUND_SIZE = 100
SHAP_NSAMPLES = 500
SEQ_LEN, INPUT_DIM = 15, 39
K_DEFAUT = 5


def stratified_sample(X, y, size, seed=SEED):
    """Echantillonnage stratifie de NB08a (cellule 5), a l'identique."""
    rng = np.random.RandomState(seed)
    unique_classes = np.unique(y)
    per_class = max(1, size // len(unique_classes))
    indices = []
    for cls in unique_classes:
        cls_idx = np.where(y == cls)[0]
        n_take = min(per_class, len(cls_idx))
        if n_take > 0:
            selected = rng.choice(cls_idx, n_take,
                replace=False)
            indices.extend(selected.tolist())
    if len(indices) < size:
        remaining = list(set(range(len(y))) -
            set(indices))
        extra = rng.choice(remaining,
            min(size - len(indices), len(remaining)),
            replace=False)
        indices.extend(extra.tolist())
    return np.array(indices[:size])


def charger_noms(models=ROOT / "models"):
    with open(Path(models) / "feature_names.pkl", "rb") as h:
        features = list(pickle.load(h))
    with open(Path(models) / "label_encoder.pkl", "rb") as h:
        classes = [str(c) for c in pickle.load(h).classes_]
    return features, classes


class ContexteXAI:
    """Modele (mode eval), fond SHAP et noms. fond_seq : fenetres VAL du fond (n, 15, 39)."""

    def __init__(self, modele, fond_seq, noms_features, noms_classes, nsamples=SHAP_NSAMPLES):
        self.modele = modele.eval()
        self.fond_seq = np.asarray(fond_seq, dtype=np.float32)
        self.fond_moyen = self.fond_seq.mean(axis=1)                 # (n, 39) : fond SHAP de NB08a
        self.valeur_fond = self.fond_seq.mean(axis=(0, 1))           # (39,) : valeur de remplacement (fidelite)
        self.features, self.classes, self.nsamples = list(noms_features), list(noms_classes), int(nsamples)
        self._explainer = None

    @classmethod
    def depuis_donnees(cls, modele, X_val, y_val, models=ROOT / "models"):
        features, classes = charger_noms(models)
        idx = stratified_sample(X_val, y_val, SHAP_BACKGROUND_SIZE, seed=SEED + 1)   # fond de NB08a
        return cls(modele, X_val[idx], features, classes)

    def proba(self, X_seq, batch=1024):
        sorties = []
        with torch.no_grad():
            for s in range(0, len(X_seq), batch):
                logits = self.modele(torch.as_tensor(np.asarray(X_seq[s:s + batch], dtype=np.float32)))
                sorties.append(torch.softmax(logits, dim=-1).numpy())
        return np.concatenate(sorties)

    def predire_moyenne(self, X_moyen):
        """Wrapper SHAP de NB08a : (n, 39) -> sequence constante (n, 15, 39) -> probabilites."""
        return self.proba(np.tile(np.asarray(X_moyen, dtype=np.float32)[:, None, :], (1, SEQ_LEN, 1)))

    def attention(self, X_seq):
        """Poids d'attention (n, 15) : chemin de MSCNN_BiLSTM_Attention.extract jusqu'au softmax de self.attn."""
        m = self.modele
        with torch.no_grad():
            x = torch.as_tensor(np.asarray(X_seq, dtype=np.float32)).permute(0, 2, 1)
            f = torch.cat((torch.relu(m.g3(m.c3(x))), torch.relu(m.g5(m.c5(x)))), dim=1)
            out, _ = m.bilstm(m.drop1(f).permute(0, 2, 1))
            return torch.softmax(m.attn(out), dim=1).squeeze(-1).numpy()

    @property
    def explainer(self):
        if self._explainer is None:
            import shap
            self._explainer = shap.KernelExplainer(self.predire_moyenne, self.fond_moyen)
        return self._explainer

    def shap_instance(self, fenetre, graine=SEED):
        """Valeurs SHAP (34, 39) de la fenetre ; graine fixee avant l'echantillonnage de KernelExplainer."""
        np.random.seed(graine)
        valeurs = self.explainer.shap_values(np.asarray(fenetre, dtype=np.float32).mean(axis=0)[None, :],
                                             nsamples=self.nsamples, silent=True)
        return np.stack([np.asarray(v)[0] for v in valeurs]) if isinstance(valeurs, list) else \
            np.moveaxis(np.asarray(valeurs)[0], -1, 0)


_CONTEXTE = None


def contexte_par_defaut():
    """Modele de config/modele_demo.json (SHA verifie) et fond SHAP de NB08a, construits une fois."""
    global _CONTEXTE
    if _CONTEXTE is None:
        from .modele_demo import charger_donnees, charger_modele_demo
        modele, _ = charger_modele_demo()
        X_val, y_val = charger_donnees()["val"]
        _CONTEXTE = ContexteXAI.depuis_donnees(modele, X_val, y_val)
    return _CONTEXTE


def expliquer_instance(fenetre, contexte=None, k=K_DEFAUT, graine=SEED):
    """Explication de l'alerte affichee : SHAP (classe predite) et attention de CETTE fenetre (15, 39)."""
    ctx = contexte or contexte_par_defaut()
    fenetre = np.asarray(fenetre, dtype=np.float32)
    assert fenetre.shape == (SEQ_LEN, INPUT_DIM), fenetre.shape
    t0 = time.perf_counter()
    p = ctx.proba(fenetre[None])[0]
    c = int(np.argmax(p))
    attention = ctx.attention(fenetre[None])[0]
    t1 = time.perf_counter()
    shap_c = ctx.shap_instance(fenetre, graine)[c]
    t_shap = time.perf_counter() - t1
    moyenne = fenetre.mean(axis=0)
    top = np.argsort(-np.abs(shap_c), kind="stable")[:k]
    return {"classe_predite": ctx.classes[c], "indice_classe": c, "score": float(p[c]),
            "top_features": [{"rang": r + 1, "feature": ctx.features[j], "indice": int(j), "shap": float(shap_c[j]),
                              "signe": "+" if shap_c[j] > 0 else "-", "valeur": float(moyenne[j])}
                             for r, j in enumerate(top)],
            "shap": [float(v) for v in shap_c], "attention": [float(a) for a in attention],
            "pas_attention_max": int(np.argmax(attention)), "temps_shap_s": round(t_shap, 3),
            "temps_total_s": round(time.perf_counter() - t0, 3), "nsamples": ctx.nsamples,
            "fond": f"{len(ctx.fond_moyen)} fenetres VAL (stratified_sample, graine {SEED + 1})"}


def remplacer(fenetre, indices, valeur_fond):
    X = np.array(fenetre, dtype=np.float32, copy=True)
    for j in indices:
        X[:, j] = valeur_fond[j]
    return X


def fidelite_instance(ctx, fenetre, shap_classe, classe, ks=(1, 3, 5, 10), n_aleatoire=5, graine=SEED):
    """Baisse de la probabilite de la classe predite quand les top-k features SHAP (|valeur|) de l'instance sont
    remplacees par la valeur de fond, contre k features tirees au hasard (n_aleatoire tirages, graine fixe)."""
    fenetre = np.asarray(fenetre, dtype=np.float32)
    p0 = float(ctx.proba(fenetre[None])[0][classe])
    ordre = np.argsort(-np.abs(np.asarray(shap_classe)), kind="stable")
    rng = np.random.RandomState(graine)
    lignes = []
    for k in ks:
        p_top = float(ctx.proba(remplacer(fenetre, ordre[:k], ctx.valeur_fond)[None])[0][classe])
        tirages = [rng.choice(INPUT_DIM, k, replace=False) for _ in range(n_aleatoire)]
        p_al = ctx.proba(np.stack([remplacer(fenetre, t, ctx.valeur_fond) for t in tirages]))[:, classe]
        lignes.append({"k": int(k), "p_initiale": p0, "p_topk": p_top, "baisse_topk": p0 - p_top,
                       "p_aleatoire_moyenne": float(p_al.mean()), "baisse_aleatoire_moyenne": float(p0 - p_al.mean()),
                       "baisse_aleatoire_ecart_type": float(p_al.std()),
                       "topk_superieure": bool(p0 - p_top > p0 - p_al.mean())})
    return lignes


def tirer_alertes(y_pred, classe_benigne, n=30, graine=SEED, exclus=()):
    """Alertes = fenetres predites comme une attaque. Ordre des classes d'attaque predites tire par graine, puis une
    fenetre tiree par classe, en repassant sur les classes si n depasse leur nombre. Retourne les indices.
    exclus : indices jamais tires (alertes deja utilisees) ; vide = tirage d'origine, inchange."""
    y_pred = np.asarray(y_pred)
    rng = np.random.default_rng(graine)
    classes = rng.permutation(sorted(int(c) for c in np.unique(y_pred) if int(c) != int(classe_benigne)))
    exclus = set(int(i) for i in exclus)
    restants = {int(c): [int(i) for i in np.flatnonzero(y_pred == c) if int(i) not in exclus] for c in classes}
    alertes = []
    while len(alertes) < n and any(restants.values()):
        for c in classes:
            if len(alertes) == n:
                break
            if restants[int(c)]:
                j = int(rng.integers(len(restants[int(c)])))
                alertes.append(int(restants[int(c)].pop(j)))
    return alertes
