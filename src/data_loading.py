"""Chargement, vérification d'intégrité (SHA-256) et validation du CSV brut CSCO.

Le CSV brut n'est JAMAIS modifié : toutes les fonctions le lisent en lecture seule.
Les colonnes sont toujours sélectionnées par leur nom (l'ordre réel est Date, Adj Close, Close, High, Low, Open, Volume).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

REQUIRED_COLUMNS = ["Date", "Adj Close", "Close", "High", "Low", "Open", "Volume"]
PRICE_COLUMNS = ["Adj Close", "Close", "High", "Low", "Open"]


class DataIntegrityError(ValueError):
    """Le jeu de données est invalide (colonnes, dates, valeurs)."""


class HashMismatchError(DataIntegrityError):
    """Le SHA-256 du CSV diffère de la référence de l'étape 01."""


def find_project_root(start: str | Path | None = None) -> Path:
    """Remonte depuis `start` (défaut : cwd) jusqu'au dossier contenant config/preprocessing.yaml."""
    start = Path(start or Path.cwd()).resolve()
    for p in [start, *start.parents]:
        if (p / "config" / "preprocessing.yaml").exists():
            return p
    raise FileNotFoundError(f"config/preprocessing.yaml introuvable depuis {start}. Lancez depuis le dossier DeepTradeSim.")


def load_config(path: str | Path) -> dict:
    """Lit le fichier YAML de configuration."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Configuration introuvable : {path}")
    with open(path, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    if not isinstance(cfg, dict):
        raise ValueError(f"Configuration invalide : {path}")
    return cfg


def sha256_file(path: str | Path) -> str:
    """SHA-256 hexadécimal d'un fichier (lecture par blocs)."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_sha256(path: str | Path, expected: str) -> str:
    """Vérifie le hash ; lève HashMismatchError s'il diffère (aucune donnée ne doit alors être générée)."""
    actual = sha256_file(path)
    if actual.lower() != str(expected).lower():
        raise HashMismatchError(
            f"SHA-256 différent pour {path}.\n  attendu : {expected}\n  obtenu  : {actual}\n"
            "Le CSV n'est pas modifié. Arrêt avant génération des données préparées."
        )
    return actual


def load_raw_csv(path: str | Path) -> pd.DataFrame:
    """Charge le CSV brut par noms de colonnes, parse Date, vérifie unicité/tri. Les lignes sont toutes conservées."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"CSV brut introuvable : {path}")
    df = pd.read_csv(path)
    return validate_ohlcv_frame(df)


def validate_ohlcv_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Valide un DataFrame OHLCV (colonnes par nom, dates uniques, valeurs finies). Retourne une copie triée par Date."""
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise DataIntegrityError(f"Colonnes manquantes : {missing}. Colonnes lues : {list(df.columns)}")
    out = df[REQUIRED_COLUMNS].copy()
    out["Date"] = pd.to_datetime(out["Date"], format="%Y-%m-%d", errors="coerce")
    if out["Date"].isna().any():
        raise DataIntegrityError("Dates non parsables détectées.")
    for c in PRICE_COLUMNS + ["Volume"]:
        out[c] = pd.to_numeric(out[c], errors="coerce").astype("float64")
    if out[REQUIRED_COLUMNS].isna().any().any():
        raise DataIntegrityError("Valeurs manquantes ou non numériques détectées.")
    if not np.isfinite(out[PRICE_COLUMNS + ["Volume"]].to_numpy()).all():
        raise DataIntegrityError("Valeurs infinies détectées.")
    if out["Date"].duplicated().any():
        raise DataIntegrityError("Dates dupliquées détectées : les dates doivent être uniques.")
    out = out.sort_values("Date", kind="stable").reset_index(drop=True)
    return out


def quality_report(df: pd.DataFrame) -> dict:
    """Contrôles de qualité simples sur le DataFrame validé (aucune modification des données)."""
    ohlc_ok = {
        "high_lt_max_open_close": int((df["High"] < df[["Open", "Close"]].max(axis=1) - 1e-9).sum()),
        "low_gt_min_open_close": int((df["Low"] > df[["Open", "Close"]].min(axis=1) + 1e-9).sum()),
        "high_lt_low": int((df["High"] < df["Low"]).sum()),
    }
    gaps = df["Date"].diff().dt.days.dropna().astype(int).value_counts().sort_index()
    return {
        "n_rows": int(len(df)),
        "first_date": str(df["Date"].iloc[0].date()),
        "last_date": str(df["Date"].iloc[-1].date()),
        "n_missing": int(df.isna().sum().sum()),
        "n_duplicate_dates": int(df["Date"].duplicated().sum()),
        "dates_sorted": bool(df["Date"].is_monotonic_increasing),
        "n_nonpositive_prices": int((df[PRICE_COLUMNS] <= 0).sum().sum()),
        "n_nonpositive_volume": int((df["Volume"] <= 0).sum()),
        "ohlc_inconsistencies": ohlc_ok,
        "calendar_gap_days_counts": {int(k): int(v) for k, v in gaps.items()},
    }


def compare_with_audit(df: pd.DataFrame, raw_cfg: dict) -> list[dict]:
    """Revalide les chiffres de l'étape 01 : retourne une liste de contrôles {check, expected, actual, ok}."""
    checks = [
        ("n_rows", raw_cfg.get("expected_rows"), int(len(df))),
        ("first_date", raw_cfg.get("expected_first_date"), str(df["Date"].iloc[0].date())),
        ("last_date", raw_cfg.get("expected_last_date"), str(df["Date"].iloc[-1].date())),
    ]
    return [{"check": n, "expected": e, "actual": a, "ok": e == a} for n, e, a in checks]
