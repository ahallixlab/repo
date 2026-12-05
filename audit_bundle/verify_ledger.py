#!/usr/bin/env python3
"""verify_ledger.py — vérificateur AUTONOME du registre (ledger) DeepTradeSim.

N'utilise que la bibliothèque standard Python (3.9+). Si le paquet `cryptography` est installé, il accélère les signatures Ed25519 ;
sinon un vérificateur Ed25519 en Python pur (RFC 8032) est utilisé (plus lent, ~1 min pour la chaîne complète). Ne dépend NI de
Streamlit NI du code du projet. Aucune clé privée n'est nécessaire (ni lue) : seules les clés PUBLIQUES de `public_keys.json` servent.

Ce que le script vérifie (chaque contrôle est rapporté PASS / FAIL / SKIP, jamais omis en silence) :
  1. intégrité des fichiers de l'archive (MANIFEST.json) ;
  2. registre de clés publiques de la chaîne == registre de référence épinglé (public_keys.json) ;
  3. bloc Genesis : recalcul du hash et comparaison au hash de référence (genesis_hash.txt) ;
  4. pour chaque bloc : index, previous_hash, hash (SHA-256 de l'en-tête canonique), racine de Merkle, tx_count, hash de chaque
     transaction, signature Ed25519 de chaque transaction, signature du bloc par le proposeur, autorité du proposeur,
     politique « quel signataire peut signer quel type », doublons, quorum (si la chaîne en exige un) ;
  5. ancrage de la tête de chaîne (hauteur, hash de tête) sur les valeurs de référence ;
  6. preuves d'inclusion de Merkle (audit_proofs.json) ;
  7. (optionnel) chaîne de hachage héritée de l'Étape 5 (ledger.jsonl) et correspondance avec les transactions migrées ;
  8. (optionnel) empreintes SHA-256 des fichiers sources enregistrés dans la chaîne (transactions REPORT_HASH).

Limite à connaître : la chaîne est PERMISSIONNÉE et vérifiée LOCALEMENT (mode mono-autorité, quorum 0 : intégrité + authenticité, pas de
consensus distribué). Les clés publiques et le hash Genesis fournis dans l'archive ne sont une racine de confiance indépendante que si
vous les comparez à une copie obtenue par un AUTRE canal (voir README_VERIFICATION.md).

Usage :  python verify_ledger.py [--chain chain.json] [--keys public_keys.json] [--genesis genesis_hash.txt] [--proofs audit_proofs.json]
                                 [--reference reference_hashes.json] [--manifest MANIFEST.json] [--legacy-ledger sources/ledger.jsonl]
                                 [--sources-dir sources] [--extra-chain live_replay/chain_live_replay.json] [--json rapport.json] [--pure-python] [--quiet]
Code de sortie : 0 = tout PASS (SKIP tolérés), 1 = au moins un FAIL, 2 = fichier requis illisible.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

TOOL_VERSION = "1.0"
ZERO_HASH = "0" * 64
EMPTY_ROOT = hashlib.sha256(b"").hexdigest()
BLOCK_VERSION = 1

# Politique de signature (identique à src/blockchain/blockchain.py : DEFAULT_POLICY).
POLICY = {
    "PREDICTION": {"prediction_agent", "migration"}, "STRATEGY_DECISION": {"strategy_agent", "migration"},
    "RISK_EVALUATION": {"risk_agent", "migration"}, "HUMAN_REVIEW": {"human_reviewer", "coordinator", "migration"},
    "ORDER_SUBMITTED": {"execution_agent", "migration"}, "ORDER_EXECUTED": {"execution_agent", "migration"},
    "PORTFOLIO_UPDATE": {"portfolio", "migration"}, "CYCLE_ERROR": {"coordinator", "migration"},
    "EXPERIMENT_STARTED": {"coordinator", "backtest_engine", "migration"}, "EXPERIMENT_FINISHED": {"coordinator", "backtest_engine", "migration"},
    "REPORT_HASH": {"backtest_engine"}, "LEGACY_MIGRATION": {"migration"}}


# --------------------------------------------------------------------------- hachage canonique
def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)


def sha256_hex(data) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def hash_obj(obj) -> str:
    return sha256_hex(canonical(obj))


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def header_of(b: dict) -> dict:
    return {"index": b["index"], "timestamp": b["timestamp"], "previous_hash": b["previous_hash"], "merkle_root": b["merkle_root"],
            "metadata": b["metadata"], "version": BLOCK_VERSION}


def tx_body(t: dict) -> dict:
    return {"tx_type": t["tx_type"], "cycle_id": t["cycle_id"], "event_date": t["event_date"], "payload": t["payload"],
            "signer_id": t["signer_id"], "created_at": t["created_at"], "nonce": t.get("nonce", 0)}


# --------------------------------------------------------------------------- Merkle (séparation de domaine 0x00 / 0x01)
def _leaf(h: str) -> str:
    return hashlib.sha256(b"\x00" + bytes.fromhex(h)).hexdigest()


def _node(l: str, r: str) -> str:
    return hashlib.sha256(b"\x01" + bytes.fromhex(l) + bytes.fromhex(r)).hexdigest()


def merkle_root(tx_hashes: list[str]) -> str:
    if not tx_hashes:
        return EMPTY_ROOT
    lvl = [_leaf(h) for h in tx_hashes]
    while len(lvl) > 1:
        lvl = [_node(lvl[i], lvl[i + 1]) if i + 1 < len(lvl) else lvl[i] for i in range(0, len(lvl), 2)]
    return lvl[0]


def merkle_verify(tx_hash: str, proof: list[dict], root: str) -> bool:
    cur = _leaf(tx_hash)
    for step in proof:
        cur = _node(cur, step["hash"]) if step["side"] == "right" else _node(step["hash"], cur)
    return cur == root


# --------------------------------------------------------------------------- Ed25519 (RFC 8032) : cryptography si disponible, sinon Python pur
_P = 2 ** 255 - 19
_Q = 2 ** 252 + 27742317777372353535851937790883648493
_D = (-121665 * pow(121666, _P - 2, _P)) % _P
_I = pow(2, (_P - 1) // 4, _P)


def _inv(x: int) -> int:
    return pow(x, _P - 2, _P)


def _recover_x(y: int, sign: int):
    if y >= _P:
        return None
    x2 = (y * y - 1) * _inv(_D * y * y + 1) % _P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_P + 3) // 8, _P)
    if (x * x - x2) % _P:
        x = x * _I % _P
    if (x * x - x2) % _P:
        return None
    return _P - x if (x & 1) != sign else x


_BY = 4 * _inv(5) % _P
_BX = _recover_x(_BY, 0)
_BASE = (_BX, _BY, 1, _BX * _BY % _P)


def _add(p1, p2):
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = (y1 - x1) * (y2 - x2) % _P
    b = (y1 + x1) * (y2 + x2) % _P
    c = 2 * t1 * t2 * _D % _P
    d = 2 * z1 * z2 % _P
    e, f, g, h = b - a, d - c, d + c, b + a
    return (e * f % _P, g * h % _P, f * g % _P, e * h % _P)


def _mul(s: int, pt):
    q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            q = _add(q, pt)
        pt = _add(pt, pt)
        s >>= 1
    return q


def _decode(b: bytes):
    y = int.from_bytes(b, "little")
    sign, y = y >> 255, y & ((1 << 255) - 1)
    x = _recover_x(y, sign)
    return None if x is None else (x, y, 1, x * y % _P)


def ed25519_verify_pure(pub: bytes, msg: bytes, sig: bytes) -> bool:
    if len(pub) != 32 or len(sig) != 64:
        return False
    a, r, s = _decode(pub), _decode(sig[:32]), int.from_bytes(sig[32:], "little")
    if a is None or r is None or s >= _Q:
        return False
    k = int.from_bytes(hashlib.sha512(sig[:32] + pub + msg).digest(), "little") % _Q
    l, rr = _mul(s, _BASE), _add(r, _mul(k, a))
    return (l[0] * rr[2] - rr[0] * l[2]) % _P == 0 and (l[1] * rr[2] - rr[1] * l[2]) % _P == 0


def make_verifier(force_pure: bool = False):
    """Retourne (fonction verify(pub_hex, message_hex, sig_hex) -> bool, nom du moteur)."""
    if not force_pure:
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

            def fast(pub_hex: str, msg_hex: str, sig_hex: str) -> bool:
                try:
                    Ed25519PublicKey.from_public_bytes(bytes.fromhex(pub_hex)).verify(bytes.fromhex(sig_hex), bytes.fromhex(msg_hex))
                    return True
                except (InvalidSignature, ValueError, TypeError):
                    return False
            return fast, "cryptography (OpenSSL)"
        except ImportError:
            pass

    def slow(pub_hex: str, msg_hex: str, sig_hex: str) -> bool:
        try:
            return ed25519_verify_pure(bytes.fromhex(pub_hex), bytes.fromhex(msg_hex), bytes.fromhex(sig_hex))
        except (ValueError, TypeError):
            return False
    return slow, "Python pur (RFC 8032)"


# --------------------------------------------------------------------------- vérification de la chaîne
class Report:
    def __init__(self) -> None:
        self.checks: list[dict] = []
        self.issues: list[dict] = []
        self.stats: dict = {}

    def check(self, cid: str, label: str, status: str, detail: str = "") -> None:
        self.checks.append({"id": cid, "label": label, "status": status, "detail": detail})

    def issue(self, block, code: str, detail: str = "") -> None:
        self.issues.append({"block": block, "code": code, "detail": detail})

    @property
    def ok(self) -> bool:
        return not any(c["status"] == "FAIL" for c in self.checks)

    def to_dict(self, engine: str) -> dict:
        return {"format": "deeptradesim-verification-report/1", "tool": f"verify_ledger.py {TOOL_VERSION}", "engine": engine,
                "verified_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "result": "PASS" if self.ok else "FAIL",
                "checks": self.checks, "issues": self.issues, "stats": self.stats}


def _verify_blocks(chain: dict, registry: dict, verify, rep: Report) -> None:
    blocks = chain.get("blocks", [])
    authorities, validators, quorum = chain.get("authorities") or [], chain.get("validators") or [], int(chain.get("quorum") or 0)
    n_tx = n_sig = 0
    for k, b in enumerate(blocks):
        i = b.get("index", k)
        try:
            prev = blocks[k - 1] if k else None
            if (prev is None and b["index"] != 0) or (prev is not None and b["index"] != prev["index"] + 1):
                rep.issue(i, "BAD_INDEX", f"index={b['index']}")
            if b["previous_hash"] != (ZERO_HASH if prev is None else prev["hash"]):
                rep.issue(i, "BAD_PREV_HASH", "previous_hash ≠ hash du bloc précédent")
            if b["hash"] != hash_obj(header_of(b)):
                rep.issue(i, "BAD_HASH", "hash ≠ SHA-256(en-tête)")
            txs = b["transactions"]
            hashes = [hash_obj(tx_body(t)) for t in txs]
            if b["merkle_root"] != merkle_root(hashes):
                rep.issue(i, "BAD_MERKLE_ROOT", "racine de Merkle ≠ recalcul des transactions")
            if b["metadata"].get("tx_count") != len(txs):
                rep.issue(i, "BAD_TX_FORMAT", "tx_count incohérent")
            seen = set()
            for p, (t, h) in enumerate(zip(txs, hashes)):
                n_tx += 1
                if t.get("tx_hash") != h:
                    rep.issue(i, "BAD_TX_HASH", f"tx #{p} : tx_hash déclaré ≠ recalcul")
                if h in seen:
                    rep.issue(i, "DUPLICATE_TX", f"tx #{p}")
                seen.add(h)
                s = t["signer_id"]
                if s not in registry:
                    rep.issue(i, "UNKNOWN_SIGNER", f"tx #{p} signer={s}")
                else:
                    n_sig += 1
                    if not t.get("signature") or not verify(registry[s], h, t["signature"]):
                        rep.issue(i, "BAD_TX_SIGNATURE", f"tx #{p}")
                    if t["tx_type"] in POLICY and s not in POLICY[t["tx_type"]]:
                        rep.issue(i, "UNAUTHORIZED_SIGNER", f"tx #{p}: {s} non autorisé pour {t['tx_type']}")
            if b["index"] > 0 or b.get("signature"):
                pr = b.get("proposer", "")
                if pr not in registry:
                    rep.issue(i, "UNKNOWN_SIGNER", f"proposeur {pr}")
                else:
                    n_sig += 1
                    if not verify(registry[pr], b["hash"], b.get("signature", "")):
                        rep.issue(i, "BAD_BLOCK_SIGNATURE", f"proposeur {pr}")
                if authorities and pr not in authorities:
                    rep.issue(i, "UNAUTHORIZED_PROPOSER", pr)
            if quorum and b["index"] > 0:
                good = {v["validator"] for v in b.get("commit_votes", []) if (not validators or v["validator"] in validators)
                        and v["validator"] in registry and verify(registry[v["validator"]], b["hash"], v["signature"])}
                if len(good) < quorum:
                    rep.issue(i, "INSUFFICIENT_QUORUM", f"{len(good)} votes valides < quorum {quorum}")
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            rep.issue(i, "BAD_TX_FORMAT", f"structure illisible ({type(e).__name__}: {e})")
    rep.stats.update({"blocks": len(blocks), "transactions": n_tx, "signatures_verified": n_sig})
    codes = sorted({x["code"] for x in rep.issues})
    first = min((x["block"] for x in rep.issues if isinstance(x["block"], int)), default=None)
    rep.check("chain", f"Vérification bloc par bloc ({len(blocks)} blocs, {n_tx} transactions, {n_sig} signatures)", "FAIL" if rep.issues else "PASS",
              f"{len(rep.issues)} anomalie(s) ; codes : {', '.join(codes)} ; premier bloc fautif : {first}" if rep.issues else "Aucune anomalie.")
    rep.check("quorum", "Quorum de validateurs", "PASS" if quorum else "SKIP",
              f"quorum = {quorum} : votes vérifiés." if quorum else "quorum = 0 : chaîne mono-autorité, intégrité et authenticité uniquement (aucun consensus distribué).")


def _verify_genesis(chain: dict, pinned_genesis: str | None, pinned_net: str | None, rep: Report) -> None:
    blocks = chain.get("blocks", [])
    if not blocks:
        rep.check("genesis", "Bloc Genesis", "FAIL", "Chaîne sans bloc.")
        return
    g = blocks[0]
    try:
        recomputed = hash_obj(header_of(g))
    except (KeyError, TypeError, ValueError) as e:
        rep.check("genesis", "Bloc Genesis", "FAIL", f"En-tête illisible : {e}")
        return
    problems = []
    if g.get("index") != 0 or g.get("previous_hash") != ZERO_HASH or g.get("transactions"):
        problems.append("structure Genesis invalide (index/previous_hash/transactions)")
    if g.get("hash") != recomputed:
        problems.append("hash Genesis déclaré ≠ recalcul")
    if g.get("metadata", {}).get("network_id") != chain.get("network_id"):
        problems.append("network_id du Genesis ≠ network_id de la chaîne")
    if pinned_genesis is None:
        problems_or_skip = "SKIP"
    else:
        problems_or_skip = "PASS"
        if recomputed != pinned_genesis:
            problems.append(f"hash Genesis recalculé {recomputed[:16]}… ≠ référence {pinned_genesis[:16]}…")
    if pinned_net and pinned_net != chain.get("network_id"):
        problems.append(f"network_id {chain.get('network_id')} ≠ référence {pinned_net}")
    status = "FAIL" if problems else problems_or_skip
    detail = "; ".join(problems) or (f"hash recalculé = {recomputed}" + ("" if pinned_genesis else " (aucune référence fournie : comparaison non faite)"))
    rep.check("genesis", "Bloc Genesis (recalcul + hash de référence)", status, detail)
    if status == "FAIL":
        rep.issue(0, "BAD_GENESIS", detail)


def _verify_proofs(chain: dict, proofs: dict, registry: dict, verify, rep: Report) -> None:
    blocks = {b["index"]: b for b in chain.get("blocks", [])}
    bad: list[str] = []
    n = 0
    for p in proofs.get("proofs", []):
        n += 1
        try:
            b = blocks.get(p["block_index"])
            tx = p["tx"]
            if b is None:
                bad.append(f"bloc {p['block_index']} absent de la chaîne"); continue
            h = hash_obj(tx_body(tx))
            if h != tx.get("tx_hash"):
                bad.append(f"bloc {b['index']} : tx_hash de la preuve ≠ recalcul")
            if hash_obj(p["block_header"]) != p["block_hash"] or p["block_hash"] != b["hash"]:
                bad.append(f"bloc {b['index']} : hash d'en-tête de la preuve ≠ chaîne")
            if p["merkle_root"] != b["merkle_root"] or not merkle_verify(h, p["merkle_proof"], p["merkle_root"]):
                bad.append(f"bloc {b['index']} : preuve de Merkle invalide")
            if b["transactions"][p["position"]]["tx_hash"] != tx["tx_hash"] if p["position"] < len(b["transactions"]) else True:
                bad.append(f"bloc {b['index']} : transaction absente à la position {p['position']}")
            if p["proposer"] not in registry or not verify(registry[p["proposer"]], p["block_hash"], p["block_signature"]):
                bad.append(f"bloc {b['index']} : signature de bloc de la preuve invalide")
        except (KeyError, TypeError, ValueError, IndexError) as e:
            bad.append(f"preuve illisible ({type(e).__name__}: {e})")
    head = chain["blocks"][-1] if chain.get("blocks") else {}
    if proofs.get("head_hash") and proofs["head_hash"] != head.get("hash"):
        bad.append("hash de tête de audit_proofs.json ≠ tête de chaîne")
    if proofs.get("chain_height") and proofs["chain_height"] != len(chain.get("blocks", [])):
        bad.append("hauteur de audit_proofs.json ≠ hauteur de chaîne")
    rep.check("proofs", f"Preuves d'inclusion de Merkle ({n} preuves)", "FAIL" if bad else "PASS", "; ".join(bad[:6]) or "Toutes les preuves vérifiées (Merkle + en-tête + signature du bloc).")
    for d in bad:
        rep.issue(None, "BAD_PROOF", d)


def _read_jsonl(path: Path) -> list[dict]:
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                raise ValueError(f"ligne {i} illisible : {e}") from e
    return rows


def _verify_legacy(chain: dict, path: Path, rep: Report) -> None:
    try:
        rows = _read_jsonl(path)
    except (OSError, ValueError, UnicodeDecodeError) as e:
        rep.check("legacy", "Chaîne héritée (Étape 5)", "FAIL", f"Lecture impossible : {e}")
        return
    bad, prev = [], ZERO_HASH
    for k, r in enumerate(rows):
        try:
            h = hash_obj({"index": r["index"], "date": r["date"], "cycle_id": r["cycle_id"], "type": r["type"], "payload": r["payload"], "prev_hash": r["prev_hash"]})
            if r["index"] != k or r["prev_hash"] != prev or r["hash"] != h:
                bad.append(k)
        except KeyError:
            bad.append(k)
        prev = r.get("hash", "")
    n_mig = n_ok = 0
    mismatch: list[int] = []
    for b in chain.get("blocks", []):
        for t in b.get("transactions", []):
            pl = t.get("payload", {})
            if pl.get("migrated") and pl.get("experiment_id") == "base_auto":
                n_mig += 1
                li = pl.get("legacy_index")
                if isinstance(li, int) and 0 <= li < len(rows) and rows[li].get("hash") == pl.get("legacy_hash"):
                    n_ok += 1
                else:
                    mismatch.append(b["index"])
    anchors = [t["payload"] for b in chain.get("blocks", []) for t in b.get("transactions", []) if t["tx_type"] == "LEGACY_MIGRATION"]
    head_ok = all(a.get("legacy_head_hash") == (rows[-1]["hash"] if rows else None) and a.get("legacy_blocks") == len(rows) for a in anchors) if anchors else None
    file_ok = all(a.get("source_sha256") == file_sha256(path) for a in anchors) if anchors else None
    problems = []
    if bad:
        problems.append(f"{len(bad)} événement(s) hérité(s) incohérent(s) (premier : {bad[0]})")
    if mismatch:
        problems.append(f"{len(mismatch)} transaction(s) migrée(s) ne correspondent pas à la chaîne héritée (premier bloc : {mismatch[0]})")
    if head_ok is False:
        problems.append("tête / longueur de la chaîne héritée ≠ ancre LEGACY_MIGRATION")
    if file_ok is False:
        problems.append("SHA-256 du fichier ledger.jsonl ≠ ancre LEGACY_MIGRATION")
    rep.check("legacy", f"Chaîne héritée de l'Étape 5 ({len(rows)} événements) ↔ {n_mig} transactions migrées", "FAIL" if problems else "PASS",
              "; ".join(problems) or f"Chaîne héritée valide ; {n_ok}/{n_mig} transactions migrées retrouvées ; ancre LEGACY_MIGRATION cohérente.")
    for d in problems:
        rep.issue(None, "BAD_LEGACY", d)


def _verify_sources(chain: dict, sdir: Path, rep: Report) -> None:
    regs = [t["payload"] for b in chain.get("blocks", []) for t in b.get("transactions", []) if t["tx_type"] == "REPORT_HASH"]
    ok, bad, absent = 0, [], []
    for p in regs:
        rel = p.get("path", "")
        cand = (sdir / rel) if rel else None
        if cand is None or not cand.resolve().is_relative_to(sdir.resolve()):
            bad.append(f"{rel} : chemin refusé"); continue
        if not cand.is_file():
            absent.append(rel); continue
        if file_sha256(cand) == p.get("sha256") and (p.get("size") is None or cand.stat().st_size == p["size"]):
            ok += 1
        else:
            bad.append(f"{rel} : empreinte ≠ celle enregistrée dans la chaîne")
    status = "FAIL" if bad else ("PASS" if ok else "SKIP")
    detail = f"{ok}/{len(regs)} fichier(s) conforme(s) ; {len(absent)} non fourni(s) (non vérifiable ici)" + (f" ; ÉCART : {'; '.join(bad[:4])}" if bad else "")
    rep.check("sources", f"Empreintes des fichiers sources enregistrés ({len(regs)} REPORT_HASH)", status, detail)
    for d in bad:
        rep.issue(None, "BAD_SOURCE_HASH", d)
    rep.stats["registered_files"] = {"declared": len(regs), "verified": ok, "not_provided": len(absent), "mismatch": len(bad)}


def structure_problem(chain) -> str | None:
    """None si la chaîne a la structure minimale vérifiable ; sinon la raison (le vérificateur échoue proprement, sans exception)."""
    if not isinstance(chain, dict) or not isinstance(chain.get("blocks"), list) or not chain["blocks"]:
        return "clé « blocks » absente, vide ou qui n'est pas une liste"
    need = {"index", "timestamp", "previous_hash", "merkle_root", "metadata", "hash", "transactions"}
    for k, b in enumerate(chain["blocks"]):
        if not isinstance(b, dict) or need - set(b) or not isinstance(b["transactions"], list) or not isinstance(b["metadata"], dict):
            return f"bloc #{k} de structure inattendue"
        for t in b["transactions"]:
            if not isinstance(t, dict) or {"tx_type", "cycle_id", "event_date", "payload", "signer_id", "created_at"} - set(t):
                return f"transaction invalide dans le bloc #{k}"
    if not isinstance(chain.get("registry", {}), dict):
        return "registre de clés invalide"
    return None


def verify_all(chain: dict, keys: dict | None = None, genesis_hash: str | None = None, proofs: dict | None = None, reference: dict | None = None,
               legacy_ledger: Path | None = None, sources_dir: Path | None = None, force_pure: bool = False) -> dict:
    """Vérification complète en mémoire ; retourne le rapport (dict). Utilisable depuis un import comme depuis la ligne de commande."""
    rep = Report()
    verify, engine = make_verifier(force_pure)
    bad_struct = structure_problem(chain)
    if bad_struct:
        rep.check("structure", "Structure de la chaîne", "FAIL", bad_struct)
        rep.issue(None, "BAD_TX_FORMAT", bad_struct)
        return rep.to_dict(engine)
    chain_reg = chain.get("registry") or {}
    registry = chain_reg
    if keys is not None:
        pinned = keys.get("registry", keys)
        diff = sorted(k for k in set(pinned) | set(chain_reg) if pinned.get(k) != chain_reg.get(k))
        rep.check("registry", f"Registre de clés publiques ({len(pinned)} signataires) == registre de référence épinglé", "FAIL" if diff else "PASS",
                  f"Écarts : {', '.join(diff)}" if diff else "Identique.")
        if diff:
            rep.issue(None, "REGISTRY_MISMATCH", ", ".join(diff))
        registry = pinned          # les signatures sont vérifiées avec les clés ÉPINGLÉES, pas celles embarquées dans la chaîne
    else:
        rep.check("registry", "Registre de clés publiques de référence", "SKIP", "Aucun registre épinglé fourni : clés de la chaîne utilisées (confiance moindre).")
    _verify_genesis(chain, genesis_hash, (keys or {}).get("network_id"), rep)
    _verify_blocks(chain, registry, verify, rep)
    blocks = chain.get("blocks", [])
    if reference:
        bad = []
        if reference.get("height") is not None and reference["height"] != len(blocks):
            bad.append(f"hauteur {len(blocks)} ≠ référence {reference['height']}")
        if reference.get("head_hash") and blocks and reference["head_hash"] != blocks[-1].get("hash"):
            bad.append("hash de tête ≠ référence")
        rep.check("anchor", "Ancrage de la tête de chaîne (hauteur + hash de tête)", "FAIL" if bad else "PASS", "; ".join(bad) or f"hauteur {len(blocks)}, tête {blocks[-1]['hash'][:16]}… conformes à la référence." if blocks else "")
        for d in bad:
            rep.issue(None, "BAD_ANCHOR", d)
    else:
        rep.check("anchor", "Ancrage de la tête de chaîne", "SKIP", "Aucune référence fournie : une troncature en queue de chaîne ne serait pas détectée.")
    if proofs is not None:
        _verify_proofs(chain, proofs, registry, verify, rep)
    else:
        rep.check("proofs", "Preuves d'inclusion de Merkle", "SKIP", "audit_proofs.json non fourni.")
    if legacy_ledger is not None and Path(legacy_ledger).is_file():
        _verify_legacy(chain, Path(legacy_ledger), rep)
    else:
        rep.check("legacy", "Chaîne héritée de l'Étape 5", "SKIP", "ledger.jsonl non fourni.")
    if sources_dir is not None and Path(sources_dir).is_dir():
        _verify_sources(chain, Path(sources_dir), rep)
    else:
        rep.check("sources", "Empreintes des fichiers sources enregistrés", "SKIP", "Dossier sources/ non fourni.")
    rep.stats.update({"network_id": chain.get("network_id"), "genesis_hash": blocks[0].get("hash") if blocks else None,
                      "head_hash": blocks[-1].get("hash") if blocks else None, "quorum": chain.get("quorum"), "authorities": chain.get("authorities")})
    return rep.to_dict(engine)


def verify_extra_chain(chain: dict, keys: dict | None, genesis_hash: str | None, label: str, force_pure: bool = False) -> dict:
    """Vérifie une chaîne SUPPLÉMENTAIRE (ex. rejeu en direct signé par les agents) avec les mêmes clés épinglées ; retourne un contrôle."""
    rep = Report()
    verify, _ = make_verifier(force_pure)
    bad_struct = structure_problem(chain)
    if bad_struct:
        return {"id": "extra:" + label, "label": f"Chaîne supplémentaire « {label} »", "status": "FAIL", "detail": bad_struct, "signers": {}, "issues": []}
    registry = (keys or {}).get("registry", chain.get("registry") or {})
    _verify_genesis(chain, genesis_hash, None, rep)
    _verify_blocks(chain, registry, verify, rep)
    signers: dict[str, int] = {}
    for b in chain.get("blocks", []):
        for t in b.get("transactions", []):
            signers[t["signer_id"]] = signers.get(t["signer_id"], 0) + 1
    bad = [c for c in rep.checks if c["status"] == "FAIL"]
    return {"id": "extra:" + label, "label": f"Chaîne supplémentaire « {label} » ({rep.stats.get('blocks')} blocs, {rep.stats.get('transactions')} transactions)",
            "status": "FAIL" if bad else "PASS", "detail": ("; ".join(c["detail"] for c in bad)[:300]) if bad else "Aucune anomalie. Signataires : " + ", ".join(f"{k} ({v})" for k, v in sorted(signers.items())),
            "signers": signers, "issues": rep.issues[:20]}


# --------------------------------------------------------------------------- ligne de commande
def _load_json(path: Path, required: bool = True):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        if required:
            print(f"ERREUR (code 2) : {path} illisible ou corrompu ({type(e).__name__}: {e})", file=sys.stderr)
            raise SystemExit(2) from None
        if path.is_file():       # un fichier optionnel PRÉSENT mais corrompu est un échec, pas un « non fourni »
            print(f"ERREUR (code 2) : {path} présent mais illisible ({type(e).__name__}: {e})", file=sys.stderr)
            raise SystemExit(2) from None
        return None


def check_manifest(manifest_path: Path, base: Path, rep_checks: list[dict]) -> None:
    man = _load_json(manifest_path)
    bad, ok = [], 0
    for rel, info in man.get("files", {}).items():
        p = base / rel
        if not p.resolve().is_relative_to(base.resolve()) or not p.is_file():
            bad.append(f"{rel} : absent")
        elif file_sha256(p) != info.get("sha256"):
            bad.append(f"{rel} : SHA-256 modifié")
        else:
            ok += 1
    rep_checks.append({"id": "manifest", "label": f"Intégrité des fichiers de l'archive (MANIFEST.json, {len(man.get('files', {}))} fichiers)",
                       "status": "FAIL" if bad else "PASS", "detail": "; ".join(bad[:6]) or f"{ok} fichier(s) conforme(s)."})


def main(argv=None) -> int:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Vérification autonome du ledger DeepTradeSim (aucune dépendance au dashboard).")
    ap.add_argument("--chain", default=str(here / "chain.json"))
    ap.add_argument("--keys", default=str(here / "public_keys.json"))
    ap.add_argument("--genesis", default=str(here / "genesis_hash.txt"))
    ap.add_argument("--proofs", default=str(here / "audit_proofs.json"))
    ap.add_argument("--reference", default=str(here / "reference_hashes.json"))
    ap.add_argument("--manifest", default=str(here / "MANIFEST.json"))
    ap.add_argument("--legacy-ledger", default=str(here / "sources" / "outputs" / "multi_agent" / "base_auto" / "ledger.jsonl"))
    ap.add_argument("--sources-dir", default=str(here / "sources"))
    ap.add_argument("--extra-chain", action="append", default=None, help="chaîne supplémentaire à vérifier (défaut : live_replay/chain_live_replay.json si présent)")
    ap.add_argument("--json", default=None, help="écrit le rapport JSON à cet emplacement")
    ap.add_argument("--pure-python", action="store_true", help="force le vérificateur Ed25519 en Python pur")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    chain = _load_json(Path(a.chain))
    bad = structure_problem(chain)
    if bad:
        print(f"ERREUR (code 2) : chain.json n'a pas la structure attendue : {bad}.", file=sys.stderr)
        return 2
    keys = _load_json(Path(a.keys), required=False)
    gen = Path(a.genesis).read_text(encoding="utf-8").strip() if Path(a.genesis).is_file() else None
    proofs, ref = _load_json(Path(a.proofs), False), _load_json(Path(a.reference), False)
    rep = verify_all(chain, keys, gen, proofs, ref, Path(a.legacy_ledger), Path(a.sources_dir), a.pure_python)
    extras = a.extra_chain if a.extra_chain is not None else [str(here / "live_replay" / "chain_live_replay.json")]
    for ep in extras:
        if Path(ep).is_file():
            ec = _load_json(Path(ep), required=False)
            chk = verify_extra_chain(ec, keys, gen, Path(ep).stem, a.pure_python) if isinstance(ec, dict) and not structure_problem(ec) else {"id": "extra", "label": f"Chaîne supplémentaire {Path(ep).name}", "status": "FAIL", "detail": "Fichier illisible ou structure inattendue."}
            rep["checks"].append(chk)
            for i in chk.pop("issues", []):
                rep["issues"].append({**i, "chain": Path(ep).stem})
            if chk["status"] == "FAIL":
                rep["result"] = "FAIL"
    if Path(a.manifest).is_file():
        extra: list[dict] = []
        check_manifest(Path(a.manifest), Path(a.manifest).parent, extra)
        rep["checks"] = extra + rep["checks"]
        if any(c["status"] == "FAIL" for c in extra):
            rep["result"] = "FAIL"
    else:
        rep["checks"].insert(0, {"id": "manifest", "label": "Intégrité des fichiers de l'archive (MANIFEST.json)", "status": "SKIP", "detail": "MANIFEST.json absent."})
    if a.json:
        Path(a.json).write_text(json.dumps(rep, indent=2, ensure_ascii=False), encoding="utf-8")
    if not a.quiet:
        print(f"DeepTradeSim — vérification du ledger (moteur Ed25519 : {rep['engine']})")
        for c in rep["checks"]:
            print(f"  [{c['status']:<4}] {c['label']}\n         {c['detail']}")
        for i in rep["issues"][:20]:
            print(f"  ! bloc {i['block']} · {i['code']} · {i['detail']}")
        s = rep["stats"]
        print(f"\nBlocs : {s.get('blocks')} · transactions : {s.get('transactions')} · signatures vérifiées : {s.get('signatures_verified')} · tête : {s.get('head_hash')}")
        print(f"RÉSULTAT GLOBAL : {rep['result']}")
    return 0 if rep["result"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
