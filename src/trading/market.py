"""Source de prix du rejeu. Seuls le coordinateur et l'ExecutionAgent lisent l'Open de t+1 ; Prediction/Strategy n'y ont pas accès."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


class MarketData:
    def __init__(self, root: str | Path, period: str = "test"):
        df = pd.read_csv(Path(root) / "data/processed/features_targets_unscaled.csv", parse_dates=["decision_date", "entry_date"])
        df = df[df["split"] == period].sort_values("decision_date")
        self._t = {d.strftime("%Y-%m-%d"): (float(c), float(o), e.strftime("%Y-%m-%d"))
                   for d, c, o, e in zip(df.decision_date, df.raw_close, df.entry_open, df.entry_date)}
        self.dates = list(self._t)

    def reference_price(self, date: str) -> float:      # clôture de t (connue à la décision)
        return self._t[date][0]

    def execution_open(self, date: str) -> float:       # Open de t+1 (prix de fill)
        return self._t[date][1]

    def execution_date(self, date: str) -> str:
        return self._t[date][2]
