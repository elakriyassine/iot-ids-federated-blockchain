"""
Arbre de Merkle pour vérification d'intégrité des transactions blockchain.

Permet de prouver qu'une transaction appartient au bloc sans recalculer
l'intégralité du bloc — complexité O(log n) au lieu de O(n).

Référence : Merkle, R. (1987). "A Digital Signature Based on a
Conventional Encryption Function." CRYPTO '87.
"""

import hashlib
from typing import List, Optional


class MerkleNode:
    """Noeud d'un arbre de Merkle."""

    def __init__(self, left=None, right=None, data=None):
        self.left = left
        self.right = right
        if data is not None:
            self.hash = hashlib.sha256(data.encode()).hexdigest()
        else:
            combined = (left.hash if left else "") + (right.hash if right else "")
            self.hash = hashlib.sha256(combined.encode()).hexdigest()


class MerkleTree:
    """
    Arbre de Merkle pour vérification d'intégrité des
    transactions dans un bloc blockchain.

    Permet de prouver qu'une transaction appartient
    au bloc sans recalculer tout le bloc.

    Référence : Merkle, R. (1987). "A Digital Signature
    Based on a Conventional Encryption Function."
    """

    def __init__(self, transactions: List[str]):
        self.transactions = transactions
        self.leaves = [MerkleNode(data=tx) for tx in transactions]
        self.root = self._build_tree(self.leaves)

    def _build_tree(self, nodes: List[MerkleNode]) -> Optional[MerkleNode]:
        if not nodes:
            return MerkleNode(data="empty")
        if len(nodes) == 1:
            return nodes[0]
        # Si nombre impair, dupliquer le dernier
        if len(nodes) % 2 == 1:
            nodes.append(nodes[-1])
        next_level = []
        for i in range(0, len(nodes), 2):
            parent = MerkleNode(left=nodes[i], right=nodes[i + 1])
            next_level.append(parent)
        return self._build_tree(next_level)

    @property
    def root_hash(self) -> str:
        return self.root.hash if self.root else hashlib.sha256(b"empty").hexdigest()

    def get_proof(self, index: int) -> List[dict]:
        """Retourne la preuve de Merkle pour la transaction à l'index donné."""
        if index < 0 or index >= len(self.leaves):
            return []
        proof = []
        nodes = self.leaves[:]
        if len(nodes) % 2 == 1:
            nodes.append(nodes[-1])
        idx = index
        while len(nodes) > 1:
            next_level = []
            for i in range(0, len(nodes), 2):
                if i == idx or i + 1 == idx:
                    if i == idx:
                        proof.append({"hash": nodes[i + 1].hash, "position": "right"})
                    else:
                        proof.append({"hash": nodes[i].hash, "position": "left"})
                    idx = i // 2
                next_level.append(MerkleNode(left=nodes[i], right=nodes[i + 1]))
            nodes = next_level
            if len(nodes) % 2 == 1 and len(nodes) > 1:
                nodes.append(nodes[-1])
        return proof

    @staticmethod
    def verify_proof(transaction: str, proof: List[dict], root_hash: str) -> bool:
        """Vérifie qu'une transaction appartient à l'arbre."""
        current = hashlib.sha256(transaction.encode()).hexdigest()
        for step in proof:
            if step["position"] == "right":
                combined = current + step["hash"]
            else:
                combined = step["hash"] + current
            current = hashlib.sha256(combined.encode()).hexdigest()
        return current == root_hash

    def to_dict(self) -> dict:
        return {
            "root_hash": self.root_hash,
            "n_transactions": len(self.transactions),
            "transactions": self.transactions,
        }
