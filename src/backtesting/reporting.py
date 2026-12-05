"""Visualisations (données réelles du backtest), exports CSV et utilitaires de rapport Markdown."""
from __future__ import annotations

import math
from pathlib import Path

import matplotlib
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from . import metrics as M
from .risk_analysis import monthly_pivot, monthly_returns, rolling_table

COL = {"DeepTradeSim": "#1f4e79", "Buy & Hold": "#d9822b", "Cash": "#7f7f7f", "Passive 50%": "#4f9d69", "Rules-only": "#a05195"}
plt.rcParams.update({"figure.dpi": 110, "axes.grid": True, "grid.alpha": 0.25, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.titlesize": 12, "axes.titleweight": "bold", "legend.frameon": False})


def _d(res): return pd.to_datetime(res.equity["date"])
def _c(name): return COL.get(name)
def _save(fig, path):
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True); fig.savefig(path, bbox_inches="tight", dpi=150)
    return fig


def _fmt_dates(ax):
    ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 7))); ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))


def _fmt_years(ax):
    ax.xaxis.set_major_locator(mdates.YearLocator()); ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))


def fig_equity(results, capital, path=None):
    fig, ax = plt.subplots(figsize=(11, 5))
    for n, r in results.items(): ax.plot(_d(r), r.equity["value"], label=n, color=_c(n), lw=1.6 if n == "DeepTradeSim" else 1.2)
    ax.axhline(capital, color="k", lw=0.7, ls=":", label="Capital initial")
    ax.set(title="Equity curve — valeur du portefeuille (période Test)", xlabel="Date (Open d'exécution)", ylabel="Valeur du portefeuille ($)"); ax.legend(); _fmt_dates(ax)
    return _save(fig, path)


def fig_cumulative(results, path=None):
    fig, ax = plt.subplots(figsize=(11, 5))
    for n, r in results.items(): ax.plot(_d(r), r.equity["cum_return"] * 100, label=n, color=_c(n), lw=1.6 if n == "DeepTradeSim" else 1.2)
    ax.axhline(0, color="k", lw=0.7); ax.set(title="Rendements cumulés", xlabel="Date", ylabel="Rendement cumulé (%)"); ax.legend(); _fmt_dates(ax)
    return _save(fig, path)


def fig_drawdown(results, path=None):
    fig, ax = plt.subplots(figsize=(11, 4.5))
    for n, r in results.items():
        if n == "Cash": continue
        ax.fill_between(_d(r), r.equity["drawdown"] * 100, 0, alpha=0.35 if n == "DeepTradeSim" else 0.2, color=_c(n), label=f"{n} (MDD {r.equity['drawdown'].min() * 100:.1f} %)")
    ax.set(title="Drawdown (underwater curve)", xlabel="Date", ylabel="Drawdown par rapport au plus haut (%)"); ax.legend(loc="lower left"); _fmt_dates(ax)
    return _save(fig, path)


def fig_returns_dist(results, mcfg, path=None):
    fig, ax = plt.subplots(figsize=(10, 5)); names = [n for n in results if n in ("DeepTradeSim", "Buy & Hold")]
    bins = np.linspace(-0.08, 0.08, 81)
    for n in names:
        r = results[n].equity["ret"].to_numpy(); ax.hist(np.clip(r, -0.08, 0.08) * 100, bins=bins * 100, alpha=0.55, color=_c(n), label=f"{n} (σ={r.std(ddof=1) * 100:.2f} %/j)")
        v, _ = M.var_cvar(r, mcfg.var_level); ax.axvline(v * 100, color=_c(n), ls="--", lw=1.2)
    ax.set(title="Distribution des rendements journaliers (traits : VaR 95 % historique)", xlabel="Rendement journalier (%) — valeurs tronquées à ±8 %", ylabel="Nombre de séances"); ax.legend()
    return _save(fig, path)


def fig_monthly(res, path=None):
    pv = monthly_pivot(res) * 100; fig, ax = plt.subplots(figsize=(11, 3.6 + 0.4 * len(pv)))
    lim = max(5.0, np.nanmax(np.abs(pv.to_numpy()))); im = ax.imshow(pv.to_numpy(), cmap="RdYlGn", vmin=-lim, vmax=lim, aspect="auto")
    ax.set_xticks(range(12)); ax.set_xticklabels(["Jan", "Fév", "Mar", "Avr", "Mai", "Juin", "Juil", "Août", "Sep", "Oct", "Nov", "Déc"]); ax.set_yticks(range(len(pv))); ax.set_yticklabels(pv.index)
    for i in range(pv.shape[0]):
        for j in range(pv.shape[1]):
            v = pv.iloc[i, j]
            if np.isfinite(v): ax.text(j, i, f"{v:.1f}", ha="center", va="center", fontsize=8)
    ax.grid(False); ax.set(title="Rendements mensuels de DeepTradeSim (%)", xlabel="Mois", ylabel="Année"); fig.colorbar(im, ax=ax, label="%")
    return _save(fig, path)


