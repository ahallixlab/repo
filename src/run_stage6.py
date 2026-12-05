"""Étape 06 — Backtesting & Performance Evaluation : python -m src.run_stage6 [--quick]

Rejoue le système multi-agents de l'étape 05 sur la période Test avec les vrais checkpoints, calcule métriques, benchmarks, risques,
sensibilités, stress tests et tests placebo, puis écrit outputs/backtesting/, reports/06_backtesting_report.md.
--quick : nombre de rejeux placebo réduit (vérification rapide, NON utilisé pour le rapport final)."""
from __future__ import annotations

import argparse
import dataclasses
import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd

from .agents.human_approval import AutoApprove
from .agents.prediction_agent import PredictionAgent
from .backtesting import benchmarks as B
from .backtesting import metrics as M
from .backtesting import risk_analysis as R
from .backtesting.engine import BacktestEngine, BacktestMarket, CachedPredictionAgent, build_context, run_config
from .trading.config import ExperimentConfig

ROOT = Path(__file__).resolve().parents[1]
STAGE5_VARIANTS = {"demo_theta0_auto": dict(signal_threshold=0.0),
                   "demo_tight_limits": dict(signal_threshold=0.0, max_order_value=5000.0, max_exposure_fraction=0.2, order_fraction=0.15)}


def split_overview(root: Path) -> pd.DataFrame:
    df = pd.read_csv(root / "data/processed/features_targets_unscaled.csv", parse_dates=["decision_date", "target_date"])
    use = {"train": "Ajustement des poids (étapes 3-4)", "validation": "Early stopping + sélection des hyperparamètres (étapes 3-4)",
           "test": "Évalué aux étapes 3-4, rejoué à l'étape 5 : DÉJÀ CONSULTÉ", "embargo": "Exclu (séparation temporelle)"}
    g = df.groupby("split").agg(n=("decision_date", "size"), first_decision=("decision_date", "min"), last_decision=("decision_date", "max")).reset_index()
    g["first_decision"] = g["first_decision"].dt.strftime("%Y-%m-%d"); g["last_decision"] = g["last_decision"].dt.strftime("%Y-%m-%d")
    g["usage"] = g["split"].map(use); order = {"train": 0, "validation": 1, "test": 2, "embargo": 3}
    return g.sort_values("split", key=lambda s: s.map(order)).reset_index(drop=True)


def stage5_consistency(root: Path, base) -> pd.DataFrame:
    """Compare le moteur 06 aux métriques publiées à l'étape 05 (outputs/multi_agent/base_auto/metrics.json)."""
    m5 = json.loads((root / "outputs/multi_agent/base_auto/metrics.json").read_text()); p = base.performance(M.MetricsConfig())
    rows = [("final_value", m5["final_value"], p["final_value"]), ("return", m5["return"], p["total_return"]), ("max_drawdown", m5["max_drawdown"], p["max_drawdown"]),
            ("n_orders_executed", m5["n_orders_executed"], p["n_fills"]), ("fees_paid", m5["fees_paid"], p["total_fees"]), ("max_exposure", m5["max_exposure"], p["max_exposure"])]
    d = pd.DataFrame(rows, columns=["metric", "stage5", "stage6_engine"]); d["abs_diff"] = (d["stage5"] - d["stage6_engine"]).abs(); d["match"] = d["abs_diff"] < 1e-6
    return d


