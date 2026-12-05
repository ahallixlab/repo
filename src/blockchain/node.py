"""Nœuds permissionnés : PoA (autorités à tour de rôle) + quorum de signatures Ed25519 des validateurs (esprit PBFT simplifié, SANS view-change complet).

Garanties (honnêtes) :
  * n=3, quorum=2 : tolère 1 nœud EN PANNE (crash fault) ; NE garantit PAS la tolérance byzantine (BFT exige n ≥ 3f+1, quorum 2f+1 : n=4, f=1, quorum=3).
  * un validateur ne vote qu'UNE fois par index (anti-équivocation) ; deux blocs concurrents ne peuvent pas atteindre chacun le quorum.
  * Un nœud n'accepte jamais de réécrire un préfixe finalisé : une divergence est DÉTECTÉE et signalée, pas « corrigée ».
`Network` = SIMULATION multi-nœuds dans un seul processus (clés/chaînes séparées par nœud). Le transport multi-processus est dans http_node.py."""
from __future__ import annotations

import time
import copy
from dataclasses import dataclass, field

from .block import Block
from .blockchain import Blockchain, ChainError
from .signatures import KeyManager
from .transaction import Transaction
from .validation import verify_block


class NodeOffline(Exception):
    pass


@dataclass
class Node:
    node_id: str
    chain: Blockchain
    online: bool = True
    voted: dict = field(default_factory=dict)       # index -> (tour, hash) voté (anti-équivocation)
    log: list = field(default_factory=list)

    @property
    def km(self) -> KeyManager: return self.chain.km

    def expected_proposer(self, index: int, round_no: int = 0) -> str:
        a = self.chain.authorities; return a[(index + round_no) % len(a)]

    # ---- réception
    def receive_tx(self, tx: Transaction) -> None:
        if not self.online: raise NodeOffline(self.node_id)
        self.chain.submit(tx)

    def vote(self, b: Block) -> dict:
        """Valide la proposition (liaison, hash, Merkle, signatures, tour de rôle PoA, non-double-vote) puis signe le hash du bloc."""
        if not self.online: raise NodeOffline(self.node_id)
        if b.index != self.chain.head.index + 1: raise ChainError(f"index {b.index} ≠ attendu {self.chain.head.index + 1} (synchronisation requise)")
        if b.proposer != self.expected_proposer(b.index, int(b.metadata.get("round", 0))): raise ChainError(f"proposeur {b.proposer} hors tour PoA")
        rep = verify_block(b, self.chain.head, self.chain.registry, None, 0, self.chain.authorities, check_votes=False, policy=self.chain.policy)
        if not rep.ok: self.log.append(("REJECT", b.index, sorted(rep.codes()))); raise ChainError(f"proposition invalide : {sorted(rep.codes())}")
        rnd = int(b.metadata.get("round", 0)); prev = self.voted.get(b.index)
        # Équivocation = deux hash différents pour le MÊME (index, tour). Un tour strictement supérieur (changement de proposeur après
        # échec de quorum) est autorisé ; un tour inférieur est refusé. Limite : pas de verrouillage de type Tendermint (voir README).
        if prev is not None and ((prev[0] == rnd and prev[1] != b.hash) or prev[0] > rnd): raise ChainError("double vote refusé (équivocation)")
        self.voted[b.index] = (rnd, b.hash); self.log.append(("VOTE", b.index, b.hash[:10]))
        return {"validator": self.node_id, "signature": self.km.sign(self.node_id, b.hash)}

    def commit(self, b: Block) -> str:
        """Ajoute un bloc finalisé (quorum vérifié). Retourne OK | NEEDS_SYNC | DUPLICATE ; lève ChainError si invalide."""
        if not self.online: raise NodeOffline(self.node_id)
        if b.index <= self.chain.head.index:
            if self.chain.blocks[b.index].hash == b.hash: return "DUPLICATE"
            self.log.append(("DIVERGENCE", b.index)); raise ChainError(f"divergence à l'index {b.index} : hash différent d'un bloc déjà finalisé")
        if b.index > self.chain.head.index + 1: return "NEEDS_SYNC"
        self.chain.append_block(b); self.log.append(("COMMIT", b.index)); return "OK"

    def sync_from(self, blocks: list[Block]) -> int:
        """Rattrape les blocs manquants d'un pair. Refuse tout pair dont le préfixe diffère du nôtre (divergence). Retourne le nb de blocs ajoutés."""
        for mine, theirs in zip(self.chain.blocks, blocks):
            if mine.hash != theirs.hash: self.log.append(("DIVERGENCE", mine.index)); raise ChainError(f"divergence à l'index {mine.index} : pair incompatible, synchronisation refusée")
        n = 0
        for b in blocks[len(self.chain.blocks):]: self.chain.append_block(b); n += 1
        if n: self.log.append(("SYNC", n))
        return n

    def divergence_with(self, other_blocks: list[Block]) -> int | None:
        """Premier index où deux copies diffèrent (None si l'une est préfixe de l'autre)."""
        for a, b in zip(self.chain.blocks, other_blocks):
            if a.hash != b.hash: return a.index
        return None

    def self_check(self):
        return self.chain.verify()

    # ---- rôle de proposeur (commun au transport local et HTTP)
    def run_round(self, peers: list, round_no: int = 0) -> Block | None:
        """Proposer un bloc : construire -> collecter les votes -> (quorum) -> commit local -> diffusion du commit. Les pairs injoignables sont ignorés."""
        if not self.online: raise NodeOffline(self.node_id)
        if self.expected_proposer(self.chain.head.index + 1, round_no) != self.node_id:
            raise ChainError(f"{self.node_id} n'est pas le proposeur du tour (round {round_no})")
        b = self.build(round_no)
        if b is None: return None
        votes = [self.vote(b)]
        for p in peers:
            try: votes.append(p.propose(b))
            except (NodeOffline, ChainError, OSError) as e: self.log.append(("NO_VOTE", p.node_id, type(e).__name__))
        if len(votes) < self.chain.quorum: self.log.append(("NO_QUORUM", b.index, len(votes))); return None
        b.commit_votes = votes; self.chain.append_block(b)
        for p in peers:
            try: p.commit(b)
            except (NodeOffline, ChainError, OSError): pass
        return b

    def build(self, round_no: int = 0) -> Block | None:
        return self.chain.build_block(self.node_id, round_no)


