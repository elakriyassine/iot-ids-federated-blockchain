"""Definition unique des attaques byzantines (NB07 v2, docker/agent/trainer.py, demo_lab).

Les parametres sont lus dans config_byzantin.json (meme dossier). Chaque fonction accepte soit un tenseur
(vecteur aplati, usage demo_lab), soit un state_dict ({nom: tenseur}, usage NB07 v2 et Docker).
Seuls les tenseurs flottants sont attaques ; les autres sont recopies tels quels.

Notations : g = modele global recu au debut du round, w = modele local apres entrainement honnete.
"""
import json
import math
from pathlib import Path
from statistics import NormalDist

import torch

CONFIG_PATH = Path(__file__).resolve().parent / "config_byzantin.json"

ATTAQUES = ("sign_flip", "bruit_gaussien", "inversion_etiquettes", "on_off", "collusion", "alie")
# Attaques qui n'ont pas besoin de l'entrainement local honnete de l'attaquant quand elles sont actives.
SANS_ENTRAINEMENT = ("bruit_gaussien", "alie")


def charger_config(path=None):
    with open(path or CONFIG_PATH, encoding="utf-8") as handle:
        return json.load(handle)


CONFIG = charger_config()
_A = CONFIG["attaques"]
SIGN_FLIP_FACTEUR = float(_A["sign_flip"]["facteur"])
BRUIT_SIGMA = float(_A["bruit_gaussien"]["sigma"])
ON_OFF_PERIODE = int(_A["on_off"]["periode"])
ALIE_Z = _A["alie"]["z"]
AMPLIFICATION_FACTEUR = float(_A["amplification"]["facteur"])


def _appliquer(fn, *etats):
    """Applique fn coordonnee par coordonnee a des tenseurs ou a des state_dicts de memes cles."""
    premier = etats[0]
    if isinstance(premier, torch.Tensor):
        return fn(*etats)
    resultat = {}
    for cle, tenseur in premier.items():
        if tenseur.is_floating_point():
            resultat[cle] = fn(*(etat[cle] for etat in etats))
        else:
            resultat[cle] = etats[-1][cle].detach().clone()
    return resultat


def sign_flip(global_state, local_state, facteur=None):
    """w_envoye = g - facteur * (w - g)."""
    a = SIGN_FLIP_FACTEUR if facteur is None else float(facteur)
    return _appliquer(lambda g, w: g - a * (w - g), global_state, local_state)


def amplification(global_state, local_state, facteur=None):
    """w_envoye = g + facteur * (w - g) (demo_lab uniquement)."""
    a = AMPLIFICATION_FACTEUR if facteur is None else float(facteur)
    return _appliquer(lambda g, w: g + a * (w - g), global_state, local_state)


def bruit_gaussien(global_state, sigma=None, generator=None):
    """w_envoye = g + sigma * N(0, 1), sans entrainement (attaquant sans connaissance)."""
    s = BRUIT_SIGMA if sigma is None else float(sigma)

    def bruit(g):
        return g + s * torch.randn(g.shape, generator=generator, dtype=g.dtype)

    return _appliquer(bruit, global_state)


def inverser_etiquettes(y, n_classes):
    """y -> (n_classes - 1) - y (tableau numpy ou tenseur)."""
    return (int(n_classes) - 1) - y


def on_off_malveillant(round_n, debut, periode=None):
    """Vrai si l'attaquant on/off est malveillant au round round_n (alternance par blocs de `periode` rounds)."""
    p = ON_OFF_PERIODE if periode is None else int(periode)
    if round_n < debut:
        return False
    return ((round_n - debut) // p) % 2 == 0


def attaque_active(attaque, round_n, debut, periode=None):
    """Vrai si l'attaquant agit de facon malveillante a ce round."""
    if attaque == "on_off":
        return on_off_malveillant(round_n, debut, periode)
    return round_n >= debut


def alie_z(n_clients, n_attaquants):
    """z de Baruch et al. 2019 : s = floor(n/2 + 1) - f ; z = Phi^-1((n - s) / n)."""
    if ALIE_Z is not None:
        return float(ALIE_Z)
    n, f = int(n_clients), int(n_attaquants)
    s = math.floor(n / 2 + 1) - f
    return NormalDist().inv_cdf((n - s) / n)


def alie(etats_honnetes, n_clients, n_attaquants, z=None):
    """w_envoye = mu - z * sigma sur les modeles locaux honnetes du round (ecart-type de population)."""
    if len(etats_honnetes) < 2:
        raise ValueError("ALIE demande au moins 2 modeles honnetes")
    zz = alie_z(n_clients, n_attaquants) if z is None else float(z)

    def perturbation(*tenseurs):
        pile = torch.stack([t.float() for t in tenseurs])
        mu = pile.mean(dim=0)
        sigma = pile.std(dim=0, unbiased=False)
        return (mu - zz * sigma).to(tenseurs[0].dtype)

    return _appliquer(perturbation, *etats_honnetes)


def votes_collusion(votant, candidats, colluders):
    """Votes forces d'un colluder : ACCEPT pour les autres colluders, REJECT pour les honnetes."""
    return {c: ("ACCEPT" if c in colluders else "REJECT") for c in sorted(candidats) if c != votant}