def compute_all(root: Path = ROOT, placebo_n: int | None = None, perm_n: int = 100, verbose: bool = True) -> dict:
    log = print if verbose else (lambda *a, **k: None)
    ctx = build_context(root); bt, mcfg = ctx.bt, ctx.mcfg; A: dict = {"ctx": ctx}
    log("1/8 DeepTradeSim (réel)…"); base = run_config(ctx, ctx.exp, name="DeepTradeSim", keep_coordinator=True)
    bh = B.buy_and_hold_result(ctx.market, ctx.exp); cash = B.cash_result(ctx.market, ctx.exp, annual_rate=mcfg.risk_free_rate if bt["benchmarks"]["cash_earns_risk_free"] else 0.0)
    pas = B.static_exposure_result(ctx.market, ctx.exp, bt["benchmarks"]["passive_exposure"], name="Passive 50%"); rules = B.rules_only_result(ctx, ctx.exp, name="Rules-only")
    main = {"DeepTradeSim": base, "Buy & Hold": bh, "Cash": cash}; controls = {"Passive 50%": pas, "Rules-only": rules}
    log("2/8 variantes autorisées…"); variants = {}
    for v in bt["variants"]:
        cfg = dataclasses.replace(ctx.exp, name=v["name"], model_kind=v.get("model_kind", ctx.exp.model_kind), mode=v.get("mode", ctx.exp.mode))
        pred = CachedPredictionAgent(PredictionAgent(root, cfg.model_kind, cfg.seeds)) if cfg.model_kind != ctx.exp.model_kind else ctx.prediction
        variants[v["name"]] = run_config(ctx, cfg, prediction=pred, approval=AutoApprove() if v.get("approve_all") else None, name=v["name"])
    for n, kw in STAGE5_VARIANTS.items(): variants[n] = run_config(ctx, ctx.exp.with_trading(**kw), name=n)   # démonstrations de MÉCANIQUE (étape 05)
    allres = {**main, **controls, **variants}
    perfs = {n: r.performance(mcfg) for n, r in allres.items()}
    A.update(base=base, main=main, controls=controls, variants=variants, allres=allres, perfs=perfs)
    A["comparison"] = B.comparison_table({n: perfs[n] for n in main})
    ext_keys = B.REQUIRED_TABLE + [("Closed trades (FIFO)", "n_trades"), ("Final value ($)", "final_value"), ("Avg exposure", "avg_exposure"), ("Total costs ($)", "total_trading_costs"),
                                   ("Calmar", "calmar_ratio"), ("Win rate (closed)", "win_rate")]
    A["extended"] = B.comparison_table({n: perfs[n] for n in allres}, ext_keys)
    A["perf_all"] = pd.DataFrame([{"strategy": n, **p} for n, p in perfs.items()])
    A["stage5_check"] = stage5_consistency(root, base)
    log("3/8 risque…"); risk_sets = {"DeepTradeSim": base, "Buy & Hold": bh, "Passive 50%": pas, "Rules-only": rules}
    A["risk_profile"] = pd.DataFrame({n: R.risk_profile(r, mcfg) for n, r in risk_sets.items()}).T.reset_index(names="strategy")
    A["dd_episodes"] = {n: M_ for n, M_ in ((n, M.drawdown_episodes(r.equity["value"], r.equity["date"], r.capital, 5)) for n, r in {"DeepTradeSim": base, "Buy & Hold": bh}.items())}
    A["yearly"] = R.yearly_breakdown({"DeepTradeSim": base, "Buy & Hold": bh, "Passive 50%": pas}, mcfg); A["risk_periods"] = R.highest_risk_periods(base, bt["stress"]["worst_windows"])
    A["risk_periods_bh"] = R.highest_risk_periods(bh, bt["stress"]["worst_windows"], top_n=1)
    A["shocks"] = R.instant_shock_table(base, bt["stress"]["instant_shocks"]); A["rf_sens"] = R.rf_sensitivity({"DeepTradeSim": base, "Buy & Hold": bh, "Rules-only": rules}, mcfg, bt["metrics"]["risk_free_sensitivity"])
    st = bt["statistics"]; A["bootstrap"] = R.block_bootstrap_sharpe({n: r.equity["ret"].to_numpy() for n, r in risk_sets.items()}, mcfg, st["bootstrap_samples"], st["bootstrap_block"], st["bootstrap_seed"])
    A["alpha_beta"] = pd.DataFrame([{"strategy": n, **R.alpha_beta(allres[n].equity["ret"], bh.equity["ret"], mcfg.rf_daily, mcfg.periods_per_year)}
                                    for n in ("DeepTradeSim", "Passive 50%", "Rules-only", "deeptradesim_lstm")])
    log("4/8 agents…"); tm = pd.read_csv(root / "data/processed/features_targets_unscaled.csv").query("split=='train'")["target"].mean()
    A["forecast_quality"] = R.forecast_quality(base.decisions, ctx.market, float(tm), ctx.exp.trading.threshold); A["agent_activity"] = R.agent_activity(base.decisions)
    log("5/8 sensibilités coûts…"); s = bt["sensitivity"]
    A["cost_grid"] = R.cost_grid(ctx, s["fee_rates"], s["slippage_rates"]); A["cost_grid_fixed"] = R.cost_grid(ctx, s["fee_rates"], s["slippage_rates"], fixed_threshold=ctx.exp.trading.threshold)
    log("6/8 sensibilités paramètres…"); A["param_sens"] = R.parameter_sensitivity(ctx, s); A["grid_th_exp"] = R.threshold_exposure_grid(ctx, s["thresholds"], s["max_exposures"])
    log("7/8 stress…"); A["stress"] = R.stress_tests(ctx, bt["stress"])
    n1 = placebo_n or st["placebo_permutations"]; log(f"8/8 placebo ({n1} décalages + {perm_n} permutations)…")
    A["placebo_shift"] = R.placebo_test(ctx, base, n1, st["placebo_seed"], "circular_shift"); A["placebo_perm"] = R.placebo_test(ctx, base, perm_n, st["placebo_seed"] + 1, "permutation")
    obs = perfs["DeepTradeSim"]; A["placebo_shift_summary"] = R.placebo_summary(obs, A["placebo_shift"]); A["placebo_perm_summary"] = R.placebo_summary(obs, A["placebo_perm"])
    # diagnostic Validation (CONTAMINÉ par la sélection de modèle : jamais utilisé pour conclure)
    vm = BacktestMarket(root, "validation"); vres = BacktestEngine(ctx.exp, ctx.prediction, vm).run(name="validation_diagnostic"); vbh = B.buy_and_hold_result(vm, ctx.exp)
    A["validation_diag"] = pd.DataFrame([{"strategy": n, **r.performance(mcfg)} for n, r in {"DeepTradeSim (validation)": vres, "Buy & Hold (validation)": vbh}.items()])
    A["splits"] = split_overview(root); A["run_digest"] = base.digest()
    return A


