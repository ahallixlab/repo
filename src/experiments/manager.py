"""G9 — ExperimentManager : créer, lancer, arrêter, reprendre, consulter et comparer des expériences (API Python)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

from ..agents.coordinator import AgentCoordinator
from ..agents.human_approval import ApprovalProvider
from ..trading.config import ExperimentConfig
from ..trading.market import MarketData


def buy_and_hold(market: MarketData, cfg, dates) -> dict:
    """Référence buy-and-hold (étiquetée comme telle) : tout le capital à l'Open de la 1re séance, même frais/slippage, sans plafond d'ordre."""
    s, f, cap = cfg.slippage_rate, cfg.fee_rate, cfg.capital
    o0, o1 = market.execution_open(dates[0]), market.execution_open(dates[-1])
    n = int(cap // (o0 * (1 + s) * (1 + f)))
    cash = cap - n * o0 * (1 + s) * (1 + f)
    curve = [cash + n * market.execution_open(d) for d in dates]
    return {"curve": curve, "final": curve[-1], "return": curve[-1] / cap - 1, "shares": n}


def _drawdown(vals):
    peak, mdd = -math.inf, 0.0
    for v in vals: peak = max(peak, v); mdd = min(mdd, v / peak - 1)
    return mdd


class ExperimentManager:
    def __init__(self, root: str | Path, prediction, market: MarketData, out_dir: str | Path | None = None):
        self.root, self.prediction, self.market = Path(root), prediction, market
        self.out = Path(out_dir) if out_dir else self.root / "outputs/multi_agent"
        self.exps: dict[str, dict] = {}

    def create(self, cfg: ExperimentConfig, approval: ApprovalProvider | None = None) -> str:
        if cfg.name in self.exps: raise ValueError(f"Expérience déjà existante : {cfg.name}")
        co = AgentCoordinator(cfg, self.prediction, self.market, approval=approval)
        self.exps[cfg.name] = {"cfg": cfg, "coord": co, "snapshot": cfg.to_dict(), "hash": cfg.config_hash(), "status": "CREATED", "next": 0}
        return cfg.name

    def run(self, name: str, dates=None, max_cycles: int | None = None) -> dict:
        e = self.exps[name]; co = e["coord"]; dates = list(dates or self.market.dates)
        if e["status"] == "CREATED": co.ledger.append(dates[0], name, "EXPERIMENT_STARTED", {"hash": e["hash"], "config": e["snapshot"]})
        e["status"] = "RUNNING"; co._stop = False
        todo = dates[e["next"]:]
        if max_cycles is not None: todo = todo[:max_cycles]
        for d in todo:
            if co._stop: break
            co.step(d); e["next"] += 1
            if co._pending: e["status"] = "WAITING_HUMAN"; return self.status(name)
        e["status"] = "COMPLETED" if e["next"] >= len(dates) else "STOPPED"
        if e["status"] == "COMPLETED": co.ledger.append(dates[-1], name, "EXPERIMENT_STOPPED", {"reason": "completed", "cycles": e["next"]})
        return self.status(name)

    def stop(self, name: str, at_date: str = ""):
        e = self.exps[name]; e["coord"].stop(); e["status"] = "STOPPED"
        e["coord"].ledger.append(at_date or "stop", name, "EXPERIMENT_STOPPED", {"reason": "user", "cycles": e["next"]})

    def status(self, name: str) -> dict:
        e = self.exps[name]; return {"name": name, "status": e["status"], "cycles_done": e["next"], "config_hash": e["hash"]}

    def metrics(self, name: str, dates=None) -> dict:
        e = self.exps[name]; co, c = e["coord"], e["cfg"].trading
        eq = [x["value"] for x in co.equity if x["value"] is not None]
        R = co.results
        ex = [r.execution for r in R if r.execution]
        peak_exp = max([x["shares"] * x["open"] / x["value"] for x in co.equity if x["value"]] or [0.0])
        return {"experiment": name, "mode": e["cfg"].mode, "model": e["cfg"].model_kind, "threshold": c.threshold, "cycles": len(R),
                "final_value": eq[-1] if eq else c.capital, "return": (eq[-1] / c.capital - 1) if eq else 0.0,
                "max_drawdown": _drawdown(eq) if eq else 0.0,
                "n_orders_executed": sum(len(x.fills) for x in ex), "n_buy": sum(1 for r in R if r.decision and r.decision.action == "BUY"),
                "n_sell": sum(1 for r in R if r.decision and r.decision.action == "SELL"),
                "n_hold": sum(1 for r in R if r.decision and r.decision.action == "HOLD"),
                "n_risk_rejected": sum(1 for r in R if r.risk and r.risk.status == "REJECTED"),
                "n_risk_modified": sum(1 for r in R if r.risk and r.risk.status == "MODIFIED"),
                "n_human_rejected": sum(1 for r in R if r.human and not r.human.approved),
                "n_exec_failed": sum(1 for x in ex if x.status == "FAILED"),
                "fees_paid": sum(x.total_fees for x in ex), "max_exposure": peak_exp,
                "ledger_ok": co.ledger.verify()[0], "ledger_blocks": len(co.ledger)}

    def compare(self, names=None) -> pd.DataFrame:
        names = list(names or self.exps)
        rows = [self.metrics(n) for n in names]
        dates = self.market.dates; t = self.exps[names[0]]["cfg"].trading
        bh = buy_and_hold(self.market, t, dates)
        rows.append({"experiment": "BUY_AND_HOLD (référence)", "mode": "-", "model": "-", "threshold": None, "cycles": len(dates),
                     "final_value": bh["final"], "return": bh["return"], "max_drawdown": _drawdown(bh["curve"]), "n_orders_executed": 1,
                     "fees_paid": None, "max_exposure": 1.0})
        return pd.DataFrame(rows)

    def save(self, name: str) -> Path:
        e = self.exps[name]; d = self.out / name; d.mkdir(parents=True, exist_ok=True)
        (d / "config_snapshot.json").write_text(json.dumps({"hash": e["hash"], **e["snapshot"]}, indent=2))
        e["coord"].ledger.save(d / "ledger.jsonl")
        pd.DataFrame(e["coord"].equity).to_csv(d / "equity.csv", index=False)
        (d / "metrics.json").write_text(json.dumps(self.metrics(name), indent=2, default=str))
        return d
