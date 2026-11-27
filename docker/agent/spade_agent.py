"""Wrapper SPADE (multi-agent) autour de la logique FL existante.

Principes de l'integration (aucune logique FL n'est reecrite ici) :

  * Redis reste le backbone de communication : les `state_dict` PyTorch,
    les votes et les hashes de blocs transitent par Redis comme avant.
  * XMPP / FIPA-ACL transporte uniquement la coordination legere :
    annonce d'update disponible, diffusion des votes, verification de chaine.
  * Toute la logique metier (training, evaluation croisee, vote, trust,
    Smart Contracts, blockchain) est injectee sous forme de callables
    construits dans `agent.py` : SPADE ne gere que le CYCLE DE VIE.

References :
  Wooldridge (2009), "An Introduction to MultiAgent Systems"
  FIPA ACL Message Structure Specification (SC00061G)
"""

import ssl
import aioxmpp

# Disable TLS verification for self-signed certs
_original_default = ssl.create_default_context
def _no_verify_context(*args, **kwargs):
    ctx = _original_default(*args, **kwargs)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx
ssl.create_default_context = _no_verify_context

import asyncio
import json
import logging

from spade.agent import Agent
from spade.behaviour import CyclicBehaviour, OneShotBehaviour
from spade.message import Message
from spade.template import Template

logger = logging.getLogger(__name__)


async def _blocking(fn, *args):
    """Execute une fonction bloquante (torch / Redis) hors de la boucle asyncio.

    Le training local et les attentes Redis durent plusieurs secondes a
    plusieurs minutes : les executer directement dans la coroutine gelerait
    la stack XMPP (heartbeats, stanzas) et provoquerait une deconnexion.
    """
    return await asyncio.to_thread(fn, *args)


class FLTrainBehaviour(CyclicBehaviour):
    """
    Behaviour cyclique : entraine le modele local a chaque round FL.

    Ref: Wooldridge (2009) - Agent Behaviours
    Protocol: FIPA-ACL Inform
    """

    async def on_start(self):
        self.round_n = 0
        logger.info(f"[{self.agent.agent_id}] TrainBehaviour started")

    async def _broadcast(self, protocol, round_n, payload):
        """Diffuse un message FIPA-ACL Inform aux pairs encore actifs.

        Une erreur XMPP ne doit JAMAIS casser le round : Redis reste la
        source de verite du protocole FL.
        """
        for peer in self.agent.all_agents:
            if peer == self.agent.agent_id or peer in self.agent.excluded:
                continue
            msg = Message(to=f"{peer}@{self.agent.xmpp_domain}")
            msg.set_metadata("performative", "inform")
            msg.set_metadata("protocol", protocol)
            msg.set_metadata("round", str(round_n))
            msg.body = json.dumps(payload)
            try:
                await self.send(msg)
            except Exception as exc:  # pragma: no cover - lien XMPP degrade
                logger.warning(
                    f"[{self.agent.agent_id}] Envoi XMPP {protocol} "
                    f"vers {peer} echoue: {exc}"
                )

    async def run(self):
        self.round_n += 1

        if self.round_n > self.agent.n_rounds:
            # Verification finale de la chaine puis cloture (blockchain JSON,
            # agent:completed, evenement AGENT_COMPLETED).
            self.agent.add_behaviour(BlockchainBehaviour())
            await _blocking(self.agent.finalize_fn)
            self.agent.fl_finished = True
            self.kill()
            return

        # Debut de round : emet ROUND_START et recalcule les agents actifs.
        is_active = await _blocking(
            self.agent.begin_round_fn, self.round_n)

        if not is_active:
            # Agent exclu : il reste une REPLIQUE PASSIVE de la blockchain.
            # Il ne s'entraine plus et ne vote plus, mais continue de valider
            # le consensus et de produire son bloc, sinon les pairs restent
            # bloques sur wait_for_block_hashes(ALL_AGENTS).
            logger.info(
                f"[{self.agent.agent_id}] Round {self.round_n} - "
                f"excluded, passive blockchain replica")
            await _blocking(self.agent.wait_updates_fn, self.round_n)
            await _blocking(
                self.agent.consensus_and_blockchain_fn, self.round_n)
            await asyncio.sleep(1)
            return

        logger.info(
            f"[{self.agent.agent_id}] Round {self.round_n} - Training")

        # Appeler la logique de training existante
        state_dict, avg_loss, train_time = await _blocking(
            self.agent.train_local_fn, self.round_n)

        # Evaluer
        my_metrics = await _blocking(self.agent.evaluate_fn, state_dict)
        my_f1 = my_metrics['f1_macro']

        # Publier sur Redis (state_dicts trop lourds pour XMPP)
        await _blocking(
            self.agent.publish_update_fn, self.round_n, state_dict,
            avg_loss, train_time, my_f1)

        # Notifier les autres agents via XMPP
        await self._broadcast('fl-update', self.round_n, {
            'type': 'UPDATE_READY',
            'agent': self.agent.agent_id,
            'round': self.round_n,
            'f1': my_f1,
            'loss': avg_loss,
        })

        # Attendre les updates des pairs via Redis
        all_updates = await _blocking(
            self.agent.wait_updates_fn, self.round_n)

        # Cross-evaluate + Vote + Consensus
        eval_scores = await _blocking(
            self.agent.cross_evaluate_fn, all_updates, self.round_n)
        my_votes = await _blocking(
            self.agent.vote_fn, eval_scores, my_f1, self.round_n)

        # Publier les votes via XMPP
        await self._broadcast('fl-vote', self.round_n, {
            'type': 'VOTE',
            'voter': self.agent.agent_id,
            'round': self.round_n,
            'votes': my_votes,
        })

        # Aussi publier sur Redis pour compatibilite
        await _blocking(
            self.agent.publish_votes_fn, self.round_n, my_votes,
            eval_scores, my_f1)

        # Attendre votes + consensus + trust + blockchain
        await _blocking(
            self.agent.consensus_and_blockchain_fn, self.round_n)

        await asyncio.sleep(1)


