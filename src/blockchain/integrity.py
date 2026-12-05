"""Intégrité renforcée (audit du 2026-11-27) : corrections C1 à C9.

Modèle de confiance — À LIRE
  * L'historique (chain.json, 983 blocs, 2022-11-03 -> 2026-09-25) est un REJEU (replay) : scellé, jamais réécrit. Son hash de fichier et sa tête
    sont ancrés dans `anchors.log` (journal d'ancres chaîné par hash, append-only).
  * Les nouveaux blocs vivent dans un SEGMENT séparé `live_segment.jsonl` (un bloc par ligne, ajout seulement, verrou + fsync), dont le premier
    bloc a pour previous_hash la tête de chain.json => continuité des hashes sans réécrire l'historique.
  * Les clés privées d'origine ont été perdues (keys/ non livré) : le segment live utilise un NOUVEAU registre de clés (v2), déclaré par une
    transaction KEY_ROTATION. Cette rotation n'est PAS authentifiée cryptographiquement par les anciennes clés (impossible) : elle n'est
    attestée que par l'ancre externe. C'est une limite documentée, pas masquée.
  * Une ancre enregistrée DANS le projet n'est pas indépendante : un attaquant qui réécrit le dossier réécrit aussi anchors.log. L'indépendance
    n'existe que si l'épinglage externe (`export_external_pin`, variable DTS_EXTERNAL_ANCHOR) est conservé HORS du projet. verify_ledger_strict()
    l'indique explicitement (independence = EXTERNAL | IN_PROJECT_ONLY)."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

try:                                    # verrou de fichier : POSIX (fcntl) ou Windows (msvcrt)
    import fcntl
    def _lock(f): fcntl.flock(f, fcntl.LOCK_EX)
    def _unlock(f): fcntl.flock(f, fcntl.LOCK_UN)
except ImportError:                     # pragma: no cover - Windows
    import msvcrt
    def _lock(f): f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_LOCK, 1)
    def _unlock(f): f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

from .block import Block
from .blockchain import DEFAULT_POLICY, Blockchain, ChainError
from .hashing import ZERO_HASH, hash_file, hash_obj
from .merkle_tree import merkle_root
from .signatures import KeyManager, verify_signature
from .transaction import Transaction
from .validation import verify_block

HIST_REL = "outputs/blockchain/chain.json"
LIVE_REL = "outputs/blockchain/live/live_segment.jsonl"
ANCHOR_REL = "outputs/blockchain/anchors/anchors.log"
LEGACY_LEDGERS = ["base_auto", "demo_theta0_auto", "demo_theta0_human", "demo_tight_limits"]
EXTERNAL_ENV = "DTS_EXTERNAL_ANCHOR"
LIVE_FORMAT = "deeptradesim-live-segment/1"
RUN_KINDS = ("REPLAY_HISTORICAL", "REPLAY_FORWARD", "LIVE_DAILY")   # REPLAY_HISTORICAL = blocs 0..982 (implicite, voir ancre baseline)
TS_TOL = 1e-3


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fsync_dir(p: Path):
    try:
        fd = os.open(str(p), os.O_RDONLY); os.fsync(fd); os.close(fd)
    except OSError:
        pass


def _last_line(f) -> str:
    f.seek(0); last = ""
    for line in f:
        if line.strip(): last = line.decode("utf-8")
    return last


def append_line_locked(path: Path, line: str, check_last=None) -> None:
    """Ajout seulement : verrou exclusif, contrôle optionnel de la dernière ligne EXISTANTE (check_last(str)->None|raise), écriture + fsync."""
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "ab+") as f:
        _lock(f)
        try:
            if check_last is not None: check_last(_last_line(f))
            f.seek(0, os.SEEK_END); f.write((line + "\n").encode("utf-8")); f.flush(); os.fsync(f.fileno())
        finally:
            _unlock(f)
    _fsync_dir(path.parent)


# =============================================================================== C1 : journal d'ancres
def read_anchors(path: str | Path) -> list[dict]:
    p = Path(path)
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def verify_anchor_chain(entries: list[dict]) -> list[str]:
    issues, prev = [], ZERO_HASH
    for i, e in enumerate(entries):
        body = {k: e[k] for k in ("seq", "utc", "prev_anchor_hash", "payload")}
        if e.get("seq") != i: issues.append(f"ancre #{i}: seq={e.get('seq')}")
        if e.get("prev_anchor_hash") != prev: issues.append(f"ancre #{i}: prev_anchor_hash rompu")
        if e.get("anchor_hash") != hash_obj(body): issues.append(f"ancre #{i}: anchor_hash ≠ recalcul")
        prev = e.get("anchor_hash")
    return issues


def append_anchor(path: str | Path, payload: dict) -> dict:
    path = Path(path); entries = read_anchors(path)
    if verify_anchor_chain(entries): raise ChainError("Journal d'ancres corrompu : ajout refusé.")
    prev = entries[-1]["anchor_hash"] if entries else ZERO_HASH
    body = {"seq": len(entries), "utc": utc_now(), "prev_anchor_hash": prev, "payload": payload}
    rec = {**body, "anchor_hash": hash_obj(body)}

    def chk(last: str):
        if (json.loads(last)["anchor_hash"] if last else ZERO_HASH) != prev: raise ChainError("Course d'écriture : le journal d'ancres a changé.")
    append_line_locked(path, json.dumps(rec, sort_keys=True, separators=(",", ":")), chk)
    return rec


def export_external_pin(root: str | Path, out_path: str | Path) -> dict:
    """Écrit l'épinglage externe (UNE ligne) à conserver HORS du projet (autre dépôt/machine/e-mail) : hash de la dernière ancre + hauteur + tête."""
    root = Path(root); e = read_anchors(root / ANCHOR_REL)[-1]; pl = e["payload"]
    pin = {"anchor_seq": e["seq"], "anchor_hash": e["anchor_hash"], "height": pl["height"], "head_hash": pl["head_hash"], "utc": e["utc"],
           "note": "Copier HORS du projet. Définir DTS_EXTERNAL_ANCHOR=<chemin> pour que la vérification l'exige."}
    Path(out_path).parent.mkdir(parents=True, exist_ok=True); Path(out_path).write_text(json.dumps(pin, indent=1, sort_keys=True), encoding="utf-8")
    return pin


