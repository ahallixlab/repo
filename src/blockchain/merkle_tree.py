"""Arbre de Merkle SHA-256 avec séparation de domaine (0x00 feuille / 0x01 nœud interne) contre l'attaque seconde-préimage.
Nombre impair de nœuds : le dernier est promu tel quel (pas de duplication => pas de collision CVE-2012-2459)."""
from __future__ import annotations

import hashlib

EMPTY_ROOT = hashlib.sha256(b"").hexdigest()


def leaf_hash(tx_hash_hex: str) -> str:
    return hashlib.sha256(b"\x00" + bytes.fromhex(tx_hash_hex)).hexdigest()


def _node(l: str, r: str) -> str:
    return hashlib.sha256(b"\x01" + bytes.fromhex(l) + bytes.fromhex(r)).hexdigest()


def _levels(tx_hashes: list[str]) -> list[list[str]]:
    lvl = [leaf_hash(h) for h in tx_hashes]; out = [lvl]
    while len(lvl) > 1:
        nxt = [_node(lvl[i], lvl[i + 1]) if i + 1 < len(lvl) else lvl[i] for i in range(0, len(lvl), 2)]
        out.append(nxt); lvl = nxt
    return out


def merkle_root(tx_hashes: list[str]) -> str:
    return EMPTY_ROOT if not tx_hashes else _levels(tx_hashes)[-1][0]


def merkle_proof(tx_hashes: list[str], index: int) -> list[dict]:
    """Preuve d'inclusion : liste de {side, hash} du niveau feuille à la racine (O(log n))."""
    if not 0 <= index < len(tx_hashes): raise IndexError("index de transaction hors bloc")
    proof, i = [], index
    for lvl in _levels(tx_hashes)[:-1]:
        sib = i ^ 1
        if sib < len(lvl): proof.append({"side": "right" if sib > i else "left", "hash": lvl[sib]})
        i //= 2
    return proof


def verify_proof(tx_hash_hex: str, proof: list[dict], root: str) -> bool:
    cur = leaf_hash(tx_hash_hex)
    for step in proof:
        cur = _node(cur, step["hash"]) if step["side"] == "right" else _node(step["hash"], cur)
    return cur == root
