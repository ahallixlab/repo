"""G2 — PortfolioSimulator minimal (provisoire, pas l'étape 06) : cash, position, frais, slippage, valorisation."""
from __future__ import annotations

from ..agents.messages import ApprovedOrder
from .config import TradingConfig


class PortfolioError(Exception):
    pass


class PortfolioSimulator:
    def __init__(self, config: TradingConfig):
        self.cfg = config
        self.cash = float(config.capital)
        self.shares = 0
        self.trades: list[dict] = []

    def value(self, price: float) -> float:
        if not price > 0: raise PortfolioError("Prix de valorisation invalide.")
        return self.cash + self.shares * price

    def snapshot(self) -> dict:
        return {"cash": self.cash, "shares": self.shares}

    def execute(self, order: ApprovedOrder, market_price: float, date: str = "") -> dict:
        """Exécute UN ordre autorisé. Achat à P(1+s), vente à P(1-s), frais f·notionnel. Atomique : erreur => état inchangé."""
        if not isinstance(order, ApprovedOrder): raise PermissionError("Seul un ApprovedOrder peut être exécuté.")
        if not (market_price == market_price and market_price > 0): raise PortfolioError("Prix de marché absent ou invalide.")
        s, f = self.cfg.slippage_rate, self.cfg.fee_rate
        if order.side == "BUY":
            price = market_price * (1 + s)
            notional = order.shares * price; fee = f * notional
            if notional + fee > self.cash + 1e-9: raise PortfolioError(f"Cash insuffisant ({self.cash:.2f} < {notional + fee:.2f}).")
            self.cash -= notional + fee; self.shares += order.shares
        else:
            if order.shares > self.shares: raise PortfolioError("Vente à découvert interdite (long-only).")
            price = market_price * (1 - s)
            notional = order.shares * price; fee = f * notional
            self.cash += notional - fee; self.shares -= order.shares
        fill = {"date": date, "cycle_id": order.cycle_id, "side": order.side, "shares": order.shares, "price": price,
                "notional": notional, "fee": fee, "slippage_cost": order.shares * market_price * s,
                "cash_after": self.cash, "shares_after": self.shares}
        self.trades.append(fill)
        return fill
