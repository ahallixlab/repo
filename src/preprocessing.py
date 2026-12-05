"""Pipeline complet de l'étape 02 : CSV brut -> features/targets -> split chronologique -> scaling Train-only -> fichiers.

Usage : `python -m src.preprocessing` depuis la racine DeepTradeSim.
"""
from __future__ import annotations

import json
import platform
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import sklearn

from . import data_loading as dl
from .features import assert_no_target_in_features, compute_features, volume_anomaly_flag
from .scaling import check_finite, save_scaler, scale_splits, scaler_parameters, transform_features
from .splits import assert_chronological, chronological_split, required_embargo_sessions, split_summary
from .targets import add_trading_dates, compare_targets, compute_targets, select_target

META_COLUMNS = ["decision_date", "entry_date", "target_date", "split"]
TARGET_COLUMNS = ["target_raw", "target_adjusted", "target"]


def build_features_targets(raw: pd.DataFrame, cfg: dict) -> tuple[pd.DataFrame, list[str], dict]:
    """Construit le tableau non scalé (lignes valides uniquement) à partir d'un DataFrame OHLCV validé.

    Retourne (table, feature_columns, info_lignes_retirées). Ne lit aucun fichier ; testable sur données synthétiques.
    """
    fcfg = cfg.get("features", {})
    feats = compute_features(raw, fcfg)
    feature_columns = list(feats.columns)
    assert_no_target_in_features(feature_columns)

    dates = add_trading_dates(raw)
    targets = compute_targets(raw)
    target = select_target(targets, cfg.get("target", {}).get("choice", "raw"))
    a = fcfg.get("volume_anomaly", {"window": 21, "threshold": 0.1})
    flag = volume_anomaly_flag(raw["Volume"], a["window"], a["threshold"]).rename("is_volume_anomaly")

    raw_cols = raw[["Open", "High", "Low", "Close", "Adj Close", "Volume"]].rename(columns=lambda c: "raw_" + c.lower().replace(" ", "_"))
    full = pd.concat(
        [dates, raw_cols, feats, flag, targets[["target_raw", "target_adjusted"]], target, targets[["entry_open", "exit_open"]]],
        axis=1,
    )

    feat_nan = full[feature_columns].isna().any(axis=1)
    tgt_nan = full[["target_raw", "target_adjusted", "target_date"]].isna().any(axis=1)
    n = len(full)
    n_warm = int(feat_nan.to_numpy().argmin()) if feat_nan.any() else 0
    if feat_nan.any() and not feat_nan.iloc[:n_warm].all() or feat_nan.iloc[n_warm:].any():
        raise ValueError("NaN de features hors warm-up initial : donnée suspecte, aucun remplissage automatique.")
    n_tail = int(tgt_nan.sum())
    if n_tail and not tgt_nan.iloc[n - n_tail:].all():
        raise ValueError("Targets NaN hors fin de série.")
    valid = ~(feat_nan | tgt_nan)
    table = full[valid].reset_index(drop=True)
    info = {
        "rows_input": n,
        "warmup_rows_dropped": n_warm,
        "warmup_reason": f"NaN de fenêtres glissantes (max fenêtre ~{max([*fcfg.get('sma_windows', [20]), *fcfg.get('volatility_windows', [20]), fcfg.get('volume_ratio_window', 20)])} séances + lags/RSI)",
        "warmup_last_dropped_date": str(full["decision_date"].iloc[n_warm - 1].date()) if n_warm else None,
        "tail_rows_without_target": n_tail,
        "tail_reason": "pas de t+1/t+2 : cible non calculable (les 2 dernières séances)",
        "rows_kept": int(valid.sum()),
        "first_decision_date": str(table["decision_date"].iloc[0].date()),
        "last_decision_date": str(table["decision_date"].iloc[-1].date()),
    }
    return table, feature_columns, info


def _jsonable(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (pd.Timestamp,)):
        return str(o.date())
    if isinstance(o, (np.ndarray,)):
        return o.tolist()
    return str(o)


