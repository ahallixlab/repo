"""Features causales : chaque valeur à la ligne i n'utilise que les lignes <= i (information disponible à la clôture de t).

Interdits respectés : pas de bfill, pas d'interpolation, pas de fenêtre centrée, pas de shift négatif, aucune target.
Les NaN de warm-up (début de série) sont conservés ici ; ils sont retirés plus tard dans preprocessing.py.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

DEFAULT_FEATURES_CFG = {
    "lag_windows": [1, 2, 3, 5],
    "sma_windows": [5, 10, 20],
    "volatility_windows": [5, 10, 20],
    "rsi_window": 14,
    "volume_ratio_window": 20,
    "volume_anomaly": {"window": 21, "threshold": 0.1},
    "include_volume_anomaly_flag": False,
    "exclude": [],
}


def rsi_wilder(close: pd.Series, window: int = 14) -> pd.Series:
    """RSI de Wilder (lissage exponentiel alpha=1/window, causal). Retourne une valeur dans [0, 100]."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    avg_loss = loss.ewm(alpha=1.0 / window, adjust=False, min_periods=window).mean()
    with np.errstate(divide="ignore", invalid="ignore"):
        rsi = 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)
    rsi = rsi.where(~((avg_gain == 0) & (avg_loss == 0)), 50.0)  # série plate : RSI neutre
    rsi = rsi.where(~((avg_loss == 0) & (avg_gain > 0)), 100.0)
    return rsi


def volume_anomaly_flag(volume: pd.Series, window: int = 21, threshold: float = 0.1) -> pd.Series:
    """True si Volume < threshold x médiane des `window` séances PRÉCÉDENTES (shift(1) => causal). Warm-up -> False."""
    prev_median = volume.shift(1).rolling(window, min_periods=window).median()
    return (volume < threshold * prev_median).fillna(False).astype(bool)


def compute_features(df: pd.DataFrame, cfg: dict | None = None) -> pd.DataFrame:
    """Calcule les features causales à partir des colonnes Open/High/Low/Close/Volume (par nom).

    Retourne un DataFrame de même index que `df`, colonnes = features (en anglais), hors `exclude`.
    """
    c = {**DEFAULT_FEATURES_CFG, **(cfg or {})}
    close, open_, high, low, vol = df["Close"], df["Open"], df["High"], df["Low"], df["Volume"]
    f = pd.DataFrame(index=df.index)

    f["return_cc_1"] = np.log(close / close.shift(1))            # Close-to-Close (log)
    f["return_oo_1"] = np.log(open_ / open_.shift(1))            # Open-to-Open historique (log), jusqu'à Open[t]
    f["overnight_gap"] = open_ / close.shift(1) - 1.0            # Open[t] / Close[t-1] - 1
    f["intraday_return"] = close / open_ - 1.0                   # Close[t] / Open[t] - 1
    for k in c["lag_windows"]:
        f[f"return_cc_lag_{k}"] = f["return_cc_1"].shift(k)      # rendement observé k séances plus tôt
    for w in c["sma_windows"]:
        f[f"sma_ratio_{w}"] = close.rolling(w, min_periods=w).mean() / close - 1.0   # ratio relatif, pas de prix absolu
    for w in c["volatility_windows"]:
        f[f"volatility_{w}"] = f["return_cc_1"].rolling(w, min_periods=w).std()
    f[f"rsi_{c['rsi_window']}"] = rsi_wilder(close, c["rsi_window"])
    f["volume_change_1"] = np.log(vol / vol.shift(1))            # log-variation du volume (volume > 0 validé)
    w = c["volume_ratio_window"]
    f[f"volume_ratio_{w}"] = vol / vol.rolling(w, min_periods=w).mean()
    f["hl_range_rel"] = (high - low) / close
    rng = (high - low)
    pos = (close - low) / rng.where(rng > 0)
    f["close_position_hl"] = pos.where(rng > 0, 0.5)             # High == Low : position neutre (même séance, causal)
    if c["include_volume_anomaly_flag"]:
        a = c["volume_anomaly"]
        f["volume_anomaly_flag"] = volume_anomaly_flag(vol, a["window"], a["threshold"]).astype(float)

    drop = [x for x in c["exclude"] if x in f.columns]
    unknown = [x for x in c["exclude"] if x not in f.columns]
    if unknown:
        raise KeyError(f"features.exclude contient des noms inconnus : {unknown}")
    return f.drop(columns=drop)


def assert_no_target_in_features(feature_columns: list[str], forbidden_prefixes=("target", "entry_open", "exit_open")) -> None:
    """Lève ValueError si une colonne de feature ressemble à une target / une donnée future."""
    bad = [c for c in feature_columns if c.startswith(tuple(forbidden_prefixes)) or "target" in c]
    if bad:
        raise ValueError(f"Colonnes de feature interdites (target / futur) : {bad}")
