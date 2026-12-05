"""Étape 08 — Robustesse statistique et analyse de puissance : python -m src.run_stage8

AJOUT en lecture seule sur les étapes 1-7 : réutilise des prévisions Test déjà produites, ne ré-entraîne aucun modèle,
n'écrit que dans outputs/robustness/. Répond à : « les écarts avec la baseline sont-ils significatifs ? »
et « combien de données faudrait-il pour détecter une amélioration donnée ? »."""
from __future__ import annotations

import json
from pathlib import Path

import matplotlib
import numpy as np
import pandas as pd
import yaml

from . import robustness as RB

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LABELS = {"gru_system": "GRU Étape 4 (système, 3 graines)", "gru_stage3": "GRU Étape 3", "lstm_stage3": "LSTM Étape 3",
          "ridge": "Régression Ridge (19 features)", "train_mean": "Baseline moyenne d'entraînement"}


def load_inputs(root: Path, cfg: dict) -> pd.DataFrame:
    P = cfg["paths"]
    test = pd.read_csv(root / P["test_scaled"], parse_dates=["decision_date"])[["decision_date", "target"]]
    s3 = pd.read_csv(root / P["stage3_predictions"], parse_dates=["decision_date"])
    s3 = s3[s3["split"] == "test"].pivot(index="decision_date", columns="model", values="y_pred")
    dec = pd.read_csv(root / P["system_decisions"], parse_dates=["decision_date"])[["decision_date", "predicted_return"]]
    df = test.merge(dec, on="decision_date", how="inner").merge(s3.reset_index(), on="decision_date", how="inner")
    df = df.rename(columns={"predicted_return": "gru_system", "gru": "gru_stage3", "lstm": "lstm_stage3"}).sort_values("decision_date").reset_index(drop=True)
    return df


