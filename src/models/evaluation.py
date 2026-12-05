"""Métriques de régression, baselines et graphiques (rendements log, jamais convertis en prix ni en profit)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

import matplotlib.pyplot as plt  # noqa: E402

UNIT = "rendement log log(Open[t+2]/Open[t+1])"


def directional_accuracy(y_true, y_pred) -> tuple[float, int, int]:
    """Part des cas où sign(y_pred) == sign(y_true). RÈGLE : on EXCLUT les observations où y_true ou y_pred vaut
    exactement 0 (signe indéfini). Retourne (accuracy, n_évaluées, n_exclues). accuracy = NaN si n_évaluées = 0."""
    yt, yp = np.asarray(y_true, float), np.asarray(y_pred, float)
    valid = (yt != 0) & (yp != 0)
    n_eval = int(valid.sum())
    if n_eval == 0:
        return float("nan"), 0, int(len(yt))
    return float((np.sign(yt[valid]) == np.sign(yp[valid])).mean()), n_eval, int(len(yt) - n_eval)


def regression_metrics(y_true, y_pred) -> dict:
    """MSE, RMSE, MAE, R² (1 - SSE/SST avec la moyenne de y_true de la partition évaluée) et Directional Accuracy."""
    yt, yp = np.asarray(y_true, float).ravel(), np.asarray(y_pred, float).ravel()
    if yt.shape != yp.shape or len(yt) == 0:
        raise ValueError("y_true et y_pred doivent avoir la même taille non nulle.")
    if not (np.isfinite(yt).all() and np.isfinite(yp).all()):
        raise ValueError("NaN/inf dans y_true ou y_pred.")
    err = yp - yt
    mse = float(np.mean(err ** 2))
    sst = float(np.sum((yt - yt.mean()) ** 2))
    da, n_eval, n_excl = directional_accuracy(yt, yp)
    return {"mse": mse, "rmse": float(np.sqrt(mse)), "mae": float(np.mean(np.abs(err))),
            "r2": float(1 - np.sum(err ** 2) / sst) if sst > 0 else float("nan"),
            "directional_accuracy": da, "da_n_evaluated": n_eval, "da_n_excluded_zero": n_excl, "n": int(len(yt))}


def baseline_predictions(kind: str, y_train, n: int) -> np.ndarray:
    """'zero' : 0.0 ; 'train_mean' : moyenne de la target du TRAIN uniquement (jamais Validation/Test)."""
    if kind == "zero":
        return np.zeros(n)
    if kind == "train_mean":
        return np.full(n, float(np.mean(y_train)))
    raise ValueError("kind doit être 'zero' ou 'train_mean'.")


def prediction_frame(seq_set, y_pred, model_name: str) -> pd.DataFrame:
    """Prédictions alignées sur decision_date / target_date (vérifie les tailles)."""
    if len(y_pred) != len(seq_set):
        raise AssertionError("Nombre de prédictions différent du nombre de séquences.")
    df = seq_set.frame()
    df.insert(0, "split", seq_set.name)
    df.insert(0, "model", model_name)
    df["y_pred"] = np.asarray(y_pred, float)
    df["residual"] = df["y_pred"] - df["y_true"]
    return df


def metrics_table(preds: pd.DataFrame) -> pd.DataFrame:
    """Une ligne par (model, split) à partir d'un DataFrame de prédictions concaténées."""
    rows = []
    for (m, s), g in preds.groupby(["model", "split"], sort=False):
        rows.append({"model": m, "split": s, **regression_metrics(g["y_true"], g["y_pred"])})
    return pd.DataFrame(rows)


# ----------------------------- graphiques -----------------------------
def _save(fig, path):
    if path is not None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(path, dpi=130, bbox_inches="tight")
    return fig


