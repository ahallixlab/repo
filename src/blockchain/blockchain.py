"""Blockchain permissionnée (mono-nœud ou répliquée par des Node). Pas de minage/PoW : l'autorité (PoA) propose, le quorum de validateurs signe."""
from __future__ import annotations

import time

from .block import Block
from .hashing import ZERO_HASH
from .merkle_tree import merkle_proof
from .signatures import KeyManager
from .transaction import TX_TYPES, Transaction
from .validation import VerificationReport, verify_block, verify_chain

# Politique : quels signataires techniques peuvent signer quel type de transaction (vérifiée à l'ajout ET lors de verify()).
DEFAULT_POLICY = {
    "PREDICTION": {"prediction_agent", "migration"}, "STRATEGY_DECISION": {"strategy_agent", "migration"},
    "RISK_EVALUATION": {"risk_agent", "migration"}, "HUMAN_REVIEW": {"human_reviewer", "coordinator", "migration"},
    "ORDER_SUBMITTED": {"execution_agent", "migration"}, "ORDER_EXECUTED": {"execution_agent", "migration"},
    "PORTFOLIO_UPDATE": {"portfolio", "migration"}, "CYCLE_ERROR": {"coordinator", "migration"},
    "EXPERIMENT_STARTED": {"coordinator", "backtest_engine", "migration"}, "EXPERIMENT_FINISHED": {"coordinator", "backtest_engine", "migration"},
    "REPORT_HASH": {"backtest_engine"}, "LEGACY_MIGRATION": {"migration"},
    # --- ajouts audit 2026-11-27 (n'affectent aucune transaction historique) ---
    "KEY_ROTATION": {"coordinator"}, "DAILY_RUN": {"coordinator"}}


class ChainError(Exception):
    pass