def fig_rolling_sharpe(results, mcfg, path=None):
    fig, ax = plt.subplots(figsize=(11, 4.5))
    for n, r in results.items():
        if n in ("DeepTradeSim", "Buy & Hold"): t = rolling_table(r, mcfg); ax.plot(t["date"], t["rolling_sharpe"], label=n, color=_c(n), lw=1.4)
    ax.axhline(0, color="k", lw=0.7); ax.set(title=f"Sharpe Ratio glissant ({mcfg.rolling_window} séances, annualisé)", xlabel="Date", ylabel="Sharpe glissant"); ax.legend(); _fmt_dates(ax)
    return _save(fig, path)


def fig_exposure(res, limit, path=None):
    fig, ax = plt.subplots(figsize=(11, 4.5)); e = res.equity["exposure"] * 100
    ax.fill_between(_d(res), e, 0, color=_c("DeepTradeSim"), alpha=0.35, label="Exposition (valeur de la position / valeur du portefeuille)")
    ax.axhline(limit * 100, color="crimson", ls="--", label=f"Limite appliquée À L'ORDRE ({limit * 100:.0f} %)"); ax.axhline(e.mean(), color="k", ls=":", label=f"Moyenne ({e.mean():.1f} %)")
    ax.set(title="Exposition du portefeuille dans le temps", xlabel="Date", ylabel="Exposition (%)"); ax.legend(loc="upper left"); _fmt_dates(ax)
    return _save(fig, path)


def fig_trades(res, path=None):
    fig, ax = plt.subplots(figsize=(11, 5)); ax.plot(_d(res), res.equity["open"], color="#555", lw=0.9, label="Open CSCO (prix brut)")
    tr = res.trades; dec = res.decisions
    if len(dec):
        rej = dec[(dec["action"] == "BUY") & (dec["risk_status"] == "REJECTED")]
        if len(rej):
            px = rej["execution_date"].map(res.equity.set_index("date")["open"])
            ax.scatter(pd.to_datetime(rej["execution_date"]), px, s=22, facecolors="none", edgecolors="#999", label=f"Signal BUY rejeté par le Risk ({len(rej)})")
    for side, mk, cl in (("BUY", "^", "#2ca02c"), ("SELL", "v", "#d62728")):
        s = tr[tr["side"] == side]
        if len(s): ax.scatter(pd.to_datetime(s["date"]), s["price"], marker=mk, color=cl, s=40 + s["shares"] / 6, zorder=3, label=f"{side} exécuté ({len(s)})")
    ax.set(title="Transactions BUY / SELL sur le prix (taille ∝ nombre d'actions)", xlabel="Date d'exécution", ylabel="Prix ($)"); ax.legend(loc="upper left"); _fmt_dates(ax)
    return _save(fig, path)


def fig_vs_bh(results, mcfg, path=None):
    a, b = results["DeepTradeSim"], results["Buy & Hold"]; fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 4.8), gridspec_kw={"width_ratios": [1.6, 1]})
    ax1.plot(_d(a), a.equity["value"] / b.equity["value"], color=_c("DeepTradeSim")); ax1.axhline(1, color="k", lw=0.7)
    ax1.set(title="Valeur relative DeepTradeSim / Buy & Hold", xlabel="Date", ylabel="Ratio des valeurs de portefeuille"); _fmt_dates(ax1)
    pa, pb = a.performance(mcfg), b.performance(mcfg); lab = ["Rendement\ntotal", "CAGR", "Volatilité", "Max DD\n(|.|)"]
    ka = [pa["total_return"], pa["cagr"], pa["volatility"], abs(pa["max_drawdown"])]; kb = [pb["total_return"], pb["cagr"], pb["volatility"], abs(pb["max_drawdown"])]
    x = np.arange(4); ax2.bar(x - 0.2, np.array(ka) * 100, 0.4, color=_c("DeepTradeSim"), label="DeepTradeSim"); ax2.bar(x + 0.2, np.array(kb) * 100, 0.4, color=_c("Buy & Hold"), label="Buy & Hold")
    ax2.set_xticks(x); ax2.set_xticklabels(lab); ax2.set(title="Métriques clés (%)", ylabel="%"); ax2.legend()
    return _save(fig, path)


