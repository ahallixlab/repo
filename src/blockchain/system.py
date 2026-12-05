"""Assemblage standard : clés (env/fichier), registre public, chaîne locale ou réseau. Clés privées dans keys/ (ignoré par git) ou DTS_KEY_*."""
from __future__ import annotations

from pathlib import Path

from .audit_layer import AGENT_KEYS, BlockchainAuditLayer
from .blockchain import Blockchain
from .node import make_network
from .signatures import KeyManager

NETWORK_ID = "deeptradesim-permissioned"


def build_local_chain(keys_dir=None, network_id: str = NETWORK_ID, authority: str = "authority1", persist_keys: bool = True, existing_chain: bool = False) -> tuple[Blockchain, KeyManager]:
    """Mode LOCAL mono-autorité (quorum 0) : intégrité + authenticité + traçabilité, SANS réplication ni consensus (≠ blockchain distribuée)."""
    km = KeyManager(keys_dir if persist_keys else None); reg = {}
    for k in [authority] + AGENT_KEYS: reg[k] = km.load_or_generate(k, allow_generate=not existing_chain) if (keys_dir and persist_keys) else km.generate(k, persist=False)
    return Blockchain(network_id, [authority], reg, [], 0, km), km


def build_consensus_network(n_nodes: int = 3, quorum: int | None = None, keys_dir=None, network_id: str = NETWORK_ID):
    """SIMULATION multi-nœuds : n nœuds (clés et copies séparées) + clés d'agents. Retourne (network, registry, agent_keymanager)."""
    akm = KeyManager(keys_dir); areg = {k: (akm.load_or_generate(k) if keys_dir else akm.generate(k, persist=False)) for k in AGENT_KEYS}
    net, reg, _ = make_network(network_id, n_nodes, quorum, None, None, keys_dir, areg)
    for n in net.nodes.values(): n.chain.registry = dict(reg)
    # les nœuds doivent aussi pouvoir signer les transactions des agents côté client : le KeyManager d'agents reste côté client (layer)
    return net, reg, akm