# =============================================================================== segment live (C4)
def registry_sha(registry: dict) -> str:
    return hash_obj(dict(sorted(registry.items())))


def load_hist(root: str | Path) -> Blockchain:
    return Blockchain.from_dict(json.loads((Path(root) / HIST_REL).read_text(encoding="utf-8")))


def load_live_segment(root: str | Path) -> tuple[dict | None, list[Block]]:
    p = Path(root) / LIVE_REL
    if not p.exists(): return None, []
    lines = [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]
    if not lines or lines[0].get("record") != "SEGMENT_HEADER": raise ChainError("Segment live sans en-tête.")
    return lines[0], [Block.from_dict(x["block"]) for x in lines[1:] if x.get("record") == "BLOCK"]


def combined_blocks(root: str | Path) -> tuple[list[Block], dict | None, Blockchain]:
    h = load_hist(root); hdr, live = load_live_segment(root)
    return list(h.blocks) + live, hdr, h


def _make_header(parent: Blockchain, registry_v2: dict, authorities: list[str], reason: str) -> dict:
    body = {"record": "SEGMENT_HEADER", "format": LIVE_FORMAT, "created_utc": utc_now(),
            "parent": {"file": HIST_REL, "height": len(parent.blocks), "head_hash": parent.head.hash, "genesis_hash": parent.blocks[0].hash,
                       "registry_v1_sha256": registry_sha(parent.registry)},
            "registry": dict(registry_v2), "authorities": list(authorities),
            "key_rotation": {"reason": reason, "old_registry_sha256": registry_sha(parent.registry), "new_registry_sha256": registry_sha(registry_v2),
                             "authenticated_by_old_keys": False,
                             "attestation": "ancre externe uniquement (les clés privées d'origine ne sont pas disponibles)"}}
    return {**body, "header_hash": hash_obj(body)}


