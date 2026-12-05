"""G7 — ExecutionAgent : n'exécute que des ordres autorisés par le Risk (et par l'humain en mode HUMAN_APPROVAL), au prix réel de fill."""
from __future__ import annotations

import math

from ..trading.config import TradingConfig
from ..trading.portfolio import PortfolioError, PortfolioSimulator
from .messages import ApprovedOrder, ExecutionReport, HumanDecision, OrderSlice, RiskApproval
from .risk_management_agent import split_sell


class ExecutionAgent:
    def __init__(self, config: TradingConfig, portfolio: PortfolioSimulator):
        self.cfg, self.pf = config, portfolio

    def _report(self, cid, status, reason, fills=(), valuation_price=None):
        v = self.pf.value(valuation_price) if valuation_price and valuation_price > 0 else None
        return ExecutionReport(cid, status, reason, tuple(fills), sum(f["shares"] for f in fills), sum(f["fee"] for f in fills),
                               sum(f["slippage_cost"] for f in fills), self.pf.cash, self.pf.shares, v)

    def execute(self, approval: RiskApproval, open_price: float | None, date: str, human: HumanDecision | None = None,
                human_required: bool = False) -> ExecutionReport:
        cid = approval.cycle_id
        if approval.action == "HOLD" or approval.status == "REJECTED" or not approval.executable:
            return self._report(cid, "NOT_EXECUTED", "RISK_REJECTED" if approval.status == "REJECTED" else "HOLD", (), open_price)
        if human_required:
            if human is None or not human.approved: return self._report(cid, "NOT_EXECUTED", "HUMAN_REJECTED", (), open_price)
            if human.order_hash != approval.order_hash(): return self._report(cid, "NOT_EXECUTED", "HUMAN_HASH_MISMATCH", (), open_price)
        if open_price is None or not (math.isfinite(open_price) and open_price > 0): return self._report(cid, "FAILED", "PRIX_ABSENT_OU_INVALIDE")
        c, fills, notes = self.cfg, [], []
        snapshot = (self.pf.cash, self.pf.shares, len(self.pf.trades))
        try:
            if approval.action == "BUY":
                s = approval.slices[0]; ep = open_price * (1 + c.slippage_rate); v = self.pf.value(open_price)
                n = min(s.shares, int(c.max_order_value // ep),
                        int(max(0.0, c.max_exposure_fraction * v - self.pf.shares * open_price) // ep),
                        int(self.pf.cash // (ep * (1 + c.fee_rate))))
                if n < 1 or n * ep < c.min_order_value:
                    return self._report(cid, "FAILED", "BUY impossible au prix réel de fill (gap : plafond/exposition/cash)", (), open_price)
                if n < s.shares: notes.append(f"réduit de {s.shares} à {n} au prix réel")
                tr = [OrderSlice("BUY", n, s.reference_price)]
            else:
                total = sum(x.shares for x in approval.slices)
                tr = [OrderSlice("SELL", k, open_price) for k in split_sell(total, open_price * (1 - c.slippage_rate), c.max_order_value)]
                if len(tr) != len(approval.slices): notes.append(f"re-fractionné en {len(tr)} ordres au prix réel")
            for sl in tr:
                order = ApprovedOrder(sl.side, sl.shares, cid, approval.order_hash())   # construit ici depuis l'approbation vérifiée
                fills.append(self.pf.execute(order, open_price, date))
        except PortfolioError as e:
            # atomicité : annule les fills partiels
            self.pf.cash, self.pf.shares = snapshot[0], snapshot[1]; del self.pf.trades[snapshot[2]:]
            return self._report(cid, "FAILED", f"ECHEC_SIMULATEUR : {e}", (), open_price)
        return self._report(cid, "EXECUTED", "; ".join(notes) or "exécuté", fills, open_price)
