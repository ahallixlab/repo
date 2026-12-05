"""Tests de l'Étape 08 (robustesse statistique) : fonctions pures, déterministes, sans dépendance à PyTorch."""
import numpy as np

from src import robustness as RB


def test_loss_differential_sign():
    y = np.array([1.0, -1.0, 2.0])
    assert (RB.loss_differential(y, np.zeros(3), y) > 0).all()          # prédiction parfaite : meilleur que 0
    assert (RB.loss_differential(y, y, np.zeros(3)) < 0).all()          # l'inverse


def test_dm_identical_forecasts_not_significant():
    rng = np.random.default_rng(0)
    y = rng.normal(0, 0.016, 976)
    d = RB.loss_differential(y, np.zeros_like(y), np.zeros_like(y) + 1e-9)
    assert RB.diebold_mariano(d)["p_two_sided"] > 0.05 or np.allclose(d, 0, atol=1e-12)


def test_dm_detects_strong_signal():
    rng = np.random.default_rng(1)
    z = rng.normal(size=2000)
    y = 0.4 * z + rng.normal(0, 0.2, 2000)
    r = RB.compare_to_baseline(y, np.zeros_like(y), 0.4 * z, lag=1, n_boot=500, block=20, seed=3)
    assert r["improvement_pct"] > 0 and r["p_model_better"] < 0.01 and r["ci_low_pct"] > 0
    assert RB.verdict(r) == "Significativement meilleur que la baseline"


def test_bootstrap_is_reproducible():
    d = np.random.default_rng(2).normal(size=300)
    a = RB.block_bootstrap_mean(d, 200, 20, 7)
    assert np.allclose(a, RB.block_bootstrap_mean(d, 200, 20, 7))
    assert not np.allclose(a, RB.block_bootstrap_mean(d, 200, 20, 8))


def test_power_formulas():
    n1 = RB.required_observations_gaussian(0.01)
    assert 3000 < n1 < 3300                                             # ≈ 31,4 / rho² pour 1 %
    assert RB.required_observations_gaussian(0.02) < n1                 # plus grand effet : moins de données
    sd = 2.0
    n = RB.required_observations(sd, 0.1)
    assert abs(RB.minimum_detectable_improvement(sd, int(round(n))) - 0.1) < 0.005


def test_directional_test_always_up_has_no_information():
    rng = np.random.default_rng(4)
    y = np.where(rng.random(1000) < 0.53, 1.0, -1.0)
    r = RB.directional_test(y, np.ones(1000))
    assert abs(r["accuracy"] - r["always_up_accuracy"]) < 1e-12 and r["p_vs_always_up"] > 0.9


def test_sharpe_years_needed_matches_formula():
    r = np.random.default_rng(5).normal(0.0008, 0.01, 1000)
    s = RB.sharpe_inference(r)
    sr = r.mean() / r.std(ddof=1)
    assert abs(s["years_needed_for_significance"] - 1.96 ** 2 * (1 + 0.5 * sr ** 2) / sr ** 2 / 252) < 0.05


def test_wilson_ci_and_sma_agent_causality():
    import pandas as pd

    from src.technical_baseline import SmaCrossoverAgent, wilson_ci
    lo, hi = wilson_ci(7, 7)
    assert 0.6 < lo < 0.7 and hi == 1.0 or abs(hi - 1.0) < 1e-9
    assert wilson_ci(0, 0)[0] != wilson_ci(0, 0)[0]                     # NaN si n = 0
    idx = [f"2020-01-{d:02d}" for d in range(1, 29)]
    up = pd.Series(range(1, 29), index=idx, dtype=float)               # tendance haussière : SMA rapide > SMA lente
    ag = SmaCrossoverAgent(up, fast=3, slow=6, value=0.01)
    assert ag.forecast(idx[-1]).predicted_return > 0 and ag.forecast(idx[0]).predicted_return == 0.0
    down = SmaCrossoverAgent(up[::-1].set_axis(idx), fast=3, slow=6, value=0.01)
    assert down.forecast(idx[-1]).predicted_return < 0
    # causalité : changer le futur ne modifie pas le signal passé
    fut = up.copy(); fut.iloc[-5:] = 1.0
    assert SmaCrossoverAgent(fut, 3, 6).forecast(idx[10]).predicted_return == ag.forecast(idx[10]).predicted_return
