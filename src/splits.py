"""Découpage chronologique Train / Validation / Test fondé sur target_date (date de sortie), sans aucun shuffle.

Méthode unique : les lignes valides (features et target calculables) sont ordonnées par target_date ; les
`round(n*train)` premières vont en Train, les `round(n*validation)` suivantes en Validation, le reste en Test.
Chaque partition est donc définie par des dates-frontières sur target_date : aucune cible ne « traverse » une
frontière (une ligne de Train sort au plus tard à la dernière target_date de Train).
Les features de Validation/Test peuvent utiliser l'historique passé (autorisé).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

SPLIT_ORDER = ["train", "validation", "test"]


def chronological_split(
    df: pd.DataFrame,
    train: float = 0.70,
    validation: float = 0.15,
    test: float = 0.15,
    date_col: str = "target_date",
    embargo_sessions: int = 0,
) -> pd.DataFrame:
    """Ajoute une colonne `split` ('train'|'validation'|'test'|'embargo'). `df` doit être trié par `date_col` strictement."""
    if not np.isclose(train + validation + test, 1.0):
        raise ValueError("train + validation + test doit valoir 1.")
    if min(train, validation, test) <= 0:
        raise ValueError("Les fractions doivent être strictement positives.")
    if embargo_sessions < 0:
        raise ValueError("embargo_sessions doit être >= 0.")
    d = df[date_col]
    if d.isna().any():
        raise ValueError(f"{date_col} contient des NaT : retirez les lignes non calculables avant le split.")
    if not d.is_monotonic_increasing or d.duplicated().any():
        raise ValueError(f"{date_col} doit être trié strictement croissant (aucun mélange autorisé).")
    n = len(df)
    n_train = int(round(n * train))
    n_val = int(round(n * validation))
    if n_train < 1 or n_val < 1 or n - n_train - n_val < 1:
        raise ValueError("Pas assez de lignes pour trois partitions non vides.")
    train_end = d.iloc[n_train - 1]
    val_end = d.iloc[n_train + n_val - 1]
    split = np.where(d <= train_end, "train", np.where(d <= val_end, "validation", "test")).astype(object)
    out = df.copy()
    out["split"] = split
    if embargo_sessions:
        for name in ("validation", "test"):
            idx = out.index[out["split"] == name][:embargo_sessions]
            out.loc[idx, "split"] = "embargo"
    return out


def required_embargo_sessions(df: pd.DataFrame, date_col: str = "target_date") -> int:
    """Nombre minimal de séances d'embargo (au début de Validation et de Test) pour que
    max(target_date partition précédente) <= min(decision_date partition suivante).

    Calculé sur le tableau SANS embargo (split attribué avec embargo_sessions=0) à partir des dates réelles.
    """
    need = 0
    for prev, nxt in (("train", "validation"), ("validation", "test")):
        prev_last = df.loc[df["split"] == prev, date_col].max()
        rows = df[df["split"] == nxt].sort_values("decision_date")
        # lignes de la partition suivante décidées AVANT que le dernier label précédent soit connu
        need = max(need, int((rows["decision_date"] < prev_last).sum()))
    return need


def assert_chronological(data, date_col: str = "target_date", matrices: dict | None = None) -> None:
    """Vérifie les frontières temporelles. `data` = tableau global avec colonne `split` OU dict {train, validation, test}.

    Contrôles : partitions non vides ; max(train.target_date) <= min(validation.decision_date) ;
    max(validation.target_date) <= min(test.decision_date) ; ordre Train < Validation < Test ;
    decision_date < entry_date < target_date ligne par ligne ; lignes `embargo` absentes des partitions/matrices.
    `matrices` (optionnel) : dict {nom: DataFrame} de matrices finales à contrôler (aucune ligne embargo).
    """
    if isinstance(data, dict):
        parts = {s: data[s] for s in SPLIT_ORDER if s in data}
        if set(parts) != set(SPLIT_ORDER):
            raise AssertionError(f"Partitions attendues : {SPLIT_ORDER}")
        embargo = None
        for s, p in parts.items():
            if "split" in p.columns and not (p["split"] == s).all():
                raise AssertionError(f"La partition {s} contient des lignes d'un autre statut (embargo inclus ?).")
    else:
        parts = {s: data[data["split"] == s] for s in SPLIT_ORDER}
        embargo = data[data["split"] == "embargo"]
        if not data[date_col].is_monotonic_increasing:
            raise AssertionError(f"{date_col} n'est pas trié : un mélange a eu lieu.")
    for s, p in parts.items():
        if p.empty:
            raise AssertionError(f"Partition vide : {s}")
        if not ((p["decision_date"] < p["entry_date"]) & (p["entry_date"] < p[date_col])).all():
            raise AssertionError(f"Ordre decision < entry < target violé dans {s}.")
        if not p["decision_date"].is_monotonic_increasing:
            raise AssertionError(f"decision_date non trié dans {s}.")
    tr, va, te = parts["train"], parts["validation"], parts["test"]
    if not tr[date_col].max() <= va["decision_date"].min():
        raise AssertionError(
            f"Frontière Train/Validation : max(train.target_date)={tr[date_col].max().date()} > "
            f"min(validation.decision_date)={va['decision_date'].min().date()}.")
    if not va[date_col].max() <= te["decision_date"].min():
        raise AssertionError(
            f"Frontière Validation/Test : max(validation.target_date)={va[date_col].max().date()} > "
            f"min(test.decision_date)={te['decision_date'].min().date()}.")
    if not (tr[date_col].max() < va[date_col].min() and va[date_col].max() < te[date_col].min()):
        raise AssertionError("Ordre Train < Validation < Test violé sur target_date.")
    if embargo is not None and len(embargo):
        keys = set(embargo["decision_date"])
        for s, p in parts.items():
            if keys & set(p["decision_date"]):
                raise AssertionError(f"Lignes embargo présentes dans {s}.")
    for name, m in (matrices or {}).items():
        if "split" in m.columns and (m["split"] == "embargo").any():
            raise AssertionError(f"Matrice {name} contient des lignes embargo.")
        if embargo is not None and len(embargo) and set(embargo["decision_date"]) & set(m["decision_date"]):
            raise AssertionError(f"Matrice {name} contient des lignes embargo.")


def split_summary(df: pd.DataFrame) -> pd.DataFrame:
    """Tableau récapitulatif : lignes, première/dernière decision_date et target_date par partition."""
    rows = []
    for s in SPLIT_ORDER + (["embargo"] if (df["split"] == "embargo").any() else []):
        p = df[df["split"] == s]
        rows.append(
            {
                "split": s,
                "n_obs": len(p),
                "decision_first": p["decision_date"].min().date() if len(p) else None,
                "decision_last": p["decision_date"].max().date() if len(p) else None,
                "target_first": p["target_date"].min().date() if len(p) else None,
                "target_last": p["target_date"].max().date() if len(p) else None,
            }
        )
    return pd.DataFrame(rows).set_index("split")
