"""Systeme multi-agents SPADE / XMPP du run v2 : 5 agents IoT + 1 agent agregateur sur Prosody.

  python -B -m fl_v2.sma          (ROLE=agent|aggregateur, AGENT=esp32|..., XMPP_JID, XMPP_PASSWORD, XMPP_CA)

Chaque agent SPADE :
  - se connecte en TLS au serveur XMPP de la v2 et VERIFIE son certificat (verify_security=True) contre l'autorite
    locale de la v2 (XMPP_CA) ; pas d'inscription en bande (comptes crees par le serveur), sauf test local ;
  - publie sa presence ; l'agregateur s'abonne aux 5 agents et n'ouvre un round que lorsque les agents sont
    presents (attente bornee par PRESENCE_S, absents journalises, aucune exclusion automatique) ;
  - recoit les messages FIPA-ACL par un CyclicBehaviour dont le Template filtre performative, protocole et ontologie
    (le thread = round est verifie a la lecture, avec la signature) ;
  - deroule chaque round dans un FSMBehaviour : un etat par etape (fl_v2/runtime.py), execute dans un thread pour
    ne pas bloquer la boucle XMPP. Les regles (vote, consensus, confiance, exclusion, agregation) sont inchangees.
"""
import asyncio
import json
import logging
import os
import sys
import time
import traceback

import spade
from spade.agent import Agent as AgentSpade
from spade.behaviour import CyclicBehaviour, FSMBehaviour, PeriodicBehaviour, State
from spade.message import Message
from spade.template import Template

from .canal_xmpp import ACL, ONTOLOGIE, CanalXMPP
from .identites import AGREGATEUR, NOMS, NOM_PAR_SERVICE, SERVICE_PAR_NOM
from .runtime import Agent, Aggregateur, contexte_depuis_env

ETATS_AGENT = ("ATTENTE_ROUND", "ENTRAINEMENT", "PUBLICATION", "EVALUATION_PAIRS", "VOTE", "CONSENSUS",
               "VERIFICATION_GLOBAL", "REGISTRE")
ETATS_AGREGATEUR = ("OUVERTURE_ROUND", "COLLECTE", "CONSENSUS", "AGREGATION", "PUBLICATION_GLOBAL", "BLOCKCHAIN")


def jids(domaine):
    """JID de chaque processus : <identifiant Docker>@<domaine> ; agregateur : aggregator@<domaine>."""
    resultat = {nom: f"{SERVICE_PAR_NOM[nom]}@{domaine}" for nom in NOMS}
    resultat[AGREGATEUR] = f"aggregator@{domaine}"
    return resultat


def template_reception():
    """Template FIPA : une des 6 paires (performative, protocole) de la v2, ontologie pfe-fl-v2."""
    t = None
    for performative, protocole in ACL.values():
        u = Template(metadata={"performative": performative, "protocol": protocole, "ontology": ONTOLOGIE})
        t = u if t is None else t | u
    return t


class Reception(CyclicBehaviour):
    async def run(self):
        msg = await self.receive(timeout=5)
        if msg is not None:
            self.agent.canal.deposer(msg.body, msg.sender, msg.get_metadata("performative"),
                                     msg.get_metadata("protocol"), msg.thread, msg.get_metadata("ontology"))


class Etape(State):
    """Un etat du FSM = une etape du round (methode du processus), executee hors de la boucle XMPP."""

    def __init__(self, nom_etat, suivant, premier=False):
        super().__init__()
        self.nom_etat, self.nom_etape, self.suivant, self.premier = nom_etat, nom_etat.lower(), suivant, premier

    async def run(self):
        p = self.agent.processus
        # SPADE conserve le next_state du passage precedent : sans remise a zero, revenir sans transition ne
        # terminerait pas le FSM (le cycle recommencerait apres le dernier round)
        self.next_state = None
        try:
            if self.premier:
                r = getattr(p, "r", 0) + 1
                if r > p.p.n_rounds:
                    await asyncio.to_thread(p.finir if isinstance(p, Aggregateur) else p.terminer)
                    p.log("termine (FSM)")
                    return                                     # pas d'etat suivant : fin du FSM
                p.debut_round(r)
            p.log(f"R{p.r:02d} etat {self.nom_etat}")
            await asyncio.to_thread(getattr(p, f"etape_{self.nom_etape}"))
            self.set_next_state(self.suivant)
        except Exception:
            self.agent.erreur = traceback.format_exc()
            p.log("ARRET SUR ERREUR\n" + self.agent.erreur)
            await asyncio.to_thread(p.terminer)


