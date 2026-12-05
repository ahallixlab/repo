"""Calculs dérivés (sans Streamlit) utilisés par la refonte : séries reconstruites, métriques sur fenêtre, flux d'agents.

Rien ici ne relance un backtest : on ne fait que relire des exports existants et recalculer des indicateurs descriptifs.
Toute série reconstruite est réconciliée avec le fichier officiel correspondant (statut explicite)."""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .data_access import SourceLog, load_csv

PPY = 252


def trading_params(root: Path) -> dict:
    """Paramètres de simulation lus dans config/trading.yaml (lecture seule)."""
    import yaml
    p = Path(root) / C.TRADING_YAML
    try:
        cfg = yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else None
    except Exception:  # noqa: BLE001
        cfg = None
    return cfg if isinstance(cfg, dict) else {}


def buy_and_hold_curve(eq: pd.DataFrame | None, params: dict, official_final: float | None) -> dict:
    """Reconstruit la courbe Buy & Hold (achat unique à l'Open d'entrée, mêmes coûts) et la réconcilie avec performance_metrics.csv.

    Retourne {series, ok, final, official, diff}. `ok` est True seulement si la valeur finale reconstruite coïncide avec le fichier officiel."""
    out = {"series": None, "ok": False, "final": None, "official": official_final, "diff": None}
    try:
        cap, fee, sl = float(params["capital"]), float(params["fee_rate"]), float(params["slippage_rate"])
        o = eq["open"].astype(float).to_numpy()
        px = o[0] * (1 + sl)
        sh = int(cap / (px * (1 + fee)))
        cash = cap - sh * px * (1 + fee)
        vals = cash + sh * o
    except Exception:  # noqa: BLE001
        return out
    s = pd.Series(vals, index=pd.to_datetime(eq["date"]), name="Buy & Hold")
    out.update(series=s, final=float(vals[-1]))
    if official_final is not None and math.isfinite(official_final):
        out["diff"] = abs(float(vals[-1]) - float(official_final))
        out["ok"] = out["diff"] < 0.01
    return out


def curve_series(df: pd.DataFrame | None, col: str = "value") -> pd.Series | None:
    if df is None or df.empty or col not in df.columns:
        return None
    return pd.Series(df[col].astype(float).to_numpy(), index=pd.to_datetime(df["date"]), name=col)


def drawdown(v: pd.Series) -> pd.Series:
    return v / v.cummax() - 1.0


def window_metrics(v: pd.Series | None) -> dict:
    """Indicateurs descriptifs sur une fenêtre (mêmes conventions que le moteur : 252 séances/an, rf = 0)."""
    keys = ("total_return", "cagr", "volatility", "sharpe_ratio", "sortino_ratio", "max_drawdown", "calmar_ratio", "n")
    if v is None or len(v) < 3:
        return {k: None for k in keys}
    r = v.pct_change().dropna()
    years = len(v) / PPY
    tot = float(v.iloc[-1] / v.iloc[0] - 1)
    cagr = float((v.iloc[-1] / v.iloc[0]) ** (1 / years) - 1) if years > 0 and v.iloc[0] > 0 else None
    sd = float(r.std(ddof=1))
    vol = sd * PPY ** 0.5
    sharpe = float(r.mean() / sd * PPY ** 0.5) if sd > 0 else None
    dd = float(np.sqrt((np.minimum(r, 0) ** 2).mean()) * PPY ** 0.5)
    sortino = float(r.mean() * PPY / dd) if dd > 0 else None
    mdd = float(drawdown(v).min())
    calmar = float(cagr / abs(mdd)) if cagr is not None and mdd < 0 else None
    return {"total_return": tot, "cagr": cagr, "volatility": vol, "sharpe_ratio": sharpe, "sortino_ratio": sortino, "max_drawdown": mdd, "calmar_ratio": calmar, "n": len(v)}


def rolling_vol(v: pd.Series, window: int = 60) -> pd.Series:
    return v.pct_change().rolling(window).std() * PPY ** 0.5


def ma_equity(root: Path, experiment: str, log: SourceLog) -> pd.Series | None:
    r = log.add(load_csv(root, C.ma_equity_path(experiment), ["date", "value"]))
    return curve_series(r.data) if r.ok else None


def decision_flows(dec: pd.DataFrame | None) -> dict | None:
    """Flux réels décision → contrôle du risque → exécution (comptes de decisions.csv)."""
    if dec is None or dec.empty:
        return None
    g = dec.groupby(["action", "risk_status", "exec_status"]).size().reset_index(name="n")
    return {"table": g, "actions": dec["action"].value_counts().to_dict(), "risk": dec["risk_status"].value_counts().to_dict(), "exec": dec["exec_status"].value_counts().to_dict()}


def monthly_activity(dec: pd.DataFrame | None) -> pd.DataFrame | None:
    if dec is None or dec.empty:
        return None
    d = dec[dec["action"] != "HOLD"].copy()
    if d.empty:
        return None
    d["Mois"] = d["decision_date"].astype(str).str[:7]
    return d.groupby(["Mois", "action"]).size().reset_index(name="Décisions")


def exposure_over_cap(eq: pd.DataFrame | None, cap: float | None) -> pd.Series | None:
    if eq is None or "exposure" not in eq.columns or cap is None:
        return None
    return eq["exposure"].astype(float) > cap + 1e-12


def merkle_levels(leaf_hashes: list[str], leaf_fn, node_fn) -> list[list[str]]:
    """Niveaux successifs de l'arbre de Merkle (feuilles → racine) avec les fonctions du vérificateur autonome."""
    lvl = [leaf_fn(h) for h in leaf_hashes]
    levels = [lvl]
    while len(lvl) > 1:
        lvl = [node_fn(lvl[j], lvl[j + 1]) if j + 1 < len(lvl) else lvl[j] for j in range(0, len(lvl), 2)]
        levels.append(lvl)
    return levels
