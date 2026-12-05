"""Bac à sable pour tester la mise à jour quotidienne SANS toucher au projet réel ni à ses clés.

Les clés privées v2 d'origine ne sont pas livrées (keys/ absent) : on reconstruit, DANS UN DOSSIER TEMPORAIRE, une chaîne équivalente avec des clés
de TEST : historique 0-982 copié tel quel (scellé), cérémonie init_live (nouveau registre v2 de test), puis rejeu forward du pipeline réel jusqu'à la
dernière date connue du projet (2026-11-25). Cette chaîne de test n'est PAS la chaîne du projet ; elle sert uniquement à prouver le fonctionnement."""
from __future__ import annotations

import shutil
import stat
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

EXCLUDE = ("__pycache__", "keys", ".pytest_cache", ".git")
BASELINE_LAST_DATE = "2026-11-25"      # dernière date de l'extension live au moment où la suite de tests a été écrite


def build_sandbox(dst: Path, keys: Path) -> Path:
    from src.daily_pipeline import init_live, run_daily
    from src.live_data import COLS
    dst = Path(dst)
    shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(*EXCLUDE))
    for d in ("outputs/daily_live", "outputs/blockchain/live", "outputs/blockchain/anchors", "data/live"):
        shutil.rmtree(dst / d, ignore_errors=True)
    for f in dst.rglob("*"):
        if f.is_file(): f.chmod(f.stat().st_mode | stat.S_IWUSR)
    raw = pd.read_csv(ROOT / "data/raw/CSCO_dataset.csv"); ext = pd.read_csv(ROOT / "data/live/CSCO_live_extension.csv")
    ext = ext[ext["Date"].astype(str) <= BASELINE_LAST_DATE]          # état de référence FIXE des tests (indépendant des mises à jour réelles faites ensuite)
    full = dst.parent / (dst.name + "_full_history.csv"); pd.concat([raw[COLS], ext[COLS]]).to_csv(full, index=False)
    init_live(dst, keys)
    run_daily(dst, keys, full, None, verbose=False)
    return dst


def synthetic_rows(last_close: float, dates: list[str], seed: int = 7) -> pd.DataFrame:
    """Barres SYNTHÉTIQUES (aléatoires, fixes par graine) pour le test uniquement — ce ne sont PAS des cotations réelles de CSCO."""
    rng = np.random.default_rng(seed); rows, c = [], last_close
    for d in dates:
        o = c * (1 + rng.normal(0, 0.004)); cl = o * (1 + rng.normal(0, 0.012)); hi = max(o, cl) * (1 + abs(rng.normal(0, 0.004))); lo = min(o, cl) * (1 - abs(rng.normal(0, 0.004)))
        rows.append({"Date": d, "Adj Close": round(cl, 6), "Close": round(cl, 6), "High": round(hi, 6), "Low": round(lo, 6), "Open": round(o, 6), "Volume": int(rng.integers(9_000_000, 25_000_000))})
        c = cl
    return pd.DataFrame(rows)


def incremental_csv(sandbox: Path, dates: list[str], out: Path, seed: int = 7, shock_first: float | None = None) -> Path:
    """CSV incrémental : dernière ligne connue (ancrage) + nouvelles barres synthétiques. shock_first=-0.12 : la 1re barre chute de 12 % (déclenche un
    signal BUY du modèle gelé, ce qui permet de tester un VRAI ordre et son règlement à l'Open suivant)."""
    from src.live_data import COLS, load_prices
    cur = load_prices(sandbox); last = cur.iloc[[-1]].copy(); last["Date"] = last["Date"].dt.strftime("%Y-%m-%d")
    new = synthetic_rows(float(last["Close"].iloc[0]), dates, seed)
    if shock_first is not None:
        c0 = float(last["Close"].iloc[0]); o, c = c0 * (1 + shock_first / 2), c0 * (1 + shock_first)
        new.loc[0, ["Open", "Close", "Adj Close", "High", "Low"]] = [o, c, c, max(o, c) * 1.003, min(o, c) * 0.997]
        for i in range(1, len(new)):                       # barres suivantes recalées sur la nouvelle clôture
            r = new.loc[i]; k = c / (float(last["Close"].iloc[0]) if i == 1 else 1); 
            o2 = c * 1.002; c2 = o2 * 1.004; new.loc[i, ["Open", "Close", "Adj Close", "High", "Low"]] = [o2, c2, c2, c2 * 1.003, o2 * 0.997]; c = c2
    pd.concat([last[COLS], new[COLS]]).to_csv(out, index=False); return out
