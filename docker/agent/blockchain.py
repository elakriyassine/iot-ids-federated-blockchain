"""Blockchain applicative locale, chaînée par SHA-256 avec Merkle Tree."""

import hashlib
import json
import time

from merkle import MerkleTree


class Block:
    def __init__(
        self,
        index,
        previous_hash,
        round_id,
        evaluation_matrix,
        votes,
        consensus,
        trust_scores,
        accepted_agents,
        rejected_agents,
        excluded_agents,
        model_global_hash,
        timestamp=None,
        contract_logs=None,
    ):
        self.index = int(index)
        self.timestamp = time.time() if timestamp is None else timestamp
        self.previous_hash = previous_hash
        self.round_id = int(round_id)
        self.evaluation_matrix = evaluation_matrix
        self.votes = votes
        self.consensus = consensus
        self.trust_scores = trust_scores
        self.accepted_agents = sorted(accepted_agents)
        self.rejected_agents = sorted(rejected_agents)
        self.excluded_agents = sorted(excluded_agents)
        self.model_global_hash = model_global_hash
        self.contract_logs = contract_logs or []

        # Construire les transactions pour le Merkle Tree
        transactions = []
        for voter in sorted(votes or {}):
            vote_dict = votes[voter]
            transactions.append(
                json.dumps(
                    {"type": "VOTE", "voter": voter, "votes": vote_dict},
                    sort_keys=True,
                )
            )
        transactions.append(
            json.dumps(
                {"type": "CONSENSUS", "result": consensus},
                sort_keys=True,
            )
        )
        transactions.append(
            json.dumps(
                {"type": "TRUST_UPDATE", "scores": trust_scores},
                sort_keys=True,
                default=str,
            )
        )
        for log_entry in self.contract_logs:
            transactions.append(
                json.dumps(
                    {"type": "CONTRACT_LOG", "log": log_entry},
                    sort_keys=True,
                    default=str,
                )
            )

        self.transactions = transactions
        if transactions:
            self.merkle_tree = MerkleTree(transactions)
            self.merkle_root = self.merkle_tree.root_hash
        else:
            self.merkle_tree = None
            self.merkle_root = hashlib.sha256(b"empty").hexdigest()

        self.hash = self.compute_hash()

    def to_dict_without_hash(self):
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "previous_hash": self.previous_hash,
            "round_id": self.round_id,
            "evaluation_matrix": self.evaluation_matrix,
            "votes": self.votes,
            "consensus": self.consensus,
            "trust_scores": self.trust_scores,
            "accepted_agents": sorted(self.accepted_agents),
            "rejected_agents": sorted(self.rejected_agents),
            "excluded_agents": sorted(self.excluded_agents),
            "model_global_hash": self.model_global_hash,
            "merkle_root": self.merkle_root,
            "contract_logs": self.contract_logs,
        }

    def compute_hash(self):
        canonical = json.dumps(
            self.to_dict_without_hash(), sort_keys=True, default=str
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def to_dict(self):
        data = self.to_dict_without_hash()
        data["hash"] = self.hash
        data["n_transactions"] = len(self.transactions)
        return data


class Blockchain:
    def __init__(self):
        genesis = Block(
            index=0,
            previous_hash="0" * 64,
            round_id=-1,
            evaluation_matrix={},
            votes={},
            consensus={},
            trust_scores={},
            accepted_agents=[],
            rejected_agents=[],
            excluded_agents=[],
            model_global_hash="0" * 64,
            timestamp=1735689600.0,
        )
        self.chain = [genesis]

    def get_last_hash(self):
        return self.chain[-1].hash

    def add_block(self, block):
        if block.previous_hash != self.get_last_hash():
            raise ValueError("Le previous_hash ne correspond pas au dernier bloc")
        if block.hash != block.compute_hash():
            raise ValueError("Le hash du bloc est invalide")
        self.chain.append(block)

    def verify_integrity(self):
        for index, block in enumerate(self.chain):
            if block.hash != block.compute_hash():
                return False, index
            if index > 0 and block.previous_hash != self.chain[index - 1].hash:
                return False, index
        return True, None

    def to_json(self, path):
        data = {
            "chain": [block.to_dict() for block in self.chain],
            "length": len(self.chain),
            "last_hash": self.get_last_hash(),
        }
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True, default=str)
