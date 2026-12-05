"""Analyse de risque, robustesse et tests statistiques du backtest.

Aucune fonction ici ne modifie les prix historiques : les scénarios changent les COÛTS, la latence ou les paramètres, et rejouent le
vrai pipeline d'agents. Les chocs instantanés sont du calcul analytique sur l'exposition observée (non rejoués, étiquetés hypothétiques).
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats

from . import metrics as M
from .benchmarks import buy_and_hold_result, shuffled_forecasts, shifted_forecasts
from .engine import BacktestEngine, BacktestMarket, BacktestResult, Context, ReplayPredictionAgent, run_config


# ------------------------------------------------------------------ séries dérivées
def rolling_table(res: BacktestResult, mcfg: M.MetricsConfig) -> pd.DataFrame:
    w, ppy = mcfg.rolling_window, mcfg.periods_per_year
    r = res.equity["ret"]; ex = r - mcfg.rf_daily
    out = pd.DataFrame({"date": pd.to_datetime(res.equity["date"])})
    out["rolling_vol"] = r.rolling(w).std(ddof=1) * math.sqrt(ppy)
    sd = ex.rolling(w).std(ddof=1)
    out["rolling_sharpe"] = (ex.rolling(w).mean() / sd.where(sd > 1e-12)) * math.sqrt(ppy)
    out["rolling_exposure"] = res.equity["exposure"].rolling(w).mean()
    return out


def monthly_returns(res: BacktestResult) -> pd.Series:
    d = pd.to_datetime(res.equity["date"]); g = (1 + res.equity["ret"]).groupby(d.dt.to_period("M")).prod() - 1
    return g


def monthly_pivot(res: BacktestResult) -> pd.DataFrame:
    m = monthly_returns(res); df = pd.DataFrame({"year": m.index.year, "month": m.index.month, "ret": m.values})
    return df.pivot(index="year", columns="month", values="ret")


def yearly_breakdown(results: dict[str, BacktestResult], mcfg: M.MetricsConfig) -> pd.DataFrame:
    rows = []
    for name, res in results.items():
        d = pd.to_datetime(res.equity["date"]); yr = d.dt.year
        for y in sorted(yr.unique()):
            r = res.equity.loc[yr == y, "ret"].to_numpy()
            v = res.equity.loc[yr == y, "value"].to_numpy(); v0 = res.equity["value"].iloc[0] / (1 + res.equity["ret"].iloc[0]) if y == yr.iloc[0] else res.equity.loc[yr < y, "value"].iloc[-1]
            rows.append({"strategy": name, "year": int(y), "n_obs": len(r), "partial_year": len(r) < 240, "total_return": float(np.prod(1 + r) - 1),
                         "volatility": M.annualized_volatility(r, mcfg.periods_per_year), "sharpe": M.sharpe_ratio(r, mcfg.rf_daily, mcfg.periods_per_year),
                         "max_drawdown": M.max_drawdown(v, v0), "avg_exposure": float(res.equity.loc[yr == y, "exposure"].mean())})
    return pd.DataFrame(rows)


def underwater_stats(res: BacktestResult) -> dict:
    dd = res.equity["drawdown"].to_numpy(); under = dd < -1e-12
    return {"pct_time_under_water": float(under.mean()), "longest_underwater_sessions": M.longest_streak(under),
            "min_equity_over_capital": float(res.equity["value"].min() / res.capital), "pct_days_below_initial_capital": float((res.equity["value"] < res.capital).mean()),
            "max_loss_usd_peak_to_trough": float((res.equity["value"].cummax() - res.equity["value"]).max())}


def risk_profile(res: BacktestResult, mcfg: M.MetricsConfig) -> dict:
    """Capital preservation, risque par trade, fréquence de trading, coûts."""
    perf = res.performance(mcfg); n = len(res.equity); t = res.config.trading
    buys = res.trades[res.trades["side"] == "BUY"] if len(res.trades) else res.trades
    risk_per_buy = (buys["notional"].to_numpy() / res.equity.set_index("date")["value"].reindex(buys["date"]).to_numpy()) if len(buys) else np.array([])
    gross_pnl = res.equity["value"].iloc[-1] - res.capital + perf["total_trading_costs"]
    return {**underwater_stats(res), "max_single_day_loss": perf["worst_day"], "fills_per_year": perf["n_fills"] / max(perf["years"], 1e-9),
            "avg_buy_size_pct_of_equity": float(risk_per_buy.mean()) if risk_per_buy.size else float("nan"),
            "max_buy_size_pct_of_equity": float(risk_per_buy.max()) if risk_per_buy.size else float("nan"),
            "max_order_value_limit": t.max_order_value, "max_exposure_limit": t.max_exposure_fraction,
            "max_exposure_observed": perf["max_exposure"], "avg_exposure": perf["avg_exposure"],
            "costs_pct_of_gross_pnl": M.safe_div(perf["total_trading_costs"], gross_pnl) if gross_pnl > 0 else float("nan"),
            "cost_drag_pct_of_capital": perf["cost_drag_pct_of_capital"], "turnover": perf["turnover"],
            "longest_losing_streak_days": perf["longest_losing_streak_days"], "longest_losing_streak_trades": perf["longest_losing_streak_trades"]}


def highest_risk_periods(res: BacktestResult, windows=(20, 60, 120), top_n: int = 3) -> pd.DataFrame:
    """Pires fenêtres glissantes RÉELLES (rendement composé), non chevauchantes, avec l'exposition moyenne pendant la fenêtre."""
    eq = res.equity; r = eq["ret"].to_numpy(); rows = []
    for w in windows:
        if len(r) < w: continue
        comp = np.array([np.prod(1 + r[i:i + w]) - 1 for i in range(len(r) - w + 1)]); used = np.zeros(len(r), bool)
        for i in np.argsort(comp):
            if used[i:i + w].any(): continue
            used[i:i + w] = True
            rows.append({"window_sessions": w, "start": eq["date"].iloc[i], "end": eq["date"].iloc[i + w - 1], "window_return": float(comp[i]),
                         "avg_exposure": float(eq["exposure"].iloc[i:i + w].mean()), "volatility": M.annualized_volatility(r[i:i + w])})
            if sum(1 for x in rows if x["window_sessions"] == w) >= top_n: break
    return pd.DataFrame(rows)