def main() -> None:
    cfg = yaml.safe_load((ROOT / "config/robustness.yaml").read_text(encoding="utf-8"))
    S, P = cfg["statistics"], cfg["paths"]
    out = ROOT / cfg["paths"]["outputs_dir"]; (out / "figures").mkdir(parents=True, exist_ok=True)
    df = load_inputs(ROOT, cfg)
    assert len(df) == 976, f"attendu 976 séances de Test, obtenu {len(df)}"
    y = df["target"].to_numpy()

    # baseline linéaire (alpha choisi sur la Validation)
    tr = pd.read_csv(ROOT / P["train_scaled"]); va = pd.read_csv(ROOT / P["validation_scaled"])
    te = pd.read_csv(ROOT / P["test_scaled"], parse_dates=["decision_date"]).set_index("decision_date").loc[df["decision_date"]].reset_index()
    ridge_pred, ridge_alpha, ridge_scores = RB.fit_ridge_baseline(tr, va, te, cfg["baselines_extra"]["ridge_alphas"])
    df["ridge"] = ridge_pred
    base = df["zero_return"].to_numpy()

    # tests appariés vs baseline « rendement nul »
    rows = []
    for key in ["gru_system", "gru_stage3", "lstm_stage3", "ridge", "train_mean"]:
        r = RB.compare_to_baseline(y, base, df[key].to_numpy(), lag=S["newey_west_lag"], n_boot=S["bootstrap_samples"], block=S["bootstrap_block"], seed=S["bootstrap_seed"], alpha=S["alpha"])
        r.update({"model": key, "label": LABELS[key]}); rows.append(r)
    t = pd.DataFrame(rows)
    k = len(t)
    t["p_two_sided_bonferroni"] = (t["p_two_sided"] * k).clip(upper=1.0)
    t["verdict"] = [RB.verdict(r, S["alpha"]) for r in t.to_dict("records")]
    cols = ["model", "label", "mse_baseline", "mse_model", "improvement_pct", "ci_low_pct", "ci_high_pct", "dm_stat", "p_two_sided", "p_two_sided_bonferroni", "p_model_better", "sigma_d_lr", "n", "verdict"]
    t[cols].to_csv(out / "paired_tests_vs_zero_baseline.csv", index=False)

    # directionnel et IC (système GRU)
    dt = RB.directional_test(y, df["gru_system"].to_numpy()); ic = RB.information_coefficients(y, df["gru_system"].to_numpy())
    pd.DataFrame([{**dt, **ic}]).to_csv(out / "directional_and_ic_gru_system.csv", index=False)

    # puissance : (a) formule gaussienne indépendante du modèle, (b) vérification avec l'écart de pertes réel du GRU système
    pw_rows = []
    n_test = len(df)
    sig = float(t.loc[t["model"] == "gru_system", "sigma_d_lr"].iloc[0]); mse_b = float(t.loc[t["model"] == "gru_system", "mse_baseline"].iloc[0])
    mde_emp = 100 * RB.minimum_detectable_improvement(sig, n_test, S["alpha"], S["power"]) / mse_b
    for imp in cfg["power"]["improvements_pct"]:
        ng = RB.required_observations_gaussian(imp / 100.0, S["alpha"], S["power"])
        ne = RB.required_observations(sig, mse_b * imp / 100.0, S["alpha"], S["power"])
        pw_rows.append({"improvement_pct": imp, "n_required_gaussian": ng, "years_gaussian": ng / S["periods_per_year"],
                        "equivalent_stocks_976obs": ng / n_test, "n_required_empirical_gru": ne, "years_empirical_gru": ne / S["periods_per_year"]})
    pw = pd.DataFrame(pw_rows); pw.to_csv(out / "power_analysis.csv", index=False)
    # amélioration minimale détectable avec le Test actuel (976 séances), formule gaussienne inversée
    grid = np.linspace(0.0005, 0.2, 4000)
    mde_gauss = 100 * float(grid[np.argmax([RB.required_observations_gaussian(g, S["alpha"], S["power"]) <= n_test for g in grid])])

    # Sharpe : durée nécessaire
    eq = pd.read_csv(ROOT / P["equity_curve"])
    sh = RB.sharpe_inference(eq["ret"].to_numpy(), S["periods_per_year"], S["alpha"])
    (out / "sharpe_inference.json").write_text(json.dumps(sh, indent=2), encoding="utf-8")

    summary = {"n_test": n_test, "ridge_alpha_selected_on_validation": ridge_alpha, "ridge_validation_mse": ridge_scores,
               "alpha": S["alpha"], "power": S["power"], "mde_pct_test_976_gaussian": mde_gauss, "mde_pct_test_976_empirical_gru": mde_emp, "directional_gru_system": dt, "ic_gru_system": ic, "sharpe": sh,
               "note": "Le Test a déjà été consulté : ces résultats décrivent la détectabilité, ils ne sélectionnent aucun modèle."}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    # figure 1 : IC bootstrap (forêt)
    fig, ax = plt.subplots(figsize=(8.2, 3.6))
    tt = t.iloc[::-1]
    ax.errorbar(tt["improvement_pct"], range(len(tt)), xerr=[tt["improvement_pct"] - tt["ci_low_pct"], tt["ci_high_pct"] - tt["improvement_pct"]], fmt="o", color="#2D5C3A", ecolor="#5BA87A", capsize=4)
    ax.axvline(0, color="#B3261E", lw=1.2, ls="--"); ax.set_yticks(range(len(tt))); ax.set_yticklabels(tt["label"])
    ax.set_xlabel("Amélioration relative du MSE Test vs « rendement nul » (%, IC 95 % bootstrap par blocs)"); ax.set_title("Tous les IC contiennent 0 : aucune supériorité démontrée")
    ax.grid(axis="x", alpha=0.3); fig.tight_layout(); fig.savefig(out / "figures/01_paired_ci_forest.png", dpi=160); plt.close(fig)

    # figure 2 : puissance (formule gaussienne + point empirique GRU)
    imps = np.linspace(0.3, 6, 120)
    ng = [RB.required_observations_gaussian(i / 100, S["alpha"], S["power"]) for i in imps]
    ne = [RB.required_observations(sig, mse_b * i / 100, S["alpha"], S["power"]) for i in imps]
    fig, ax = plt.subplots(figsize=(8.2, 3.6))
    ax.plot(imps, np.array(ng) / 252, color="#2D5C3A", lw=2.2, label="Prédicteur calibré (gaussien)")
    ax.plot(imps, np.array(ne) / 252, color="#5BA87A", lw=1.6, ls=":", label="Écart de pertes réel du GRU")
    ax.axhline(n_test / 252, color="#B3261E", ls="--", lw=1.2); ax.text(imps[-1], n_test / 252 * 1.08, f"Test actuel : {n_test / 252:.1f} ans", ha="right", color="#B3261E")
    ax.set_yscale("log"); ax.set_xlabel("Amélioration relative du MSE à détecter (%)"); ax.set_ylabel("Années de données (log)")
    ax.set_title("Puissance 80 %, seuil 5 % : durée nécessaire pour détecter une amélioration"); ax.grid(alpha=0.3); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(out / "figures/02_power_curve.png", dpi=160); plt.close(fig)
    # ---------- stratégie à règles techniques (SMA 20/50) et taux de réussite ----------
    from .technical_baseline import run_sma_benchmark, wilson_ci
    sma = run_sma_benchmark(ROOT)
    pm = pd.read_csv(ROOT / "outputs/backtesting/performance_metrics.csv").set_index("strategy")
    keep = ["final_value", "total_return", "cagr", "volatility", "sharpe_ratio", "max_drawdown", "n_fills", "avg_exposure", "total_trading_costs"]
    rows_b = []
    for lab, src in [("DeepTradeSim (GRU)", pm.loc["DeepTradeSim"]), ("Buy & Hold", pm.loc["Buy & Hold"])]:
        rows_b.append({"strategy": lab, **{k: float(src[k]) for k in keep}})
    rows_b.append({"strategy": "Règle technique SMA 20/50", **{k: float(sma["perf"][k]) for k in keep}})
    pd.DataFrame(rows_b).to_csv(out / "technical_rule_benchmark.csv", index=False)
    fq = json.loads((ROOT / "outputs/backtesting/forecast_quality.json").read_text(encoding="utf-8"))
    dts = pm.loc["DeepTradeSim"]
    n_all = int(dts["n_trades_incl_open"]); w_all = int(round(float(dts["win_rate_incl_open"]) * n_all))
    n_buy = int(fq["buy_signal"]["n"]); w_buy = int(round(fq["buy_signal"]["hit_rate_up"] * n_buy))
    hr = []
    for lab, k, n in [("DeepTradeSim — lots clôturés", int(dts["winning_trades"]), int(dts["n_trades"])),
                      ("DeepTradeSim — lots clôturés + ouverts (latent)", w_all, n_all),
                      ("DeepTradeSim — signaux BUY suivis d'une hausse (décision)", w_buy, n_buy),
                      ("Règle SMA 20/50 — lots clôturés", sma["wins_closed"], sma["n_closed"])]:
        lo, hi = wilson_ci(k, n)
        hr.append({"mesure": lab, "gagnants": k, "n": n, "taux": k / n if n else float("nan"), "ic95_bas": lo, "ic95_haut": hi})
    pd.DataFrame(hr).to_csv(out / "trade_hit_rates.csv", index=False)
    print(pd.DataFrame(rows_b).round(4).to_string()); print(pd.DataFrame(hr).round(3).to_string())

    print(t[["label", "improvement_pct", "ci_low_pct", "ci_high_pct", "p_two_sided", "verdict"]].to_string())
    print(pw.to_string()); print('MDE gauss %.2f%% emp %.2f%%' % (mde_gauss, mde_emp)); print('ridge alpha', ridge_alpha); print(json.dumps(sh, indent=2)); print(dt, ic)


if __name__ == "__main__":
    main()