class Blockchain:
    def __init__(self, network_id: str, authorities: list[str], registry: dict[str, str], validators: list[str] | None = None, quorum: int = 0,
                 km: KeyManager | None = None, policy: dict | None = None, genesis_meta: dict | None = None, max_tx_per_block: int = 500):
        self.network_id, self.authorities, self.registry = network_id, list(authorities), dict(registry)
        self.validators, self.quorum = list(validators or []), quorum
        self.km, self.policy, self.max_tx = km or KeyManager(), policy if policy is not None else DEFAULT_POLICY, max_tx_per_block
        self.genesis_meta = {"network_id": network_id, "authorities": list(authorities), "genesis": True, **(genesis_meta or {})}
        self.blocks: list[Block] = [Block.build(0, 0.0, ZERO_HASH, [], self.genesis_meta, "")]   # genesis déterministe (identique sur tous les nœuds)
        self.mempool: list[Transaction] = []; self._nonce = 0
        self.timings: dict[str, list[float]] = {"block_create": [], "verify": []}

    # ------------------------------------------------------------ état
    @property
    def height(self) -> int: return len(self.blocks)          # nombre de blocs (prochain index)
    @property
    def head(self) -> Block: return self.blocks[-1]
    @property
    def n_transactions(self) -> int: return sum(len(b.transactions) for b in self.blocks)

    # ------------------------------------------------------------ transactions
    def add_transaction(self, tx_type: str, cycle_id: str, event_date: str, payload: dict, signer_id: str) -> Transaction:
        if tx_type not in TX_TYPES: raise ChainError(f"Type de transaction inconnu : {tx_type}")
        if signer_id not in self.registry: raise ChainError(f"Signataire inconnu : {signer_id}")
        if self.policy and tx_type in self.policy and signer_id not in self.policy[tx_type]:
            raise ChainError(f"{signer_id} n'est pas autorisé à signer {tx_type}")
        self._nonce += 1
        tx = Transaction(tx_type, str(cycle_id), str(event_date), payload, signer_id, time.time(), self._nonce)
        tx.signature = self.km.sign(signer_id, tx.tx_hash)
        return self.submit(tx)

    def submit(self, tx: Transaction) -> Transaction:
        """Ajoute une transaction DÉJÀ signée au mempool après contrôle de signature et de politique."""
        if not tx.verify_signature(self.registry): raise ChainError("Signature de transaction invalide.")
        if self.policy and tx.tx_type in self.policy and tx.signer_id not in self.policy[tx.tx_type]: raise ChainError("Signataire non autorisé pour ce type.")
        if any(t.tx_hash == tx.tx_hash for t in self.mempool): return tx
        self.mempool.append(tx); return tx

    # ------------------------------------------------------------ blocs
    def build_block(self, proposer: str, round_no: int = 0, extra_meta: dict | None = None, limit: int | None = None) -> Block | None:
        """Construit et signe (proposeur) un bloc à partir du mempool, SANS l'ajouter à la chaîne."""
        if not self.mempool: return None
        t0 = time.perf_counter(); txs = self.mempool[: limit or self.max_tx]
        b = Block.build(self.head.index + 1, time.time(), self.head.hash, txs, {"round": round_no, "network_id": self.network_id, **(extra_meta or {})}, proposer)
        b.signature = self.km.sign(proposer, b.hash); self.timings["block_create"].append(time.perf_counter() - t0); return b

    def append_block(self, b: Block, check_votes: bool = True) -> Block:
        rep = verify_block(b, self.head, self.registry, self.validators, self.quorum, self.authorities, check_votes=check_votes, policy=self.policy)
        if not rep.ok: raise ChainError(f"Bloc rejeté : {sorted(rep.codes())} {rep.issues[:2]}")
        self.blocks.append(b); done = {t.tx_hash for t in b.transactions}; self.mempool = [t for t in self.mempool if t.tx_hash not in done]; return b

    def create_block(self, proposer: str, extra_meta: dict | None = None, limit: int | None = None) -> Block | None:
        """Mode local (quorum 0, mono-autorité) : construit + ajoute. Sur une chaîne à quorum, utiliser un réseau de Node."""
        if self.quorum: raise ChainError("Chaîne à quorum : le bloc doit être voté par les validateurs (voir node.py).")
        if proposer not in self.authorities: raise ChainError(f"{proposer} n'est pas une autorité.")
        b = self.build_block(proposer, 0, extra_meta, limit); return self.append_block(b) if b else None

    def flush(self, proposer: str, extra_meta: dict | None = None) -> list[Block]:
        out = []
        while self.mempool: out.append(self.create_block(proposer, extra_meta))
        return out

    # ------------------------------------------------------------ vérification / recherche
    def verify(self) -> VerificationReport:
        t0 = time.perf_counter(); r = verify_chain(self.blocks, self.registry, self.validators, self.quorum, self.authorities, self.policy)   # C3 : autorité du proposeur désormais contrôlée
        self.timings["verify"].append(time.perf_counter() - t0); return r

    def verify_block_at(self, index: int) -> VerificationReport:
        return verify_block(self.blocks[index], self.blocks[index - 1] if index else None, self.registry, self.validators, self.quorum, self.authorities, policy=self.policy)

    def blocks_snapshot(self) -> tuple:
        """C8 : copie PROFONDE en lecture seule (tuple de Block reconstruits) ; la modifier n'affecte pas la chaîne. Python ne peut pas
        empêcher la mutation de `self.blocks` : la vraie protection reste verify() + ancres externes (voir integrity.py)."""
        import copy; return tuple(Block.from_dict(copy.deepcopy(b.to_dict())) for b in self.blocks)

    def transactions(self):
        for b in self.blocks:
            for k, t in enumerate(b.transactions): yield b, k, t

    def search(self, tx_type: str | None = None, cycle_id: str | None = None, signer_id: str | None = None, date_from: str | None = None,
               date_to: str | None = None, experiment_id: str | None = None, where: dict | None = None) -> list[dict]:
        out = []
        for b, k, t in self.transactions():
            if tx_type and t.tx_type != tx_type: continue
            if cycle_id is not None and t.cycle_id != str(cycle_id): continue
            if signer_id and t.signer_id != signer_id: continue
            if date_from and t.event_date < date_from: continue
            if date_to and t.event_date > date_to: continue
            if experiment_id and t.payload.get("experiment_id") != experiment_id: continue
            if where and any(t.payload.get(a) != v for a, v in where.items()): continue
            out.append({"block": b.index, "position": k, "tx": t})
        return out

    def find_tx(self, tx_hash: str):
        for b, k, t in self.transactions():
            if t.tx_hash == tx_hash: return b, k, t
        return None

    def inclusion_proof(self, tx_hash: str) -> dict:
        f = self.find_tx(tx_hash)
        if f is None: raise ChainError("Transaction introuvable.")
        b, k, t = f
        return {"tx": t.to_dict(), "block_index": b.index, "block_hash": b.hash, "block_header": b.header(), "proposer": b.proposer, "block_signature": b.signature,
                "merkle_root": b.merkle_root, "merkle_proof": merkle_proof([x.tx_hash for x in b.transactions], k), "position": k}

    # ------------------------------------------------------------ sérialisation
    def to_dict(self) -> dict:
        return {"format": "deeptradesim-chain/1", "network_id": self.network_id, "authorities": self.authorities, "validators": self.validators, "quorum": self.quorum,
                "registry": self.registry, "genesis_meta": self.genesis_meta, "max_tx_per_block": self.max_tx, "blocks": [b.to_dict() for b in self.blocks],
                "pending": [t.to_dict() for t in self.mempool]}

    @classmethod
    def from_dict(cls, d: dict, km: KeyManager | None = None, policy: dict | None = None) -> "Blockchain":
        c = cls.__new__(cls)
        c.network_id, c.authorities, c.registry, c.validators, c.quorum = d["network_id"], d["authorities"], d["registry"], d["validators"], d["quorum"]
        c.km, c.policy, c.max_tx, c.genesis_meta = km or KeyManager(), policy if policy is not None else DEFAULT_POLICY, d.get("max_tx_per_block", 500), d["genesis_meta"]
        c.blocks = [Block.from_dict(b) for b in d["blocks"]]; c.mempool = [Transaction.from_dict(t) for t in d.get("pending", [])]
        c._nonce = max([t.nonce for _, _, t in c.transactions()] + [t.nonce for t in c.mempool] + [0]); c.timings = {"block_create": [], "verify": []}
        return c