class LiveWriter:
    """Écrivain du segment live : transactions signées -> bloc signé -> ajout append-only vérifié. Aucun accès aux anciens blocs."""

    def __init__(self, root: str | Path, km: KeyManager, authority: str = "authority1"):
        self.root = Path(root); self.km, self.authority = km, authority
        blocks, hdr, hist = combined_blocks(root)
        if hdr is None: raise ChainError("Segment live absent : lancer d'abord la cérémonie d'initialisation (init_live_segment).")
        self.header, self.registry, self.authorities = hdr, hdr["registry"], hdr["authorities"]
        for k, pub in self.registry.items():                       # C7 : les clés privées chargées doivent correspondre au registre publié
            if not km.has(k) or km.public(k) != pub: raise ChainError(f"Clé privée '{k}' absente ou différente du registre v2 : arrêt (pas de nouvelle identité silencieuse).")
        self.head = blocks[-1]; self.pending: list[Transaction] = []
        self._nonce = max(t.nonce for b in blocks for t in b.transactions)

    def add(self, tx_type: str, cycle_id: str, event_date: str, payload: dict, signer: str) -> Transaction:
        pol = DEFAULT_POLICY
        if signer not in self.registry: raise ChainError(f"Signataire inconnu : {signer}")
        if tx_type in pol and signer not in pol[tx_type]: raise ChainError(f"{signer} non autorisé pour {tx_type}")
        self._nonce += 1
        tx = Transaction(tx_type, str(cycle_id), str(event_date), payload, signer, time.time(), self._nonce)
        tx.signature = self.km.sign(signer, tx.tx_hash); self.pending.append(tx); return tx

    def seal(self, meta: dict) -> Block | None:
        if not self.pending: return None
        if meta.get("run_kind") not in RUN_KINDS: raise ChainError(f"run_kind obligatoire dans {RUN_KINDS}")
        ts = max(time.time(), self.head.timestamp + 1e-6)
        b = Block.build(self.head.index + 1, ts, self.head.hash, self.pending, {"round": 0, "network_id": "deeptradesim-permissioned", **meta}, self.authority)
        b.signature = self.km.sign(self.authority, b.hash)
        rep = verify_block(b, self.head, self.registry, [], 0, self.authorities, policy=DEFAULT_POLICY)
        if not rep.ok: raise ChainError(f"Bloc live rejeté avant écriture : {rep.issues[:2]}")
        prev_hash = self.head.hash

        def chk(last: str):                                         # la dernière ligne sur disque doit être exactement la tête mémoire
            disk = json.loads(last)["block"]["hash"] if last and json.loads(last).get("record") == "BLOCK" else None
            if disk is not None and disk != prev_hash: raise ChainError("Tête sur disque ≠ tête mémoire : écriture refusée (concurrence ou altération).")
        append_line_locked(self.root / LIVE_REL, json.dumps({"record": "BLOCK", "block": b.to_dict()}, sort_keys=True, separators=(",", ":")), chk)
        self.head, self.pending = b, []; return b