def run_preprocessing(root: str | Path | None = None, cfg: dict | None = None, output_dir: str | Path | None = None, write: bool = True) -> dict:
    """Exécute tout le pipeline. Arrête (HashMismatchError) AVANT toute génération si le hash du CSV diffère."""
    root = Path(root) if root else dl.find_project_root()
    cfg = cfg or dl.load_config(root / "config" / "preprocessing.yaml")
    raw_path = root / cfg["paths"]["raw_csv"]
    out_dir = Path(output_dir) if output_dir else root / cfg["paths"]["processed_dir"]

    sha = dl.verify_sha256(raw_path, cfg["raw_data"]["expected_sha256"])
    raw = dl.load_raw_csv(raw_path)
    quality = dl.quality_report(raw)
    audit_checks = dl.compare_with_audit(raw, cfg["raw_data"])

    table, feature_columns, drop_info = build_features_targets(raw, cfg)
    sp = cfg["split"]
    emb = sp.get("embargo_sessions", 0)
    needed = required_embargo_sessions(chronological_split(table, sp["train"], sp["validation"], sp["test"], "target_date", 0))
    if emb < needed:
        raise ValueError(f"embargo_sessions={emb} insuffisant : {needed} séance(s) nécessaire(s) d'après les dates réelles.")
    table = chronological_split(table, sp["train"], sp["validation"], sp["test"], "target_date", emb)
    assert_chronological(table)

    method, prefix = cfg["scaling"]["method"], cfg["scaling"]["prefix"]
    scaler, scaled = scale_splits(table, feature_columns, method, prefix)

    keep = META_COLUMNS + TARGET_COLUMNS + ["is_volume_anomaly"]
    scaled_tables = {}
    for s, X in scaled.items():
        part = table.loc[table["split"] == s, keep].copy()
        part["is_volume_anomaly"] = part["is_volume_anomaly"].astype(int)
        scaled_tables[s] = pd.concat([part, X], axis=1)
        check_finite(X, f"{s} scalé")

    assert_chronological(scaled_tables, matrices=scaled_tables)
    all_scaled = pd.concat([table[keep], transform_features(scaler, table, feature_columns, prefix)], axis=1)
    all_scaled["is_volume_anomaly"] = all_scaled["is_volume_anomaly"].astype(int)
    check_finite(all_scaled.filter(like=prefix), "historique scalé")
    train_X = table.loc[table["split"] == "train", feature_columns]
    summary = split_summary(table)
    anomalies = table.loc[table["is_volume_anomaly"], "decision_date"].dt.strftime("%Y-%m-%d").tolist()
    metadata = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "raw_csv": {"path": cfg["paths"]["raw_csv"], "sha256": sha, "hash_matches_stage1": True, **quality},
        "audit_revalidation": audit_checks,
        "target": {"default": cfg["target"]["choice"], "comparison": compare_targets(table),
                   "definition_raw": "log(Open[t+2]/Open[t+1])", "definition_adjusted": "log(AdjOpen[t+2]/AdjOpen[t+1]), AdjOpen=Open*AdjClose/Close (source de Adj Close non confirmée ; dividendes à gérer dans le futur moteur de portefeuille)"},
        "dropped_rows": drop_info,
        "volume_anomaly_dates_in_dataset": anomalies,
        "feature_columns": feature_columns,
        "split": {"method": sp["method"], "fractions": [sp["train"], sp["validation"], sp["test"]], "embargo_sessions": emb,
                  "required_embargo_sessions": needed,
                  "boundary_checks": {
                      "train_last_target_date": str(table.loc[table["split"] == "train", "target_date"].max().date()),
                      "validation_first_decision_date": str(table.loc[table["split"] == "validation", "decision_date"].min().date()),
                      "validation_last_target_date": str(table.loc[table["split"] == "validation", "target_date"].max().date()),
                      "test_first_decision_date": str(table.loc[table["split"] == "test", "decision_date"].min().date()),
                      "assert_train_target_le_validation_decision": True, "assert_validation_target_le_test_decision": True},
                  "n_embargo": int((table["split"] == "embargo").sum()),
                  "table": json.loads(summary.reset_index().to_json(orient="records", date_format="iso"))},
        "scaler": {"method": method, "fit_on": "train_only", "n_fit_rows": int(len(train_X)),
                   "fit_decision_date_range": [str(table.loc[table["split"] == "train", "decision_date"].min().date()), str(table.loc[table["split"] == "train", "decision_date"].max().date())],
                   "parameters": scaler_parameters(scaler), "prefix": prefix, "target_scaled": False},
        "shapes": {s: list(t.shape) for s, t in scaled_tables.items()},
        "versions": {"python": platform.python_version(), "pandas": pd.__version__, "numpy": np.__version__, "sklearn": sklearn.__version__},
    }

    result = {"raw": raw, "table": table, "scaled": scaled_tables, "scaled_all": all_scaled, "scaler": scaler, "feature_columns": feature_columns,
              "metadata": metadata, "split_summary": summary, "sha256": sha, "output_dir": out_dir}
    if write:
        out_dir.mkdir(parents=True, exist_ok=True)
        o = cfg["outputs"]
        unscaled = table.copy()
        unscaled["is_volume_anomaly"] = unscaled["is_volume_anomaly"].astype(int)
        unscaled.to_csv(out_dir / o["unscaled"], index=False)
        for s in ("train", "validation", "test"):
            scaled_tables[s].to_csv(out_dir / o[s], index=False)
        with open(out_dir / o["feature_columns"], "w", encoding="utf-8") as f:
            json.dump({"feature_columns": feature_columns, "scaled_columns": [prefix + c for c in feature_columns], "target_column": "target", "target_choice": cfg["target"]["choice"]}, f, indent=2, ensure_ascii=False)
        all_scaled.to_csv(out_dir / o["scaled_all"], index=False)
        save_scaler(scaler, feature_columns, out_dir / o["scaler"], method)
        with open(out_dir / o["metadata"], "w", encoding="utf-8") as f:
            json.dump(metadata, f, indent=2, ensure_ascii=False, default=_jsonable)
        # le CSV brut ne doit pas avoir bougé
        dl.verify_sha256(raw_path, cfg["raw_data"]["expected_sha256"])
    return result


if __name__ == "__main__":
    res = run_preprocessing()
    print(res["split_summary"].to_string())
    print({k: v for k, v in res["metadata"]["shapes"].items()})
