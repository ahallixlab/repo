"""Ed25519 (bibliothèque `cryptography`) + gestion de clés.

Règles : AUCUNE clé privée dans le code ni dans la chaîne. Une clé privée provient (par priorité) de
  1) la variable d'environnement  DTS_KEY_<ID_EN_MAJUSCULES>  (graine 32 octets en base64) ;
  2) un fichier  <keys_dir>/<id>.key  (permissions 0600, dossier `keys/` ignoré par git) créé par `generate()`.
Seules les clés PUBLIQUES (hex) sont publiées dans le registre (config/blockchain.yaml, chaîne)."""
from __future__ import annotations

import base64
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

_RAW = dict(encoding=serialization.Encoding.Raw)


def public_hex(priv: Ed25519PrivateKey) -> str:
    return priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()


def sign(priv: Ed25519PrivateKey, message_hex: str) -> str:
    return priv.sign(bytes.fromhex(message_hex)).hex()


def verify_signature(pub_hex: str, message_hex: str, sig_hex: str) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(bytes.fromhex(sig_hex), bytes.fromhex(message_hex)); return True
    except (InvalidSignature, ValueError, TypeError):
        return False


class KeyManager:
    """Détient les clés privées d'un processus (jamais sérialisées dans la chaîne) et le registre public des signataires."""

    def __init__(self, keys_dir: str | Path | None = None):
        self.keys_dir = Path(keys_dir) if keys_dir else None
        self._priv: dict[str, Ed25519PrivateKey] = {}

    @staticmethod
    def env_name(key_id: str) -> str:
        return "DTS_KEY_" + "".join(c if c.isalnum() else "_" for c in key_id).upper()

    def generate(self, key_id: str, persist: bool = True) -> str:
        """Génère une paire ; si persist et keys_dir : écrit la graine (0600). Retourne la clé publique hex."""
        k = Ed25519PrivateKey.generate(); self._priv[key_id] = k
        if persist and self.keys_dir:
            self.keys_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            p = self.keys_dir / f"{key_id}.key"
            seed = k.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f: f.write(base64.b64encode(seed))
        return public_hex(k)

    def load(self, key_id: str) -> str:
        """Charge la clé depuis l'environnement puis le fichier ; lève KeyError si absente (jamais de clé par défaut)."""
        env = os.environ.get(self.env_name(key_id))
        if env: seed = base64.b64decode(env)
        elif self.keys_dir and (self.keys_dir / f"{key_id}.key").exists(): seed = base64.b64decode((self.keys_dir / f"{key_id}.key").read_bytes())
        else: raise KeyError(f"Clé privée introuvable pour '{key_id}' (variable {self.env_name(key_id)} ou fichier keys/{key_id}.key).")
        self._priv[key_id] = Ed25519PrivateKey.from_private_bytes(seed); return public_hex(self._priv[key_id])

    def load_or_generate(self, key_id: str, allow_generate: bool | None = None) -> str:
        """C7 : la génération silencieuse d'une nouvelle identité est interdite dès qu'une chaîne existe (allow_generate=False) ou si la
        variable DTS_FORBID_KEY_GENERATION=1 est définie ; sinon (compatibilité) elle reste possible mais émet un avertissement."""
        try: return self.load(key_id)
        except KeyError:
            if allow_generate is None: allow_generate = os.environ.get("DTS_FORBID_KEY_GENERATION", "") not in ("1", "true", "TRUE")
            if not allow_generate:
                raise KeyError(f"Clé privée '{key_id}' introuvable et génération interdite : une chaîne existe déjà (une nouvelle clé = nouvelle identité, "
                               f"rotation à faire explicitement via src.blockchain.integrity.rotate_keys).")
            import warnings; warnings.warn(f"Génération d'une NOUVELLE clé pour '{key_id}' (clé existante introuvable).", RuntimeWarning, stacklevel=2)
            return self.generate(key_id)

    def has(self, key_id: str) -> bool:
        return key_id in self._priv

    def public(self, key_id: str) -> str:
        return public_hex(self._priv[key_id])

    def sign(self, key_id: str, message_hex: str) -> str:
        if key_id not in self._priv: raise KeyError(f"Pas de clé privée chargée pour '{key_id}'.")
        return sign(self._priv[key_id], message_hex)
