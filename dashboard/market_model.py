"""Logique de la page « Données de marché » (sans Streamlit). Le dataset n'est jamais modifié : lecture seule."""
from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C
from .data_access import SourceLog, load_csv, load_json

PRICE_COLS = ["Adj Close", "Close", "Open", "High", "Low"]


def raw_prices(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.RAW_CSV, ["Date", "Adj Close", "Close", "High", "Low", "Open", "Volume"]))
    if not r.ok:
        return None
    df = r.data.copy(); df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
    return df if df["Date"].notna().all() else None


def dataset_summary(df: pd.DataFrame | None) -> dict:
    if df is None:
        return {"n": None, "first": None, "last": None, "years": None}
    return {"n": len(df), "first": df["Date"].min().date().isoformat(), "last": df["Date"].max().date().isoformat(),
            "years": (df["Date"].max() - df["Date"].min()).days / 365.25}


def detected_anomalies(df: pd.DataFrame | None, meta: dict | None) -> dict:
    """Recalcule en lecture seule les indicateurs d'anomalies documentés (rapport Étape 1) pour les confronter aux valeurs documentées.
    Aucune observation n'est supprimée ni modifiée."""
    out: dict = {"volume_dates": [], "extreme_10": None, "extreme_20": None, "gaps_10": None, "documented": {"extreme_10": 43, "extreme_20": 2, "gaps_10": 14}}
    dates = (meta or {}).get("volume_anomaly_dates_in_dataset") or []
    if df is not None:
        lr = np.log(df["Adj Close"]).diff(); gap = np.log(df["Open"] / df["Close"].shift())
        out.update(extreme_10=int((lr.abs() > 0.10).sum()), extreme_20=int((lr.abs() > 0.20).sum()), gaps_10=int((gap.abs() > 0.10).sum()))
        sub = df[df["Date"].dt.strftime("%Y-%m-%d").isin(dates)].copy()
        sub["Date"] = sub["Date"].dt.strftime("%Y-%m-%d"); out["volume_dates"] = sub.to_dict("records")
    else:
        out["volume_dates"] = [{"Date": d} for d in dates]
    return out


def audit_report_anomalies(root: Path, log: SourceLog) -> str | None:
    """Section « Anomalies » du rapport Étape 1 (texte source, non modifié)."""
    p = Path(root) / C.AUDIT_REPORT
    if not p.is_file():
        return None
    m = re.search(r"## 6\. Anomalies.*?(?=\n## 7\.)", p.read_text(encoding="utf-8"), re.S)
    return m.group(0) if m else None


def preprocessing_info(root: Path, log: SourceLog) -> dict:
    meta = log.add(load_json(root, C.PREPROC_META)); feats = log.add(load_json(root, C.FEATURES_JSON, ["feature_columns"]))
    return {"meta": meta.data if meta.ok else None, "features": feats.data["feature_columns"] if feats.ok else None}
