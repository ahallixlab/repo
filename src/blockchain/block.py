"""Bloc : en-tête (index, timestamp, previous_hash, merkle_root, metadata) haché en SHA-256 ; transactions ; signature du proposeur ;
certificat de commit (votes Ed25519 des validateurs) HORS du hash (ajouté après le vote, il signe le hash)."""
from __future__ import annotations

from dataclasses import dataclass, field

from .hashing import hash_obj
from .merkle_tree import merkle_root
from .transaction import Transaction

BLOCK_VERSION = 1


@dataclass
class Block:
    index: int
    timestamp: float
    previous_hash: str
    merkle_root: str
    metadata: dict
    transactions: list[Transaction]
    hash: str = ""
    proposer: str = ""
    signature: str = ""
    commit_votes: list[dict] = field(default_factory=list)   # [{validator, signature}]

    def header(self) -> dict:
        return {"index": self.index, "timestamp": self.timestamp, "previous_hash": self.previous_hash, "merkle_root": self.merkle_root,
                "metadata": self.metadata, "version": BLOCK_VERSION}

    def compute_hash(self) -> str:
        return hash_obj(self.header())

    @classmethod
    def build(cls, index, timestamp, previous_hash, txs: list[Transaction], metadata: dict, proposer: str = "") -> "Block":
        md = {**metadata, "tx_count": len(txs), "proposer": proposer}
        b = cls(index, timestamp, previous_hash, merkle_root([t.tx_hash for t in txs]), md, txs, proposer=proposer)
        b.hash = b.compute_hash(); return b

    def to_dict(self) -> dict:
        return {**self.header(), "hash": self.hash, "proposer": self.proposer, "signature": self.signature,
                "commit_votes": self.commit_votes, "transactions": [t.to_dict() for t in self.transactions]}

    @classmethod
    def from_dict(cls, d: dict) -> "Block":
        return cls(d["index"], d["timestamp"], d["previous_hash"], d["merkle_root"], d["metadata"], [Transaction.from_dict(t) for t in d["transactions"]],
                   d["hash"], d.get("proposer", ""), d.get("signature", ""), d.get("commit_votes", []))