def instant_shock_table(res: BacktestResult, shocks) -> pd.DataFrame:
    """HYPOTHÉTIQUE (non rejoué) : perte instantanée = exposition × choc, à l'exposition moyenne et maximale observées."""
    avg, mx = float(res.equity["exposure"].mean()), float(res.equity["exposure"].max())
    return pd.DataFrame([{"shock_on_asset": s, "loss_at_avg_exposure": avg * s, "loss_at_max_exposure": mx * s,
                          "loss_usd_at_max_exposure": mx * s * float(res.equity["value"].iloc[-1])} for s in shocks])


def alpha_beta(r_s, r_b, rf_daily: float = 0.0, ppy: int = 252) -> dict:
    """MCO : (r_s - rf) = alpha + beta (r_b - rf) + eps. alpha annualisé = alpha_jour × ppy ; t-stats classiques (hétéroscédasticité non corrigée)."""
    y = np.asarray(r_s, float) - rf_daily; x = np.asarray(r_b, float) - rf_daily; n = len(y)
    if n < 3 or np.std(x) < 1e-12: return {k: float("nan") for k in ("beta", "alpha_annual", "alpha_t", "beta_t", "r2")}
    X = np.column_stack([np.ones(n), x]); coef = np.linalg.lstsq(X, y, rcond=None)[0]; e = y - X @ coef
    se = np.sqrt(np.diag((e @ e / (n - 2)) * np.linalg.inv(X.T @ X))); r2 = 1 - (e @ e) / ((y - y.mean()) @ (y - y.mean()))
    return {"beta": float(coef[1]), "alpha_annual": float(coef[0] * ppy), "alpha_t": float(coef[0] / se[0]), "beta_t": float(coef[1] / se[1]), "r2": float(r2)}


