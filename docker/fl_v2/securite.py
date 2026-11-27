"""Securite des echanges : JSON canonique, hash de modele, safetensors (aucun pickle), signatures eth_account."""
import hashlib
import json
import time

import torch
from eth_account import Account
from eth_account.messages import encode_defunct
from safetensors.torch import load as st_load
from safetensors.torch import save as st_save


def json_canonique(objet):
    return json.dumps(objet, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def sha256_hex(donnees):
    return hashlib.sha256(donnees).hexdigest()


def hash_modele(etat):
    """Hash canonique d'un state_dict (cles triees, dtype, forme, octets) : meme fonction que la v1 (agent.py)."""
    digest = hashlib.sha256()
    for cle in sorted(etat):
        tenseur = etat[cle].detach().cpu().contiguous()
        digest.update(cle.encode("utf-8"))
        digest.update(str(tenseur.dtype).encode("ascii"))
        digest.update(str(tuple(tenseur.shape)).encode("ascii"))
        digest.update(tenseur.numpy().tobytes())
    return digest.hexdigest()


def serialiser(etat):
    """state_dict -> octets safetensors (format sans execution de code a la lecture)."""
    return st_save({k: v.detach().cpu().contiguous() for k, v in etat.items()})


def deserialiser(octets):
    return {k: v for k, v in st_load(octets).items()}


class Signataire:
    """Signe les en-tetes de message avec la cle du compte Besu de l'emetteur (message EIP-191)."""

    def __init__(self, cle_privee):
        self._compte = Account.from_key(cle_privee)
        self.adresse = self._compte.address
        self.durees_ms = []

    def signer(self, entete):
        t0 = time.perf_counter()
        signature = self._compte.sign_message(encode_defunct(text=json_canonique(entete))).signature.hex()
        self.durees_ms.append((time.perf_counter() - t0) * 1000.0)
        return signature


def adresse_signataire(entete, signature):
    return Account.recover_message(encode_defunct(text=json_canonique(entete)), signature=signature)


def signature_valide(entete, signature, adresse_attendue):
    try:
        return adresse_signataire(entete, signature).lower() == adresse_attendue.lower()
    except Exception:   # signature mal formee
        return False


def charger_cle(chemin):
    """Cle privee hexadecimale (fichier monte en lecture seule) ; jamais affichee ni journalisee."""
    with open(chemin, encoding="ascii") as h:
        cle = h.read().strip()
    return cle if cle.startswith("0x") else "0x" + cle


def egal_tenseurs(a, b):
    return sorted(a) == sorted(b) and all(torch.equal(a[k], b[k]) for k in a)