class PresenceDirigee(PeriodicBehaviour):
    """Agent IoT : presence dirigee vers l'agent agregateur toutes les 15 s. Une presence dirigee est remise par le
    serveur meme sans abonnement (RFC 6121, 4.6) : la disponibilite ne depend ni du roster ni de l'ordre de demarrage."""

    async def run(self):
        self.agent.client.send_presence(pto=self.agent.canal.jids[AGREGATEUR])


class Cycle(FSMBehaviour):
    async def on_end(self):
        await self.agent.stop()


class AgentSMA(AgentSpade):
    """Agent SPADE securise : TLS verifie contre l'autorite locale de la v2 (aucune desactivation)."""

    def __init__(self, jid, mot_de_passe, port, ca, processus, etats, avec_presence):
        super().__init__(jid, mot_de_passe, port=port, verify_security=True)
        self.ca, self.processus, self.etats, self.avec_presence = ca, processus, etats, avec_presence
        self.canal = processus.canal
        self.erreur = None
        self.disponibles = {}               # JID nu -> disponible (derniere presence recue), toutes sources confondues

    def _presence_recue(self, presence):
        """Tous les stanzas de presence (evenement slixmpp 'presence', avant tout filtrage du roster) : une presence
        sans type ou de type chat / away / dnd / xa = disponible ; unavailable = indisponible."""
        nu, type_ = presence["from"].bare, presence["type"]
        if nu == self.jid.bare or type_ not in ("available", "chat", "away", "dnd", "xa", "unavailable"):
            return
        disponible = type_ != "unavailable"
        if self.avec_presence and self.disponibles.get(nu) != disponible:
            self.processus.log(f"presence XMPP : {nu} {'disponible' if disponible else 'indisponible'} ({type_})")
        self.disponibles[nu] = disponible

    async def _async_connect(self):
        self.client.ssl_context.load_verify_locations(cafile=str(self.ca))
        await super()._async_connect()

    async def setup(self):
        boucle = asyncio.get_running_loop()
        recepteur = Reception()
        self.add_behaviour(recepteur, template_reception())

        async def envoyer(messages):
            for to, corps, performative, protocole, thread in messages:
                m = Message(to=to, body=corps, thread=thread)
                m.set_metadata("performative", performative)
                m.set_metadata("protocol", protocole)
                m.set_metadata("ontology", ONTOLOGIE)
                await recepteur.send(m)

        self.canal.envoyer = lambda messages: asyncio.run_coroutine_threadsafe(envoyer(messages), boucle).result(120)
        self.presence.approve_all = True

        def presence_apres_abonnement(pair):
            # presence renvoyee apres approbation (diffusion + presence dirigee vers l'abonne) : l'abonne connait
            # aussitot la disponibilite, meme si le serveur ne relaie pas la presence courante
            self.presence.set_available()
            self.client.send_presence(pto=pair)
        self.presence.on_subscribe = presence_apres_abonnement
        self.client.add_event_handler("presence", self._presence_recue)
        self.presence.set_available()
        if not self.avec_presence:
            self.client.send_presence(pto=self.canal.jids[AGREGATEUR])
            self.add_behaviour(PresenceDirigee(period=15))
        if self.avec_presence:
            for nom in NOMS:
                self.presence.subscribe(self.canal.jids[nom])
            self.processus.avant_ouverture = self.attendre_presence
        fsm = Cycle()
        for k, nom_etat in enumerate(self.etats):
            suivant = self.etats[(k + 1) % len(self.etats)]
            fsm.add_state(nom_etat, Etape(nom_etat, suivant, premier=(k == 0)), initial=(k == 0))
        for k, nom_etat in enumerate(self.etats):
            fsm.add_transition(nom_etat, self.etats[(k + 1) % len(self.etats)])
        self.add_behaviour(fsm)

    def presents(self):
        resultat = []
        for nom in NOMS:
            jid = self.canal.jids[nom]
            try:
                roster = self.presence.get_contact(jid).is_available()
            except Exception:              # pas encore dans le roster SPADE
                roster = False
            if roster or self.disponibles.get(jid, False):
                resultat.append(nom)
        return resultat

    def attendre_presence(self, r):
        """Appele avant chaque ouverture de round (thread de l'etape) : presence XMPP des agents, attente bornee."""
        attendus = set(NOMS)               # les agents exclus suivent aussi chaque round (registre complet)
        t0 = time.monotonic()
        limite = t0 + float(os.environ.get("PRESENCE_S", "300"))
        while set(self.presents()) < attendus and time.monotonic() < limite:
            time.sleep(0.5)
        if r == 1:
            time.sleep(2.0)                # delai de grace : comportements de reception installes apres la presence
        presents = self.presents()
        absents = sorted(attendus - set(presents), key=NOMS.index)
        if absents:
            self.processus.log(f"R{r:02d} presence XMPP : absents {absents} apres {time.monotonic() - t0:.0f} s")
            if os.environ.get("PRESENCE_OBLIGATOIRE", "0") == "1":     # run de fumee : echec immediat
                raise RuntimeError(f"R{r} : presence XMPP non detectee pour {absents} (PRESENCE_OBLIGATOIRE=1)")
        return {"presents": presents, "absents": absents, "attente_s": round(time.monotonic() - t0, 3)}


