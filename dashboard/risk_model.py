"""Logique de la page « Risque et exposition ». Le plafond de 50 % est vérifié à l'ORDRE (comportement historique conservé)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .data_access import SourceLog, load_csv, load_json
from .backtest_model import equity


def limit_fraction(root: Path, log: SourceLog) -> float | None:
    """Plafond prévu : config/trading.yaml (clé max_exposure_fraction), recoupé avec risk_profile.csv."""
    import yaml
    p = Path(root) / C.TRADING_YAML
    try:
        cfg = yaml.safe_load(p.read_text(encoding="utf-8")) if p.is_file() else None
        v = cfg.get("max_exposure_fraction") if isinstance(cfg, dict) else None
        log.add(load_csv(root, "outputs/backtesting/risk_profile.csv", ["strategy"]))
        return float(v) if v is not None else None
    except Exception:
        return None


def risk_profile(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, "outputs/backtesting/risk_profile.csv", ["strategy", "max_exposure_limit", "max_exposure_observed", "avg_exposure"])); return r.data if r.ok else None


def exposure_stats(eq: pd.DataFrame | None, limit: float | None) -> dict:
    if eq is None or "exposure" not in eq.columns:
        return {"max": None, "avg": None, "n_over": None, "share_over": None, "episodes": []}
    e = eq["exposure"].astype(float); over = (e > limit + 1e-12) if limit is not None else pd.Series(False, index=e.index)
    eps, start = [], None
    for i, flag in enumerate(over.tolist() + [False]):
        if flag and start is None:
            start = i
        elif not flag and start is not None:
            seg = eq.iloc[start:i]; eps.append({"début": str(seg["date"].iloc[0]), "fin": str(seg["date"].iloc[-1]), "séances": len(seg), "exposition_max": float(seg["exposure"].max())}); start = None
    return {"max": float(e.max()), "avg": float(e.mean()), "n_over": int(over.sum()) if limit is not None else None,
            "share_over": float(over.mean()) if limit is not None else None, "episodes": eps}


def risk_windows(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.RISK_PERIODS, ["window_sessions", "start", "end", "window_return"])); return r.data if r.ok else None


def stress(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.STRESS, ["scenario", "total_return", "max_drawdown"])); return r.data if r.ok else None


def sensitivity(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.SENS_EXPO, ["threshold", "max_exposure", "total_return", "max_drawdown"])); return r.data if r.ok else None


def risk_rejections(root: Path, log: SourceLog) -> dict | None:
    r = log.add(load_json(root, C.AGENT_ACTIVITY)); return r.data.get("risk_reasons") if r.ok else None
