"""Acces a FLTrustRegistry sur la chaine Besu v2 : transactions signees localement et mesurees, lectures non comptees.

Chaque transaction est journalisee (type, round, emetteur, gas utilise, temps d'inclusion envoi -> recu, octets de
calldata, bloc, hash). Les lectures (call, receipts, logs) ne sont pas des transactions et ne sont pas comptees.
"""
import json
import time
from pathlib import Path


class ChaineNulle:
    """Chaine desactivee (tests hors Docker) : aucune transaction, phases toujours atteintes."""
    actif = False
    duree_s = 0.0

    def __init__(self):
        self.transactions = []

    def __getattr__(self, nom):
        return lambda *a, **k: None


class ChaineBesu:
    actif = True

    def __init__(self, rpc_url, chemin_contrat, cle_privee, emetteur, journal_tx, delai_s=1800, w3=None, prix_gaz=0):
        """w3 et prix_gaz : injection pour le test d'integration sur EVM local (Besu : gasPrice 0, sans base fee)."""
        from eth_account import Account
        from web3 import Web3
        from web3.middleware import ExtraDataToPOAMiddleware

        if w3 is None:
            w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 60}))
            w3.middleware_onion.inject(ExtraDataToPOAMiddleware, layer=0)
        self.w3, self.prix_gaz = w3, prix_gaz
        deploiement = json.loads(Path(chemin_contrat).read_text(encoding="utf-8"))
        self.contrat = self.w3.eth.contract(address=deploiement["contract_address"], abi=deploiement["abi"])
        self.compte = Account.from_key(cle_privee)
        self.emetteur, self.journal_tx, self.delai_s = emetteur, Path(journal_tx), delai_s
        self.chain_id = self.w3.eth.chain_id
        self.nonce = self.w3.eth.get_transaction_count(self.compte.address, "pending")
        self.transactions = []
        self.duree_s = 0.0          # temps passe dans les transactions et les attentes on-chain

    # ------------------------------------------------------------------ transactions
    def _transaction(self, type_, round_, fonction):
        tx = fonction.build_transaction({"from": self.compte.address, "nonce": self.nonce, "gas": 3_000_000,
                                         "gasPrice": self.prix_gaz, "chainId": self.chain_id})
        signee = self.compte.sign_transaction(tx)
        t0 = time.time()
        tx_hash = self.w3.eth.send_raw_transaction(signee.raw_transaction)
        self.nonce += 1
        recu = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=self.delai_s, poll_latency=0.1)
        t1 = time.time()
        self.duree_s += t1 - t0
        ligne = {"type": type_, "round": int(round_), "emetteur": self.emetteur, "tx_hash": self.w3.to_hex(tx_hash),
                 "bloc": recu.blockNumber, "gas_utilise": recu.gasUsed, "statut": recu.status,
                 "octets_calldata": len(bytes.fromhex(tx["data"][2:])), "t_envoi": t0, "t_recu": t1,
                 "inclusion_s": t1 - t0}
        self.transactions.append(ligne)
        with open(self.journal_tx, "a", encoding="utf-8") as h:
            h.write(json.dumps(ligne) + "\n")
        if recu.status != 1:
            raise RuntimeError(f"{self.emetteur} : transaction {type_} R{round_} annulee (revert)")
        return recu

    def ouvrir_round(self, r):
        return self._transaction("openRound", r, self.contrat.functions.openRound(r))

    def soumettre_hash(self, r, hash_hex):
        return self._transaction("submitModelHash", r, self.contrat.functions.submitModelHash(r, bytes.fromhex(hash_hex)))

    def ouvrir_vote(self, r):
        return self._transaction("startVotingPhase", r, self.contrat.functions.startVotingPhase(r))

    def voter(self, r, adresse_candidat, code):
        return self._transaction("submitVote", r, self.contrat.functions.submitVote(r, adresse_candidat, code))

    def voter_groupe(self, r, votes):
        """Mode de demonstration (VOTES_GROUPES=1) : memes transactions que voter() appele pour chaque vote, dans le meme
        ordre de nonce, envoyees sans attendre chaque recu, puis attente de tous les recus dans cet ordre. votes = [(adresse
        du candidat, code)]. Le journal des transactions garde le meme format."""
        envois, debut = [], time.time()
        for adresse, code in votes:
            tx = self.contrat.functions.submitVote(r, adresse, code).build_transaction(
                {"from": self.compte.address, "nonce": self.nonce, "gas": 3_000_000, "gasPrice": self.prix_gaz,
                 "chainId": self.chain_id})
            signee = self.compte.sign_transaction(tx)
            t0 = time.time()
            envois.append((tx, self.w3.eth.send_raw_transaction(signee.raw_transaction), t0))
            self.nonce += 1
        for tx, tx_hash, t0 in envois:
            recu = self.w3.eth.wait_for_transaction_receipt(tx_hash, timeout=self.delai_s, poll_latency=0.1)
            t1 = time.time()
            ligne = {"type": "submitVote", "round": int(r), "emetteur": self.emetteur, "tx_hash": self.w3.to_hex(tx_hash),
                     "bloc": recu.blockNumber, "gas_utilise": recu.gasUsed, "statut": recu.status,
                     "octets_calldata": len(bytes.fromhex(tx["data"][2:])), "t_envoi": t0, "t_recu": t1,
                     "inclusion_s": t1 - t0}
            self.transactions.append(ligne)
            with open(self.journal_tx, "a", encoding="utf-8") as h:
                h.write(json.dumps(ligne) + "\n")
            if recu.status != 1:
                raise RuntimeError(f"{self.emetteur} : transaction submitVote R{r} annulee (revert)")
        self.duree_s += time.time() - debut

    def finaliser_vote(self, r):
        return self._transaction("finalizeVoting", r, self.contrat.functions.finalizeVoting(r))

    def enregistrer_global(self, r, hash_hex, racine_hex):
        return self._transaction("registerGlobalModelHash", r, self.contrat.functions.registerGlobalModelHash(
            r, bytes.fromhex(hash_hex), bytes.fromhex(racine_hex)))

    def finaliser_round(self, r):
        return self._transaction("finalizeRound", r, self.contrat.functions.finalizeRound(r))

    # ------------------------------------------------------------------ lectures (non comptees)
    def phase(self, r):
        return self.contrat.functions.getRoundPhase(r).call()

    def attendre(self, predicat, description, attente_s=0.5):
        t0 = time.monotonic()
        limite = t0 + self.delai_s
        try:
            while not predicat():
                if time.monotonic() > limite:
                    raise TimeoutError(f"{self.emetteur} : attente on-chain depassee ({description})")
                time.sleep(attente_s)
        finally:
            self.duree_s += time.monotonic() - t0

    def attendre_phase(self, r, phase):
        self.attendre(lambda: self.phase(r) >= phase, f"phase {phase} du round {r}")

    def tous_hashes_soumis(self, r, adresses):
        return all(self.contrat.functions.hasSubmittedHash(r, a).call() for a in adresses)

    def nb_votes(self, r):
        return self.contrat.functions.roundVoteCount(r).call(), self.contrat.functions.roundExpectedVoteCount(r).call()

    def decision(self, r, adresse):
        return self.contrat.functions.getRoundDecision(r, adresse).call()

    def confiance(self, adresse):
        return self.contrat.functions.getTrust(adresse).call()

    def exclu(self, adresse):
        return self.contrat.functions.isExcluded(adresse).call()


PHASES = {"HASH_SUBMISSION": 1, "VOTING": 2, "VOTING_FINALIZED": 3, "GLOBAL_MODEL_REGISTERED": 4, "FINALIZED": 5}
