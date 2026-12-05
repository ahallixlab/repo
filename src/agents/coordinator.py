"""G8 — AgentCoordinator : seul point de communication entre agents. 1 cycle = Prediction -> Strategy -> Risk -> [humain] -> Execution."""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field

from ..trading.config import ExperimentConfig
from ..trading.ledger import AuditLedger
from ..trading.portfolio import PortfolioSimulator
from .execution_agent import ExecutionAgent
from .human_approval import ApprovalProvider, AutoApprove
from .messages import (DecisionMessage, ExecutionReport, ForecastMessage, HumanDecision, HumanReviewRequest, RiskApproval)
from .risk_management_agent import RiskManagementAgent
from .strategy_agent import StrategyAgent


class SequenceError(Exception):
    pass


@dataclass
class CycleResult:
    cycle_id: str
    status: str                      # COMPLETED | PENDING_HUMAN | ERROR
    forecast: ForecastMessage | None = None
    decision: DecisionMessage | None = None
    risk: RiskApproval | None = None
    human: HumanDecision | None = None
    execution: ExecutionReport | None = None
    error: str = ""
    value_after: float | None = None


class AgentCoordinator:
    def __init__(self, config: ExperimentConfig, prediction, market, portfolio: PortfolioSimulator | None = None,
                 ledger: AuditLedger | None = None, approval: ApprovalProvider | None = None):
        self.cfg, self.t = config, config.trading
        self.prediction, self.market = prediction, market
        self.portfolio = portfolio or PortfolioSimulator(self.t)
        self.ledger = ledger or AuditLedger()
        self.strategy, self.risk = StrategyAgent(self.t), RiskManagementAgent(self.t)
        self.execution = ExecutionAgent(self.t, self.portfolio)
        self.approval = approval or AutoApprove()
        self.results: list[CycleResult] = []
        self._pending: dict[str, CycleResult] = {}
        self._stop = False
        self.equity: list[dict] = []

    # ---- helpers
    def _check(self, msg, cid, kind):
        if msg.cycle_id != cid: raise SequenceError(f"cycle_id incohérent : {msg.cycle_id} != {cid} ({kind})")

    def _view(self, ref):
        return {"cash": self.portfolio.cash, "shares": self.portfolio.shares, "value": self.portfolio.value(ref)}

    def stop(self): self._stop = True

    # ---- cycle
    def step(self, date: str) -> CycleResult:
        cid, led = date, self.ledger
        res = CycleResult(cid, "COMPLETED")
        try:
            ref = self.market.reference_price(date)
            f = self.prediction.forecast(date, cid); self._check(f, cid, "forecast"); res.forecast = f
            led.append(date, cid, "PREDICTION_GENERATED", f.to_dict())
            d = self.strategy.decide(f, ref, self._view(ref)); self._check(d, cid, "decision"); res.decision = d
            led.append(date, cid, "DECISION_GENERATED", d.to_dict())
            r = self.risk.evaluate(d, self._view(ref)); self._check(r, cid, "risk"); res.risk = r   # Risk TOUJOURS avant exécution
            led.append(date, cid, "RISK_EVALUATED", r.to_dict())
            human = None
            if self.cfg.mode == "HUMAN_APPROVAL" and r.executable:   # un REJECTED n'est jamais soumis à l'humain
                req = HumanReviewRequest(cid, f.to_dict(), d.to_dict(), r.to_dict(), r.order_hash())
                led.append(date, cid, "HUMAN_REVIEW_REQUESTED", req.to_dict())
                human = self.approval.review(req)
                if human is None:
                    res.status = "PENDING_HUMAN"; self._pending[cid] = res; self.results.append(res); return res
            return self._finish(res, human, date)
        except Exception as e:  # erreur contrôlée : tracée, jamais silencieuse
            res.status, res.error = "ERROR", f"{type(e).__name__}: {e}"
            led.append(date, cid, "CYCLE_ERROR", {"error": res.error})
            self.results.append(res); return res

    def _finish(self, res: CycleResult, human: HumanDecision | None, date: str) -> CycleResult:
        cid, led, r = res.cycle_id, self.ledger, res.risk
        if human is not None:
            self._check(human, cid, "human"); res.human = human
            led.append(date, cid, "HUMAN_DECISION", human.to_dict())
        need_h = self.cfg.mode == "HUMAN_APPROVAL" and r.executable
        open_p = self.market.execution_open(date)
        rep = self.execution.execute(r, open_p, self.market.execution_date(date), human, need_h)
        self._check(rep, cid, "execution"); res.execution = rep; res.value_after = rep.value_after
        led.append(date, cid, "EXECUTION_RESULT", rep.to_dict())
        self.equity.append({"date": self.market.execution_date(date), "cycle_id": cid, "value": rep.value_after,
                            "cash": rep.cash_after, "shares": rep.shares_after, "open": open_p})
        if res not in self.results: self.results.append(res)
        return res

    def resolve(self, cycle_id: str, human: HumanDecision) -> CycleResult:
        res = self._pending.pop(cycle_id, None)
        if res is None: raise SequenceError(f"Aucun cycle en attente : {cycle_id}")
        try:
            return self._finish(res, human, cycle_id)
        except Exception as e:
            res.status, res.error = "ERROR", f"{type(e).__name__}: {e}"; self.ledger.append(cycle_id, cycle_id, "CYCLE_ERROR", {"error": res.error}); return res

    def run(self, dates) -> list[CycleResult]:
        """Cycles un par un ; stop() est vérifié ENTRE deux cycles (arrêt propre, état conservé)."""
        self._stop = False; out = []
        for d in dates:
            if self._stop: break
            if self._pending: raise SequenceError("Un cycle est en attente d'une décision humaine.")
            out.append(self.step(d))
        return out

    def explain(self, cycle_id: str) -> str:
        r = next((x for x in self.results if x.cycle_id == cycle_id), None)
        if r is None: return f"Cycle {cycle_id} inconnu."
        L = [f"Cycle {cycle_id} [{r.status}]"]
        if r.forecast: L.append(f"1) Prévision : r̂={r.forecast.predicted_return}, désaccord entre graines={r.forecast.seed_dispersion_std} ({r.forecast.status})")
        if r.decision: L.append(f"2) Décision : {r.decision.action} — {r.decision.reasoning}")
        if r.risk:
            L.append(f"3) Risque : {r.risk.status} — {'; '.join(r.risk.reasons)}")
            L += [f"     - {c.name}: valeur={c.value} limite={c.limit} {'OK' if c.passed else 'ÉCHEC'}" for c in r.risk.checks]
        if r.human: L.append(f"4) Humain : {'approuvé' if r.human.approved else 'rejeté'} par {r.human.reviewer} ({r.human.comment})")
        if r.execution: L.append(f"5) Exécution : {r.execution.status} — {r.execution.reason}; {r.execution.total_shares} actions, frais {r.execution.total_fees:.2f}")
        if r.error: L.append(f"Erreur : {r.error}")
        return "\n".join(L)
