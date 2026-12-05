"""Logique pure de la Vue d'ensemble (sans Streamlit) : indicateurs tracés, contrôles de réconciliation, état d'intégrité.

Chaque indicateur porte : fichier source, champ, identifiant d'expérience, statut de chargement."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from . import config as C
from .data_access import LoadResult, SourceLog, Status, exists_nonempty, load_csv, load_json


@dataclass(frozen=True)
class Metric:
    key: str
    label: str
    kind: str                 # pct | usd | ratio | int
    value: float | None
    source: str
    field: str
    experiment_id: str
    status: Status


@dataclass(frozen=True)
class Check:
    name: str
    left_src: str
    left: float | None
    right_src: str
    right: float | None
    status: str               # OK | ECART | INDISPONIBLE

    @property
    def abs_diff(self) -> float | None:
        return None if self.left is None or self.right is None else abs(self.left - self.right)


# (clé, libellé, nature, colonne de performance_metrics.csv)
HEADLINE = [
    ("final_value", "Valeur finale", "usd", "final_value"),
    ("total_return", "Total Return", "pct", "total_return"),
    ("cagr", "CAGR", "pct", "cagr"),
    ("volatility", "Volatilité annualisée", "pct", "volatility"),
    ("sharpe_ratio", "Sharpe Ratio", "ratio", "sharpe_ratio"),
    ("sortino_ratio", "Sortino Ratio", "ratio", "sortino_ratio"),
    ("max_drawdown", "Maximum Drawdown", "pct", "max_drawdown"),
    ("n_fills", "Ordres exécutés", "int", "n_fills"),
    ("avg_exposure", "Exposition moyenne", "pct", "avg_exposure"),
    ("max_exposure", "Exposition maximale observée", "pct", "max_exposure"),
]
STRATEGIES = [("DeepTradeSim", C.HISTORICAL_EXPERIMENT), ("Buy & Hold", C.BUY_AND_HOLD_ID)]


def _num(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _cell(df: pd.DataFrame, key_col: str, key: str, col: str) -> float | None:
    if df is None or df.empty or key_col not in df.columns or col not in df.columns:
        return None
    row = df[df[key_col] == key]
    return None if row.empty else _num(row.iloc[0][col])


def headline_metrics(root: Path, log: SourceLog) -> dict[str, list[Metric]]:
    perf = log.add(load_csv(root, C.PERF, ["strategy"]))
    out: dict[str, list[Metric]] = {}
    for strat, exp_id in STRATEGIES:
        out[strat] = [
            Metric(k, lab, kind, _cell(perf.data, "strategy", strat, col) if perf.ok else None, C.PERF, col, exp_id, perf.status)
            for k, lab, kind, col in HEADLINE
        ]
    return out


def _check(name, ls, lv, rs, rv, rel=1e-9, abs_tol=1e-9) -> Check:
    if lv is None or rv is None:
        return Check(name, ls, lv, rs, rv, "INDISPONIBLE")
    return Check(name, ls, lv, rs, rv, "OK" if math.isclose(lv, rv, rel_tol=rel, abs_tol=abs_tol) else "ECART")


def reconciliation(root: Path, log: SourceLog) -> list[Check]:
    """Compare des valeurs censées être identiques dans des fichiers produits à des étapes différentes."""
    perf = log.add(load_csv(root, C.PERF, ["strategy"]))
    bench = log.add(load_csv(root, C.BENCH, ["Metric"]))
    eq = log.add(load_csv(root, C.EQUITY, ["value"]))
    s5 = log.add(load_csv(root, C.STAGE5_CHECK, ["metric", "stage5", "stage6_engine"]))
    ma = log.add(load_json(root, C.MA_METRICS))
    cmp_ = log.add(load_csv(root, C.MA_COMPARISON, ["experiment"]))
    bc = log.add(load_json(root, C.BC_RESULTS))

    P = lambda s, c: _cell(perf.data, "strategy", s, c) if perf.ok else None   # noqa: E731
    M = lambda k: _num(ma.data.get(k)) if ma.ok else None                       # noqa: E731
    B = lambda metric, col: _cell(bench.data, "Metric", metric, col) if bench.ok else None  # noqa: E731
    D, H = "DeepTradeSim", "Buy & Hold"
    eq_last = _num(eq.data["value"].iloc[-1]) if eq.ok else None
    replay = _num(bc.data.get("live_replay", {}).get("final_value")) if bc.ok and isinstance(bc.data.get("live_replay"), dict) else None
    mid = f"multi_agent/{C.HISTORICAL_EXPERIMENT}/metrics.json"
    cmp_base = lambda col: _cell(cmp_.data, "experiment", C.HISTORICAL_EXPERIMENT, col) if cmp_.ok else None  # noqa: E731
    cmp_bh = lambda col: _cell(cmp_.data, "experiment", "BUY_AND_HOLD (référence)", col) if cmp_.ok else None  # noqa: E731

    checks = [
        _check("Valeur finale : Étape 6 vs Étape 5", "performance_metrics.csv", P(D, "final_value"), mid, M("final_value")),
        _check("Rendement total : Étape 6 vs Étape 5", "performance_metrics.csv", P(D, "total_return"), mid, M("return")),
        _check("Maximum Drawdown : Étape 6 vs Étape 5", "performance_metrics.csv", P(D, "max_drawdown"), mid, M("max_drawdown")),
        _check("Ordres exécutés : Étape 6 vs Étape 5", "performance_metrics.csv", P(D, "n_fills"), mid, M("n_orders_executed")),
        _check("Exposition max : Étape 6 vs Étape 5", "performance_metrics.csv", P(D, "max_exposure"), mid, M("max_exposure")),
        _check("Valeur finale : courbe d'équité vs métriques", "equity_curve.csv (dernière ligne)", eq_last, "performance_metrics.csv", P(D, "final_value")),
        _check("Total Return DeepTradeSim : benchmark_comparison vs métriques", "benchmark_comparison.csv", B("Total Return", D), "performance_metrics.csv", P(D, "total_return")),
        _check("Total Return Buy & Hold : benchmark_comparison vs métriques", "benchmark_comparison.csv", B("Total Return", H), "performance_metrics.csv", P(H, "total_return")),
        _check("Sharpe Ratio DeepTradeSim : benchmark_comparison vs métriques", "benchmark_comparison.csv", B("Sharpe Ratio", D), "performance_metrics.csv", P(D, "sharpe_ratio")),
        _check("Maximum Drawdown Buy & Hold : benchmark_comparison vs métriques", "benchmark_comparison.csv", B("Maximum Drawdown", H), "performance_metrics.csv", P(H, "max_drawdown")),
        _check("Total Return Buy & Hold : comparison.csv (Étape 5) vs métriques", "multi_agent/comparison.csv", cmp_bh("return"), "performance_metrics.csv", P(H, "total_return")),
        _check("Valeur finale : comparison.csv (Étape 5) vs métriques", "multi_agent/comparison.csv", cmp_base("final_value"), "performance_metrics.csv", P(D, "final_value")),
        _check("Valeur finale : rejeu live blockchain (Étape 7) vs métriques", "blockchain/results.json", replay, "performance_metrics.csv", P(D, "final_value")),
    ]
    # Contrôle interne déjà produit par l'Étape 6 : tous les `match` doivent être vrais.
    if s5.ok and "match" in s5.data.columns:
        all_match = bool(s5.data["match"].astype(str).str.lower().isin(["true", "1"]).all())
        checks.append(Check("stage5_check.csv : toutes les lignes `match`", "stage5_check.csv", float(len(s5.data)), "attendu : tout vrai", float(len(s5.data)) if all_match else -1.0, "OK" if all_match else "ECART"))
    else:
        checks.append(Check("stage5_check.csv : toutes les lignes `match`", "stage5_check.csv", None, "attendu : tout vrai", None, "INDISPONIBLE"))
    return checks


@dataclass(frozen=True)
class Integrity:
    available: bool
    chain_ok: bool | None
    n_blocks: int | None
    migration_complete: bool | None
    tamper_detected: int | None
    tamper_total: int | None
    source: str = C.BC_RESULTS


def integrity_status(root: Path, log: SourceLog) -> Integrity:
    r = log.add(load_json(root, C.BC_RESULTS))
    if not r.ok:
        return Integrity(False, None, None, None, None, None)
    d = r.data
    ver = d.get("verification") if isinstance(d.get("verification"), dict) else {}
    mig = d.get("migration_check") if isinstance(d.get("migration_check"), dict) else {}
    tamper = d.get("tamper") if isinstance(d.get("tamper"), list) else []
    return Integrity(
        True,
        ver.get("ok") if isinstance(ver.get("ok"), bool) else None,
        int(ver["n_blocks"]) if isinstance(ver.get("n_blocks"), (int, float)) else None,
        mig.get("complete") if isinstance(mig.get("complete"), bool) else None,
        sum(1 for t in tamper if isinstance(t, dict) and t.get("detected") is True) if tamper else None,
        len(tamper) if tamper else None,
    )


def stage_artifact_status(root: Path) -> list[tuple[str, int, int, list[str]]]:
    """(étape, présents, attendus, manquants) — présence non vide uniquement."""
    rows = []
    for stage, files in C.STAGE_ARTIFACTS.items():
        missing = [f for f in files if not exists_nonempty(root, f)]
        rows.append((stage, len(files) - len(missing), len(files), missing))
    return rows


def exposure_note(root: Path, log: SourceLog) -> dict:
    """Plafond appliqué à l'ordre (historique) vs exposition continue observée — deux notions distinctes."""
    rp = log.add(load_csv(root, C.RISK_PROFILE, ["strategy"]))
    g = lambda col: _cell(rp.data, "strategy", "DeepTradeSim", col) if rp.ok else None  # noqa: E731
    return {"limit": g("max_exposure_limit"), "observed_max": g("max_exposure_observed"), "avg": g("avg_exposure"),
            "source": C.RISK_PROFILE, "experiment_id": C.HISTORICAL_EXPERIMENT, "status": rp.status}


def inference_summary(root: Path, log: SourceLog) -> dict:
    ab = log.add(load_csv(root, C.ALPHA_BETA, ["strategy", "alpha_t"]))
    return {"alpha_t": _cell(ab.data, "strategy", "DeepTradeSim", "alpha_t") if ab.ok else None, "source": C.ALPHA_BETA, "status": ab.status}
