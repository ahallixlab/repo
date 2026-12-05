"""Chargement tolérant aux pannes : un fichier absent, vide ou corrompu n'interrompt jamais le tableau de bord.

Chaque lecture renvoie un `LoadResult` (statut explicite, chemin relatif, empreinte SHA-256) — base de la traçabilité."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Sequence

import pandas as pd


class Status(str, Enum):
    OK = "OK"
    MISSING = "MISSING"
    EMPTY = "EMPTY"
    CORRUPTED = "CORRUPTED"


@dataclass(frozen=True)
class LoadResult:
    status: Status
    rel_path: str
    data: Any = None
    sha256: str | None = None
    message: str = ""

    @property
    def ok(self) -> bool:
        return self.status is Status.OK


def _resolve(root: Path, rel: str) -> Path | None:
    """Refuse toute sortie de la racine du projet (traversée de chemin)."""
    root = Path(root).resolve()
    p = (root / rel).resolve()
    try:
        p.relative_to(root)
    except ValueError:
        return None
    return p


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _precheck(root: Path, rel: str, empty_data: Any) -> tuple[Path | None, LoadResult | None]:
    p = _resolve(root, rel)
    if p is None:
        return None, LoadResult(Status.CORRUPTED, rel, empty_data, None, "Chemin hors de la racine du projet (refusé).")
    if not p.is_file():
        return None, LoadResult(Status.MISSING, rel, empty_data, None, "Fichier introuvable.")
    try:
        if p.stat().st_size == 0:
            return None, LoadResult(Status.EMPTY, rel, empty_data, None, "Fichier vide (0 octet).")
        digest = file_sha256(p)
    except OSError as e:
        return None, LoadResult(Status.CORRUPTED, rel, empty_data, None, f"Lecture impossible : {e}")
    return p, LoadResult(Status.OK, rel, None, digest, "")


def load_csv(root: Path, rel: str, required_columns: Sequence[str] = ()) -> LoadResult:
    empty = pd.DataFrame(columns=list(required_columns))
    p, pre = _precheck(root, rel, empty)
    if p is None:
        return pre
    try:
        df = pd.read_csv(p)
    except pd.errors.EmptyDataError:
        return LoadResult(Status.EMPTY, rel, empty, pre.sha256, "Aucune donnée exploitable.")
    except (pd.errors.ParserError, UnicodeDecodeError, ValueError) as e:
        return LoadResult(Status.CORRUPTED, rel, empty, pre.sha256, f"CSV illisible : {type(e).__name__}.")
    if df.empty:
        return LoadResult(Status.EMPTY, rel, df, pre.sha256, "Aucune ligne de données.")
    missing = [c for c in required_columns if c not in df.columns]
    if missing:
        return LoadResult(Status.CORRUPTED, rel, empty, pre.sha256, f"Colonnes manquantes : {', '.join(missing)}.")
    return LoadResult(Status.OK, rel, df, pre.sha256, f"{len(df)} lignes.")


def load_json(root: Path, rel: str, required_keys: Sequence[str] = ()) -> LoadResult:
    p, pre = _precheck(root, rel, {})
    if p is None:
        return pre
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        return LoadResult(Status.CORRUPTED, rel, {}, pre.sha256, f"JSON illisible : {type(e).__name__}.")
    if not isinstance(data, dict):
        return LoadResult(Status.CORRUPTED, rel, {}, pre.sha256, "Structure JSON inattendue (objet attendu).")
    if not data:
        return LoadResult(Status.EMPTY, rel, {}, pre.sha256, "Objet JSON vide.")
    missing = [k for k in required_keys if k not in data]
    if missing:
        return LoadResult(Status.CORRUPTED, rel, {}, pre.sha256, f"Clés manquantes : {', '.join(missing)}.")
    return LoadResult(Status.OK, rel, data, pre.sha256, f"{len(data)} clés.")


def load_jsonl(root: Path, rel: str, required_keys: Sequence[str] = ()) -> LoadResult:
    """JSON Lines (ex. ledger) : une ligne illisible rend le fichier CORRUPTED (aucune ligne n'est ignorée silencieusement)."""
    p, pre = _precheck(root, rel, [])
    if p is None:
        return pre
    rows: list[dict] = []
    try:
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict) or any(k not in obj for k in required_keys):
                return LoadResult(Status.CORRUPTED, rel, [], pre.sha256, f"Ligne {i} invalide.")
            rows.append(obj)
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        return LoadResult(Status.CORRUPTED, rel, [], pre.sha256, f"JSONL illisible : {type(e).__name__}.")
    if not rows:
        return LoadResult(Status.EMPTY, rel, [], pre.sha256, "Aucune ligne.")
    return LoadResult(Status.OK, rel, rows, pre.sha256, f"{len(rows)} lignes.")


def exists_nonempty(root: Path, rel: str) -> bool:
    p = _resolve(root, rel)
    return bool(p and p.is_file() and p.stat().st_size > 0)


@dataclass
class SourceLog:
    """Registre des sources effectivement lues pendant le rendu d'une page (affiché dans « Traçabilité »)."""
    items: dict[str, LoadResult] = field(default_factory=dict)

    def add(self, r: LoadResult) -> LoadResult:
        self.items[r.rel_path] = r
        return r

    def problems(self) -> list[LoadResult]:
        return [r for r in self.items.values() if not r.ok]
