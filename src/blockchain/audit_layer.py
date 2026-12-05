"""Couche d'audit Blockchain : interface compatible AuditLedger (append/events/verify/save/load/__len__) branchable dans AgentCoordinator.

Le moteur de trading ne dépend JAMAIS de la blockchain : toute erreur d'enregistrement/scellement est capturée, comptée, et la transaction reste dans une
file d'attente locale (mempool persistable) rejouée par `flush()` — mode local dégradé documenté."""
from __future__ import annotations

import time
from pathlib import Path

from ..trading.ledger import AuditLedger
from .blockchain import Blockchain, ChainError
from .hashing import hash_file, hash_obj
from .persistence import load_chain, save_chain, save_pending_queue
from .signatures import KeyManager
from .transaction import LEGACY_MAP
from .validation import verify_block

AGENT_KEYS = ["prediction_agent", "strategy_agent", "risk_agent", "execution_agent", "portfolio", "coordinator", "human_reviewer", "backtest_engine", "migration"]
SEAL_ON = {"EXECUTION_RESULT", "CYCLE_ERROR", "EXPERIMENT_STARTED", "EXPERIMENT_STOPPED", "HUMAN_REVIEW_REQUESTED"}


def _r(x, n=8):
    return round(x, n) if isinstance(x, float) else x


def events_to_txs(event_type: str, payload: dict, model_version: str = "unknown") -> list[tuple[str, str, dict]]:
    """Traduit un événement Stage 5 en transactions COMPACTES : (tx_type, signer_id, payload). Le JSON complet n'est pas stocké : payload_hash l'ancre."""
    ph = hash_obj(payload); p = payload
    if event_type == "PREDICTION_GENERATED":
        return [("PREDICTION", "prediction_agent", {"payload_hash": ph, "prediction_ref": ph[:16], "model_kind": p.get("model_kind"), "model_version": model_version,
                 "n_members": p.get("n_members"), "predicted_return": _r(p.get("predicted_return")), "seed_dispersion_std": _r(p.get("seed_dispersion_std")),
                 "status": p.get("status"), "prediction_timestamp": p.get("decision_date")})]
    if event_type == "DECISION_GENERATED":
        return [("STRATEGY_DECISION", "strategy_agent", {"payload_hash": ph, "action": p.get("action"), "reference_price": _r(p.get("reference_price")),
                 "proposed_shares": p.get("proposed_shares"), "proposed_notional": _r(p.get("proposed_notional")), "decision_timestamp": p.get("cycle_id")})]
    if event_type == "RISK_EVALUATED":
        ch = p.get("checks") or []
        return [("RISK_EVALUATION", "risk_agent", {"payload_hash": ph, "status": p.get("status"), "action": p.get("action"), "reasons": list(p.get("reasons") or [])[:6],
                 "n_checks": len(ch), "n_failed": sum(1 for c in ch if not c.get("passed", True)), "slices": [[s.get("side"), s.get("shares")] for s in (p.get("slices") or [])]})]
    if event_type in ("HUMAN_REVIEW_REQUESTED", "HUMAN_DECISION"):
        return [("HUMAN_REVIEW", "human_reviewer" if event_type == "HUMAN_DECISION" else "coordinator",
                 {"payload_hash": ph, "stage": event_type, "approved": p.get("approved"), "reviewer": p.get("reviewer"), "order_hash": p.get("order_hash")})]
    if event_type == "EXECUTION_RESULT":
        fills = [{k: _r(f.get(k)) for k in ("side", "shares", "price", "fee", "slippage_cost")} for f in (p.get("fills") or [])]
        out = []
        if fills: out.append(("ORDER_SUBMITTED", "execution_agent", {"payload_hash": ph, "orders": [[f["side"], f["shares"]] for f in fills]}))
        out.append(("ORDER_EXECUTED", "execution_agent", {"payload_hash": ph, "status": p.get("status"), "reason": p.get("reason"), "fills": fills, "total_shares": p.get("total_shares"),
                    "total_fees": _r(p.get("total_fees")), "total_slippage_cost": _r(p.get("total_slippage_cost"))}))
        out.append(("PORTFOLIO_UPDATE", "portfolio", {"payload_hash": ph, "cash": _r(p.get("cash_after")), "shares": p.get("shares_after"), "portfolio_value": _r(p.get("value_after"))}))
        return out
    if event_type == "CYCLE_ERROR": return [("CYCLE_ERROR", "coordinator", {"payload_hash": ph, "error": str(p.get("error"))[:300]})]
    if event_type == "EXPERIMENT_STARTED":
        return [("EXPERIMENT_STARTED", "coordinator", {"payload_hash": ph, "strategy_config_hash": p.get("hash"), "genesis": bool(p.get("genesis")), "backtest": bool(p.get("backtest"))})]
    if event_type == "EXPERIMENT_STOPPED": return [("EXPERIMENT_FINISHED", "coordinator", {"payload_hash": ph, "reason": p.get("reason"), "cycles": p.get("cycles")})]
    return [(LEGACY_MAP.get(event_type, "LEGACY_MIGRATION"), "coordinator", {"payload_hash": ph})]