def plot_loss_curves(histories: dict, path=None):
    """Loss MSE Train / Validation par epoch pour chaque modèle (échelle log, meilleur epoch repéré)."""
    fig, axes = plt.subplots(1, len(histories), figsize=(6 * len(histories), 4), squeeze=False)
    for ax, (name, h) in zip(axes[0], histories.items()):
        df = pd.DataFrame(h["epochs"])
        ax.plot(df["epoch"], df["train_loss"], label="Train (mode eval)")
        ax.plot(df["epoch"], df["val_loss"], label="Validation")
        ax.axvline(h["best_epoch"], color="gray", ls="--", label=f"meilleur epoch = {h['best_epoch']}")
        ax.set_yscale("log"); ax.set_xlabel("epoch"); ax.set_ylabel("MSE (rendement log)²  [échelle log]")
        ax.set_title(f"{name.upper()} — loss par epoch"); ax.legend(); ax.grid(alpha=.3)
    fig.tight_layout()
    return _save(fig, path)


def plot_pred_vs_true(pred_df: pd.DataFrame, split: str, path=None):
    """Target réelle vs prédite : série temporelle (par target_date) + nuage de points avec diagonale y=x."""
    models = [m for m in pred_df["model"].unique()]
    fig, axes = plt.subplots(len(models), 2, figsize=(13, 3.6 * len(models)), squeeze=False,
                             gridspec_kw={"width_ratios": [2.2, 1]})
    for r, m in enumerate(models):
        g = pred_df[(pred_df["model"] == m) & (pred_df["split"] == split)]
        a, b = axes[r]
        a.plot(g["target_date"], g["y_true"], lw=.6, color="tab:gray", label="réel")
        a.plot(g["target_date"], g["y_pred"], lw=1.0, color="tab:red", label="prédit")
        a.set_title(f"{m.upper()} — {split} : réel vs prédit"); a.set_xlabel("target_date (date de sortie)")
        a.set_ylabel(UNIT); a.legend(); a.grid(alpha=.3)
        b.scatter(g["y_pred"], g["y_true"], s=4, alpha=.4)
        lim = np.percentile(np.abs(g["y_true"]), 99.5)
        b.plot([-lim, lim], [-lim, lim], "k--", lw=.8, label="y = x")
        b.set_xlim(-lim, lim); b.set_ylim(-lim, lim)
        b.set_xlabel("prédit"); b.set_ylabel("réel"); b.set_title("nuage (axes zoomés à 99,5 %)"); b.legend(); b.grid(alpha=.3)
    fig.tight_layout()
    return _save(fig, path)


def plot_error_comparison(table: pd.DataFrame, splits=("validation", "test"), path=None):
    """Barres RMSE et MAE par modèle (axe y partant de 0, unités = rendement log)."""
    fig, axes = plt.subplots(1, 2, figsize=(11, 4))
    for ax, metric in zip(axes, ("rmse", "mae")):
        piv = table[table["split"].isin(splits)].pivot(index="model", columns="split", values=metric)[list(splits)]
        piv.plot.bar(ax=ax, rot=0); ax.set_ylim(0, None)
        ax.set_ylabel(f"{metric.upper()} (rendement log)"); ax.set_title(f"{metric.upper()} par modèle"); ax.grid(axis="y", alpha=.3)
    fig.tight_layout()
    return _save(fig, path)


def plot_residuals(pred_df: pd.DataFrame, split: str, path=None):
    """Histogrammes des résidus (prédit − réel) par modèle, sur une même échelle."""
    models = list(pred_df["model"].unique())
    g = pred_df[pred_df["split"] == split]
    lim = np.percentile(np.abs(g["residual"]), 99.5)
    fig, axes = plt.subplots(1, len(models), figsize=(4 * len(models), 3.6), sharey=True, squeeze=False)
    for ax, m in zip(axes[0], models):
        ax.hist(g[g["model"] == m]["residual"].clip(-lim, lim), bins=60, color="tab:blue", alpha=.8)
        ax.axvline(0, color="k", lw=.8); ax.set_title(m); ax.set_xlabel("résidu (prédit − réel), rendement log")
    axes[0][0].set_ylabel("effectif"); fig.suptitle(f"Résidus — {split} (queues tronquées à 99,5 %)")
    fig.tight_layout()
    return _save(fig, path)