# ------------------------------------------------------------------ bootstrap
def block_bootstrap_sharpe(returns: dict[str, np.ndarray], mcfg: M.MetricsConfig, n: int = 2000, block: int = 20, seed: int = 0) -> pd.DataFrame:
    """Bootstrap par blocs CIRCULAIRES (mêmes blocs pour toutes les séries) : IC 95 % du Sharpe + différence vs première série."""
    names = list(returns); R = np.vstack([returns[k] for k in names]); T = R.shape[1]; rng = np.random.default_rng(seed)
    nb = math.ceil(T / block); sh = np.empty((n, len(names)))
    for b in range(n):
        starts = rng.integers(0, T, nb); idx = ((starts[:, None] + np.arange(block)[None, :]) % T).ravel()[:T]
        for j in range(len(names)): sh[b, j] = M.sharpe_ratio(R[j, idx], mcfg.rf_daily, mcfg.periods_per_year)
    rows = []
    for j, k in enumerate(names):
        x = sh[:, j]; x = x[np.isfinite(x)]
        row = {"strategy": k, "sharpe_point": M.sharpe_ratio(R[j], mcfg.rf_daily, mcfg.periods_per_year),
               "ci95_low": float(np.percentile(x, 2.5)) if x.size else np.nan, "ci95_high": float(np.percentile(x, 97.5)) if x.size else np.nan}
        if j > 0:
            d = sh[:, 0] - sh[:, j]; d = d[np.isfinite(d)]
            row.update({"diff_vs_first_low": float(np.percentile(d, 2.5)), "diff_vs_first_high": float(np.percentile(d, 97.5)), "p_first_better": float(np.mean(d > 0))})
        rows.append(row)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ sensibilité / stress (rejeu réel du pipeline)
def _row(label: dict, res: BacktestResult, mcfg, bh: dict | None = None) -> dict:
    p = res.performance(mcfg)
    out = {**label, "final_value": p["final_value"], "total_return": p["total_return"], "cagr": p["cagr"], "volatility": p["volatility"],
           "sharpe_ratio": p["sharpe_ratio"], "max_drawdown": p["max_drawdown"], "n_fills": p["n_fills"], "avg_exposure": p["avg_exposure"],
           "total_trading_costs": p["total_trading_costs"], "cost_drag_pct_of_capital": p["cost_drag_pct_of_capital"],
           "threshold": res.config.trading.threshold}
    if bh is not None: out["excess_return_vs_bh"] = p["total_return"] - bh["total_return"]
    return out


def cost_grid(ctx: Context, fee_rates, slippage_rates, fixed_threshold: float | None = None) -> pd.DataFrame:
    """Grille frais × slippage. fixed_threshold=None : θ recalculé par la règle D5 (comportement du système) ; sinon θ figé."""
    rows = []
    for f in fee_rates:
        for s in slippage_rates:
            kw = {"fee_rate": f, "slippage_rate": s}
            if fixed_threshold is not None: kw["signal_threshold"] = fixed_threshold
            cfg = ctx.exp.with_trading(**kw); res = run_config(ctx, cfg, name=f"cost_f{f}_s{s}")
            bh = buy_and_hold_result(ctx.market, cfg).performance(ctx.mcfg)
            rows.append(_row({"fee_rate": f, "slippage_rate": s, "threshold_mode": "D5" if fixed_threshold is None else f"fixe={fixed_threshold}"}, res, ctx.mcfg, bh))
    return pd.DataFrame(rows)


def parameter_sensitivity(ctx: Context, cfg_s: dict) -> pd.DataFrame:
    """Un paramètre à la fois autour de la configuration de base (les autres restent ceux de config/trading.yaml)."""
    rows = []
    for key, vals, field in (("threshold", cfg_s["thresholds"], "signal_threshold"), ("order_fraction", cfg_s["order_fractions"], "order_fraction"),
                             ("max_exposure", cfg_s["max_exposures"], "max_exposure_fraction")):
        for v in vals:
            res = run_config(ctx, ctx.exp.with_trading(**{field: v}), name=f"{key}_{v}")
            rows.append(_row({"parameter": key, "value": v}, res, ctx.mcfg))
    return pd.DataFrame(rows)