class LocalPeer:
    """Adaptateur de transport en mémoire (même interface que HttpPeer)."""
    def __init__(self, node: Node): self.node, self.node_id = node, node.node_id
    def propose(self, b): return self.node.vote(Block.from_dict(copy.deepcopy(b.to_dict())))     # copie PROFONDE : aucun objet partagé entre nœuds
    def commit(self, b): return self.node.commit(Block.from_dict(copy.deepcopy(b.to_dict())))
    def submit_tx(self, tx): self.node.receive_tx(Transaction.from_dict(copy.deepcopy(tx.to_dict())))
    def blocks(self): return [Block.from_dict(copy.deepcopy(x.to_dict())) for x in self.node.chain.blocks]


class Network:
    """SIMULATION de réseau multi-nœuds (un seul processus Python) : message passing par appels de méthodes, pannes simulées via `online`."""

    def __init__(self, nodes: list[Node]):
        self.nodes = {n.node_id: n for n in nodes}; self.peers = {n.node_id: LocalPeer(n) for n in nodes}
        self.sync_times: list[float] = []; self.round_times: list[float] = []

    def broadcast_tx(self, tx: Transaction) -> None:
        for p in self.peers.values():
            try: p.submit_tx(tx)
            except NodeOffline: pass

    def propose_round(self) -> Block | None:
        """Un tour de consensus : essaie les autorités dans l'ordre PoA (round 0, 1, …) jusqu'à ce qu'un proposeur EN LIGNE finalise un bloc."""
        t0 = time.perf_counter(); ref = max((n for n in self.nodes.values() if n.online), key=lambda n: n.chain.height, default=None)
        if ref is None: return None
        idx = ref.chain.head.index + 1
        base = max((n.voted[idx][0] + 1 for n in self.nodes.values() if n.online and idx in n.voted), default=0)   # reprend après le dernier tour déjà voté (échec de quorum)
        for r in range(base, base + len(ref.chain.authorities)):
            prop = self.nodes[ref.expected_proposer(idx, r)]
            if not prop.online or prop.chain.height != ref.chain.height: continue
            b = prop.run_round([p for i, p in self.peers.items() if i != prop.node_id], r)
            if b is not None: self.round_times.append(time.perf_counter() - t0); return b
        return None

    def run_until_empty(self, max_rounds: int = 10_000) -> list[Block]:
        out = []
        for _ in range(max_rounds):
            b = self.propose_round()
            if b is None: break
            out.append(b)
        return out

    def catch_up(self, node_id: str) -> int:
        """Un nœud revenu en ligne se synchronise sur le pair le plus long (en validant chaque bloc, quorum compris)."""
        t0 = time.perf_counter(); n = self.nodes[node_id]; n.online = True
        best = max((x for x in self.nodes.values() if x.online and x is not n), key=lambda x: x.chain.height, default=None)
        added = n.sync_from(self.peers[best.node_id].blocks()) if best else 0
        self.sync_times.append(time.perf_counter() - t0); return added

    def heads(self) -> dict:
        return {i: (n.chain.height, n.chain.head.hash[:12], n.online) for i, n in self.nodes.items()}

    def consistent(self) -> bool:
        online = [n for n in self.nodes.values() if n.online]
        return len({(n.chain.height, n.chain.head.hash) for n in online}) == 1

    def divergences(self) -> list[tuple]:
        ns = list(self.nodes.values()); return [(a.node_id, b.node_id, a.divergence_with(b.chain.blocks)) for i, a in enumerate(ns) for b in ns[i + 1:] if a.divergence_with(b.chain.blocks) is not None]


def make_network(network_id: str = "deeptradesim-permissioned", n_nodes: int = 3, quorum: int | None = None, extra_ids: list[str] | None = None,
                 genesis_meta: dict | None = None, keys_dir=None, extra_registry: dict | None = None, policy=None):
    """Crée n nœuds (node1..nodeN), chacun avec SA clé privée et SA copie de la chaîne ; genesis identique. Retourne (Network, registry public)."""
    ids = [f"node{i + 1}" for i in range(n_nodes)]; kms = {}; reg = dict(extra_registry or {})
    for i in ids + list(extra_ids or []):
        km = KeyManager(keys_dir); reg[i] = km.load_or_generate(i) if keys_dir else km.generate(i, persist=False); kms[i] = km
    q = quorum if quorum is not None else n_nodes // 2 + 1
    nodes = []
    for i in ids:
        km = KeyManager(keys_dir)
        km._priv[i] = kms[i]._priv[i]                                               # un nœud ne détient QUE sa clé de nœud
        nodes.append(Node(i, Blockchain(network_id, ids, reg, ids, q, km, policy, genesis_meta)))
    return Network(nodes), reg, kms
