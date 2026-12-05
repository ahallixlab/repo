"""Logique de la page « Deep Learning » : comparaison au baseline Zero-return, sans jamais surévaluer les modèles."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .data_access import SourceLog, load_csv, load_json

METRICS = ["mse", "mae", "rmse", "r2"]


def verdict(model_mse, base_mse, seed_std=None, n_seeds=0) -> str:
    """Étiquette prudente (D14). Supérieur seulement si l'écart relatif >= 1 % ET >= 2 écarts-types inter-graines (si disponibles)."""
    try:
        m, b = float(model_mse), float(base_mse)
    except (TypeError, ValueError):
        return "n/d"
    if not (np.isfinite(m) and np.isfinite(b)) or b <= 0:
        return "n/d"
    rel = (b - m) / b
    if rel < 0:
        return "Moins bon que le baseline" if abs(rel) >= C.BETTER_REL_MARGIN else "Équivalent au baseline (légèrement moins bon, dans le bruit)"
    sd = float(seed_std) if seed_std is not None and np.isfinite(seed_std) else None
    if rel >= C.BETTER_REL_MARGIN and n_seeds >= 2 and sd is not None and (b - m) >= 2 * sd:
        return "Meilleur que le baseline (écart ≥ 1 % et ≥ 2 σ inter-graines)"
    return "Non démontré : équivalent au baseline (écart < 1 % ou dans le bruit des graines)"


def stage3_metrics(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.TRAIN_METRICS, ["model", "split"] + METRICS))
    return r.data if r.ok else None


def test_comparison(root: Path, log: SourceLog) -> pd.DataFrame | None:
    """Tableau Test (Étapes 3 et 4) + écart au baseline + étiquette. Source unique : test_metrics_summary.csv."""
    r = log.add(load_csv(root, C.OPT_SUMMARY, ["model"] + METRICS))
    if not r.ok:
        return None
    d = r.data.copy(); base = d.loc[d["model"] == C.BASELINE, "mse"]
    if base.empty:
        return None
    b = float(base.iloc[0])
    d["delta_mse_vs_baseline_pct"] = (d["mse"] - b) / b
    d["verdict"] = [("Baseline de référence" if r["model"] == C.BASELINE else verdict(r["mse"], b, r.get("mse_std"), int(r["n_seeds"]) if pd.notna(r.get("n_seeds")) else 0))
                    for r in d.to_dict("records")]
    return d


def seed_table(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.OPT_BY_SEED, ["model", "seed"] + METRICS))
    return r.data if r.ok else None


def selection_flags(root: Path, log: SourceLog) -> dict | None:
    r = log.add(load_json(root, C.TRAIN_SELECTION)); return r.data if r.ok else None


def model_configs(root: Path, log: SourceLog) -> dict[str, dict | None]:
    out = {}
    for label, rel in C.MODEL_CONFIGS.items():
        r = log.add(load_json(root, rel)); out[label] = r.data if r.ok else None
    return out


def predictions(root: Path, model: str, split: str, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.TRAIN_PRED, ["model", "split", "decision_date", "y_true", "y_pred"]))
    if not r.ok:
        return None
    d = r.data; d = d[(d["model"] == model) & (d["split"] == split)]
    return d if len(d) else None


def prediction_models_splits(root: Path, log: SourceLog) -> tuple[list[str], list[str]]:
    r = log.add(load_csv(root, C.TRAIN_PRED, ["model", "split"]))
    return (sorted(r.data["model"].unique()), ["train", "validation", "test"]) if r.ok else ([], [])