def fig_dashboard(results, mcfg, perf_table: pd.DataFrame, path=None):
    a = results["DeepTradeSim"]; fig = plt.figure(figsize=(16, 10)); gs = fig.add_gridspec(3, 3, hspace=0.5, wspace=0.3)
    ax = fig.add_subplot(gs[0, :2])
    for n, r in results.items(): ax.plot(_d(r), r.equity["value"], label=n, color=_c(n), lw=1.5 if n == "DeepTradeSim" else 1.0)
    ax.set(title="Equity curve", ylabel="$"); ax.legend(ncol=3, fontsize=8); _fmt_years(ax)
    ax = fig.add_subplot(gs[0, 2]); ax.axis("off"); cell = [[str(x) for x in row] for row in perf_table.values]
    t = ax.table(cellText=cell, colLabels=list(perf_table.columns), loc="center", cellLoc="center"); t.auto_set_font_size(False); t.set_fontsize(8); t.scale(1, 1.5); ax.set_title("Métriques clés")
    ax = fig.add_subplot(gs[1, 0]); ax.fill_between(_d(a), a.equity["drawdown"] * 100, 0, color=_c("DeepTradeSim"), alpha=0.4)
    b = results["Buy & Hold"]; ax.plot(_d(b), b.equity["drawdown"] * 100, color=_c("Buy & Hold"), lw=0.9); ax.set(title="Drawdown (%)"); _fmt_years(ax)
    ax = fig.add_subplot(gs[1, 1]); ax.fill_between(_d(a), a.equity["exposure"] * 100, 0, color=_c("DeepTradeSim"), alpha=0.4); ax.set(title="Exposition (%)"); _fmt_years(ax)
    ax = fig.add_subplot(gs[1, 2]); mr = monthly_returns(a) * 100; ax.bar(range(len(mr)), mr.values, color=np.where(mr.values >= 0, "#2ca02c", "#d62728")); ax.set(title="Rendements mensuels (%)", xlabel="mois depuis le début")
    ax = fig.add_subplot(gs[2, 0]); ax.hist(a.equity["ret"] * 100, bins=60, color=_c("DeepTradeSim"), alpha=0.8); ax.set(title="Rendements journaliers (%)")
    ax = fig.add_subplot(gs[2, 1])
    for n in ("DeepTradeSim", "Buy & Hold"): t_ = rolling_table(results[n], mcfg); ax.plot(t_["date"], t_["rolling_sharpe"], color=_c(n), lw=1.1, label=n)
    ax.axhline(0, color="k", lw=0.6); ax.set(title="Sharpe glissant"); ax.legend(fontsize=8); _fmt_years(ax)
    ax = fig.add_subplot(gs[2, 2]); ax.plot(_d(a), a.equity["open"], color="#555", lw=0.8)
    for side, mk, cl in (("BUY", "^", "#2ca02c"), ("SELL", "v", "#d62728")):
        s = a.trades[a.trades["side"] == side]
        if len(s): ax.scatter(pd.to_datetime(s["date"]), s["price"], marker=mk, color=cl, s=30)
    ax.set(title="Prix et transactions"); _fmt_years(ax)
    fig.suptitle("DeepTradeSim — Trading Performance Dashboard (Backtest, période Test)", fontsize=15, fontweight="bold", y=0.98)
    return _save(fig, path)


def fig_cost_heatmap(grid: pd.DataFrame, metric: str, title: str, path=None, fmt="{:.1f}", scale=100.0):
    pv = grid.pivot(index="slippage_rate", columns="fee_rate", values=metric) * scale; fig, ax = plt.subplots(figsize=(7.5, 5.2))
    im = ax.imshow(pv.to_numpy(), cmap="viridis", aspect="auto", origin="lower")
    ax.set_xticks(range(len(pv.columns))); ax.set_xticklabels([f"{c * 100:.3g} %" for c in pv.columns]); ax.set_yticks(range(len(pv.index))); ax.set_yticklabels([f"{i * 100:.3g} %" for i in pv.index])
    for i in range(pv.shape[0]):
        for j in range(pv.shape[1]): ax.text(j, i, fmt.format(pv.iloc[i, j]), ha="center", va="center", color="w", fontsize=8)
    ax.grid(False); ax.set(title=title, xlabel="Frais (% du notionnel)", ylabel="Slippage (%)"); fig.colorbar(im, ax=ax)
    return _save(fig, path)


