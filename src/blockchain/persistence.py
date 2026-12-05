"""Persistance JSON atomique (écriture dans un fichier temporaire puis os.replace) + chargement avec ancrage de confiance externe.
Le registre de clés publiques ET le hash du genesis contenus dans chain.json ne sont PAS dignes de confiance seuls (un attaquant qui
réécrit tout le fichier peut réécrire aussi le registre) : on les épingle via `trusted_registry` / `expected_genesis_hash`."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .blockchain import Blockchain, ChainError
from .hashing import canonical


def save_chain(chain: Blockchain, path: str | Path) -> Path:
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(chain.to_dict(), f, sort_keys=True, separators=(",", ":")); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path); return path


def load_chain(path: str | Path, km=None, trusted_registry: dict | None = None, expected_genesis_hash: str | None = None, verify: bool = True) -> Blockchain:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if d.get("format") != "deeptradesim-chain/1": raise ChainError("Format de chaîne inconnu.")
    if trusted_registry is not None:
        for k, v in d["registry"].items():
            if trusted_registry.get(k) != v: raise ChainError(f"Clé publique '{k}' différente du registre de confiance épinglé.")
    c = Blockchain.from_dict(d, km)
    if expected_genesis_hash and c.blocks[0].hash != expected_genesis_hash: raise ChainError("Hash du genesis différent de celui attendu.")
    if verify:                                   # C2 : échec explicite à la lecture (verify=False réservé aux outils d'analyse de falsification)
        rep = c.verify()
        if not rep.ok: raise ChainError(f"Chaîne invalide au chargement : {sorted(rep.codes())} (premier bloc fautif : {rep.first_bad_block}).")
    return c


def save_pending_queue(txs, path: str | Path) -> None:
    """File d'attente locale (mode dégradé) : transactions signées non encore scellées."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text("\n".join(canonical(t.to_dict()) for t in txs) + ("\n" if txs else ""))
