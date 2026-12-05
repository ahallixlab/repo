"""G6 — RiskManagementAgent : contrôles obligatoires consignés (D3), plafond 20 000 $ par ordre (D8), liquidation fractionnée."""
from __future__ import annotations

import math

from ..trading.config import TradingConfig
from .messages import DecisionMessage, OrderSlice, RiskApproval, RiskCheck


def split_sell(shares: int, price: float, max_order_value: float) -> list[int]:
    """Fractionne une quantité en tranches dont la valeur (shares*price) <= max_order_value. La somme est conservée."""
    per = max(1, int(math.floor(max_order_value / price)))
    out = [per] * (shares // per)
    if shares % per: out.append(shares % per)
    return out


class RiskManagementAgent:
    def __init__(self, config: TradingConfig):
        self.cfg = config

    def evaluate(self, d: DecisionMessage, view: dict) -> RiskApproval:
        c, checks, P = self.cfg, [], d.reference_price
        shares, cash, value = int(view["shares"]), float(view["cash"]), float(view["value"])
        def chk(name, val, lim, ok, detail=""): checks.append(RiskCheck(name, val, lim, bool(ok), detail)); return ok
        def reject(*why): return RiskApproval(d.cycle_id, "REJECTED", d.action, (), tuple(checks), tuple(why))
        if not chk("message_valide_prix_ref>0", P, "> 0", P > 0 and math.isfinite(P)): return reject("MESSAGE_INVALIDE")
        if d.action == "HOLD":
            chk("hold_sans_ordre", 0, 0, True); return RiskApproval(d.cycle_id, "APPROVED", "HOLD", (), tuple(checks), ("HOLD : aucun ordre",))
        if d.action == "SELL":
            if not chk("position_disponible", shares, "> 0", shares > 0): return reject("SELL_SANS_POSITION")
            qty = min(d.proposed_shares or shares, shares)
            sl = split_sell(qty, P * (1 - c.slippage_rate), c.max_order_value)
            chk("ordre_max_par_tranche", f"{len(sl)} tranche(s) <= {c.max_order_value:.0f}$", c.max_order_value, True, "liquidation fractionnée (D8)")
            return RiskApproval(d.cycle_id, "APPROVED", "SELL", tuple(OrderSlice("SELL", n, P) for n in sl), tuple(checks),
                                (f"SELL {qty} actions en {len(sl)} ordre(s)",))
        # ----- BUY
        ep = P * (1 + c.slippage_rate)                       # prix avec marge de slippage
        caps = {"ordre_max": int(c.max_order_value // ep),
                "exposition_max": int(max(0.0, c.max_exposure_fraction * value - shares * P) // ep),
                "cash_disponible": int(cash // (ep * (1 + c.fee_rate)))}
        n = d.proposed_shares
        chk("ordre_max", n * ep, c.max_order_value, n * ep <= c.max_order_value)
        chk("exposition_max", (shares * P + n * ep) / value, c.max_exposure_fraction, shares * P + n * ep <= c.max_exposure_fraction * value + 1e-9)
        chk("cash_disponible", n * ep * (1 + c.fee_rate), cash, n * ep * (1 + c.fee_rate) <= cash)
        final = min(n, *caps.values())
        if final == n:
            return RiskApproval(d.cycle_id, "APPROVED", "BUY", (OrderSlice("BUY", n, P),), tuple(checks), ("tous les contrôles réussis",))
        reasons = tuple(f"PLAFOND_{k.upper()}" for k, v in caps.items() if v < n)
        if final >= 1 and final * ep >= c.min_order_value:
            chk("montant_minimum", final * ep, c.min_order_value, True)
            return RiskApproval(d.cycle_id, "MODIFIED", "BUY", (OrderSlice("BUY", final, P),), tuple(checks), reasons + (f"réduit de {n} à {final}",))
        chk("montant_minimum", final * ep, c.min_order_value, False)
        return reject(*reasons, "MONTANT_SOUS_MINIMUM")
