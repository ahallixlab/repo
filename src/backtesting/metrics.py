"""Indicateurs quantitatifs du backtesting (fonctions pures, sans dépendance aux agents).

Conventions (documentées dans README / rapport 06) :
- Une observation = une séance de bourse ; valorisation à l'Open d'exécution (cohérent avec l'étape 05).
- Série de rendements : r_0 = V_1/V_initial - 1 (coût d'entrée éventuel, zéro durée de marché), r_k = V_{k+1}/V_k - 1.
  Ainsi  prod(1+r_k) - 1 = rendement total exactement.
- Annualisation : periods_per_year (252). CAGR = (V_T/V_0)^(ppy/N) - 1, N = nombre d'observations.
- Taux sans risque ANNUEL composé rf -> par séance : rf_d = (1+rf)^(1/ppy) - 1.
- Les ratios indéfinis (écart-type nul, aucun drawdown, aucun trade) valent NaN, jamais 0 ni inf trompeurs.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

NAN = float("nan")


@dataclass(frozen=True)
class MetricsConfig:
    periods_per_year: int = 252
    risk_free_rate: float = 0.0
    mar: float | None = None
    min_observations: int = 30
    rolling_window: int = 63
    var_level: float = 0.95

    def __post_init__(self):
        if self.periods_per_year < 1: raise ValueError("periods_per_year >= 1.")
        if self.risk_free_rate <= -1: raise ValueError("risk_free_rate > -1.")
        if not 0.5 <= self.var_level < 1: raise ValueError("var_level dans [0.5, 1[.")

    @property
    def rf_daily(self) -> float:
        return (1 + self.risk_free_rate) ** (1 / self.periods_per_year) - 1

    @property
    def mar_daily(self) -> float:
        m = self.risk_free_rate if self.mar is None else self.mar
        return (1 + m) ** (1 / self.periods_per_year) - 1

    @classmethod
    def from_dict(cls, d: dict) -> "MetricsConfig":
        keys = cls.__dataclass_fields__.keys()
        return cls(**{k: v for k, v in d.items() if k in keys})


def safe_div(a: float, b: float, eps: float = 1e-15) -> float:
    return NAN if (b is None or a is None or not math.isfinite(b) or abs(b) < eps) else a / b


# ------------------------------------------------------------------ rendements
def returns_from_values(values, initial_capital: float) -> np.ndarray:
    """r_0 = V_1/V_init - 1 ; r_k = V_{k+1}/V_k - 1. Longueur = len(values)."""
    v = np.asarray(values, dtype=float)
    if v.size == 0: return np.array([])
    if not initial_capital > 0: raise ValueError("initial_capital > 0.")
    prev = np.concatenate([[initial_capital], v[:-1]])
    return v / prev - 1.0


def total_return(values, initial_capital: float) -> float:
    v = np.asarray(values, dtype=float)
    return NAN if v.size == 0 else float(v[-1] / initial_capital - 1.0)


def cumulative_returns(returns) -> np.ndarray:
    return np.cumprod(1.0 + np.asarray(returns, dtype=float)) - 1.0


def cagr(initial: float, final: float, n_periods: int, ppy: int = 252) -> float:
    """(V_T/V_0)^(ppy/N) - 1. NaN si N < 1 ou valeur finale <= 0."""
    if n_periods < 1 or initial <= 0 or final <= 0: return NAN
    return float((final / initial) ** (ppy / n_periods) - 1.0)


def annualized_volatility(returns, ppy: int = 252) -> float:
    r = np.asarray(returns, dtype=float)
    return NAN if r.size < 2 else float(np.std(r, ddof=1) * math.sqrt(ppy))


def sharpe_ratio(returns, rf_daily: float = 0.0, ppy: int = 252) -> float:
    """Sharpe = mean(r - rf_d) / std(r - rf_d, ddof=1) * sqrt(ppy). NaN si < 2 observations ou écart-type nul."""
    r = np.asarray(returns, dtype=float)
    if r.size < 2: return NAN
    ex = r - rf_daily; sd = np.std(ex, ddof=1)
    return NAN if sd < 1e-12 else float(np.mean(ex) / sd * math.sqrt(ppy))


def downside_deviation(returns, mar_daily: float = 0.0) -> float:
    """sqrt(mean(min(r - MAR, 0)^2)) sur TOUTES les observations (semi-écart-type cible)."""
    r = np.asarray(returns, dtype=float)
    return NAN if r.size == 0 else float(np.sqrt(np.mean(np.minimum(r - mar_daily, 0.0) ** 2)))


def sortino_ratio(returns, mar_daily: float = 0.0, ppy: int = 252) -> float:
    """Sortino = mean(r - MAR) / downside_deviation * sqrt(ppy). NaN si aucune observation sous le MAR."""
    r = np.asarray(returns, dtype=float)
    if r.size < 2: return NAN
    dd = downside_deviation(r, mar_daily)
    return NAN if not dd > 1e-12 else float(np.mean(r - mar_daily) / dd * math.sqrt(ppy))


# ------------------------------------------------------------------ drawdown
def drawdown_series(values, initial_capital: float | None = None) -> np.ndarray:
    """DD_t = V_t / max_{s<=t} V_s - 1 (<= 0). Si initial_capital est donné, il fait partie de l'historique du pic."""
    v = np.asarray(values, dtype=float)
    if v.size == 0: return np.array([])
    base = v if initial_capital is None else np.concatenate([[initial_capital], v])
    dd = base / np.maximum.accumulate(base) - 1.0
    return dd if initial_capital is None else dd[1:]


