"""Étape 08 (suite) — Stratégie de référence à RÈGLES TECHNIQUES (croisement de moyennes mobiles).

Demandée par le cahier des charges (« stratégie simple fondée sur des règles techniques »). AJOUT : n'altère aucun résultat existant.
La règle est fixée a priori (SMA 20 / SMA 50), jamais ajustée sur le Test. Elle passe par le MÊME moteur, les MÊMES agents Stratégie/Risque/Exécution,
les MÊMES frais, slippage, plafonds et dates d'exécution (Open de t+1) que DeepTradeSim : seule la source du signal change.
Causalité : SMA calculées uniquement avec les clôtures <= date de décision."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

from .agents.messages import ForecastMessage
from .backtesting import metrics as M
from .backtesting.engine import BacktestEngine, BacktestMarket, load_backtest_config
from .trading.config import load_experiment_config

ROOT = Path(__file__).resolve().parents[1]


class SmaCrossoverAgent:
    """Signal technique : SMA(fast) > SMA(slow) -> BUY (prévision +value) ; sinon SELL (prévision -value). Long-only via le Risk Agent."""

    def __init__(self, closes: pd.Series, fast: int = 20, slow: int = 50, value: float = 0.01):
        c = closes.sort_index()
        self.fast_ma, self.slow_ma = c.rolling(fast).mean(), c.rolling(slow).mean()
        self.value, self.kind = float(value), f"sma_{fast}_{slow}"

    def forecast(self, decision_date, cycle_id=None):
        f, s = self.fast_ma.get(decision_date, np.nan), self.slow_ma.get(decision_date, np.nan)
        v = 0.0 if (np.isnan(f) or np.isnan(s)) else (self.value if f > s else -self.value)
        return ForecastMessage(cycle_id or decision_date, decision_date, self.kind, 1, v, 0.0, (v,), notes="CONTRÔLE : règle technique SMA (aucun apprentissage)")


def wilson_ci(k: int, n: int, level: float = 0.95) -> tuple[float, float]:
    if n == 0:
        return (float("nan"), float("nan"))
    z = stats.norm.ppf(0.5 + level / 2); p = k / n
    den = 1 + z * z / n; c = p + z * z / (2 * n); h = z * np.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / den, (c + h) / den)


def run_sma_benchmark(root: Path = ROOT, fast: int = 20, slow: int = 50) -> dict:
    bt = load_backtest_config(root)
    exp = load_experiment_config(root / bt["trading_config"], name=f"sma_{fast}_{slow}")
    market = BacktestMarket(root, bt.get("period", "test"))
    px = pd.read_csv(root / "data/processed/features_targets_unscaled.csv", parse_dates=["decision_date"]).sort_values("decision_date")
    closes = pd.Series(px["raw_close"].astype(float).values, index=px["decision_date"].dt.strftime("%Y-%m-%d"))
    res = BacktestEngine(exp, SmaCrossoverAgent(closes, fast, slow, max(0.01, 3 * exp.trading.threshold)), market).run(None, name=f"sma_{fast}_{slow}")
    perf = res.performance(M.MetricsConfig.from_dict(bt["metrics"]))
    closed, openl = res.lots()
    last_open = float(res.equity["open"].iloc[-1])
    wins_closed = int((closed["net_pnl"] > 0).sum()) if len(closed) else 0
    wins_open = int((openl["entry_price"] < last_open).sum()) if len(openl) else 0     # marqués au dernier Open (latent)
    return {"perf": perf, "n_closed": int(len(closed)), "wins_closed": wins_closed, "n_open": int(len(openl)), "wins_open": wins_open, "result": res}
