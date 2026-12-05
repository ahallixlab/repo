"""Hachage SHA-256 et sérialisation canonique (même convention que l'AuditLedger Stage 5 : clés triées, séparateurs compacts)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ZERO_HASH = "0" * 64


def canonical(obj) -> str:
    """JSON canonique déterministe : clés triées, sans espaces, UTF-8 ; NaN/inf interdits (non déterministes entre langages)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)


def sha256_hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def hash_obj(obj) -> str:
    return sha256_hex(canonical(obj))


def hash_file(path: str | Path, chunk: int = 1 << 20) -> str:
    """Empreinte SHA-256 d'un fichier du projet (rapport, CSV, config…) lu par blocs."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()