def threshold_exposure_grid(ctx: Context, thresholds, exposures) -> pd.DataFrame:
    rows = []
    for th in thresholds:
        for ex in exposures:
            res = run_config(ctx, ctx.exp.with_trading(signal_threshold=th, max_exposure_fraction=ex), name=f"th{th}_ex{ex}")
            rows.append(_row({"threshold": th, "max_exposure": ex}, res, ctx.mcfg))
    return pd.DataFrame(rows)


def stress_tests(ctx: Context, stress: dict) -> pd.DataFrame:
    """Chocs de coûts (×k frais ET slippage) et latence d'exécution (+1 séance). Prix historiques inchangés."""
    rows = []; t = ctx.exp.trading
    for k in stress["cost_multipliers"]:
        cfg = ctx.exp.with_trading(fee_rate=t.fee_rate * k, slippage_rate=t.slippage_rate * k)
        res = run_config(ctx, cfg, name=f"stress_cost_x{k}"); bh = buy_and_hold_result(ctx.market, cfg).performance(ctx.mcfg)
        rows.append(_row({"scenario": f"coûts ×{k}", "kind": "cost"}, res, ctx.mcfg, bh))
    for dly in stress["execution_delay_sessions"]:
        mk = BacktestMarket(ctx.root, ctx.market.period, execution_delay=dly)
        res = BacktestEngine(ctx.exp, ctx.prediction, mk).run(name=f"stress_delay_{dly}")
        bh = buy_and_hold_result(mk, ctx.exp).performance(ctx.mcfg)
        rows.append(_row({"scenario": f"exécution +{dly} séance(s)", "kind": "latency"}, res, ctx.mcfg, bh))
    return pd.DataFrame(rows)


def rf_sensitivity(results: dict[str, BacktestResult], mcfg: M.MetricsConfig, rates) -> pd.DataFrame:
    rows = []
    for rf in rates:
        c = M.MetricsConfig(**{**mcfg.__dict__, "risk_free_rate": rf, "mar": None})
        for n, r in results.items():
            p = r.performance(c); rows.append({"risk_free_rate": rf, "strategy": n, "sharpe_ratio": p["sharpe_ratio"], "sortino_ratio": p["sortino_ratio"]})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ placebo (timing des prévisions)
def placebo_test(ctx: Context, base: BacktestResult, n: int, seed: int, kind: str = "circular_shift", min_shift: int = 20) -> pd.DataFrame:
    """Rejoue le pipeline avec les VRAIES prévisions du modèle désalignées du marché (n rejeux).

    kind="circular_shift" : décalage circulaire aléatoire (|k| >= min_shift) -> même loi ET même autocorrélation des prévisions.
    kind="permutation"    : permutation aléatoire dans le temps -> même loi, autocorrélation détruite (secondaire : modifie aussi l'exposition).
    Si le modèle avait un pouvoir de timing, la stratégie réelle se classerait dans la queue haute de la distribution placebo."""
    if kind not in ("circular_shift", "permutation"): raise ValueError("kind inconnu.")
    dates = ctx.market.dates; N = len(dates); fc = {d: ctx.prediction.forecast(d, d) for d in dates}; rng = np.random.default_rng(seed); rows = []
    for i in range(n):
        if kind == "circular_shift": k = int(rng.integers(min_shift, N - min_shift + 1)); fcs = shifted_forecasts(fc, k)
        else: k = None; fcs = shuffled_forecasts(fc, rng)
        res = BacktestEngine(ctx.exp, ReplayPredictionAgent(fcs), ctx.market).run(name=f"placebo_{kind}_{i}"); p = res.performance(ctx.mcfg)
        rows.append({"run": i, "kind": kind, "shift": k, "total_return": p["total_return"], "sharpe_ratio": p["sharpe_ratio"], "max_drawdown": p["max_drawdown"],
                     "avg_exposure": p["avg_exposure"], "n_fills": p["n_fills"], "total_trading_costs": p["total_trading_costs"]})
    return pd.DataFrame(rows)


