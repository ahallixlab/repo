"""Chargements communs aux pages (lecture seule) : performance, équité, Buy & Hold reconstruit, agents."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .. import agents_model as AM
from .. import analytics as A
from .. import backtest_model as BM
from .. import config as C
from ..data_access import SourceLog, load_csv

DTS, BH = "DeepTradeSim", "Buy & Hold"


def perf_rows(root: Path, log: SourceLog) -> dict[str, dict]:
    r = log.add(load_csv(root, C.PERF, ["strategy"]))
    return {x["strategy"]: x for x in r.data.to_dict("records")} if r.ok else {}


def core(root: Path, log: SourceLog) -> dict:
    """Courbe d'équité officielle + Buy & Hold reconstruit (réconcilié avec performance_metrics.csv)."""
    perf = perf_rows(root, log)
    eq = BM.equity(root, log)
    bh = A.buy_and_hold_curve(eq, A.trading_params(root), (perf.get(BH) or {}).get("final_value")) if eq is not None else {"series": None, "ok": False, "final": None, "official": None, "diff": None}
    return {"perf": perf, "eq": eq, "dts": A.curve_series(eq), "bh": bh}