def init_live_segment(root: str | Path, keys_dir: str | Path, reason: str, signer_ids: list[str]) -> dict:
    """Cérémonie UNIQUE (refuse si le segment existe) : génère le registre v2, écrit l'en-tête, scelle le bloc 983 (KEY_ROTATION)."""
    root = Path(root)
    if (root / LIVE_REL).exists(): raise ChainError("Segment live déjà initialisé : jamais réinitialisé.")
    parent = load_hist(root)
    if not parent.verify().ok: raise ChainError("Historique invalide : cérémonie refusée.")
    km = KeyManager(keys_dir); reg = {k: km.generate(k, persist=True) for k in signer_ids}
    hdr = _make_header(parent, reg, ["authority1"], reason)
    append_line_locked(root / LIVE_REL, json.dumps(hdr, sort_keys=True, separators=(",", ":")))
    w = LiveWriter(root, km)
    w.add("KEY_ROTATION", "KEY_ROTATION_V2", "report", {"reason": reason, **hdr["key_rotation"], "parent_head_hash": parent.head.hash,
          "parent_height": len(parent.blocks), "registry_v2": reg}, "coordinator")
    w.seal({"run_kind": "LIVE_DAILY", "experiment_id": "key_rotation", "note": "rotation de clés — non authentifiée par les anciennes clés"})
    return hdr


# =============================================================================== C1/C5 : ancres
def _legacy_heads(root: Path) -> dict:
    from ..trading.ledger import AuditLedger
    out = {}
    for n in LEGACY_LEDGERS:
        p = root / "outputs/multi_agent" / n / "ledger.jsonl"
        if p.exists():
            led = AuditLedger.load(p); ok, bad = led.verify()
            out[n] = {"blocks": len(led.blocks), "head_hash": led.blocks[-1]["hash"], "valid": ok, "sha256": hash_file(p)}
    return out


def build_anchor_payload(root: str | Path, kind: str, extra: dict | None = None, sealed_files: dict | None = None) -> dict:
    root = Path(root); blocks, hdr, hist = combined_blocks(root)
    pl = {"kind": kind, "height": len(blocks), "head_hash": blocks[-1].hash, "genesis_hash": blocks[0].hash,
          "segments": {"historical": {"file": HIST_REL, "n_blocks": len(hist.blocks), "head_hash": hist.head.hash, "sha256": hash_file(root / HIST_REL),
                                      "era": "REPLAY_HISTORICAL"},
                       "live": {"file": LIVE_REL, "n_blocks": len(blocks) - len(hist.blocks), "header_hash": hdr["header_hash"] if hdr else None}},
          "registries": {"v1": registry_sha(hist.registry), "v2": registry_sha(hdr["registry"]) if hdr else None},
          "legacy_ledgers": _legacy_heads(root)}
    if sealed_files is not None: pl["sealed_files"] = sealed_files
    if extra: pl.update(extra)
    return pl


def seal_files(root: str | Path, rels: list[str]) -> dict:
    root = Path(root); out = {}
    for r in rels:
        p = root / r
        if p.exists(): out[r] = hash_file(p)
    return out


def make_read_only(root: str | Path, rels: list[str]) -> None:
    """Défense en profondeur (pas une garantie) : retire le droit d'écriture sur les fichiers scellés."""
    for r in rels:
        try: os.chmod(Path(root) / r, 0o444)
        except OSError: pass


# =============================================================================== C3/C9 : vérification stricte
class Report:
    def __init__(self): self.checks: list[dict] = []

    def add(self, name: str, status: str, detail: str = ""): self.checks.append({"check": name, "status": status, "detail": detail})

    @property
    def ok(self) -> bool: return not any(c["status"] == "FAIL" for c in self.checks)

    def to_dict(self) -> dict:
        return {"ok": self.ok, "n_fail": sum(c["status"] == "FAIL" for c in self.checks), "n_warn": sum(c["status"] == "WARN" for c in self.checks),
                "checks": self.checks}

    def text(self) -> str:
        return "\n".join(f"[{c['status']:4}] {c['check']}" + (f" — {c['detail']}" if c["detail"] else "") for c in self.checks)