def max_drawdown(values, initial_capital: float | None = None) -> float:
    dd = drawdown_series(values, initial_capital)
    return 0.0 if dd.size == 0 else float(dd.min())


def calmar_ratio(cagr_value: float, mdd: float) -> float:
    """CAGR / |MDD|. NaN si MDD = 0 (aucun drawdown) ou CAGR indéfini."""
    return NAN if not math.isfinite(cagr_value) else safe_div(cagr_value, abs(mdd))


def drawdown_episodes(values, dates, initial_capital: float | None = None, top_n: int = 5) -> pd.DataFrame:
    """Épisodes de drawdown : pic -> creux -> récupération (retour au pic). Triés par profondeur."""
    v = np.asarray(values, dtype=float); dts = list(dates)
    if v.size == 0: return pd.DataFrame(columns=["peak_date", "trough_date", "recovery_date", "depth", "duration_sessions", "recovery_sessions"])
    base, bd = (v, dts) if initial_capital is None else (np.concatenate([[initial_capital], v]), [dts[0]] + dts)
    peak = np.maximum.accumulate(base); eps = []; i = 0; n = len(base)
    while i < n:
        if base[i] < peak[i] - 1e-12:
            s = i - 1                                   # dernier point au pic
            while s > 0 and base[s] < peak[s] - 1e-12: s -= 1
            j = i
            while j < n and base[j] < peak[s] - 1e-12: j += 1
            seg = base[s:j]; k = s + int(np.argmin(seg))
            eps.append({"peak_date": bd[s], "trough_date": bd[k], "recovery_date": bd[j] if j < n else None,
                        "depth": float(base[k] / base[s] - 1.0), "duration_sessions": int(k - s),
                        "recovery_sessions": int(j - k) if j < n else None})
            i = j
        else:
            i += 1
    out = pd.DataFrame(eps)
    return out.sort_values("depth").head(top_n).reset_index(drop=True) if len(out) else out


def longest_streak(flags) -> int:
    """Plus longue suite consécutive de True."""
    best = cur = 0
    for f in flags:
        cur = cur + 1 if f else 0; best = max(best, cur)
    return int(best)


def var_cvar(returns, level: float = 0.95) -> tuple[float, float]:
    """VaR/CVaR historiques (pertes exprimées en rendement négatif) : quantile (1-level) et moyenne en deçà."""
    r = np.sort(np.asarray(returns, dtype=float))
    if r.size < 2: return NAN, NAN
    q = float(np.quantile(r, 1 - level)); tail = r[r <= q]
    return q, float(tail.mean()) if tail.size else NAN


