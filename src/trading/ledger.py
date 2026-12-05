"""G3 — AuditLedger : chaîne de hachage SHA-256 locale (PAS une blockchain distribuée : ni consensus ni minage)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

EVENT_TYPES = ("PREDICTION_GENERATED", "DECISION_GENERATED", "RISK_EVALUATED", "HUMAN_REVIEW_REQUESTED", "HUMAN_DECISION",
               "EXECUTION_RESULT", "CYCLE_ERROR", "EXPERIMENT_STARTED", "EXPERIMENT_STOPPED")
GENESIS_PREV = "0" * 64


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def compute_hash(index, date, cycle_id, event_type, payload, prev_hash) -> str:
    body = canonical({"index": index, "date": date, "cycle_id": cycle_id, "type": event_type, "payload": payload, "prev_hash": prev_hash})
    return hashlib.sha256(body.encode()).hexdigest()


class AuditLedger:
    def __init__(self):
        self.blocks: list[dict] = []
        self._append("1970-01-01", "GENESIS", "EXPERIMENT_STARTED", {"genesis": True})

    def _append(self, date, cycle_id, event_type, payload) -> dict:
        prev = self.blocks[-1]["hash"] if self.blocks else GENESIS_PREV
        payload = json.loads(canonical(payload))
        b = {"index": len(self.blocks), "date": str(date), "cycle_id": str(cycle_id), "type": event_type, "payload": payload,
             "prev_hash": prev, "hash": compute_hash(len(self.blocks), str(date), str(cycle_id), event_type, payload, prev)}
        self.blocks.append(b)
        return b

    def append(self, date, cycle_id, event_type, payload) -> dict:
        if event_type not in EVENT_TYPES: raise ValueError(f"Type d'événement inconnu : {event_type}")
        return self._append(date, cycle_id, event_type, payload)

    def verify(self) -> tuple[bool, int | None]:
        """Recalcule toute la chaîne ; retourne (ok, index du premier bloc altéré)."""
        prev = GENESIS_PREV
        for i, b in enumerate(self.blocks):
            if b["index"] != i or b["prev_hash"] != prev or b["hash"] != compute_hash(i, b["date"], b["cycle_id"], b["type"], b["payload"], prev):
                return False, i
            prev = b["hash"]
        return True, None

    def events(self, event_type: str | None = None, cycle_id: str | None = None) -> list[dict]:
        return [b for b in self.blocks if (event_type is None or b["type"] == event_type) and (cycle_id is None or b["cycle_id"] == cycle_id)]

    def save(self, path: str | Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("\n".join(canonical(b) for b in self.blocks) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> "AuditLedger":
        led = cls.__new__(cls); led.blocks = [json.loads(l) for l in Path(path).read_text().splitlines() if l.strip()]
        return led

    def __len__(self):
        return len(self.blocks)
