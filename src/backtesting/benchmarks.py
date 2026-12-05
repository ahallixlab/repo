"""Benchmarks : Buy & Hold, Cash, exposition passive, « règles seules » et placebo (prévisions permutées).

Tous utilisent la MÊME période, les MÊMES dates d'exécution/valorisation (Open de t+1) et les MÊMES frais/slippage que la stratégie
(config/trading.yaml). Hypothèses : pas de plafond par ordre pour Buy & Hold et exposition passive (référence théorique, comme à l'étape 05) ;
aucune liquidation finale facturée (stratégie et benchmarks sont valorisés au dernier Open, sans frais de sortie) ; dividendes non simulés.
"""
from __future__ import annotations

import dataclasses

import numpy as np
import pandas as pd

from ..experiments.manager import buy_and_hold
from ..trading.config import ExperimentConfig, TradingConfig
from . import metrics as M
from .engine import BacktestResult, ConstantPredictionAgent, ReplayPredictionAgent, BacktestEngine, TRADE_COLS


def _result(name, cfg: ExperimentConfig, rows, fills) -> BacktestResult:
    eq = pd.DataFrame(rows); eq["position_value"] = eq["shares"] * eq["open"]; eq["exposure"] = eq["position_value"] / eq["value"]
    eq["ret"] = M.returns_from_values(eq["value"], cfg.trading.capital); eq["cum_return"] = M.cumulative_returns(eq["ret"])
    eq["drawdown"] = M.drawdown_series(eq["value"], cfg.trading.capital)
    tr = pd.DataFrame(fills, columns=TRADE_COLS)
    return BacktestResult(name, cfg, eq, pd.DataFrame(), tr, {d: i for i, d in enumerate(eq["date"])}, True, 0, 0.0, None)


def _entry_fill(t: TradingConfig, date, cid, n, o0):
    if n < 1: return []
    price = o0 * (1 + t.slippage_rate); notional = n * price; fee = t.fee_rate * notional
    return [{"trade_id": 1, "date": date, "cycle_id": cid, "side": "BUY", "shares": n, "market_price": o0, "price": price, "notional": notional,
             "fee": fee, "slippage_cost": n * o0 * t.slippage_rate, "total_cost": fee + n * o0 * t.slippage_rate,
             "cash_after": t.capital - notional - fee, "shares_after": n}]


def buy_and_hold_result(market, cfg: ExperimentConfig, dates=None, name="buy_and_hold") -> BacktestResult:
    """Buy & Hold : réutilise `buy_and_hold` de l'étape 05 (tout le capital à l'Open de la 1re séance, mêmes coûts)."""
    dates = list(dates or market.dates); t = cfg.trading; bh = buy_and_hold(market, t, dates)
    n = bh["shares"]; o0 = market.execution_open(dates[0]); cash = t.capital - n * o0 * (1 + t.slippage_rate) * (1 + t.fee_rate)
    rows = [{"date": market.execution_date(d), "decision_date": d, "value": v, "cash": cash, "shares": n, "open": market.execution_open(d)} for d, v in zip(dates, bh["curve"])]
    return _result(name, cfg, rows, _entry_fill(t, market.execution_date(dates[0]), dates[0], n, o0))


def static_exposure_result(market, cfg: ExperimentConfig, fraction: float, dates=None, name=None) -> BacktestResult:
    """Exposition passive : `fraction` du capital investi à l'Open de la 1re séance puis conservé (contrôle de bêta)."""
    if not 0 < fraction <= 1: raise ValueError("fraction dans ]0, 1].")
    dates = list(dates or market.dates); t = cfg.trading; o0 = market.execution_open(dates[0]); s, f = t.slippage_rate, t.fee_rate
    n = int(fraction * t.capital // (o0 * (1 + s) * (1 + f))); cash = t.capital - n * o0 * (1 + s) * (1 + f)
    rows = []
    for d in dates:
        op = market.execution_open(d); rows.append({"date": market.execution_date(d), "decision_date": d, "value": cash + n * op, "cash": cash, "shares": n, "open": op})
    return _result(name or f"passive_{int(fraction * 100)}pct", cfg, rows, _entry_fill(t, market.execution_date(dates[0]), dates[0], n, o0))


def cash_result(market, cfg: ExperimentConfig, dates=None, annual_rate: float = 0.0, name="cash") -> BacktestResult:
    """Cash / aucun trading : le capital reste en liquidités (rémunéré à `annual_rate`, 0 par défaut)."""
    dates = list(dates or market.dates); cap = cfg.trading.capital; dr = (1 + annual_rate) ** (1 / 252) - 1
    rows = [{"date": market.execution_date(d), "decision_date": d, "value": cap * (1 + dr) ** (i + 1), "cash": cap * (1 + dr) ** (i + 1), "shares": 0,
             "open": market.execution_open(d)} for i, d in enumerate(dates)]
    return _result(name, cfg, rows, [])


def rules_only_result(ctx, cfg: ExperimentConfig, dates=None, name="rules_only_long") -> BacktestResult:
    """Contrôle « règles seules » : prévision constante positive -> BUY à chaque séance, filtré par le vrai Risk/Execution (plafond d'exposition)."""
    return BacktestEngine(cfg, ConstantPredictionAgent(max(0.01, 3 * cfg.trading.threshold)), ctx.market).run(dates, name=name)


def shuffled_forecasts(forecasts: dict, rng: np.random.Generator) -> dict:
    """Permute dans le temps la séquence des prévisions : même loi marginale, timing détruit (placebo)."""
    keys = list(forecasts); perm = rng.permutation(len(keys))
    return {k: forecasts[keys[j]] for k, j in zip(keys, perm)}


def shifted_forecasts(forecasts: dict, k: int) -> dict:
    """Décalage circulaire de k séances : même loi ET même autocorrélation des prévisions, alignement avec le marché détruit (placebo)."""
    keys = list(forecasts); n = len(keys)
    return {keys[i]: forecasts[keys[(i + k) % n]] for i in range(n)}


def metric_row(name: str, res: BacktestResult, mcfg: M.MetricsConfig) -> dict:
    return {"strategy": name, **res.performance(mcfg)}


REQUIRED_TABLE = [("Total Return", "total_return"), ("CAGR", "cagr"), ("Volatility", "volatility"), ("Sharpe Ratio", "sharpe_ratio"),
                  ("Sortino Ratio", "sortino_ratio"), ("Maximum Drawdown", "max_drawdown"), ("Number of Trades", "n_fills")]   # n_fills = ordres exécutés (achats + ventes)


def comparison_table(perfs: dict[str, dict], keys=REQUIRED_TABLE) -> pd.DataFrame:
    """Tableau Metric × stratégies rempli avec les résultats réels (NaN = indéfini)."""
    return pd.DataFrame({"Metric": [k for k, _ in keys], **{n: [p[m] for _, m in keys] for n, p in perfs.items()}})
