"""Construction des séquences temporelles (fenêtres glissantes) SANS fuite d'information.

Principe : pour une observation de date de décision t, l'entrée X est la matrice des `lookback` dernières lignes
de features, de t-lookback+1 jusqu'à t INCLUS. La target (log(Open[t+2]/Open[t+1])) n'est jamais dans X.

Historique et embargo : les lignes `embargo` ne sont jamais des exemples (ni pour l'entraînement ni pour les
métriques), mais leurs features (calculées avec des données <= leur decision_date) peuvent servir d'HISTORIQUE d'entrée
d'une fenêtre ultérieure, car elles sont connues à la date de décision de cette fenêtre.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from numpy.lib.stride_tricks import sliding_window_view

from ..splits import SPLIT_ORDER, assert_chronological

DATE_COLS = ["decision_date", "entry_date", "target_date"]
# Sous-chaînes interdites dans un nom de feature (target, dates, split, prix bruts, métadonnées).
FORBIDDEN_TOKENS = ("target", "date", "split", "raw_", "anomaly")


@dataclass
class SequenceSet:
    """Séquences d'une partition : X (n, lookback, n_features), y (n,), dates alignées ligne à ligne."""
    name: str
    X: np.ndarray
    y: np.ndarray
    decision_date: np.ndarray
    entry_date: np.ndarray
    target_date: np.ndarray
    row_idx: np.ndarray  # position de la ligne de decision_date dans l'historique complet

    def __len__(self) -> int:
        return len(self.y)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame({"decision_date": self.decision_date, "entry_date": self.entry_date,
                             "target_date": self.target_date, "y_true": self.y})


def check_feature_columns(feature_columns: list[str], scaled_columns: list[str], prefix: str = "scaled_") -> None:
    """Aucune colonne de features ne doit être une target, une date ou une métadonnée."""
    if [prefix + c for c in feature_columns] != list(scaled_columns):
        raise AssertionError("scaled_columns n'est pas la liste préfixée de feature_columns (ordre inclus).")
    for c in scaled_columns:
        if not c.startswith(prefix):
            raise AssertionError(f"{c} ne commence pas par {prefix!r}.")
        bad = [t for t in FORBIDDEN_TOKENS if t in c[len(prefix):].lower()]
        if bad or c in DATE_COLS + ["split", "target", "target_raw", "target_adjusted"]:
            raise AssertionError(f"Colonne interdite dans les features : {c} ({bad}).")


def load_stage2_history(project_root: str | Path, processed_dir: str = "data/processed", target_column: str = "target"):
    """Charge les partitions validées de l'étape 02 + les lignes embargo (historique complet, ordre chronologique).

    Retourne (history, scaled_columns, feature_columns). `history` contient : dates, split, target, features scalées.
    Les trois fichiers *_scaled.csv sont la source des exemples ; features_scaled_all.csv ne fournit que les lignes
    embargo et sert de contrôle de cohérence.
    """
    root = Path(project_root) / processed_dir
    meta = json.loads((root / "feature_columns.json").read_text())
    feature_columns, scaled_columns = meta["feature_columns"], meta["scaled_columns"]
    check_feature_columns(feature_columns, scaled_columns)
    keep = DATE_COLS + ["split", target_column] + scaled_columns
    parts = [pd.read_csv(root / f"{s}_scaled.csv", parse_dates=DATE_COLS) for s in SPLIT_ORDER]
    allf = pd.read_csv(root / "features_scaled_all.csv", parse_dates=DATE_COLS)
    emb = allf[allf["split"] == "embargo"]
    history = pd.concat([p[keep] for p in parts] + [emb[keep]]).sort_values("decision_date").reset_index(drop=True)
    ref = allf[keep].sort_values("decision_date").reset_index(drop=True)
    if len(ref) != len(history) or not (ref["decision_date"] == history["decision_date"]).all() \
            or not (ref["split"] == history["split"]).all() \
            or not np.allclose(ref[scaled_columns + [target_column]].to_numpy(float),
                               history[scaled_columns + [target_column]].to_numpy(float)):
        raise AssertionError("Les partitions *_scaled.csv ne sont pas cohérentes avec features_scaled_all.csv.")
    if target_column != "target":
        raise ValueError("Seule la colonne 'target' (non scalée) est supportée à l'étape 03.")
    return history, scaled_columns, feature_columns


def check_history(history: pd.DataFrame) -> None:
    """Historique : trié, contigu (séances consécutives), sans NaN/inf, dates décision < entrée < sortie."""
    if not history["decision_date"].is_monotonic_increasing or history["decision_date"].duplicated().any():
        raise AssertionError("L'historique doit être trié strictement par decision_date (aucun mélange).")
    if not ((history["decision_date"] < history["entry_date"]) & (history["entry_date"] < history["target_date"])).all():
        raise AssertionError("decision_date < entry_date < target_date violé.")
    # Observations consécutives : entry_date[i] = decision_date[i+1] et target_date[i] = decision_date[i+2].
    if not (history["entry_date"].iloc[:-1].to_numpy() == history["decision_date"].iloc[1:].to_numpy()).all():
        raise AssertionError("Historique non contigu : une fenêtre glissante traverserait un trou.")
    if not (history["target_date"].iloc[:-2].to_numpy() == history["decision_date"].iloc[2:].to_numpy()).all():
        raise AssertionError("Historique non contigu (target_date).")
    num = history.drop(columns=DATE_COLS + ["split"]).to_numpy(dtype="float64")
    if not np.isfinite(num).all():
        raise AssertionError("NaN/inf dans l'historique (features ou target).")