def save_all(A: dict, root: Path = ROOT) -> Path:
    from .backtesting import reporting as P
    out = root / "outputs/backtesting"; fig = out / "figures"; fig.mkdir(parents=True, exist_ok=True); ctx = A["ctx"]; mcfg = ctx.mcfg; main = A["main"]; base = A["base"]; theta = ctx.exp.trading.threshold
    view = {**main, "Passive 50%": A["controls"]["Passive 50%"]}
    P.save_core_outputs(out, base, A["perf_all"], A["comparison"], A["extended"])
    for k in ("risk_profile", "yearly", "risk_periods", "risk_periods_bh", "shocks", "rf_sens", "bootstrap", "cost_grid", "cost_grid_fixed", "param_sens", "grid_th_exp", "stress",
              "placebo_shift", "placebo_perm", "placebo_shift_summary", "placebo_perm_summary", "validation_diag", "splits", "stage5_check", "alpha_beta"):
        A[k].to_csv(out / f"{ {'cost_grid': 'sensitivity_costs_d5', 'cost_grid_fixed': 'sensitivity_costs_fixed_theta', 'param_sens': 'sensitivity_parameters', 'grid_th_exp': 'sensitivity_threshold_exposure', 'stress': 'stress_tests'}.get(k, k) }.csv", index=False)
    for n, d in A["dd_episodes"].items(): d.to_csv(out / f"drawdown_episodes_{n.replace(' & ', '_and_').replace(' ', '_').lower()}.csv", index=False)
    (out / "forecast_quality.json").write_text(json.dumps(A["forecast_quality"], indent=2)); (out / "agent_activity.json").write_text(json.dumps(A["agent_activity"], indent=2, default=str))
    perf_tbl = pd.DataFrame({"Métrique": ["Rendement", "Sharpe", "Max DD", "Ordres"], "DeepTradeSim": [f"{A['perfs']['DeepTradeSim'][k]:.3g}" for k in ("total_return", "sharpe_ratio", "max_drawdown", "n_fills")],
                             "B&H": [f"{A['perfs']['Buy & Hold'][k]:.3g}" for k in ("total_return", "sharpe_ratio", "max_drawdown", "n_fills")]})
    P.fig_equity(view, base.capital, fig / "01_equity_curve.png"); P.fig_cumulative(view, fig / "02_cumulative_returns.png"); P.fig_drawdown(view, fig / "03_drawdown_curve.png")
    P.fig_returns_dist(main, mcfg, fig / "04_daily_returns_distribution.png"); P.fig_monthly(base, fig / "05_monthly_returns.png"); P.fig_rolling_sharpe(main, mcfg, fig / "06_rolling_sharpe.png")
    P.fig_exposure(base, ctx.exp.trading.max_exposure_fraction, fig / "07_portfolio_exposure.png"); P.fig_trades(base, fig / "08_buy_sell_transactions.png"); P.fig_vs_bh(main, mcfg, fig / "09_deeptradesim_vs_buy_and_hold.png")
    P.fig_dashboard(view, mcfg, perf_tbl, fig / "10_performance_dashboard.png")
    P.fig_cost_heatmap(A["cost_grid"], "total_return", "Sensibilité aux coûts — rendement total (%), θ recalculé (D5)", fig / "11_cost_sensitivity_total_return.png")
    P.fig_cost_heatmap(A["cost_grid"], "sharpe_ratio", "Sensibilité aux coûts — Sharpe, θ recalculé (D5)", fig / "11b_cost_sensitivity_sharpe.png", fmt="{:.2f}", scale=1.0)
    P.fig_param_sensitivity(A["param_sens"], A["perfs"]["Buy & Hold"]["total_return"], fig / "12_parameter_sensitivity.png")
    P.fig_placebo(A["placebo_shift"], A["perfs"]["DeepTradeSim"], fig / "13_placebo_circular_shift.png"); P.fig_forecast_scatter(base.decisions, ctx.market, theta, fig / "14_forecast_vs_realized.png")
    P.fig_stress(A["stress"], 0, 0, fig / "15_stress_tests.png")
    import matplotlib.pyplot as plt; plt.close("all")
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--quick", action="store_true"); a = ap.parse_args(); matplotlib.use("Agg")
    A = compute_all(ROOT, placebo_n=30 if a.quick else None, perm_n=20 if a.quick else 100); out = save_all(A, ROOT); print("écrit :", out)
    print(A["comparison"].to_string()); print(A["stage5_check"].to_string())


if __name__ == "__main__":
    main()
