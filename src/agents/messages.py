"""G1 — Messages immuables et validés échangés via l'AgentCoordinator (jamais entre agents)."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field

ACTIONS = ("BUY", "SELL", "HOLD")
RISK_STATUSES = ("APPROVED", "MODIFIED", "REJECTED")
EXEC_STATUSES = ("EXECUTED", "NOT_EXECUTED", "FAILED")


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str)


def _finite(x, name):
    if x is None or not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x):
        raise ValueError(f"{name} doit être un nombre fini (reçu {x!r}).")


class _Msg:
    def to_dict(self) -> dict:
        return json.loads(_canon(asdict(self)))

    def digest(self) -> str:
        return hashlib.sha256(_canon(self.to_dict()).encode()).hexdigest()


@dataclass(frozen=True)
class ForecastMessage(_Msg):
    cycle_id: str
    decision_date: str
    model_kind: str
    n_members: int
    predicted_return: float | None      # rendement LOG prévu Open[t+1] -> Open[t+2] (moyenne des graines)
    seed_dispersion_std: float | None   # écart-type entre graines = DÉSACCORD (jamais une confiance)
    member_predictions: tuple = ()
    horizon: str = "log(Open[t+2]/Open[t+1])"
    status: str = "OK"
    notes: str = ""
    confidence: None = None             # non fournie par les modèles : toujours None

    def __post_init__(self):
        if not self.cycle_id: raise ValueError("cycle_id requis.")
        if self.status not in ("OK", "INVALID"): raise ValueError("status doit être OK ou INVALID.")
        if self.confidence is not None: raise ValueError("confidence doit rester None : l'écart-type entre graines est un désaccord.")
        if self.status == "OK":
            _finite(self.predicted_return, "predicted_return"); _finite(self.seed_dispersion_std, "seed_dispersion_std")
            if self.seed_dispersion_std < 0: raise ValueError("seed_dispersion_std < 0.")
            if self.n_members < 1 or len(self.member_predictions) != self.n_members: raise ValueError("n_members incohérent.")
        object.__setattr__(self, "member_predictions", tuple(float(v) for v in self.member_predictions))

    @property
    def valid(self) -> bool:
        return self.status == "OK"


@dataclass(frozen=True)
class DecisionMessage(_Msg):
    cycle_id: str
    action: str
    reasoning: str
    reference_price: float              # clôture de t (jamais un prix futur)
    proposed_shares: int = 0
    proposed_notional: float = 0.0
    params: tuple = ()                  # ((nom, valeur), ...) : seuil, position, exposition...

    def __post_init__(self):
        if self.action not in ACTIONS: raise ValueError(f"action doit être dans {ACTIONS}.")
        if not self.cycle_id: raise ValueError("cycle_id requis.")
        _finite(self.reference_price, "reference_price")
        if self.reference_price <= 0: raise ValueError("reference_price doit être > 0.")
        if not isinstance(self.proposed_shares, int) or self.proposed_shares < 0: raise ValueError("proposed_shares entier >= 0.")
        if self.action == "BUY" and self.proposed_shares < 1: raise ValueError("BUY exige proposed_shares >= 1.")
        if self.action == "HOLD" and self.proposed_shares != 0: raise ValueError("HOLD n'a aucune quantité.")
        object.__setattr__(self, "params", tuple((str(k), v) for k, v in dict(self.params).items()) if isinstance(self.params, dict) else tuple(self.params))


@dataclass(frozen=True)
class RiskCheck(_Msg):
    name: str
    value: float | str | None
    limit: float | str | None
    passed: bool
    detail: str = ""


@dataclass(frozen=True)
class OrderSlice(_Msg):
    side: str
    shares: int
    reference_price: float

    def __post_init__(self):
        if self.side not in ("BUY", "SELL"): raise ValueError("side doit être BUY ou SELL.")
        if not isinstance(self.shares, int) or self.shares < 1: raise ValueError("shares entier >= 1.")
        if not self.reference_price > 0: raise ValueError("reference_price > 0.")


@dataclass(frozen=True)
class RiskApproval(_Msg):
    cycle_id: str
    status: str
    action: str
    slices: tuple = ()
    checks: tuple = ()
    reasons: tuple = ()

    def __post_init__(self):
        if self.status not in RISK_STATUSES: raise ValueError(f"status doit être dans {RISK_STATUSES}.")
        if self.action not in ACTIONS: raise ValueError("action invalide.")
        object.__setattr__(self, "slices", tuple(self.slices)); object.__setattr__(self, "checks", tuple(self.checks))
        object.__setattr__(self, "reasons", tuple(self.reasons))
        if self.status == "REJECTED" and self.slices: raise ValueError("Un rejet ne contient aucun ordre.")
        if self.status != "REJECTED" and self.action != "HOLD" and not self.slices: raise ValueError("Approbation sans ordre.")
        if not self.checks: raise ValueError("D3 : la liste des contrôles effectués est obligatoire.")

    @property
    def total_shares(self) -> int:
        return sum(s.shares for s in self.slices)

    @property
    def executable(self) -> bool:
        return self.status in ("APPROVED", "MODIFIED") and bool(self.slices)

    def order_hash(self) -> str:
        return hashlib.sha256(_canon({"cycle_id": self.cycle_id, "action": self.action,
                                      "slices": [s.to_dict() for s in self.slices]}).encode()).hexdigest()


@dataclass(frozen=True)
class ApprovedOrder:
    """Seul objet accepté par le PortfolioSimulator : ne peut être construit que depuis une approbation exécutable."""
    side: str
    shares: int
    cycle_id: str
    order_hash: str

    @classmethod
    def from_approval(cls, approval: RiskApproval, slice_: OrderSlice) -> "ApprovedOrder":
        if not approval.executable or slice_ not in approval.slices:
            raise PermissionError("ApprovedOrder exige une approbation Risk exécutable contenant cette tranche.")
        return cls(slice_.side, slice_.shares, approval.cycle_id, approval.order_hash())


@dataclass(frozen=True)
class ExecutionReport(_Msg):
    cycle_id: str
    status: str
    reason: str = ""
    fills: tuple = ()                   # dicts canoniques (side, shares, price, fee, slippage_cost)
    total_shares: int = 0
    total_fees: float = 0.0
    total_slippage_cost: float = 0.0
    cash_after: float | None = None
    shares_after: int | None = None
    value_after: float | None = None

    def __post_init__(self):
        if self.status not in EXEC_STATUSES: raise ValueError(f"status doit être dans {EXEC_STATUSES}.")
        object.__setattr__(self, "fills", tuple(self.fills))


@dataclass(frozen=True)
class HumanReviewRequest(_Msg):
    cycle_id: str
    forecast: dict
    decision: dict
    risk: dict
    order_hash: str


@dataclass(frozen=True)
class HumanDecision(_Msg):
    cycle_id: str
    approved: bool
    reviewer: str
    comment: str
    order_hash: str

    def __post_init__(self):
        if not isinstance(self.approved, bool): raise ValueError("approved doit être un booléen.")
        if not self.reviewer: raise ValueError("reviewer requis (traçabilité).")