def build_sequences(history: pd.DataFrame, scaled_columns: list[str], split: str, lookback: int,
                    target_column: str = "target") -> SequenceSet:
    """Fenêtres glissantes de `lookback` séances se terminant à la decision_date, pour les lignes de `split`."""
    if split not in SPLIT_ORDER:
        raise ValueError(f"split doit être dans {SPLIT_ORDER} (les lignes embargo ne sont jamais des exemples).")
    if lookback < 1:
        raise ValueError("lookback doit être >= 1.")
    check_history(history)
    check_feature_columns([c[len("scaled_"):] for c in scaled_columns], scaled_columns)
    feats = history[scaled_columns].to_numpy(dtype=np.float32)
    n = len(history)
    windows = sliding_window_view(feats, lookback, axis=0).transpose(0, 2, 1)  # (n-L+1, L, F)
    end_idx = np.arange(lookback - 1, n)  # la fenêtre i se termine à la ligne i+L-1
    sel = (history["split"].to_numpy()[end_idx] == split)
    row_idx = end_idx[sel]
    X = np.ascontiguousarray(windows[sel])
    y = history[target_column].to_numpy(dtype=np.float32)[row_idx]
    ss = SequenceSet(split, X, y, history["decision_date"].to_numpy()[row_idx], history["entry_date"].to_numpy()[row_idx],
                     history["target_date"].to_numpy()[row_idx], row_idx)
    validate_sequence_set(ss, history, scaled_columns, lookback, target_column)
    return ss


def validate_sequence_set(ss: SequenceSet, history: pd.DataFrame, scaled_columns: list[str], lookback: int,
                          target_column: str = "target") -> None:
    """Assertions de dimensions, de dates, d'alignement des targets et d'absence de fuite."""
    n, f = len(ss), len(scaled_columns)
    if ss.X.shape != (n, lookback, f) or ss.y.shape != (n,):
        raise AssertionError(f"Dimensions invalides : X{ss.X.shape}, y{ss.y.shape}, attendu ({n},{lookback},{f}).")
    if ss.X.dtype != np.float32 or ss.y.dtype != np.float32:
        raise AssertionError("X et y doivent être float32.")
    if not (np.isfinite(ss.X).all() and np.isfinite(ss.y).all()):
        raise AssertionError("NaN/inf dans X ou y.")
    if n == 0:
        raise AssertionError(f"Aucune séquence pour {ss.name}.")
    if not (np.diff(ss.decision_date.astype("int64")) > 0).all():
        raise AssertionError("decision_date des séquences non strictement croissante (mélange).")
    if not ((ss.decision_date < ss.entry_date) & (ss.entry_date < ss.target_date)).all():
        raise AssertionError("decision_date < entry_date < target_date violé dans les séquences.")
    if not (history["split"].to_numpy()[ss.row_idx] == ss.name).all():
        raise AssertionError("Une séquence n'appartient pas à la partition annoncée (embargo ?).")
    # La fenêtre i = lignes row_idx[i]-L+1 ... row_idx[i] : features identiques, dates <= decision_date.
    idx = ss.row_idx[:, None] + np.arange(-lookback + 1, 1)[None, :]
    if idx.min() < 0:
        raise AssertionError("Fenêtre débordant avant le début de l'historique.")
    feats = history[scaled_columns].to_numpy(dtype=np.float32)
    if not np.array_equal(ss.X, feats[idx]):
        raise AssertionError("X ne correspond pas aux lignes [t-L+1, t] de l'historique.")
    win_dates = history["decision_date"].to_numpy()[idx]
    if not (win_dates.max(axis=1) == ss.decision_date).all():
        raise AssertionError("Une fenêtre contient une feature postérieure à la decision_date.")
    if not np.array_equal(ss.y, history[target_column].to_numpy(dtype=np.float32)[ss.row_idx]):
        raise AssertionError("Target mal alignée avec la decision_date.")
    if not np.array_equal(ss.target_date, history["target_date"].to_numpy()[ss.row_idx]):
        raise AssertionError("target_date mal alignée.")


def build_all_sequences(history: pd.DataFrame, scaled_columns: list[str], lookback: int, target_column: str = "target"):
    """Construit Train/Validation/Test. Retourne ({split: SequenceSet}, info). Vérifie aussi les frontières (étape 02)."""
    assert_chronological(history)  # frontières Train/Val/Test + embargo exclus des partitions
    sets = {s: build_sequences(history, scaled_columns, s, lookback, target_column) for s in SPLIT_ORDER}
    info = {"lookback_window": lookback, "n_features": len(scaled_columns), "n_history_rows": len(history)}
    for s in SPLIT_ORDER:
        n_rows = int((history["split"] == s).sum())
        info[f"n_rows_{s}"] = n_rows
        info[f"n_sequences_{s}"] = len(sets[s])
        info[f"n_dropped_short_history_{s}"] = n_rows - len(sets[s])
    info["n_embargo_rows_history_only"] = int((history["split"] == "embargo").sum())
    # Train et Validation/Test n'utilisent chacun que leurs propres labels : partitions de lignes disjointes.
    keys = [set(sets[s].decision_date.tolist()) for s in SPLIT_ORDER]
    if keys[0] & keys[1] or keys[1] & keys[2] or keys[0] & keys[2]:
        raise AssertionError("Des séquences apparaissent dans plusieurs partitions.")
    return sets, info