class BlockchainAuditLayer:
    """Enregistre les événements d'agents sur la blockchain ; un bloc par « frontière de cycle » (SEAL_ON) ou tous les `max_buffer` événements."""

    def __init__(self, chain: Blockchain, proposer: str | None = None, experiment_id: str = "exp", model_version: str = "unknown", network=None,
                 max_buffer: int = 200, queue_path: str | Path | None = None, signer_override: str | None = None):
        self.chain, self.proposer, self.experiment_id, self.model_version = chain, proposer or chain.authorities[0], experiment_id, model_version
        self.network, self.max_buffer, self.queue_path, self.signer_override = network, max_buffer, queue_path, signer_override
        self.n_events, self.errors, self._buf, self.seal_times = 0, [], 0, []

    def record(self, date, cycle_id, event_type, payload, extra: dict | None = None) -> list:
        """Ne lève JAMAIS : en cas d'échec, l'erreur est tracée dans self.errors et le moteur continue."""
        txs = []
        try:
            for tx_type, signer, pl in events_to_txs(event_type, payload, self.model_version):
                pl = {**pl, "experiment_id": self.experiment_id, **(extra or {})}
                tx = self.chain.add_transaction(tx_type, cycle_id, str(date), pl, self.signer_override or signer)
                if self.network: self.network.broadcast_tx(tx)
                txs.append(tx); self._buf += 1
            self.n_events += 1
            if event_type in SEAL_ON or self._buf >= self.max_buffer: self.seal()
        except Exception as e:  # noqa: BLE001 — isolation volontaire du moteur de trading
            self.errors.append(f"{type(e).__name__}: {e}"); self._persist_queue()
        return txs

    def add(self, tx_type, cycle_id, date, payload, signer) -> object:
        """Ajoute une transaction (diffusée aux nœuds si réseau)."""
        tx = self.chain.add_transaction(tx_type, cycle_id, str(date), payload, signer)
        if self.network: self.network.broadcast_tx(tx)
        return tx

    def seal(self) -> int:
        """Crée un bloc (local, ou tour de consensus si réseau). Retourne le nombre de blocs ajoutés ; échec => file d'attente conservée."""
        t0 = time.perf_counter(); n = 0
        try:
            if self.network:
                blocks = self.network.run_until_empty(); n = len(blocks); done = {t.tx_hash for b in blocks for t in b.transactions}
                self.chain.mempool = [t for t in self.chain.mempool if t.tx_hash not in done]     # file client purgée des tx finalisées par le réseau
            else:
                while self.chain.mempool: self.chain.create_block(self.proposer); n += 1
            self._buf = 0
        except Exception as e:  # noqa: BLE001
            self.errors.append(f"seal: {type(e).__name__}: {e}"); self._persist_queue()
        self.seal_times.append(time.perf_counter() - t0); return n

    def flush(self) -> int:
        """Rejoue la file d'attente après rétablissement (réseau revenu, etc.)."""
        return self.seal()

    @property
    def queue_size(self) -> int: return len(self.chain.mempool)

    def _persist_queue(self):
        if self.queue_path:
            try: save_pending_queue(self.chain.mempool, self.queue_path)
            except OSError: pass

    # ---- interface AuditLedger-compatible
    def append(self, date, cycle_id, event_type, payload): self.record(date, cycle_id, event_type, payload); return {}
    def verify(self): r = self.chain.verify(); return r.ok, r.first_bad_block
    def events(self, event_type=None, cycle_id=None):
        return [x["tx"].to_dict() for x in self.chain.search(tx_type=event_type, cycle_id=cycle_id)]
    def __len__(self): return self.chain.n_transactions
    def save(self, path): save_chain(self.chain, path)