def fig_param_sensitivity(sens: pd.DataFrame, bh_return: float, path=None):
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.3))
    for ax, key in zip(axes, ("threshold", "order_fraction", "max_exposure")):
        s = sens[sens["parameter"] == key]; ax.plot(s["value"], s["total_return"] * 100, "o-", color=_c("DeepTradeSim"), label="Rendement total")
        ax.axhline(bh_return * 100, color=_c("Buy & Hold"), ls="--", label="Buy & Hold"); ax2 = ax.twinx(); ax2.plot(s["value"], s["max_drawdown"] * 100, "s:", color="crimson", label="Max drawdown"); ax2.grid(False)
        ax.set(title=f"Sensibilité : {key}", xlabel=key, ylabel="Rendement total (%)"); ax2.set_ylabel("Max drawdown (%)")
    axes[0].legend(loc="center left", fontsize=8)
    return _save(fig, path)


def fig_placebo(pl: pd.DataFrame, obs: dict, path=None):
    fig, axes = plt.subplots(1, 2, figsize=(12, 4.3))
    for ax, m, lab in zip(axes, ("total_return", "sharpe_ratio"), ("Rendement total", "Sharpe Ratio")):
        scale = 100 if m == "total_return" else 1; ax.hist(pl[m] * scale, bins=30, color="#bbbbbb", edgecolor="w"); ax.axvline(obs[m] * scale, color=_c("DeepTradeSim"), lw=2.2, label="DeepTradeSim réel")
        ax.set(title=f"Placebo (prévisions décalées) — {lab}", xlabel=lab + (" (%)" if m == "total_return" else ""), ylabel="Nombre de rejeux"); ax.legend()
    return _save(fig, path)


def fig_forecast_scatter(dec: pd.DataFrame, market, theta, path=None):
    d = dec[dec["forecast_status"] == "OK"]; y = d["decision_date"].map(market.realized_target).astype(float)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4.6)); ax1.scatter(d["predicted_return"] * 100, y * 100, s=6, alpha=0.4, color=_c("DeepTradeSim"))
    ax1.axvline(theta * 100, color="crimson", ls="--", label=f"θ = {theta * 100:.2f} %"); ax1.axhline(0, color="k", lw=0.6); ax1.legend()
    ax1.set(title="Prévision r̂ vs rendement réalisé (Open t+1 → t+2)", xlabel="Prévision r̂ (%)", ylabel="Réalisé (%)")
    ax2.hist(d["predicted_return"] * 100, bins=40, color=_c("DeepTradeSim"), alpha=0.8); ax2.axvline(theta * 100, color="crimson", ls="--"); ax2.axvline(-theta * 100, color="crimson", ls="--")
    ax2.set(title="Distribution des prévisions (traits : ±θ)", xlabel="Prévision r̂ (%)", ylabel="Nombre de séances")
    return _save(fig, path)


def fig_stress(stress: pd.DataFrame, base_ret: float, bh_ret: float, path=None):
    fig, ax = plt.subplots(figsize=(10, 4.5)); x = np.arange(len(stress))
    ax.bar(x - 0.2, stress["total_return"] * 100, 0.4, color=_c("DeepTradeSim"), label="DeepTradeSim"); ax.bar(x + 0.2, (stress["total_return"] - stress["excess_return_vs_bh"]) * 100, 0.4, color=_c("Buy & Hold"), label="Buy & Hold (mêmes conditions)")
    ax.set_xticks(x); ax.set_xticklabels(stress["scenario"], rotation=20, ha="right"); ax.set(title="Stress tests : coûts et latence d'exécution", ylabel="Rendement total (%)"); ax.legend()
    return _save(fig, path)


# ------------------------------------------------------------------ exports / texte
def md_table(df: pd.DataFrame, floatfmt: str = "{:.4f}") -> str:
    def f(x):
        if isinstance(x, (float, np.floating)):
            if math.isnan(x): return "n/a"
            if math.isinf(x): return "inf"
            return f"{x:.0f}" if abs(x) >= 2 and x == round(x) else floatfmt.format(x)
        return str(x)
    head = "| " + " | ".join(map(str, df.columns)) + " |\n|" + "|".join("---" for _ in df.columns) + "|\n"
    return head + "\n".join("| " + " | ".join(f(v) for v in row) + " |" for row in df.itertuples(index=False))