class PeerMessageBehaviour(CyclicBehaviour):
    """
    Behaviour reactif : consomme les messages FIPA-ACL des pairs.

    Materialise la REACTIVITE et la CAPACITE SOCIALE de l'agent
    (Wooldridge 2009). Les messages sont purement informationnels :
    la synchronisation reelle du round reste portee par Redis.
    """

    async def run(self):
        msg = await self.receive(timeout=10)
        if not msg:
            return
        protocol = msg.get_metadata("protocol")
        try:
            payload = json.loads(msg.body)
        except (TypeError, ValueError):
            payload = {"raw": msg.body}
        logger.info(
            f"[{self.agent.agent_id}] FIPA-ACL {protocol} "
            f"<- {msg.sender}: {payload.get('type', 'MESSAGE')} "
            f"(round {msg.get_metadata('round')})")


class BlockchainBehaviour(OneShotBehaviour):
    """
    Behaviour one-shot : verifie l'integrite de la
    blockchain a la fin de tous les rounds.
    """

    async def run(self):
        logger.info(f"[{self.agent.agent_id}] "
                    f"Final blockchain verification")
        is_valid, _ = self.agent.blockchain.verify_integrity()
        msg = Message(
            to=f"aggregator@{self.agent.xmpp_domain}")
        msg.set_metadata("performative", "inform")
        msg.set_metadata("protocol", "blockchain-verify")
        msg.body = json.dumps({
            'type': 'CHAIN_VERIFIED',
            'agent': self.agent.agent_id,
            'valid': is_valid,
            'length': len(self.agent.blockchain.chain)
        })
        try:
            await self.send(msg)
        except Exception:
            pass


class IoTAgent(Agent):
    """
    Agent IoT SPADE pour le Federated Learning.

    Implemente les 5 criteres de Wooldridge (2009) :
    1. Autonomie : decide seul son vote
    2. Reactivite : reagit aux updates via XMPP
    3. Pro-activite : evalue activement ses pairs
    4. Capacite sociale : communique par FIPA-ACL
    5. Memoire : trust score persistant + blockchain
    """

    def __init__(self, jid, password, agent_id=None,
                 xmpp_domain=None, all_agents=None, n_rounds=None,
                 train_local_fn=None, evaluate_fn=None,
                 publish_update_fn=None, wait_updates_fn=None,
                 cross_evaluate_fn=None, vote_fn=None,
                 publish_votes_fn=None,
                 consensus_and_blockchain_fn=None,
                 blockchain=None, excluded=None,
                 begin_round_fn=None, finalize_fn=None,
                 verify_security=False, **kwargs):
        if isinstance(agent_id, bool):
            verify_security = agent_id
            agent_id = kwargs.pop('agent_id', None)
        super().__init__(jid, password, verify_security=verify_security)
        self.agent_id = agent_id
        self.xmpp_domain = xmpp_domain
        self.all_agents = all_agents
        self.n_rounds = n_rounds
        self.train_local_fn = train_local_fn
        self.evaluate_fn = evaluate_fn
        self.publish_update_fn = publish_update_fn
        self.wait_updates_fn = wait_updates_fn
        self.cross_evaluate_fn = cross_evaluate_fn
        self.vote_fn = vote_fn
        self.publish_votes_fn = publish_votes_fn
        self.consensus_and_blockchain_fn = \
            consensus_and_blockchain_fn
        self.blockchain = blockchain
        self.excluded = excluded
        # Bornes du cycle de vie : ROUND_START / AGENT_SKIP_EXCLUDED en debut
        # de round, blockchain JSON + agent:completed + AGENT_COMPLETED en fin.
        self.begin_round_fn = begin_round_fn
        self.finalize_fn = finalize_fn
        self.train_behaviour = None
        self.fl_finished = False

    async def setup(self):
        logger.info(f"IoTAgent {self.agent_id} started "
                    f"(SPADE + FIPA-ACL)")
        # Ajouter les behaviours
        train = FLTrainBehaviour()
        self.train_behaviour = train
        self.add_behaviour(train)

        # Ecoute des messages de coordination des pairs (fl-update / fl-vote)
        try:
            fl_template = (
                Template(metadata={"protocol": "fl-update"})
                | Template(metadata={"protocol": "fl-vote"})
            )
            self.add_behaviour(PeerMessageBehaviour(), fl_template)
        except Exception as exc:  # pragma: no cover - API Template variable
            logger.warning(
                f"[{self.agent_id}] Template FIPA-ACL indisponible ({exc}) - "
                f"ecoute generique")
            self.add_behaviour(PeerMessageBehaviour())
