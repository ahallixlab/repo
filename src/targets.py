"""Dates decision/entry/target et cibles Open-to-Open (brute et ajustée candidate).

Chronologie (en SÉANCES OBSERVÉES, pas en jours calendaires) :
  decision_date = t   (features calculées à la clôture de t, prédiction après la clôture)
  entry_date    = t+1 (entrée simulée à l'Open de t+1)
  target_date   = t+2 (sortie simulée à l'Open de t+2 ; sert aussi à assigner la partition)
Les shifts négatifs ci-dessous ne servent QU'À fabriquer les cibles/dates, jamais les features.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TARGET_CHOICES = ("raw", "adjusted")


def add_trading_dates(df: pd.DataFrame) -> pd.DataFrame:
    """Retourne decision_date, entry_date, target_date (NaT pour les 2 dernières lignes selon le cas)."""
    if not df["Date"].is_monotonic_increasing or df["Date"].duplicated().any():
        raise ValueError("Les dates doivent être uniques et triées croissantes.")
    return pd.DataFrame(
        {
            "decision_date": df["Date"],
            "entry_date": df["Date"].shift(-1),
            "target_date": df["Date"].shift(-2),
        },
        index=df.index,
    )


def adjusted_open(df: pd.DataFrame) -> pd.Series:
    """AdjOpen = Open * AdjClose / Close (candidat ; la source de Adj Close n'est pas confirmée)."""
    return df["Open"] * df["Adj Close"] / df["Close"]


def compute_targets(df: pd.DataFrame) -> pd.DataFrame:
    """target_raw = log(Open[t+2]/Open[t+1]) ; target_adjusted = même formule sur AdjOpen ; + prix d'entrée/sortie bruts."""
    open_raw = df["Open"]
    adj = adjusted_open(df)
    entry_open = open_raw.shift(-1)
    exit_open = open_raw.shift(-2)
    return pd.DataFrame(
        {
            "target_raw": np.log(exit_open / entry_open),
            "target_adjusted": np.log(adj.shift(-2) / adj.shift(-1)),
            "entry_open": entry_open,
            "exit_open": exit_open,
        },
        index=df.index,
    )


def select_target(targets: pd.DataFrame, choice: str = "raw") -> pd.Series:
    """Choisit la colonne cible de référence (configurable : 'raw' par défaut, 'adjusted' pour comparaison)."""
    if choice not in TARGET_CHOICES:
        raise ValueError(f"target.choice doit être dans {TARGET_CHOICES}, reçu : {choice!r}")
    return targets[f"target_{choice}"].rename("target")


def compare_targets(df: pd.DataFrame) -> dict:
    """Statistiques de comparaison brute vs ajustée sur les lignes où les deux existent."""
    d = df[["target_raw", "target_adjusted"]].dropna()
    diff = d["target_adjusted"] - d["target_raw"]
    return {
        "n": int(len(d)),
        "correlation": float(d["target_raw"].corr(d["target_adjusted"])),
        "mean_raw": float(d["target_raw"].mean()),
        "mean_adjusted": float(d["target_adjusted"].mean()),
        "std_raw": float(d["target_raw"].std()),
        "std_adjusted": float(d["target_adjusted"].std()),
        "n_diff_nonzero": int((diff.abs() > 1e-12).sum()),
        "mean_abs_diff": float(diff.abs().mean()),
        "max_abs_diff": float(diff.abs().max()),
        "sign_disagreements": int((np.sign(d["target_raw"]) != np.sign(d["target_adjusted"])).sum()),
    }
