"""Transaction = événement DeepTradeSim signé. La charge utile est COMPACTE : champs clés + payload_hash (SHA-256 du JSON complet
conservé dans les fichiers du projet) — les données volumineuses ne sont pas stockées on-chain."""
from __future__ import annotations

from dataclasses import dataclass, field

from .hashing import canonical, hash_obj
from .signatures import verify_signature

TX_TYPES = ("PREDICTION", "STRATEGY_DECISION", "RISK_EVALUATION", "HUMAN_REVIEW", "ORDER_SUBMITTED", "ORDER_EXECUTED", "PORTFOLIO_UPDATE",
            "CYCLE_ERROR", "EXPERIMENT_STARTED", "EXPERIMENT_FINISHED", "REPORT_HASH", "GENESIS", "LEGACY_MIGRATION", "KEY_ROTATION", "DAILY_RUN")
LEGACY_MAP = {"PREDICTION_GENERATED": "PREDICTION", "DECISION_GENERATED": "STRATEGY_DECISION", "RISK_EVALUATED": "RISK_EVALUATION",
              "HUMAN_REVIEW_REQUESTED": "HUMAN_REVIEW", "HUMAN_DECISION": "HUMAN_REVIEW", "EXECUTION_RESULT": "ORDER_EXECUTED",
              "CYCLE_ERROR": "CYCLE_ERROR", "EXPERIMENT_STARTED": "EXPERIMENT_STARTED", "EXPERIMENT_STOPPED": "EXPERIMENT_FINISHED"}


@dataclass
class Transaction:
    tx_type: str
    cycle_id: str
    event_date: str          # date de simulation (marché) de l'événement
    payload: dict            # résumé compact + payload_hash (+ legacy_ref éventuel)
    signer_id: str
    created_at: float        # horodatage réel (epoch s) de l'enregistrement
    nonce: int = 0
    signature: str = ""

    def body(self) -> dict:
        return {"tx_type": self.tx_type, "cycle_id": self.cycle_id, "event_date": self.event_date, "payload": self.payload,
                "signer_id": self.signer_id, "created_at": self.created_at, "nonce": self.nonce}

    @property
    def tx_hash(self) -> str:
        """Identifiant = SHA-256 du corps canonique (la signature n'en fait pas partie, elle signe ce hash)."""
        return hash_obj(self.body())

    def to_dict(self) -> dict:
        return {**self.body(), "tx_hash": self.tx_hash, "signature": self.signature}

    @classmethod
    def from_dict(cls, d: dict) -> "Transaction":
        return cls(d["tx_type"], d["cycle_id"], d["event_date"], d["payload"], d["signer_id"], d["created_at"], d.get("nonce", 0), d.get("signature", ""))

    def verify_signature(self, registry: dict[str, str]) -> bool:
        pub = registry.get(self.signer_id)
        return bool(pub and self.signature and verify_signature(pub, self.tx_hash, self.signature))