def fabrique_canal(domaine, sortie):
    def fabrique(processus):
        def journal_acl(ligne):
            with open(sortie / "acl.jsonl", "a", encoding="utf-8") as h:
                h.write(json.dumps(ligne) + "\n")
        return CanalXMPP(processus.ctx.client, processus.ctx.run_id, processus.signataire, processus.nom,
                         processus.ctx.adresses, jids(domaine), processus._rejet, journal_acl)
    return fabrique


async def demarrer(role):
    from pathlib import Path
    domaine = os.environ.get("XMPP_DOMAINE", "prosody")
    sortie = Path(os.environ.get("SORTIE", "/output"))
    sortie.mkdir(parents=True, exist_ok=True)
    ctx = contexte_depuis_env(fabrique_canal(domaine, sortie))
    if role == "aggregateur":
        processus, etats = Aggregateur(ctx), ETATS_AGREGATEUR
    else:
        processus, etats = Agent(NOM_PAR_SERVICE[os.environ["AGENT"]], ctx), ETATS_AGENT
    for tentative in range(1, 7):                    # serveur XMPP pas encore pret : nouvelles tentatives bornees
        agent = AgentSMA(jids(domaine)[processus.nom], os.environ["XMPP_PASSWORD"],
                         int(os.environ.get("XMPP_PORT", "5222")), os.environ["XMPP_CA"], processus, etats,
                         avec_presence=(role == "aggregateur"))
        try:
            await agent.start(auto_register=os.environ.get("XMPP_INSCRIPTION", "0") == "1")
            break
        except Exception as e:
            processus.log(f"connexion XMPP impossible (tentative {tentative}/6) : {type(e).__name__} {e}")
            if tentative == 6:
                raise
            await asyncio.sleep(5 * tentative)
    processus.log(f"agent SPADE {agent.jid} connecte (TLS verifie), FSM {' -> '.join(etats)}")
    import torch
    processus.log(f"torch {torch.__version__} | threads {torch.get_num_threads()} (interop "
                  f"{torch.get_num_interop_threads()}) | MKL {torch.backends.mkl.is_available()} | "
                  f"oneDNN {torch.backends.mkldnn.is_available()} | {sys.platform}")
    if os.environ.get("JOURNAL_PARALLELE") == "1":          # mode de demonstration
        from .protocole import description_parallele
        processus.log(description_parallele())
    while agent.is_alive():
        await asyncio.sleep(1)
    return agent.erreur


def main():
    logging.basicConfig(level=logging.WARNING)
    role = os.environ.get("ROLE", "agent")
    os.environ["ROLE_NOM"] = AGREGATEUR if role == "aggregateur" else NOM_PAR_SERVICE[os.environ["AGENT"]]
    resultat = {}

    async def principal():
        resultat["erreur"] = await demarrer(role)

    spade.run(principal())
    sys.exit(1 if resultat.get("erreur") else 0)


if __name__ == "__main__":
    main()
