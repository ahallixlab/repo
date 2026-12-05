"""Scaling sans data leakage : fit sur Train uniquement, transform sur Train/Validation/Test.

Seules les colonnes de features sont scalées. Dates, targets, split, prix bruts et métadonnées restent intacts.
"""
from __future__ import annotations

from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.preprocessing import RobustScaler, StandardScaler

SCALERS = {"standard": StandardScaler, "robust": RobustScaler}


def make_scaler(method: str = "robust"):
    """Instancie le scaler choisi ('robust' : médiane/IQR, résistant aux queues épaisses ; 'standard' : moyenne/écart-type)."""
    if method not in SCALERS:
        raise ValueError(f"scaling.method doit être dans {list(SCALERS)}, reçu : {method!r}")
    return SCALERS[method]()


def check_finite(values, name: str = "matrice") -> None:
    """Lève ValueError si NaN ou inf présents."""
    arr = np.asarray(values, dtype="float64")
    if np.isnan(arr).any():
        raise ValueError(f"{name} contient des NaN.")
    if np.isinf(arr).any():
        raise ValueError(f"{name} contient des valeurs infinies.")


def fit_scaler_on_train(train_df: pd.DataFrame, feature_columns: list[str], method: str = "robust"):
    """Fit du scaler sur les features de Train UNIQUEMENT (le DataFrame passé doit être le Train)."""
    if "split" in train_df.columns and not (train_df["split"] == "train").all():
        raise ValueError("fit_scaler_on_train : le DataFrame contient des lignes hors Train.")
    check_finite(train_df[feature_columns], "features Train")
    scaler = make_scaler(method)
    scaler.fit(train_df[feature_columns].to_numpy(dtype="float64"))
    return scaler


def transform_features(scaler, df: pd.DataFrame, feature_columns: list[str], prefix: str = "scaled_") -> pd.DataFrame:
    """Applique scaler.transform (aucun refit) et renvoie un DataFrame de colonnes `prefix + feature`."""
    X = scaler.transform(df[feature_columns].to_numpy(dtype="float64"))
    check_finite(X, "features scalées")
    return pd.DataFrame(X, index=df.index, columns=[prefix + c for c in feature_columns])


def scale_splits(df: pd.DataFrame, feature_columns: list[str], method: str = "robust", prefix: str = "scaled_"):
    """Fit sur Train puis transforme chaque partition. Retourne (scaler, {split: DataFrame scalé des seules features})."""
    scaler = fit_scaler_on_train(df[df["split"] == "train"], feature_columns, method)
    scaled = {s: transform_features(scaler, df[df["split"] == s], feature_columns, prefix) for s in ("train", "validation", "test")}
    return scaler, scaled


def scaler_parameters(scaler) -> dict:
    """Paramètres appris (listes JSON-sérialisables) : preuve de ce que le scaler a vu."""
    if isinstance(scaler, RobustScaler):
        return {"center_median": scaler.center_.tolist(), "scale_iqr": scaler.scale_.tolist()}
    return {"mean": scaler.mean_.tolist(), "scale_std": scaler.scale_.tolist(), "n_samples_seen": int(scaler.n_samples_seen_)}


def save_scaler(scaler, feature_columns: list[str], path: str | Path, method: str) -> None:
    """Sauvegarde le scaler avec la liste ORDONNÉE des features (joblib)."""
    joblib.dump({"scaler": scaler, "feature_columns": list(feature_columns), "method": method}, path)


def load_scaler(path: str | Path) -> dict:
    """Recharge {'scaler', 'feature_columns', 'method'}."""
    return joblib.load(path)