class DualLedger:
    """Écrit à la fois dans l'AuditLedger legacy (Stage 5, fichiers existants inchangés) ET dans la blockchain. Branchable : AgentCoordinator(ledger=DualLedger(...))."""

    def __init__(self, layer: BlockchainAuditLayer, legacy: AuditLedger | None = None):
        self.legacy, self.layer = legacy or AuditLedger(), layer

    def append(self, date, cycle_id, event_type, payload):
        b = self.legacy.append(date, cycle_id, event_type, payload)             # source de vérité historique : lève si type inconnu (comportement inchangé)
        self.layer.record(date, cycle_id, event_type, payload, {"legacy_index": b["index"], "legacy_hash": b["hash"]}); return b

    def verify(self):
        ok1, i1 = self.legacy.verify(); ok2, i2 = self.layer.verify(); return ok1 and ok2, i1 if not ok1 else i2

    def events(self, event_type=None, cycle_id=None): return self.legacy.events(event_type, cycle_id)
    def save(self, path): self.legacy.save(path)
    def __len__(self): return len(self.legacy)
    @property
    def blocks(self): return self.legacy.blocks


# ------------------------------------------------------------------ migration contrôlée de l'AuditLedger Stage 5
def migrate_legacy_ledger(layer: BlockchainAuditLayer, legacy_path: str | Path, strict: bool = True) -> dict:
    """Vérifie la chaîne SHA-256 legacy PUIS rejoue chaque événement en transactions (signées par 'migration'), 1 bloc par cycle.
    Chaque transaction porte legacy_index/legacy_hash : la correspondance est vérifiable par verify_migration(). Le fichier legacy n'est jamais modifié.
    Note : la signature 'migration' atteste la MIGRATION, pas l'authenticité de l'événement original (les événements Stage 5 n'étaient pas signés)."""
    legacy_path = Path(legacy_path); led = AuditLedger.load(legacy_path); ok, bad = led.verify()
    if not ok and strict: raise ChainError(f"Ledger legacy corrompu au bloc {bad} : migration refusée.")
    layer.signer_override = "migration"; t0 = time.perf_counter(); cur = None
    for b in led.blocks:
        if b["index"] == 0: continue                                              # genesis legacy : ancré par legacy_head_hash
        if cur is not None and b["cycle_id"] != cur: layer.seal()
        cur = b["cycle_id"]
        layer.record(b["date"], b["cycle_id"], b["type"], b["payload"], {"legacy_index": b["index"], "legacy_hash": b["hash"], "migrated": True})
    layer.seal(); layer.signer_override = None
    anchor = layer.add("LEGACY_MIGRATION", "MIGRATION", led.blocks[-1]["date"], {
        "experiment_id": layer.experiment_id, "source_file": legacy_path.name, "source_sha256": hash_file(legacy_path), "legacy_blocks": len(led.blocks),
        "legacy_head_hash": led.blocks[-1]["hash"], "legacy_chain_valid": ok}, "migration")
    layer.seal()
    return {"legacy_blocks": len(led.blocks), "legacy_valid": ok, "transactions": layer.chain.n_transactions, "blocks": layer.chain.height, "seconds": time.perf_counter() - t0,
            "anchor_tx": anchor.tx_hash}


def verify_migration(chain: Blockchain, legacy_path: str | Path, experiment_id: str | None = None) -> dict:
    """Compare chaîne legacy (recalculée) et transactions migrées : chaque legacy_hash doit exister, être inchangé, et payload_hash == SHA-256(payload legacy)."""
    led = AuditLedger.load(legacy_path); ok, bad = led.verify(); by = {b["index"]: b for b in led.blocks}; seen, mism = set(), []
    for x in chain.search(experiment_id=experiment_id):
        pl = x["tx"].payload; li = pl.get("legacy_index")
        if li is None: continue
        b = by.get(li); seen.add(li)
        if b is None or b["hash"] != pl.get("legacy_hash") or hash_obj(b["payload"]) != pl.get("payload_hash"): mism.append(li)
    missing = sorted(set(by) - {0} - seen)
    return {"legacy_chain_valid": ok, "events_matched": len(seen) - len(mism), "mismatches": mism, "missing": missing, "complete": ok and not mism and not missing}


# ------------------------------------------------------------------ rapports de backtesting
REPORT_ROLES = {"outputs/backtesting/performance_metrics.csv": "performance_metrics", "outputs/backtesting/equity_curve.csv": "equity_curve",
                "outputs/backtesting/trades.csv": "trades", "outputs/backtesting/decisions.csv": "decisions", "outputs/backtesting/benchmark_comparison.csv": "benchmark_comparison",
                "outputs/backtesting/risk_profile.csv": "risk_profile", "reports/06_backtesting_report.md": "backtesting_report",
                "config/backtesting.yaml": "backtesting_config", "config/trading.yaml": "strategy_config"}


