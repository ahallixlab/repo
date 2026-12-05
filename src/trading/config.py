"""G1 — Configuration validée de la simulation (D2, D5, D9)."""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

import yaml

MODES = ("AUTO", "HUMAN_APPROVAL")


def round_trip_threshold(fee_rate: float, slippage_rate: float) -> float:
    """D5 : θ = ln[(1+s)(1+f) / ((1-s)(1-f))] — rendement log perdu sur un aller-retour à prix inchangé."""
    s, f = slippage_rate, fee_rate
    return math.log((1 + s) * (1 + f) / ((1 - s) * (1 - f)))


@dataclass(frozen=True)
class TradingConfig:
    capital: float = 100_000.0
    fee_rate: float = 0.001
    slippage_rate: float = 0.0005
    max_exposure_fraction: float = 0.5
    max_order_value: float = 20_000.0
    min_order_value: float = 100.0
    order_fraction: float = 0.10
    signal_threshold: float | None = None
    max_seed_disagreement: float | None = None

    def __post_init__(self):
        if not self.capital > 0: raise ValueError("capital doit être > 0.")
        if not 0 <= self.fee_rate < 0.1: raise ValueError("fee_rate hors [0, 0.1[.")
        if not 0 <= self.slippage_rate < 0.1: raise ValueError("slippage_rate hors [0, 0.1[.")
        if not 0 < self.max_exposure_fraction <= 1: raise ValueError("max_exposure_fraction hors ]0, 1].")
        if not self.max_order_value > 0: raise ValueError("max_order_value doit être > 0.")
        if not 0 <= self.min_order_value <= self.max_order_value: raise ValueError("min_order_value hors [0, max_order_value].")
        if not 0 < self.order_fraction <= 1: raise ValueError("order_fraction hors ]0, 1].")
        if self.signal_threshold is not None and self.signal_threshold < 0: raise ValueError("signal_threshold < 0.")
        if self.max_seed_disagreement is not None and self.max_seed_disagreement < 0: raise ValueError("max_seed_disagreement < 0.")

    @property
    def threshold(self) -> float:
        """Seuil effectif : explicite, sinon dérivé de la config (D5)."""
        return self.signal_threshold if self.signal_threshold is not None else round_trip_threshold(self.fee_rate, self.slippage_rate)


@dataclass(frozen=True)
class ExperimentConfig:
    name: str = "experience"
    model_kind: str = "gru"
    seeds: tuple = (42, 43, 44)
    mode: str = "AUTO"
    period: str = "test"
    trading: TradingConfig = field(default_factory=TradingConfig)
    description: str = ""

    def __post_init__(self):
        if not self.name or not isinstance(self.name, str): raise ValueError("name requis.")
        if self.mode not in MODES: raise ValueError(f"mode doit être dans {MODES}.")
        if self.model_kind not in ("gru", "lstm"): raise ValueError("model_kind doit être 'gru' ou 'lstm'.")
        if self.period != "test": raise ValueError("D7 : le rejeu se fait sur la période Test uniquement.")
        if len(self.seeds) < 1 or len(set(self.seeds)) != len(self.seeds): raise ValueError("seeds : liste non vide sans doublon.")
        object.__setattr__(self, "seeds", tuple(int(s) for s in self.seeds))

    def to_dict(self) -> dict:
        d = asdict(self); d["seeds"] = list(self.seeds); d["trading"]["effective_threshold"] = self.trading.threshold
        return d

    def config_hash(self) -> str:
        return hashlib.sha256(json.dumps(self.to_dict(), sort_keys=True).encode()).hexdigest()

    def with_trading(self, **kw) -> "ExperimentConfig":
        return replace(self, trading=replace(self.trading, **kw))


def load_experiment_config(path: str | Path, name: str = "base") -> ExperimentConfig:
    raw = yaml.safe_load(Path(path).read_text())
    model = raw.get("model", {})
    t_keys = TradingConfig.__dataclass_fields__.keys()
    trading = TradingConfig(**{k: raw[k] for k in t_keys if k in raw and k != "capital"}, capital=raw["capital"])
    return ExperimentConfig(name=name, model_kind=model.get("kind", "gru"), seeds=tuple(model.get("seeds", (42, 43, 44))),
                            mode=raw.get("mode", "AUTO"), period=raw.get("period", "test"), trading=trading)
