"""Vérification de blocs / chaîne. Chaque anomalie reçoit un code (pas de simple booléen) pour localiser la falsification."""
from __future__ import annotations

from dataclasses import dataclass, field

from .block import Block
from .hashing import ZERO_HASH
from .merkle_tree import merkle_root
from .signatures import verify_signature

CODES = ("BAD_INDEX", "BAD_PREV_HASH", "BAD_HASH", "BAD_MERKLE_ROOT", "BAD_TX_SIGNATURE", "UNKNOWN_SIGNER", "BAD_BLOCK_SIGNATURE",
         "UNAUTHORIZED_PROPOSER", "UNAUTHORIZED_SIGNER", "INSUFFICIENT_QUORUM", "BAD_TX_FORMAT", "DUPLICATE_TX")


@dataclass
class VerificationReport:
    ok: bool = True
    n_blocks: int = 0
    issues: list[dict] = field(default_factory=list)   # {block, code, detail}

    def add(self, block: int, code: str, detail: str = ""):
        self.ok = False; self.issues.append({"block": block, "code": code, "detail": detail})

    @property
    def first_bad_block(self) -> int | None:
        return min((i["block"] for i in self.issues), default=None)

    def codes(self) -> set[str]:
        return {i["code"] for i in self.issues}

    def to_dict(self) -> dict:
        return {"ok": self.ok, "n_blocks": self.n_blocks, "first_bad_block": self.first_bad_block, "issues": self.issues}


def verify_block(b: Block, prev: Block | None, registry: dict[str, str], validators: list[str] | None = None, quorum: int = 0,
                 authorities: list[str] | None = None, rep: VerificationReport | None = None, check_votes: bool = True,
                 policy: dict | None = None) -> VerificationReport:
    """Vérifie : index, previous_hash, hash, Merkle root, signatures des transactions, signature du proposeur, (autorité), quorum."""
    rep = rep or VerificationReport(n_blocks=1); i = b.index
    if (prev is None and b.index != 0) or (prev is not None and b.index != prev.index + 1): rep.add(i, "BAD_INDEX", f"index={b.index}")
    exp_prev = ZERO_HASH if prev is None else prev.hash
    if b.previous_hash != exp_prev: rep.add(i, "BAD_PREV_HASH", "previous_hash ≠ hash du bloc précédent")
    if b.hash != b.compute_hash(): rep.add(i, "BAD_HASH", "hash ≠ SHA-256(en-tête)")
    if b.merkle_root != merkle_root([t.tx_hash for t in b.transactions]): rep.add(i, "BAD_MERKLE_ROOT", "racine de Merkle ≠ recalcul des transactions")
    if b.metadata.get("tx_count") != len(b.transactions): rep.add(i, "BAD_TX_FORMAT", "tx_count incohérent")
    seen = set()
    for k, t in enumerate(b.transactions):
        if t.tx_hash in seen: rep.add(i, "DUPLICATE_TX", f"tx #{k}")
        seen.add(t.tx_hash)
        if t.signer_id not in registry: rep.add(i, "UNKNOWN_SIGNER", f"tx #{k} signer={t.signer_id}")
        elif not t.verify_signature(registry): rep.add(i, "BAD_TX_SIGNATURE", f"tx #{k}")
        if policy is not None and t.signer_id in registry and t.tx_type in policy and t.signer_id not in policy[t.tx_type]:
            rep.add(i, "UNAUTHORIZED_SIGNER", f"tx #{k}: {t.signer_id} non autorisé pour {t.tx_type}")
    if b.index > 0 or b.signature:
        if b.proposer not in registry: rep.add(i, "UNKNOWN_SIGNER", f"proposeur {b.proposer}")
        elif not verify_signature(registry[b.proposer], b.hash, b.signature): rep.add(i, "BAD_BLOCK_SIGNATURE", f"proposeur {b.proposer}")
        if authorities is not None and b.proposer not in authorities: rep.add(i, "UNAUTHORIZED_PROPOSER", b.proposer)
    if check_votes and quorum and b.index > 0:
        good = {v["validator"] for v in b.commit_votes if (not validators or v["validator"] in validators) and v["validator"] in registry
                and verify_signature(registry[v["validator"]], b.hash, v["signature"])}
        if len(good) < quorum: rep.add(i, "INSUFFICIENT_QUORUM", f"{len(good)} votes valides < quorum {quorum}")
    return rep


def verify_chain(blocks: list[Block], registry: dict[str, str], validators: list[str] | None = None, quorum: int = 0,
                 authorities: list[str] | None = None, policy: dict | None = None) -> VerificationReport:
    rep = VerificationReport(n_blocks=len(blocks))
    for k, b in enumerate(blocks):
        verify_block(b, blocks[k - 1] if k else None, registry, validators, quorum, authorities, rep, True, policy)
    return rep