# ------------------------------------------------------------------ transactions
def build_lots(fills: pd.DataFrame, session_index: dict | None = None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Appariement FIFO des achats et des ventes -> (trades clôturés, lots encore ouverts).

    Un « trade » = un lot d'achat (partiellement) soldé par une vente. P&L net = (P_vente - P_achat)*q - frais_achat_au_prorata
    - frais_vente_au_prorata ; les prix de fill contiennent déjà le slippage. Frais d'achat répartis par action achetée.
    """
    cols = ["entry_date", "exit_date", "shares", "entry_price", "exit_price", "gross_pnl", "fees", "net_pnl", "return",
            "holding_sessions", "holding_days"]
    if fills is None or len(fills) == 0: return pd.DataFrame(columns=cols), pd.DataFrame(columns=["entry_date", "shares", "entry_price", "fee_per_share"])
    lots, closed = [], []
    for _, f in fills.sort_values(["date"], kind="stable").iterrows():
        if f["side"] == "BUY":
            lots.append({"entry_date": f["date"], "shares": int(f["shares"]), "entry_price": float(f["price"]), "fee_per_share": float(f["fee"]) / int(f["shares"])})
        else:
            left, sell_fee_ps = int(f["shares"]), float(f["fee"]) / int(f["shares"])
            while left > 0:
                if not lots: raise ValueError("Vente sans lot ouvert (violation long-only).")
                lot = lots[0]; q = min(left, lot["shares"])
                gross = (float(f["price"]) - lot["entry_price"]) * q
                fees = (lot["fee_per_share"] + sell_fee_ps) * q
                cost_basis = lot["entry_price"] * q + lot["fee_per_share"] * q
                hs = (session_index[f["date"]] - session_index[lot["entry_date"]]) if session_index else np.nan
                hd = (pd.Timestamp(f["date"]) - pd.Timestamp(lot["entry_date"])).days
                closed.append({"entry_date": lot["entry_date"], "exit_date": f["date"], "shares": q, "entry_price": lot["entry_price"],
                               "exit_price": float(f["price"]), "gross_pnl": gross, "fees": fees, "net_pnl": gross - fees,
                               "return": (gross - fees) / cost_basis, "holding_sessions": hs, "holding_days": hd})
                lot["shares"] -= q; left -= q
                if lot["shares"] == 0: lots.pop(0)
    return pd.DataFrame(closed, columns=cols), pd.DataFrame(lots, columns=["entry_date", "shares", "entry_price", "fee_per_share"])


def win_rate(pnls) -> float:
    p = np.asarray(pnls, dtype=float)
    return NAN if p.size == 0 else float(np.mean(p > 0))


def profit_factor(pnls) -> float:
    """Profits bruts / |pertes brutes|. NaN sans trade ; +inf s'il y a des gains et aucune perte ; NaN si gains et pertes nuls."""
    p = np.asarray(pnls, dtype=float)
    if p.size == 0: return NAN
    gp, gl = p[p > 0].sum(), -p[p < 0].sum()
    if gl > 0: return float(gp / gl)
    return math.inf if gp > 0 else NAN


# ------------------------------------------------------------------ agrégation
def compute_performance(equity: pd.DataFrame, fills: pd.DataFrame, initial_capital: float, cfg: MetricsConfig,
                        session_index: dict | None = None, last_open: float | None = None) -> dict:
    """Toutes les métriques (A. rendement, B. risque, C. trading) à partir de la courbe d'équité et des fills.

    equity : colonnes date, value, shares, open (une ligne par séance d'exécution). fills : sortie du PortfolioSimulator."""
    n = len(equity); v = equity["value"].to_numpy(dtype=float) if n else np.array([])
    r = returns_from_values(v, initial_capital)
    ppy = cfg.periods_per_year; vT = float(v[-1]) if n else initial_capital
    tot = total_return(v, initial_capital); cg = cagr(initial_capital, vT, n, ppy)
    mdd = max_drawdown(v, initial_capital)
    q, cq = var_cvar(r, cfg.var_level)
    closed, open_lots = build_lots(fills, session_index)
    pnl = closed["net_pnl"].to_numpy(dtype=float) if len(closed) else np.array([])
    fills = fills if fills is not None else pd.DataFrame()
    nb = int((fills["side"] == "BUY").sum()) if len(fills) else 0; ns = int((fills["side"] == "SELL").sum()) if len(fills) else 0
    expo = (equity["shares"] * equity["open"] / equity["value"]).to_numpy(dtype=float) if n else np.array([])
    unreal = float(((last_open if last_open is not None else (equity["open"].iloc[-1] if n else 0.0)) - open_lots["entry_price"]).mul(open_lots["shares"]).sum()) if len(open_lots) else 0.0
    fees = float(fills["fee"].sum()) if len(fills) else 0.0; slip = float(fills["slippage_cost"].sum()) if len(fills) else 0.0
    traded = float(fills["notional"].sum()) if len(fills) else 0.0
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    lo = last_open if last_open is not None else (float(equity["open"].iloc[-1]) if n else 0.0)
    open_pnl = ((lo - open_lots["entry_price"] - open_lots["fee_per_share"]) * open_lots["shares"]).to_numpy(dtype=float) if len(open_lots) else np.array([])
    pnl_all = np.concatenate([pnl, open_pnl])          # variante : lots ouverts valorisés au dernier Open (sans frais de sortie)
    m = {
        # A. rendement
        "initial_capital": initial_capital, "final_value": vT, "total_return": tot, "cumulative_return": tot, "cagr": cg,
        "avg_daily_return": float(r.mean()) if r.size else NAN, "annualized_arithmetic_return": float(r.mean() * ppy) if r.size else NAN,
        "best_day": float(r.max()) if r.size else NAN, "worst_day": float(r.min()) if r.size else NAN,
        "n_observations": n, "years": n / ppy,
        # B. risque
        "volatility": annualized_volatility(r, ppy), "downside_deviation_annualized": downside_deviation(r, cfg.mar_daily) * math.sqrt(ppy) if r.size else NAN,
        "max_drawdown": mdd, "sharpe_ratio": sharpe_ratio(r, cfg.rf_daily, ppy), "sortino_ratio": sortino_ratio(r, cfg.mar_daily, ppy),
        "calmar_ratio": calmar_ratio(cg, mdd), f"var_{int(cfg.var_level * 100)}": q, f"cvar_{int(cfg.var_level * 100)}": cq,
        "longest_losing_streak_days": longest_streak(r < 0),
        "risk_free_rate_annual": cfg.risk_free_rate, "periods_per_year": ppy,
        # C. trading
        "n_fills": nb + ns, "n_buy_fills": nb, "n_sell_fills": ns, "n_trades": int(len(closed)), "n_open_lots": int(len(open_lots)),
        "winning_trades": int(wins.size), "losing_trades": int(losses.size), "win_rate": win_rate(pnl), "profit_factor": profit_factor(pnl),
        "avg_profit_per_trade": float(wins.mean()) if wins.size else NAN, "avg_loss_per_trade": float(losses.mean()) if losses.size else NAN,
        "avg_net_pnl_per_trade": float(pnl.mean()) if pnl.size else NAN,
        "longest_losing_streak_trades": longest_streak(pnl < 0) if pnl.size else 0,
        "avg_holding_sessions": float(closed["holding_sessions"].mean()) if len(closed) else NAN,
        "avg_holding_days": float(closed["holding_days"].mean()) if len(closed) else NAN,
        "unrealized_pnl_open_lots": unreal,
        "n_trades_incl_open": int(pnl_all.size), "win_rate_incl_open": win_rate(pnl_all), "profit_factor_incl_open": profit_factor(pnl_all),
        "total_fees": fees, "total_slippage_cost": slip, "total_trading_costs": fees + slip, "cost_drag_pct_of_capital": (fees + slip) / initial_capital,
        "turnover": traded / float(np.mean(v)) if n and np.mean(v) > 0 else NAN,
        "avg_exposure": float(expo.mean()) if expo.size else NAN, "max_exposure": float(expo.max()) if expo.size else NAN,
        "time_in_market": float(np.mean(expo > 0)) if expo.size else NAN,
        "short_period_warning": bool(n < cfg.min_observations),
    }
    return m