def strict_extra_issues(blocks: list[Block]) -> dict[str, list[str]]:
    """C3 : contrôles que verify_block ne fait pas (inter-blocs)."""
    seen, out = {}, {"duplicate_tx": [], "nonce": [], "timestamp": [], "created_at": [], "event_date": []}
    last_nonce, last_ts, last_date = 0, -1.0, ""
    for b in blocks:
        if b.index and b.timestamp + TS_TOL < last_ts: out["timestamp"].append(f"bloc {b.index}")
        if b.index: last_ts = max(last_ts, b.timestamp)
        for t in b.transactions:
            if t.tx_hash in seen: out["duplicate_tx"].append(f"bloc {b.index} = bloc {seen[t.tx_hash]}")
            seen[t.tx_hash] = b.index
            if t.nonce <= last_nonce: out["nonce"].append(f"bloc {b.index} nonce {t.nonce} ≤ {last_nonce}")
            last_nonce = max(last_nonce, t.nonce)
            if b.index and t.created_at > b.timestamp + TS_TOL: out["created_at"].append(f"bloc {b.index}")
            ed = t.event_date
            if len(ed) == 10 and ed[:2] == "20":
                if ed < last_date: out["event_date"].append(f"bloc {b.index} {ed} < {last_date}")
                last_date = max(last_date, ed)
    return out


