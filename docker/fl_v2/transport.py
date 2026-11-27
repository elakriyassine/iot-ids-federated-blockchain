"""Canal signe au-dessus de Redis : chaque message = en-tete JSON signe (+ blob safetensors reference par son SHA-256).

Un message est accepte seulement si : JSON valide, meme run, meme type, meme round (sinon rejeu refuse), emetteur
attendu et pas encore accepte, signature de l'adresse Besu de l'emetteur, blob present et de SHA-256 annonce.
Tout message refuse est journalise (raison, emetteur annonce) et ignore ; l'attente continue jusqu'au message valide.
"""
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from .securite import json_canonique, sha256_hex, signature_valide


class MemoireRedis:
    """Sous-ensemble de l'API redis-py en memoire (tests d'integration hors Docker), sur des octets."""

    def __init__(self):
        self._donnees, self._listes = {}, {}
        self._verrou = threading.Lock()

    @staticmethod
    def _octets(valeur):
        return valeur if isinstance(valeur, bytes) else str(valeur).encode("utf-8")

    def ping(self):
        return True

    def set(self, cle, valeur):
        with self._verrou:
            self._donnees[cle] = self._octets(valeur)

    def get(self, cle):
        with self._verrou:
            return self._donnees.get(cle)

    def rpush(self, cle, valeur):
        with self._verrou:
            self._listes.setdefault(cle, []).append(self._octets(valeur))
            return len(self._listes[cle])

    def delete(self, *cles):
        with self._verrou:
            return sum(1 for c in cles if self._donnees.pop(c, None) is not None)

    def lrange(self, cle, debut, fin):
        with self._verrou:
            liste = self._listes.get(cle, [])
            return list(liste[debut:] if fin == -1 else liste[debut:fin + 1])


class StockageFichiers:
    """Stockage cle -> octets partage entre processus locaux (test multi-agents hors Docker) : set / get / delete,
    ecriture atomique. Remplace Redis seulement dans ce test ; en Docker, les blobs sont sur Redis protege."""

    def __init__(self, dossier):
        self.dossier = Path(dossier)
        self.dossier.mkdir(parents=True, exist_ok=True)

    def _chemin(self, cle):
        return self.dossier / hashlib.sha256(str(cle).encode("utf-8")).hexdigest()

    def ping(self):
        return True

    def set(self, cle, valeur):
        chemin = self._chemin(cle)
        tmp = chemin.with_suffix(f".tmp{os.getpid()}")
        tmp.write_bytes(valeur if isinstance(valeur, bytes) else str(valeur).encode("utf-8"))
        os.replace(tmp, chemin)

    def get(self, cle):
        chemin = self._chemin(cle)
        return chemin.read_bytes() if chemin.exists() else None

    def delete(self, *cles):
        n = 0
        for cle in cles:
            chemin = self._chemin(cle)
            if chemin.exists():
                chemin.unlink()
                n += 1
        return n


class Canal:
    def __init__(self, client, run_id, signataire, emetteur, adresses, journal_rejets=None, attente_s=0.2):
        self.client, self.run_id, self.signataire, self.emetteur = client, run_id, signataire, emetteur
        self.adresses = adresses
        self.journal_rejets = journal_rejets or (lambda rejet: None)
        self.attente_s = attente_s
        self.octets_emis = {}       # (type, round) -> octets publies (en-tete + blob)
        self.durees_verif_ms = []

    def _cle(self, type_, round_):
        return f"fix3:{self.run_id}:{type_}:{round_}"

    def publier(self, type_, round_, contenu, blob=None):
        entete = dict(contenu, run=self.run_id, type=type_, round=int(round_), emetteur=self.emetteur)
        if blob is not None:
            entete["blob_sha256"] = sha256_hex(blob)
            self.client.set(f"fix3:{self.run_id}:blob:{entete['blob_sha256']}", blob)
        message = json_canonique({"entete": entete, "signature": self.signataire.signer(entete)})
        self.client.rpush(self._cle(type_, round_), message)
        self.octets_emis[(type_, int(round_))] = len(message) + (len(blob) if blob is not None else 0)
        return entete

    def _rejeter(self, type_, round_, raison, emetteur=None):
        self.journal_rejets({"recepteur": self.emetteur, "type": type_, "round": int(round_),
                             "emetteur_annonce": emetteur, "raison": raison, "t": time.time()})

    def _valider(self, brut, type_, round_, attendus, acceptes):
        try:
            message = json.loads(brut)
            entete, signature = message["entete"], message["signature"]
            emetteur = entete["emetteur"]
        except Exception:
            self._rejeter(type_, round_, "message illisible")
            return None
        if entete.get("run") != self.run_id or entete.get("type") != type_ or entete.get("round") != int(round_):
            self._rejeter(type_, round_, "run, type ou round different (rejeu)", emetteur)
            return None
        if emetteur not in attendus:
            self._rejeter(type_, round_, "emetteur non attendu", emetteur)
            return None
        if emetteur in acceptes:
            self._rejeter(type_, round_, "doublon", emetteur)
            return None
        t0 = time.perf_counter()
        valide = signature_valide(entete, signature, self.adresses[emetteur])
        self.durees_verif_ms.append((time.perf_counter() - t0) * 1000.0)
        if not valide:
            self._rejeter(type_, round_, "signature absente ou invalide", emetteur)
            return None
        blob = None
        if "blob_sha256" in entete:
            blob = self.client.get(f"fix3:{self.run_id}:blob:{entete['blob_sha256']}")
            if blob is None or sha256_hex(blob) != entete["blob_sha256"]:
                self._rejeter(type_, round_, "blob absent ou altere", emetteur)
                return None
        return emetteur, entete, blob

    def supprimer_blobs(self, shas):
        """Libere la memoire Redis des modeles d'un round termine (tous les blocs ont ete recus)."""
        if shas:
            self.client.delete(*[f"fix3:{self.run_id}:blob:{s}" for s in shas])

    def attendre(self, type_, round_, attendus, delai_s):
        """{emetteur: (en-tete, blob)} pour chaque emetteur attendu, apres validation complete."""
        attendus = set(attendus)
        acceptes, lus = {}, 0
        limite = time.monotonic() + delai_s
        while len(acceptes) < len(attendus):
            nouveaux = self.client.lrange(self._cle(type_, round_), lus, -1)
            lus += len(nouveaux)
            for brut in nouveaux:
                resultat = self._valider(brut, type_, round_, attendus, acceptes)
                if resultat:
                    acceptes[resultat[0]] = resultat[1:]
            if len(acceptes) < len(attendus):
                if time.monotonic() > limite:
                    raise TimeoutError(f"{self.emetteur} : {type_} R{round_} incomplet, recus {sorted(acceptes)}")
                time.sleep(self.attente_s)
        return acceptes
