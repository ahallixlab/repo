"""Logique de la page « Backtesting » : chaque résultat est rattaché à son expérience, sa période et son fichier source. Aucun recalcul de backtest."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .data_access import SourceLog, load_csv

KEY = [("initial_capital", "Capital initial", "usd"), ("final_value", "Capital final", "usd"), ("total_return", "Rendement total", "pct"),
       ("cagr", "Rendement annualisé (CAGR)", "pct"), ("sharpe_ratio", "Sharpe", "ratio"), ("max_drawdown", "Drawdown maximal", "pct"),
       ("n_fills", "Ordres exécutés", "int"), ("n_trades", "Trades clôturés (FIFO)", "int"), ("win_rate", "Taux de réussite", "pct")]
EXT_ROWS = {"Final value ($)": "final_value", "Total Return": "total_return", "CAGR": "cagr", "Sharpe Ratio": "sharpe_ratio", "Maximum Drawdown": "max_drawdown",
            "Number of Trades": "n_fills", "Closed trades (FIFO)": "n_trades", "Win rate (closed)": "win_rate"}
# Libellés d'expérience : colonnes du fichier source → (identifiant, description)
EXT_LABELS = {"DeepTradeSim": ("base_auto", "Historique (GRU, plafond 50 % à l'ordre)"), "Buy & Hold": (C.BUY_AND_HOLD_ID, "Référence passive"), "Cash": ("CASH", "Aucune exposition"),
              "Passive 50%": ("PASSIVE_50", "Exposition passive 50 %"), "Rules-only": ("RULES_ONLY", "Règles seules, sans modèle"),
              "deeptradesim_lstm": ("deeptradesim_lstm", "Variante LSTM"), "deeptradesim_human_auto_approve": ("deeptradesim_human_auto_approve", "Approbation humaine auto"),
              "demo_theta0_auto": ("demo_theta0_auto", "Démo θ = 0"), "demo_tight_limits": ("demo_tight_limits", "Démo limites serrées")}


def period(root: Path, log: SourceLog) -> dict:
    eq = log.add(load_csv(root, C.EQUITY, ["date", "value"]))
    sp = log.add(load_csv(root, C.SPLITS, ["split", "first_decision", "last_decision"]))
    out = {"exec_first": None, "exec_last": None, "n": None, "dec_first": None, "dec_last": None}
    if eq.ok:
        out.update(exec_first=str(eq.data["date"].iloc[0]), exec_last=str(eq.data["date"].iloc[-1]), n=len(eq.data))
    if sp.ok:
        t = sp.data[sp.data["split"] == "test"]
        if len(t):
            out.update(dec_first=str(t["first_decision"].iloc[0]), dec_last=str(t["last_decision"].iloc[0]))
    return out


def label_period(p: dict) -> str:
    return f"Test : {p['dec_first']} → {p['dec_last']} ({p['n']} séances)" if p["dec_first"] and p["n"] else "n/d"


def main_table(root: Path, log: SourceLog) -> pd.DataFrame | None:
    """Une ligne par stratégie de performance_metrics.csv (même fichier, même période, mêmes coûts)."""
    r = log.add(load_csv(root, C.PERF, ["strategy"] + [k for k, _, _ in KEY if k not in ("win_rate",)]))
    return r.data if r.ok else None


def extended_table(root: Path, log: SourceLog) -> pd.DataFrame | None:
    """benchmark_comparison_extended.csv transposé : une ligne par expérience (colonne source = identifiant d'expérience)."""
    r = log.add(load_csv(root, C.BENCH_EXT, ["Metric"]))
    if not r.ok:
        return None
    d = r.data.set_index("Metric"); rows = []
    for col in d.columns:
        row = {"column": col, "experiment": EXT_LABELS.get(col, (col, ""))[0], "desc": EXT_LABELS.get(col, (col, ""))[1]}
        for lab, key in EXT_ROWS.items():
            row[key] = pd.to_numeric(d.loc[lab, col], errors="coerce") if lab in d.index else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


def multi_agent_runs(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.MA_COMPARISON, ["experiment", "final_value", "return", "max_drawdown", "cycles"])); return r.data if r.ok else None


def equity(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.EQUITY, ["date", "value", "drawdown", "exposure"])); return r.data if r.ok else None


def trades(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.TRADES, ["trade_id", "date", "side", "shares", "price"])); return r.data if r.ok else None


def yearly(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.YEARLY, ["strategy", "year", "total_return"])); return r.data if r.ok else None


def recompute_checks(eq: pd.DataFrame | None, perf_row: dict | None, ppy: int = 252, rf: float = 0.0) -> list[dict]:
    """Recalcul INDÉPENDANT, à partir de la courbe d'équité exportée, de quelques indicateurs (ce n'est pas un nouveau backtest)."""
    if eq is None or perf_row is None or len(eq) < 3:
        return []
    v = eq["value"].astype(float); r = v.pct_change().dropna()
    mdd = float((v / v.cummax() - 1).min()); years = len(v) / ppy
    calc = {"final_value": float(v.iloc[-1]), "total_return": float(v.iloc[-1] / v.iloc[0] - 1), "max_drawdown": mdd,
            "cagr": float((v.iloc[-1] / v.iloc[0]) ** (1 / years) - 1) if years > 0 else np.nan,
            "sharpe_ratio": float((r.mean() - rf) / r.std(ddof=1) * ppy ** 0.5) if r.std(ddof=1) > 0 else np.nan}
    tol = {"final_value": 1e-6, "total_return": 1e-6, "max_drawdown": 1e-6, "cagr": 5e-3, "sharpe_ratio": 5e-3}
    out = []
    for k, c in calc.items():
        rep = perf_row.get(k)
        try:
            rep = float(rep)
        except (TypeError, ValueError):
            rep = float("nan")
        ok = bool(np.isfinite(rep) and np.isfinite(c) and abs(rep - c) <= tol[k] * max(1.0, abs(rep)))
        out.append({"key": k, "reported": rep, "recomputed": c, "ok": ok, "tol": tol[k]})
    return out
