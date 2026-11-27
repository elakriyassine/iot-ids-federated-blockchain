"""Canal FIPA-ACL sur XMPP (SPADE) : memes messages signes que transport.Canal, transportes en messages ACL.

Chaque message = corps JSON {entete signe, signature} + metadonnees FIPA : performative, protocol, ontology
'pfe-fl-v2', thread = round. Les donnees lourdes (poids safetensors) restent sur le stockage (Redis protege) :
le message porte leur hash SHA-256 et leur cle ; le blob est refuse si son hash differe du message signe.

Un message ACL est accepte seulement si, en plus des controles de transport.Canal (run, type, round, emetteur
attendu, doublon, signature eth_account, blob) : expediteur XMPP = JID de l'emetteur signe, performative et
protocole conformes au type, thread = round. Tout refus est journalise (rejets.jsonl et acl.jsonl).
"""
import json
import threading
import time

from .identites import AGREGATEUR, NOMS
from .securite import json_canonique, sha256_hex
from .transport import Canal

ONTOLOGIE = "pfe-fl-v2"
ACL = {"ouverture": ("request", "fl-round"), "update": ("inform", "fl-update"), "vote": ("inform", "fl-vote"),
       "global": ("inform", "fl-global"), "bloc": ("inform", "fl-block"), "exclusion": ("inform", "fl-exclusion")}
TYPE_PAR_PROTOCOLE = {protocole: type_ for type_, (_, protocole) in ACL.items()}
TOUS = (*NOMS, AGREGATEUR)
DESTINATAIRES = {"ouverture": NOMS, "update": TOUS, "vote": TOUS, "global": NOMS, "bloc": (AGREGATEUR,),
                 "exclusion": NOMS}


class CanalXMPP(Canal):
    def __init__(self, stockage, run_id, signataire, emetteur, adresses, jids, journal_rejets=None, journal_acl=None,
                 attente_s=0.1):
        super().__init__(stockage, run_id, signataire, emetteur, adresses, journal_rejets, attente_s)
        self.jids = {n: j.lower() for n, j in jids.items()}
        self.journal_acl = journal_acl or (lambda ligne: None)
        self.envoyer = None              # fonction fournie par l'agent SPADE : envoie une liste de messages ACL
        self._boite, self._verrou = {}, threading.Lock()
        self.compteurs = {}              # round -> messages et octets XMPP envoyes, octets du stockage (blobs)

    # ---------------------------------------------------------------------------------- reception (boucle SPADE)
    def deposer(self, corps, expediteur, performative, protocole, thread, ontologie):
        """Appele par le comportement de reception : range le message par (type, thread), sans le valider."""
        type_ = TYPE_PAR_PROTOCOLE.get(protocole)
        cle = (type_, str(thread))
        with self._verrou:
            self._boite.setdefault(cle, []).append((corps, str(expediteur).split("/")[0].lower(), performative,
                                                    protocole, str(thread), ontologie))
        self.journal_acl({"sens": "recu", "performative": performative, "protocol": protocole, "thread": thread,
                          "expediteur": str(expediteur).split("/")[0], "t": time.time()})

    # ----------------------------------------------------------------------------------------------- emission
    def publier(self, type_, round_, contenu, blob=None):
        entete = dict(contenu, run=self.run_id, type=type_, round=int(round_), emetteur=self.emetteur)
        octets_blob = 0
        if blob is not None:
            entete["blob_sha256"] = sha256_hex(blob)
            entete["cle_redis"] = f"fix3:{self.run_id}:blob:{entete['blob_sha256']}"
            self.client.set(entete["cle_redis"], blob)
            octets_blob = len(blob)
        corps = json_canonique({"entete": entete, "signature": self.signataire.signer(entete)})
        performative, protocole = ACL[type_]
        destinataires = [d for d in DESTINATAIRES[type_] if d != self.emetteur]
        self.envoyer([(self.jids[d], corps, performative, protocole, str(int(round_))) for d in destinataires])
        if self.emetteur in DESTINATAIRES[type_]:          # mises a jour et votes : aussi pour soi
            self.deposer(corps, self.jids[self.emetteur], performative, protocole, int(round_), ONTOLOGIE)
        c = self.compteurs.setdefault(int(round_), {"messages_xmpp": 0, "octets_xmpp": 0, "octets_stockage": 0})
        c["messages_xmpp"] += len(destinataires)
        c["octets_xmpp"] += len(corps.encode("utf-8")) * len(destinataires)
        c["octets_stockage"] += octets_blob
        self.octets_emis[(type_, int(round_))] = len(corps) * max(1, len(destinataires)) + octets_blob
        for d in destinataires:
            self.journal_acl({"sens": "envoye", "performative": performative, "protocol": protocole,
                              "thread": int(round_), "destinataire": d, "type": type_, "t": time.time()})
        return entete

    # ---------------------------------------------------------------------------------------------- attente
    def _refus_acl(self, type_, round_, raison, emetteur):
        self._rejeter(type_, round_, raison, emetteur)
        self.journal_acl({"sens": "refuse", "type": type_, "thread": int(round_), "emetteur_annonce": emetteur,
                          "statut": raison, "t": time.time()})

    def _valider_acl(self, element, type_, round_, attendus, acceptes):
        corps, expediteur, performative, protocole, thread, ontologie = element
        try:
            emetteur = json.loads(corps)["entete"]["emetteur"]
        except Exception:
            emetteur = None
        if ontologie != ONTOLOGIE or (performative, protocole) != ACL[type_] or thread != str(int(round_)):
            self._refus_acl(type_, round_, "metadonnees FIPA non conformes", emetteur)
            return None
        if emetteur not in self.jids or expediteur != self.jids[emetteur]:
            self._refus_acl(type_, round_, "expediteur XMPP different de l'emetteur signe", emetteur)
            return None
        resultat = self._valider(corps, type_, round_, attendus, acceptes)
        if resultat:
            self.journal_acl({"sens": "accepte", "type": type_, "performative": performative, "protocol": protocole,
                              "thread": int(round_), "emetteur": emetteur, "statut": "signature valide",
                              "verif_ms": round(self.durees_verif_ms[-1], 1), "t": time.time()})
        else:
            self.journal_acl({"sens": "refuse", "type": type_, "thread": int(round_), "emetteur_annonce": emetteur,
                              "statut": "voir rejets.jsonl", "t": time.time()})
        return resultat

    def attendre(self, type_, round_, attendus, delai_s):
        attendus = set(attendus)
        acceptes, lus = {}, 0
        limite = time.monotonic() + delai_s
        cle = (type_, str(int(round_)))
        while len(acceptes) < len(attendus):
            with self._verrou:
                nouveaux = list(self._boite.get(cle, [])[lus:])
            lus += len(nouveaux)
            for element in nouveaux:
                resultat = self._valider_acl(element, type_, round_, attendus, acceptes)
                if resultat:
                    acceptes[resultat[0]] = resultat[1:]
            if len(acceptes) < len(attendus):
                if time.monotonic() > limite:
                    raise TimeoutError(f"{self.emetteur} : {type_} R{round_} incomplet, recus {sorted(acceptes)}")
                time.sleep(self.attente_s)
        return acceptes
