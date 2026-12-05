"""Étape 08 — Robustesse statistique des prévisions et analyse de puissance.

Fonctions pures (numpy/pandas/scipy). Ne ré-entraîne rien : compare des prévisions DÉJÀ produites aux baselines
avec des tests appariés, des IC bootstrap par blocs et une analyse de puissance. Le Test a déjà été consulté
(étapes 3-6) : ces tests décrivent ce qui est détectable, ils ne servent JAMAIS à sélectionner un modèle.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats

# ----------------------------------------------------------------------------- pertes et tests appariés

def loss_differential(y: np.ndarray, p_base: np.ndarray, p_model: np.ndarray) -> np.ndarray:
    """d_t = (y-p_base)^2 - (y-p_model)^2. Positif : le modèle est meilleur que la baseline à la date t."""
    y, p_base, p_model = (np.asarray(a, float) for a in (y, p_base, p_model))
    return (y - p_base) ** 2 - (y - p_model) ** 2


def long_run_variance(d: np.ndarray, lag: int = 1) -> float:
    """Variance de longue période de Newey-West (noyau de Bartlett) de la série d."""
    d = np.asarray(d, float)
    n = len(d)
    e = d - d.mean()
    v = float(e @ e) / n
    for k in range(1, lag + 1):
        g = float(e[k:] @ e[:-k]) / n
        v += 2.0 * (1.0 - k / (lag + 1.0)) * g
    return max(v, 1e-30)


def diebold_mariano(d: np.ndarray, lag: int = 1) -> dict:
    """Test de Diebold-Mariano (H0 : E[d]=0) avec correction de Harvey-Leybourne-Newbold (horizon 1)."""
    d = np.asarray(d, float)
    n = len(d)
    lrv = long_run_variance(d, lag)
    stat = d.mean() / np.sqrt(lrv / n)
    stat *= np.sqrt((n - 1.0) / n)           # correction HLN pour h = 1
    p_two = 2.0 * stats.t.sf(abs(stat), df=n - 1)
    p_one = stats.t.sf(stat, df=n - 1)         # H1 : le modèle est MEILLEUR (d > 0)
    return {"dm_stat": float(stat), "p_two_sided": float(p_two), "p_model_better": float(p_one), "lrv": float(lrv), "n": int(n)}


def block_bootstrap_mean(d: np.ndarray, n_samples: int, block: int, seed: int) -> np.ndarray:
    """Bootstrap circulaire par blocs de la moyenne de d (préserve l'autocorrélation locale)."""
    d = np.asarray(d, float)
    n = len(d)
    rng = np.random.default_rng(seed)
    n_blocks = int(np.ceil(n / block))
    starts = rng.integers(0, n, size=(n_samples, n_blocks))
    idx = (starts[:, :, None] + np.arange(block)[None, None, :]) % n
    idx = idx.reshape(n_samples, -1)[:, :n]
    return d[idx].mean(axis=1)


def compare_to_baseline(y, p_base, p_model, *, lag: int, n_boot: int, block: int, seed: int, alpha: float = 0.05) -> dict:
    """Résumé complet : écart relatif de MSE (positif = amélioration), DM, IC bootstrap."""
    y = np.asarray(y, float)
    d = loss_differential(y, p_base, p_model)
    mse_b = float(np.mean((y - np.asarray(p_base, float)) ** 2))
    mse_m = float(np.mean((y - np.asarray(p_model, float)) ** 2))
    dm = diebold_mariano(d, lag)
    boots = block_bootstrap_mean(d, n_boot, block, seed)
    lo, hi = np.quantile(boots, [alpha / 2, 1 - alpha / 2])
    rel = lambda v: 100.0 * v / mse_b  # noqa: E731
    return {"mse_baseline": mse_b, "mse_model": mse_m, "improvement_pct": rel(d.mean()),
            "ci_low_pct": rel(lo), "ci_high_pct": rel(hi), **dm,
            "sigma_d_lr": float(np.sqrt(dm["lrv"]))}


def verdict(row: dict, alpha: float = 0.05) -> str:
    if row["p_model_better"] < alpha and row["ci_low_pct"] > 0:
        return "Significativement meilleur que la baseline"
    if row["p_two_sided"] < alpha and row["improvement_pct"] < 0:
        return "Significativement moins bon que la baseline"
    return "Non distinguable de la baseline"


# ----------------------------------------------------------------------------- directionnel et IC

def directional_test(y: np.ndarray, pred: np.ndarray) -> dict:
    """Précision directionnelle (séances avec y != 0 et pred != 0) testée contre DEUX références :
    50 % (hasard) et le taux de hausse réalisé, c'est-à-dire la précision d'une règle « toujours haussier »
    (un modèle qui prédit presque toujours « hausse » atteint ce taux sans aucune information)."""
    y, pred = np.asarray(y, float), np.asarray(pred, float)
    m = (y != 0) & (pred != 0)
    k = int((np.sign(y[m]) == np.sign(pred[m])).sum())
    n = int(m.sum())
    up_rate = float((y[m] > 0).mean())
    res50 = stats.binomtest(k, n, 0.5, alternative="two-sided")
    resup = stats.binomtest(k, n, up_rate, alternative="two-sided")
    ci = res50.proportion_ci(confidence_level=0.95, method="exact")
    return {"n": n, "hits": k, "accuracy": k / n, "ci_low": float(ci.low), "ci_high": float(ci.high),
            "p_vs_50pct": float(res50.pvalue), "always_up_accuracy": up_rate, "p_vs_always_up": float(resup.pvalue),
            "share_pred_up": float((pred[m] > 0).mean())}


def information_coefficients(y, pred) -> dict:
    pr, pp = stats.pearsonr(y, pred)
    sr, sp = stats.spearmanr(y, pred)
    return {"pearson": float(pr), "pearson_p": float(pp), "spearman": float(sr), "spearman_p": float(sp)}


# ----------------------------------------------------------------------------- puissance

def required_observations(sigma_d: float, delta: float, alpha: float = 0.05, power: float = 0.80) -> float:
    """Nombre d'observations pour détecter une amélioration moyenne `delta` de la perte (test bilatéral, DM)."""
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    return float((z * sigma_d / delta) ** 2)


def required_observations_gaussian(rel_improvement: float, alpha: float = 0.05, power: float = 0.80) -> float:
    """Observations nécessaires pour détecter, par test DM, un prédicteur optimalement calibré dont le MSE est
    inférieur de `rel_improvement` (ex. 0,01 = 1 %) à celui de la baseline nulle. Hypothèse : rendement et signal
    gaussiens, indépendance des séances. Alors R²_oos = rho² = rel_improvement et Var(d)/E(d)² = (4 - 2 rho²)/rho².
    Les queues épaisses des rendements réels augmentent ce nombre : c'est donc une borne basse optimiste."""
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    r2 = float(rel_improvement)
    return float(z ** 2 * (4.0 - 2.0 * r2) / r2)


def minimum_detectable_improvement(sigma_d: float, n: int, alpha: float = 0.05, power: float = 0.80) -> float:
    z = stats.norm.ppf(1 - alpha / 2) + stats.norm.ppf(power)
    return float(z * sigma_d / np.sqrt(n))


def sharpe_inference(returns: np.ndarray, periods: int = 252, alpha: float = 0.05) -> dict:
    """Sharpe annualisé, erreur standard de Lo (2002, i.i.d.), IC et durée nécessaire pour rejeter SR = 0."""
    r = np.asarray(returns, float)
    n = len(r)
    sr = r.mean() / r.std(ddof=1)                      # par séance
    se = np.sqrt((1.0 + 0.5 * sr ** 2) / n)
    z = stats.norm.ppf(1 - alpha / 2)
    sr_a = sr * np.sqrt(periods)
    years_needed = (z ** 2) * (1.0 + 0.5 * sr ** 2) / (sr ** 2) / periods
    return {"sharpe_annual": float(sr_a), "se_annual": float(se * np.sqrt(periods)),
            "ci_low": float((sr - z * se) * np.sqrt(periods)), "ci_high": float((sr + z * se) * np.sqrt(periods)),
            "n_obs": int(n), "years_observed": float(n / periods), "years_needed_for_significance": float(years_needed)}


# ----------------------------------------------------------------------------- baseline linéaire (Ridge)

def fit_ridge_baseline(train: pd.DataFrame, valid: pd.DataFrame, test: pd.DataFrame, alphas: list[float]) -> tuple[np.ndarray, float, dict]:
    """Ridge sur les 19 features mises à l'échelle. alpha choisi sur la VALIDATION ; prévisions Test renvoyées."""
    from sklearn.linear_model import Ridge

    cols = [c for c in train.columns if c.startswith("scaled_")]
    Xtr, ytr = train[cols].to_numpy(), train["target"].to_numpy()
    Xva, yva = valid[cols].to_numpy(), valid["target"].to_numpy()
    scores = {}
    for a in alphas:
        scores[a] = float(np.mean((yva - Ridge(alpha=a).fit(Xtr, ytr).predict(Xva)) ** 2))
    best = min(scores, key=scores.get)
    model = Ridge(alpha=best).fit(Xtr, ytr)
    return model.predict(test[cols].to_numpy()), float(best), scores