def placebo_summary(obs: dict, pl: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for m in ("total_return", "sharpe_ratio", "max_drawdown", "avg_exposure"):
        x = pl[m].dropna().to_numpy(); o = obs[m]
        rows.append({"metric": m, "observed": o, "placebo_mean": float(x.mean()), "placebo_std": float(x.std(ddof=1)), "placebo_p05": float(np.percentile(x, 5)),
                     "placebo_median": float(np.median(x)), "placebo_p95": float(np.percentile(x, 95)),
                     "percentile_rank": float(np.mean(x <= o)), "p_value_one_sided_ge": float((np.sum(x >= o) + 1) / (len(x) + 1))})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ qualité des prévisions et des agents
def forecast_quality(decisions: pd.DataFrame, market: BacktestMarket, train_mean: float, threshold: float) -> dict:
    """Évaluation A POSTERIORI des prévisions du PredictionAgent contre la cible réalisée log(Open[t+2]/Open[t+1])."""
    d = decisions[decisions["forecast_status"] == "OK"].copy(); d["y"] = d["decision_date"].map(market.realized_target)
    p, y = d["predicted_return"].to_numpy(float), d["y"].to_numpy(float)
    mse_m, mse_0, mse_mu = float(np.mean((y - p) ** 2)), float(np.mean(y ** 2)), float(np.mean((y - train_mean) ** 2))
    nz = (np.abs(p) > 0) & (np.abs(y) > 0)
    buy = d["predicted_return"] > threshold; sell = d["predicted_return"] < -threshold
    def cond(mask):
        yy = y[mask.to_numpy()]
        return {"n": int(mask.sum()), "mean_realized": float(yy.mean()) if yy.size else float("nan"), "hit_rate_up": float(np.mean(yy > 0)) if yy.size else float("nan")}
    rest = y[~buy.to_numpy()]; by = y[buy.to_numpy()]
    welch = stats.ttest_ind(by, rest, equal_var=False) if by.size > 1 and rest.size > 1 else None
    return {"n_forecasts": int(len(d)), "n_invalid": int((decisions["forecast_status"] != "OK").sum()), "pred_mean": float(p.mean()), "pred_std": float(p.std(ddof=1)),
            "pred_min": float(p.min()), "pred_max": float(p.max()), "realized_std": float(y.std(ddof=1)), "pearson_ic": float(np.corrcoef(p, y)[0, 1]) if p.std() > 0 else float("nan"),
            "spearman_ic": float(stats.spearmanr(p, y).statistic) if p.std() > 0 else float("nan"),
            "directional_accuracy": float(np.mean(np.sign(p[nz]) == np.sign(y[nz]))), "share_pred_positive": float(np.mean(p > 0)),
            "share_realized_positive": float(np.mean(y > 0)),
            "mse_model": mse_m, "mse_zero_baseline": mse_0, "mse_train_mean_baseline": mse_mu, "oos_r2_vs_zero": 1 - mse_m / mse_0, "oos_r2_vs_train_mean": 1 - mse_m / mse_mu,
            "buy_signal": cond(buy), "sell_signal": cond(sell), "no_buy_signal_mean_realized": float(rest.mean()),
            "buy_vs_rest_welch_t": float(welch.statistic) if welch else float("nan"), "buy_vs_rest_welch_p": float(welch.pvalue) if welch else float("nan"),
            "threshold": threshold}


def agent_activity(decisions: pd.DataFrame) -> dict:
    """Activité des quatre agents : décisions, verdicts du Risk (et raisons), résultats d'exécution."""
    reasons = decisions["risk_reasons"].str.split("; ").explode(); reasons = reasons[reasons.notna() & (reasons != "")]
    return {"decisions": decisions["action"].value_counts().to_dict(), "risk_status": decisions["risk_status"].value_counts().to_dict(),
            "risk_reasons": reasons.value_counts().to_dict(), "exec_status": decisions["exec_status"].value_counts().to_dict(),
            "exec_reasons": decisions.loc[decisions["exec_status"].isin(["NOT_EXECUTED", "FAILED"]), "exec_reason"].value_counts().to_dict(),
            "cycle_errors": int((decisions["status"] == "ERROR").sum())}