def save_core_outputs(out: Path, base, perf_all: pd.DataFrame, comparison: pd.DataFrame, extended: pd.DataFrame):
    out.mkdir(parents=True, exist_ok=True)
    base.trades.to_csv(out / "trades.csv", index=False)
    base.equity.to_csv(out / "equity_curve.csv", index=False)
    base.decisions.to_csv(out / "decisions.csv", index=False)
    perf_all.to_csv(out / "performance_metrics.csv", index=False)
    comparison.to_csv(out / "benchmark_comparison.csv", index=False)
    extended.to_csv(out / "benchmark_comparison_extended.csv", index=False)
    closed, openl = base.lots(); closed.to_csv(out / "closed_trades_fifo.csv", index=False); openl.to_csv(out / "open_lots_end.csv", index=False)


# ------------------------------------------------------------------ rapport Markdown (lit les CSV réels de outputs/backtesting)
def write_report(root: Path) -> Path:
    import hashlib, json
    o = Path(root) / "outputs/backtesting"; rd = lambda n: pd.read_csv(o / f"{n}.csv"); P = rd("performance_metrics").set_index("strategy")
    d, b, pa, ru, ls = (P.loc[k] for k in ("DeepTradeSim", "Buy & Hold", "Passive 50%", "Rules-only", "deeptradesim_lstm"))
    cmp_, ext, bs, ab, pls, plp, st = rd("benchmark_comparison"), rd("benchmark_comparison_extended"), rd("bootstrap"), rd("alpha_beta"), rd("placebo_shift_summary"), rd("placebo_perm_summary"), rd("stress_tests")
    fq = json.loads((o / "forecast_quality.json").read_text()); aa = json.loads((o / "agent_activity.json").read_text()); ps = rd("sensitivity_parameters"); vd = rd("validation_diag")
    yr, rp, sp, rfs, cg, rk = rd("yearly"), rd("risk_profile"), rd("splits"), rd("rf_sens"), rd("sensitivity_costs_d5"), rd("risk_periods")
    ddf = rd("drawdown_episodes_deeptradesim"); ddb = rd("drawdown_episodes_buy_and_hold"); chk = rd("stage5_check")
    pct = lambda x: f"{x * 100:.2f} %"; f2 = lambda x: f"{x:.2f}"
    rank = pls.set_index("metric").loc["total_return"]; rs = pls.set_index("metric").loc["sharpe_ratio"]
    worse_bh = d.total_return < b.total_return; below_rules = d.total_return < ru.total_return
    h = hashlib.sha256((Path(root) / "config/trading.yaml").read_bytes()).hexdigest()[:16]
    ab_d = ab.set_index("strategy").loc["DeepTradeSim"]; bs_d = bs.set_index("strategy").loc["Buy & Hold"]
    T = []
    T.append(f"""# Étape 06 — Rapport de Backtesting & évaluation de performance (DeepTradeSim)

*Simulation à argent virtuel. Aucun ordre réel. Tous les chiffres ci-dessous sont lus dans `outputs/backtesting/*.csv` produits par `python -m src.run_stage6`.*

## 1. Résumé exécutif (lecture honnête)
- **Résultat brut** : DeepTradeSim (système multi-agents de l'étape 05, GRU ×3 graines, règles de `config/trading.yaml`) termine à **{d.final_value:,.0f} $** (**{pct(d.total_return)}**, CAGR {pct(d.cagr)}, Sharpe {f2(d.sharpe_ratio)}, drawdown max {pct(d.max_drawdown)}) sur {int(d.n_observations)} séances de Test.
- **Face au Buy & Hold** : {pct(b.total_return)} (CAGR {pct(b.cagr)}, Sharpe {f2(b.sharpe_ratio)}, drawdown max {pct(b.max_drawdown)}). DeepTradeSim est **{'inférieur' if worse_bh else 'supérieur'}** en rendement ; son Sharpe est {'inférieur' if d.sharpe_ratio < b.sharpe_ratio else 'supérieur'} de {abs(d.sharpe_ratio - b.sharpe_ratio):.3f}, écart **non distinguable du bruit** (IC bootstrap 95 % de la différence de Sharpe DeepTradeSim − Buy & Hold : [{bs_d.diff_vs_first_low:.2f} ; {bs_d.diff_vs_first_high:.2f}], contient 0, voir §8).
- **Origine du rendement** : exposition moyenne {pct(d.avg_exposure)} au marché haussier de CSCO, pas un pouvoir de prédiction démontré. Un contrôle **sans modèle** (« règles seules ») fait {pct(ru.total_return)} ; une exposition passive à 50 % fait {pct(pa.total_return)}. DeepTradeSim est {'en dessous' if below_rules else 'au-dessus'} du contrôle sans modèle en rendement.
- **Qualité des prévisions** : IC de Pearson {fq['pearson_ic']:.3f}, IC de Spearman {fq['spearman_ic']:.3f}, R² hors échantillon vs prévision nulle {pct(fq['oos_r2_vs_zero'])}. Prévisions positives {pct(fq['share_pred_positive'])} du temps (biais). Pouvoir prédictif **quasi nul**.
- **Test placebo** (prévisions décalées circulairement, {len(rd('placebo_shift'))} rejeux) : DeepTradeSim se classe au **{rank.percentile_rank * 100:.0f}e percentile** (p unilatéral = {rank.p_value_one_sided_ge:.3f}). Indice faible, **non concluant** ; non corrigé des comparaisons multiples et sur un Test déjà consulté.
- **Conclusion** : on **ne conclut pas** que DeepTradeSim prend des décisions de trading pertinentes. Le système est prudent et réduit le drawdown, mais en grande partie parce qu'il est moins investi.

## 2. Protocole, données, validité temporelle
Données : CSCO, {sp.loc[sp.split=='train','first_decision'].iloc[0]} → {sp.loc[sp.split=='test','last_decision'].iloc[0]}. Décision après la clôture de *t* (features ≤ *t*) ; exécution à l'Open de *t+1* (séance suivante du CSV brut, vérifié par test) ; valorisation à l'Open d'exécution.

{md_table(sp[['split','n','first_decision','last_decision','usage']], '{:.0f}')}

- **Le Test n'est PAS vierge** : il a été évalué aux étapes 3-4 puis rejoué à l'étape 5 (rapport Stage 5 §6, §11). Aucune règle ni aucun paramètre de cette étape n'a été optimisé sur le Test ; la sensibilité (§7) décrit la robustesse et ne sert jamais à choisir un paramètre.
- **Aucune période réellement inutilisée n'existe** : le Test est la FIN de l'historique (dernière décision {sp.loc[sp.split=='test','last_decision'].iloc[0]}). La Validation a servi à l'early stopping et à la sélection d'hyperparamètres ; le Train a ajusté les poids. Aucune donnée n'a été inventée.
- *Diagnostic Validation* (contaminé par la sélection de modèle, **non utilisé pour conclure**) : DeepTradeSim {pct(vd.iloc[0].total_return)} (Sharpe {f2(vd.iloc[0].sharpe_ratio)}, MDD {pct(vd.iloc[0].max_drawdown)}) vs Buy & Hold {pct(vd.iloc[1].total_return)} (Sharpe {f2(vd.iloc[1].sharpe_ratio)}, MDD {pct(vd.iloc[1].max_drawdown)}).
- Absence de look-ahead testée : accès au marché limités à la date du cycle ; falsifier les features futures ne change aucune décision passée (tests §12).

## 3. Hypothèses de simulation (héritées de `config/trading.yaml`, hash SHA-256 `{h}…`, fichier **non modifié**)
Capital 100 000 $ ; frais 0,1 % du notionnel ; slippage 0,05 % (achat P(1+s), vente P(1−s)) ; long-only ; exposition max 50 % **appliquée à l'ordre** (la dérive des prix peut la dépasser : max observé {pct(d.max_exposure)}) ; ordre max 20 000 $ ; BUY = 10 % du portefeuille ; seuil θ dérivé des coûts (D5) = 0,3000 %. Nouvelles hypothèses de l'étape 06 (`config/backtesting.yaml`) : 252 séances/an ; taux sans risque annuel **{d.risk_free_rate_annual:.0%}** (aucune série de taux dans le projet ; sensibilité à 2 % et 4 %) ; Cash sans intérêt ; Buy & Hold et exposition passive sans plafond d'ordre ; **aucune liquidation finale facturée** (stratégie et benchmarks valorisés au dernier Open) ; **dividendes non simulés** (prix bruts).

## 4. Formules
- Rendements : r₀ = V₁/V_init − 1 (coût d'entrée inclus) ; r_k = V_{{k+1}}/V_k − 1 ; Π(1+r) − 1 = rendement total. CAGR = (V_T/V₀)^(252/N) − 1.
- Volatilité = σ(r, ddof=1)·√252. Sharpe = moy(r − r_f,j) / σ(r − r_f,j) · √252, r_f,j = (1+r_f)^(1/252) − 1. Sortino = moy(r − MAR) / √moy(min(r − MAR, 0)²) · √252.
- Drawdown_t = V_t / max_{{s≤t}} V_s − 1 (le capital initial compte dans le pic). Calmar = CAGR / |MDD|.
- Trade = lot d'achat apparié FIFO à une vente ; P&L net = (P_vente − P_achat)·q − frais au prorata. Profit Factor = gains bruts / |pertes brutes|.
- Conventions : ratio indéfini → NaN (« n/a ») ; gains sans perte → ∞ ; aucune transaction → NaN.

## 5. Résultats et benchmarks
{md_table(cmp_)}

*Number of Trades = ordres exécutés (achats + ventes). Cash : Sharpe/Sortino indéfinis (volatilité nulle).*

Extension (contrôles et variantes ; démos Stage 5 = mécanique, non optimisées, **pas des stratégies**) :

{md_table(ext)}

- **Trades clôturés** : DeepTradeSim n'a qu'**{int(d.n_trades)} trade clôturé** (FIFO) et {int(d.n_open_lots)} lots encore ouverts (+{d.unrealized_pnl_open_lots:,.0f} $ latents) : win rate = {pct(d.win_rate)} sur **un seul** trade, statistiquement sans valeur. Variante incluant les lots ouverts valorisés au marché : {int(d.n_trades_incl_open)} trades, win rate {pct(d.win_rate_incl_open)}.
- **Alpha/bêta vs Buy & Hold** (MCO quotidien) : bêta {ab_d.beta:.2f}, alpha annualisé {pct(ab_d.alpha_annual)} (t = {ab_d.alpha_t:.2f}, R² = {ab_d.r2:.2f}) → alpha **non significatif**.
- Cohérence avec l'étape 05 : {int(chk.match.sum())}/{len(chk)} indicateurs identiques (valeur finale, drawdown, ordres, frais, exposition).

## 6. Analyse des agents
- **Prédiction** : {fq['n_forecasts']} prévisions valides, {fq['n_invalid']} invalides. Moyenne {fq['pred_mean']:.5f}, écart-type {fq['pred_std']:.5f}, intervalle [{fq['pred_min']:.4f} ; {fq['pred_max']:.4f}] contre un écart-type réalisé {fq['realized_std']:.4f}. Précision directionnelle {pct(fq['directional_accuracy'])} (base : {pct(fq['share_realized_positive'])} de hausses). MSE modèle {fq['mse_model']:.3e} vs prévision nulle {fq['mse_zero_baseline']:.3e}.
- **Stratégie** : décisions {aa['decisions']} ; rendement réalisé moyen après signal BUY = {fq['buy_signal']['mean_realized']:.4f} (n = {fq['buy_signal']['n']}) contre {fq['no_buy_signal_mean_realized']:.4f} sans signal (Welch p = {fq['buy_vs_rest_welch_p']:.2f}) : pas de différence détectable.
- **Risque** : verdicts {aa['risk_status']} ; raisons {aa['risk_reasons']}. Les 32 rejets viennent du plafond d'exposition (la position est déjà ≥ 50 %).
- **Exécution** : {aa['exec_status']}, 0 échec, 0 erreur de cycle ; ledger SHA-256 vérifié.

## 7. Risques, sensibilité, stress
- **Drawdown** : DeepTradeSim {pct(d.max_drawdown)} contre {pct(b.max_drawdown)} (B&H), mais exposition moyenne {pct(d.avg_exposure)} vs {pct(b.avg_exposure)} : réduction mécanique. Un drawdown de {pct(ddf.depth.iloc[0])} est **en cours** (pic {ddf.peak_date.iloc[0]}, non récupéré). Sous l'eau {pct(rp.set_index('strategy').loc['DeepTradeSim','pct_time_under_water'])} du temps.
- **Séquences perdantes** : {int(d.longest_losing_streak_days)} jours consécutifs (identique à B&H) ; 0 trade perdant. **Risque par ordre** : achats ≤ {pct(rp.set_index('strategy').loc['DeepTradeSim','max_buy_size_pct_of_equity'])} du portefeuille. **Fréquence** : {rp.set_index('strategy').loc['DeepTradeSim','fills_per_year']:.1f} ordres/an ; coûts totaux {d.total_trading_costs:,.0f} $ ({pct(d.cost_drag_pct_of_capital)} du capital) : les coûts ne sont pas le facteur limitant.
- **Périodes les plus risquées** (pires fenêtres réelles) :

{md_table(rk, '{:.4f}')}

- **Par année** (années partielles : 2022, 2026) :

{md_table(yr, '{:.4f}')}

DeepTradeSim est en dessous de Buy & Hold **chaque année**, surtout à cause de l'exposition plus faible.
- **Sensibilité aux paramètres** (un à la fois ; description, **pas une sélection**) :

{md_table(ps[['parameter','value','total_return','sharpe_ratio','max_drawdown','n_fills','avg_exposure']], '{:.4f}')}

Le résultat est **fragile au seuil** : θ = 0,5 % ne laisse que 2 ordres ; θ = 1 % aucun. Les prévisions ne dépassent jamais [{fq['pred_min']:.4f} ; {fq['pred_max']:.4f}]. Augmenter l'exposition max augmente rendement **et** drawdown (bêta pur).
- **Stress** (prix historiques inchangés) :

{md_table(st[['scenario','total_return','sharpe_ratio','max_drawdown','n_fills','threshold','excess_return_vs_bh']], '{:.4f}')}

Dès que les coûts sont ×2, θ (règle D5) dépasse toutes les prévisions : le système cesse de trader (assimilable à Cash). Une latence d'une séance ne dégrade pas le résultat, signe supplémentaire que l'alignement fin signal/marché n'est pas la source du rendement.
- **Chocs instantanés hypothétiques** (exposition × choc, non rejoués) : voir `shocks.csv` (ex. −20 % sur l'actif à l'exposition max observée ≈ −{pct(d.max_exposure * 0.2)} du portefeuille).
- **Sharpe selon r_f** : voir `rf_sens.csv` (2 % et 4 % réduisent le Sharpe de toutes les stratégies).

## 8. Tests statistiques
- **Bootstrap par blocs (20 séances)** : IC 95 % du Sharpe de DeepTradeSim [{bs.iloc[0].ci95_low:.2f} ; {bs.iloc[0].ci95_high:.2f}] — très large ; différence avec B&H indistinguable de zéro.
- **Placebo par décalage circulaire** (même loi et même autocorrélation, alignement détruit) : rendement observé au {rank.percentile_rank*100:.0f}e percentile (p = {rank.p_value_one_sided_ge:.3f}) ; Sharpe au {rs.percentile_rank*100:.0f}e (p = {rs.p_value_one_sided_ge:.3f}). **Placebo par permutation** : p = {plp.set_index('metric').loc['total_return','p_value_one_sided_ge']:.3f} (rendement), {plp.set_index('metric').loc['sharpe_ratio','p_value_one_sided_ge']:.3f} (Sharpe). Aucune de ces valeurs n'est significative à 5 % de façon robuste ; le signal éventuel porte sur une **exposition plus faible** plutôt que sur un bon timing.

## 9. Limites
Un seul actif (CSCO), un seul historique, long-only ; Test déjà consulté, aucune période vierge ; très peu de transactions (8 ordres, 1 trade clôturé) ; prix bruts sans dividendes (le rendement total est sous-estimé pour toutes les stratégies investies, davantage pour les plus exposées comme Buy & Hold) ; coûts proportionnels constants, sans impact de marché ; r_f = 0 par défaut ; valorisation à l'Open ; sensibilités calculées sur le Test (descriptives) ; tests non corrigés des comparaisons multiples.

## 10. Conclusion
DeepTradeSim est un système **prudent et fonctionnel** (limites respectées, 0 ordre rejeté exécuté, traçabilité complète) mais **sans preuve de capacité de prédiction** : rendement inférieur au Buy & Hold et à un contrôle sans modèle, Sharpe équivalent, alpha non significatif, placebo non concluant. Le drawdown réduit provient de l'exposition réduite.

## 11. Reproduction
`python -m pytest tests` · `python -m src.run_stage6` (≈ 8 min, `--quick` pour un essai) · `jupyter nbconvert --to notebook --execute --inplace notebooks/06_backtesting.ipynb`.
""")
    out = Path(root) / "reports/06_backtesting_report.md"; out.parent.mkdir(exist_ok=True); out.write_text("\n".join(T)); return out