def verify_ledger_strict(root: str | Path, external_pin: str | Path | None = None) -> Report:
    """Vérification COMPLÈTE exigée à chaque exécution. FAIL = intégrité compromise ; WARN = observation/limite connue ; PASS = ok."""
    root = Path(root); R = Report()
    # --- 1. journal d'ancres
    try: anchors = read_anchors(root / ANCHOR_REL)
    except Exception as e: R.add("anchors.log lisible", "FAIL", str(e)); return R
    if not anchors: R.add("anchors.log présent", "FAIL", "aucune ancre : l'historique n'est pas ancré"); return R
    iss = verify_anchor_chain(anchors); R.add("journal d'ancres chaîné par hash", "FAIL" if iss else "PASS", "; ".join(iss) or f"{len(anchors)} ancres")
    last = anchors[-1]
    # --- 2. épinglage externe
    pin_path = external_pin or os.environ.get(EXTERNAL_ENV)
    independence = "IN_PROJECT_ONLY"
    if pin_path:
        try:
            pin = json.loads(Path(pin_path).read_text(encoding="utf-8")); i = pin["anchor_seq"]
            ok = i < len(anchors) and anchors[i]["anchor_hash"] == pin["anchor_hash"]
            R.add("ancre EXTERNE épinglée retrouvée dans le journal", "PASS" if ok else "FAIL",
                  f"seq {i}" if ok else "l'ancre épinglée hors projet est absente/modifiée : réécriture ou troncature probable")
            if ok: independence = "EXTERNAL"
        except Exception as e: R.add("ancre EXTERNE épinglée", "FAIL", f"illisible : {e}")
    else: R.add("ancre EXTERNE épinglée", "WARN", f"aucune ({EXTERNAL_ENV} non défini) : sans copie hors projet, un attaquant qui réécrit tout le dossier n'est PAS détecté")
    R.add("indépendance de l'ancre", "PASS" if independence == "EXTERNAL" else "WARN", independence)
    # --- 3. fichiers scellés
    sealed = anchors[0]["payload"].get("sealed_files", {}); bad = []
    for rel, h in sealed.items():
        p = root / rel
        if not p.exists(): bad.append(f"{rel}: ABSENT")
        elif hash_file(p) != h: bad.append(f"{rel}: MODIFIÉ")
    R.add(f"fichiers historiques scellés ({len(sealed)}) inchangés", "FAIL" if bad else "PASS", "; ".join(bad[:6]) or "SHA-256 identiques à la baseline")
    # --- 4. chaîne historique
    try: blocks, hdr, hist = combined_blocks(root)
    except Exception as e: R.add("chargement des segments", "FAIL", str(e)); return R
    nh = len(hist.blocks)
    R.add("registre v1 == ancre", "PASS" if registry_sha(hist.registry) == anchors[0]["payload"]["registries"]["v1"] else "FAIL")
    R.add("genesis == ancre", "PASS" if blocks[0].hash == anchors[0]["payload"]["genesis_hash"] else "FAIL")
    rep = hist.verify(); R.add("historique : SHA-256, previous_hash, Merkle, signatures, autorité (983 blocs)", "PASS" if rep.ok else "FAIL",
                               "" if rep.ok else f"{sorted(rep.codes())} bloc {rep.first_bad_block}")
    ex = strict_extra_issues(list(hist.blocks))
    for k, v in ex.items():
        if v: R.add(f"historique : contrôle inter-blocs '{k}'", "WARN", f"{len(v)} observation(s) historiques non modifiables, ex. {v[0]}")
    # --- 5. segment live
    if hdr is not None:
        hb = {k: v for k, v in hdr.items() if k != "header_hash"}
        R.add("segment live : en-tête intact", "PASS" if hdr["header_hash"] == hash_obj(hb) else "FAIL")
        R.add("segment live : parent == tête de chain.json", "PASS" if hdr["parent"]["head_hash"] == hist.head.hash and hdr["parent"]["height"] == nh else "FAIL")
        R.add("registre v2 == ancre", "PASS" if registry_sha(hdr["registry"]) == last["payload"]["registries"]["v2"] else "FAIL")
        live = blocks[nh:]; vr = []
        for k, b in enumerate(live):
            prev = blocks[nh + k - 1]
            r = verify_block(b, prev, hdr["registry"], [], 0, hdr["authorities"], policy=DEFAULT_POLICY)
            if not r.ok: vr.append(f"bloc {b.index}: {sorted(r.codes())}")
            if b.metadata.get("run_kind") not in RUN_KINDS: vr.append(f"bloc {b.index}: run_kind absent")
        R.add(f"segment live : {len(live)} blocs (hash, lien, Merkle, signatures v2, autorité, run_kind)", "FAIL" if vr else "PASS", "; ".join(vr[:3]))
        exl = strict_extra_issues(blocks[nh - 1:])
        for k, v in exl.items(): R.add(f"segment live : contrôle inter-blocs '{k}'", "FAIL" if v else "PASS", "; ".join(v[:3]))
        link = bool(live) and live[0].previous_hash == hist.head.hash
        R.add("continuité chain.json -> segment live (previous_hash)", "PASS" if link or not live else "FAIL")
    # --- 6. préfixe de chaque ancre (troncature / réécriture / réordonnancement)
    badp = []
    for a in anchors:
        h, hh = a["payload"]["height"], a["payload"]["head_hash"]
        if len(blocks) < h: badp.append(f"ancre {a['seq']}: chaîne plus courte ({len(blocks)} < {h}) => TRONCATURE")
        elif blocks[h - 1].hash != hh: badp.append(f"ancre {a['seq']}: bloc {h - 1} ≠ hash ancré")
    R.add("préfixe de chaîne conforme à TOUTES les ancres", "FAIL" if badp else "PASS", "; ".join(badp[:3]) or f"hauteur {len(blocks)}, dernière ancre à {last['payload']['height']}")
    if len(blocks) > last["payload"]["height"]:
        R.add("blocs postérieurs à la dernière ancre", "WARN", f"{len(blocks) - last['payload']['height']} bloc(s) non encore ancré(s)")
    # --- 7. ledgers legacy
    badl = []
    for n, v in last["payload"].get("legacy_ledgers", {}).items():
        p = root / "outputs/multi_agent" / n / "ledger.jsonl"
        if not p.exists() or hash_file(p) != v["sha256"]: badl.append(n)
    R.add("ledgers legacy (Stage 5) conformes aux ancres", "FAIL" if badl else "PASS", ", ".join(badl))
    return R
