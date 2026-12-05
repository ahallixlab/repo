"""G5 — StrategyAgent : BUY si r̂ > θ ; SELL si r̂ < -θ et position > 0 ; sinon HOLD (θ = D5, jamais optimisé sur le Test)."""
from __future__ import annotations

import math

from ..trading.config import TradingConfig
from .messages import DecisionMessage, ForecastMessage


class StrategyAgent:
    def __init__(self, config: TradingConfig):
        self.cfg = config

    def decide(self, forecast: ForecastMessage, reference_price: float, view: dict) -> DecisionMessage:
        th, shares, value = self.cfg.threshold, int(view["shares"]), float(view["value"])
        params = {"threshold": th, "position_shares": shares, "position_value": shares * reference_price,
                  "exposure": shares * reference_price / value if value > 0 else 0.0,
                  "seed_dispersion_std": forecast.seed_dispersion_std, "predicted_return": forecast.predicted_return}
        def hold(why): return DecisionMessage(forecast.cycle_id, "HOLD", why, reference_price, 0, 0.0, params)
        if not forecast.valid: return hold(f"HOLD : prévision invalide ({forecast.notes}).")
        r, d = forecast.predicted_return, forecast.seed_dispersion_std
        mx = self.cfg.max_seed_disagreement
        if mx is not None and d > mx: return hold(f"HOLD : désaccord entre graines {d:.2e} > {mx:.2e}.")
        if r > th:
            n = int(math.floor(self.cfg.order_fraction * value / reference_price))
            if n < 1: return hold("HOLD : taille d'ordre < 1 action.")
            return DecisionMessage(forecast.cycle_id, "BUY", f"BUY : r̂={r:.5f} > θ={th:.5f}.", reference_price, n, n * reference_price, params)
        if r < -th:
            if shares > 0:
                return DecisionMessage(forecast.cycle_id, "SELL", f"SELL : r̂={r:.5f} < -θ={-th:.5f}, position={shares}.", reference_price,
                                       shares, shares * reference_price, params)
            return hold(f"HOLD : r̂={r:.5f} < -θ mais aucune position (long-only).")
        return hold(f"HOLD : |r̂|={abs(r):.5f} <= θ={th:.5f} (signal inférieur aux coûts d'aller-retour).")