def register_backtest_report(layer: BlockchainAuditLayer, root: str | Path, experiment_id: str, files: dict | None = None, extra_files: dict | None = None) -> dict:
    """Ancre sur la blockchain les empreintes SHA-256 des fichiers du backtest (les données restent dans les fichiers, pas dans les blocs)."""
    root = Path(root); files = {**(files or REPORT_ROLES), **(extra_files or {})}; reg = {}
    layer.signer_override = None; ch = layer.chain
    layer.add("EXPERIMENT_STARTED", experiment_id, "report", {"experiment_id": experiment_id, "kind": "report_registration"}, "backtest_engine")
    for rel, role in files.items():
        p = root / rel
        if not p.exists(): continue
        h = hash_file(p); reg[role] = h
        layer.add("REPORT_HASH", experiment_id, "report", {"experiment_id": experiment_id, "role": role, "path": rel, "sha256": h, "size": p.stat().st_size}, "backtest_engine")
    layer.add("EXPERIMENT_FINISHED", experiment_id, "report", {"experiment_id": experiment_id, "kind": "report_registration",
        "strategy_config_hash": reg.get("strategy_config"), "performance_metrics_hash": reg.get("performance_metrics"), "backtesting_report_hash": reg.get("backtesting_report"),
        "n_files": len(reg)}, "backtest_engine")
    layer.seal(); return reg


def verify_report(chain: Blockchain, root: str | Path, rel_path: str) -> dict:
    """Compare le fichier actuel à la dernière empreinte enregistrée : MATCH | MODIFIED | NOT_REGISTERED | MISSING_FILE."""
    recs = [x["tx"] for x in chain.search(tx_type="REPORT_HASH") if x["tx"].payload.get("path") == rel_path]
    if not recs: return {"path": rel_path, "status": "NOT_REGISTERED"}
    last = recs[-1]; p = Path(root) / rel_path
    if not p.exists(): return {"path": rel_path, "status": "MISSING_FILE", "tx_hash": last.tx_hash}
    cur = hash_file(p)
    return {"path": rel_path, "status": "MATCH" if cur == last.payload["sha256"] else "MODIFIED", "registered": last.payload["sha256"], "current": cur, "tx_hash": last.tx_hash}


# ------------------------------------------------------------------ preuves d'audit exportables
def export_audit_proofs(chain: Blockchain, path: str | Path, tx_hashes: list[str] | None = None, limit: int | None = 50, **search) -> dict:
    import json
    sel = [x["tx"].tx_hash for x in chain.search(**search)] if tx_hashes is None else tx_hashes
    if limit: sel = sel[:limit]
    doc = {"format": "deeptradesim-audit-proofs/1", "network_id": chain.network_id, "chain_height": chain.height, "head_hash": chain.head.hash,
           "genesis_hash": chain.blocks[0].hash, "registry": {k: v for k, v in chain.registry.items()}, "chain_verification": chain.verify().to_dict(),
           "proofs": [chain.inclusion_proof(h) for h in sel]}
    Path(path).parent.mkdir(parents=True, exist_ok=True); Path(path).write_text(json.dumps(doc, indent=1, sort_keys=True)); return doc


def verify_proof_document(doc: dict, trusted_registry: dict | None = None) -> list[dict]:
    """Vérification INDÉPENDANTE (sans la chaîne) : hash de tx, signature, preuve de Merkle jusqu'à la racine, hash d'en-tête, signature du proposeur."""
    from .block import BLOCK_VERSION
    from .merkle_tree import verify_proof
    from .signatures import verify_signature
    from .transaction import Transaction
    reg = trusted_registry if trusted_registry is not None else doc["registry"]; res = []
    for p in doc["proofs"]:
        t = Transaction.from_dict(p["tx"]); h = p["block_header"]
        checks = {"tx_hash": t.tx_hash == p["tx"]["tx_hash"], "tx_signature": t.verify_signature(reg),
                  "merkle_inclusion": verify_proof(t.tx_hash, p["merkle_proof"], p["merkle_root"]), "root_in_header": h["merkle_root"] == p["merkle_root"],
                  "header_hash": hash_obj(h) == p["block_hash"],
                  "proposer_signature": (p["block_index"] == 0) or verify_signature(reg.get(p["proposer"], ""), p["block_hash"], p["block_signature"]) if reg.get(p["proposer"]) else False}
        res.append({"tx_hash": t.tx_hash, "block": p["block_index"], "valid": all(checks.values()), **checks})
    return res


def models_fingerprint(model_dir: str | Path) -> str:
    """Empreinte SHA-256 de l'ensemble des checkpoints d'un dossier (version du modèle utilisée pour les prédictions)."""
    d = Path(model_dir); fs = sorted(p for p in d.rglob("*") if p.is_file())
    return hash_obj({p.relative_to(d).as_posix(): hash_file(p) for p in fs})[:32] if fs else "no-checkpoints"
