"""Données live CSCO (audit 2026-11-27) : extension APPEND-ONLY du CSV brut, sans jamais modifier data/raw/CSCO_dataset.csv.

Règles : (1) toute ligne nouvelle a une date strictement postérieure à la dernière connue ; (2) les lignes déjà connues (raw + extension) ne
peuvent pas être modifiées (comparaison OHLCV, tolérance 1e-6) ; (3) hash glissant des lignes enregistré dans la blockchain à chaque run ;
(4) 'Adj Close' est conservé mais JAMAIS utilisé pour les features/exécutions (il se re-calcule à chaque nouveau dividende)."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

import numpy as np
import pandas as pd

COLS = ["Date", "Adj Close", "Close", "High", "Low", "Open", "Volume"]
OHLCV = ["Open", "High", "Low", "Close", "Volume"]
RAW_REL, EXT_REL = "data/raw/CSCO_dataset.csv", "data/live/CSCO_live_extension.csv"
TOL = 1e-6


class LiveDataError(ValueError):
    pass


def parse_price_csv(path: str | Path) -> pd.DataFrame:
    """Lit le CSV du projet (en-tête simple) OU l'export Yahoo à 3 lignes d'en-tête (Price/Ticker/Date)."""
    head = Path(path).read_text(encoding="utf-8").splitlines()[:1]
    skip = [1, 2] if head and head[0].startswith("Price") else None
    df = pd.read_csv(path, skiprows=skip)
    df = df.rename(columns={df.columns[0]: "Date"})
    df["Date"] = pd.to_datetime(df["Date"])
    missing = [c for c in COLS if c not in df.columns]
    if missing: raise LiveDataError(f"Colonnes manquantes : {missing}")
    return df[COLS].sort_values("Date").reset_index(drop=True)


def validate_ohlcv(df: pd.DataFrame) -> dict:
    """Contrôles : dates, doublons, valeurs manquantes, cohérence OHLC, volumes, sauts extrêmes. Retourne un dict ; 'errors' vide = valide."""
    err, warn = [], []
    if df["Date"].duplicated().any(): err.append(f"{int(df['Date'].duplicated().sum())} date(s) dupliquée(s)")
    if not df["Date"].is_monotonic_increasing: err.append("dates non triées")
    if df[COLS[1:]].isna().any().any(): err.append(f"{int(df[COLS[1:]].isna().sum().sum())} valeur(s) manquante(s)")
    if (df[["Open", "High", "Low", "Close"]] <= 0).any().any(): err.append("prix <= 0")
    if (df["Volume"] <= 0).any(): err.append("volume <= 0")
    if (df["High"] < df["Low"]).any(): err.append("High < Low")
    if ((df["High"] < df[["Open", "Close"]].max(axis=1) - 1e-6) | (df["Low"] > df[["Open", "Close"]].min(axis=1) + 1e-6)).any(): err.append("OHLC incohérent")
    r = df["Close"].pct_change().abs(); big = df.loc[r > 0.25, "Date"].dt.strftime("%Y-%m-%d").tolist()
    if big: warn.append(f"sauts > 25 % : {big}")
    gaps = df["Date"].diff().dt.days; g = df.loc[gaps > 5, "Date"].dt.strftime("%Y-%m-%d").tolist()
    if g: warn.append(f"trous > 5 jours calendaires : {g}")
    return {"n_rows": len(df), "first": str(df["Date"].min().date()), "last": str(df["Date"].max().date()), "errors": err, "warnings": warn}


def rolling_hash(df: pd.DataFrame, n: int | None = None) -> str:
    """Hash glissant SHA-256 des n premières lignes (date + OHLCV, repr exacte) : détecte toute modification rétroactive."""
    h = "0" * 64
    for row in df.head(n if n is not None else len(df)).itertuples(index=False):
        line = f"{row.Date:%Y-%m-%d}|{row.Open!r}|{row.High!r}|{row.Low!r}|{row.Close!r}|{int(row.Volume)}"
        h = hashlib.sha256((h + line).encode()).hexdigest()
    return h


def load_prices(root: str | Path) -> pd.DataFrame:
    root = Path(root); raw = pd.read_csv(root / RAW_REL, parse_dates=["Date"])[COLS]
    ext = root / EXT_REL
    df = pd.concat([raw, pd.read_csv(ext, parse_dates=["Date"])[COLS]]) if ext.exists() else raw
    df = df.sort_values("Date").reset_index(drop=True); v = validate_ohlcv(df)
    if v["errors"]: raise LiveDataError(f"Données invalides : {v['errors']}")
    return df


def prepare_extension(root: str | Path, new_csv: str | Path, require_full_history: bool = True) -> tuple[pd.DataFrame, pd.DataFrame]:
    """LECTURE SEULE : valide un CSV entrant contre l'historique connu et retourne (prix_courants, lignes_à_ajouter). N'écrit rien.
    Refuse toute divergence OHLCV sur les dates déjà connues. require_full_history=True : le CSV doit couvrir tout l'historique (export complet) ;
    False : CSV incrémental autorisé, à condition de contenir la dernière date connue (ligne d'ancrage : garantit qu'aucune séance n'est sautée
    entre l'existant et les nouvelles lignes) et de ne contredire aucune date commune."""
    root = Path(root); cur = load_prices(root); new = parse_price_csv(new_csv)
    v = validate_ohlcv(new)
    if v["errors"]: raise LiveDataError(f"Nouveau CSV invalide : {v['errors']}")
    last = cur["Date"].max(); m = cur.merge(new, on="Date", suffixes=("_cur", "_new"))
    diffs = {c: float((m[f"{c}_cur"] - m[f"{c}_new"]).abs().max()) for c in OHLCV if len(m)}
    bad = {c: d for c, d in diffs.items() if d > TOL * max(1.0, float(m[f"{c}_cur"].abs().max()))}
    if bad: raise LiveDataError(f"Le nouveau CSV contredit l'historique déjà enregistré (refus de réécrire) : {bad}")
    if require_full_history and len(m) != len(cur): raise LiveDataError(f"Le nouveau CSV ne couvre pas tout l'historique ({len(m)} / {len(cur)} dates communes).")
    if not require_full_history and last not in set(m["Date"]):
        raise LiveDataError(f"CSV incrémental sans ligne d'ancrage : il doit contenir la dernière date connue ({last.date()}) pour garantir l'absence de séance manquante.")
    return cur, new[new["Date"] > last]


def update_extension(root: str | Path, new_csv: str | Path, require_full_history: bool = True) -> dict:
    """Ajoute à l'extension les SEULES dates postérieures à la dernière connue. Refuse toute divergence sur l'existant.
    Écriture ATOMIQUE (fichier temporaire + fsync + os.replace) : l'extension n'est jamais à moitié écrite."""
    root = Path(root); cur, add = prepare_extension(root, new_csv, require_full_history); last = cur["Date"].max()
    if len(add) == 0: return {"added": 0, "last": str(last.date())}
    p = root / EXT_REL; p.parent.mkdir(parents=True, exist_ok=True)
    out = add.copy(); out["Date"] = out["Date"].dt.strftime("%Y-%m-%d")
    if p.exists():
        old = p.read_bytes(); old = old if old.endswith(b"\n") else old + b"\n"
        payload = old + out.to_csv(header=False, index=False, lineterminator="\n").encode("utf-8")
    else: payload = out.to_csv(index=False, lineterminator="\n").encode("utf-8")
    tmp = p.with_name(p.name + ".tmp")
    with open(tmp, "wb") as f: f.write(payload); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, p)
    return {"added": len(add), "first_added": str(add["Date"].min().date()), "last": str(add["Date"].max().date())}
