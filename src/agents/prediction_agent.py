"""G4 — PredictionAgent : 3 checkpoints GRU (étape 4) -> rendement log prédit (moyenne) + désaccord entre graines."""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import torch

from ..models import MODELS
from ..models.sequences import load_stage2_history
from .messages import ForecastMessage


class PredictionAgent:
    def __init__(self, root: str | Path, model_kind: str = "gru", seeds=(42, 43, 44)):
        self.root, self.kind = Path(root), model_kind
        cfg = json.loads((self.root / "models/stage4" / model_kind / "config.json").read_text())
        self.lookback = int(cfg["spec"]["lookback"])
        history, scaled_cols, _ = load_stage2_history(self.root)
        # Seules les dates de décision et les features scalées sont conservées : AUCUNE target ni prix futur en mémoire.
        self._dates = [d.strftime("%Y-%m-%d") for d in history["decision_date"]]
        self._row = {d: i for i, d in enumerate(self._dates)}
        self._feats = history[scaled_cols].to_numpy(dtype=np.float32)
        self.models = {}
        for s in seeds:
            ck = torch.load(self.root / cfg["seed_checkpoints"][str(s)], map_location="cpu", weights_only=False)
            m = MODELS[model_kind](**ck["model_config"]); m.load_state_dict(ck["state_dict"]); m.eval()
            self.models[int(s)] = m

    def forecast(self, decision_date: str, cycle_id: str | None = None) -> ForecastMessage:
        cid = cycle_id or decision_date
        def invalid(note):
            return ForecastMessage(cid, decision_date, self.kind, len(self.models), None, None, (), status="INVALID", notes=note)
        i = self._row.get(decision_date)
        if i is None: return invalid("date de décision inconnue de l'historique")
        if i - self.lookback + 1 < 0: return invalid("historique insuffisant")
        x = torch.from_numpy(self._feats[i - self.lookback + 1: i + 1][None])   # features de [t-L+1, t] uniquement
        if not torch.isfinite(x).all(): return invalid("features non finies")
        with torch.no_grad():
            preds = [float(m(x).item()) for m in self.models.values()]
        if not all(math.isfinite(p) for p in preds): return invalid("prédiction non finie")
        return ForecastMessage(cid, decision_date, self.kind, len(preds), float(np.mean(preds)), float(np.std(preds)), tuple(preds),
                               notes="seed_dispersion_std = désaccord entre graines, pas une confiance")
