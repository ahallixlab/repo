"""Moteur de backtesting : rejoue chronologiquement le vrai système multi-agents de l'étape 05.

PredictionAgent -> StrategyAgent -> RiskManagementAgent -> [porte humaine] -> ExecutionAgent -> PortfolioSimulator
Tout passe par l'AgentCoordinator de l'étape 05 (aucun second système multi-agents). Ce module ajoute :
chargement de configuration, enregistrement structuré (équité, décisions, transactions), métriques et reproductibilité.
"""
from __future__ import annotations

import dataclasses
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from ..agents.coordinator import AgentCoordinator
from ..agents.human_approval import ApprovalProvider
from ..agents.messages import ForecastMessage
from ..trading.config import ExperimentConfig, load_experiment_config
from ..trading.market import MarketData
from . import metrics as M

ROOT = Path(__file__).resolve().parents[2]


class BacktestError(Exception):
    pass


# ------------------------------------------------------------------ marché
class BacktestMarket(MarketData):
    """MarketData de l'étape 05 + colonnes d'analyse a posteriori (cible réalisée, Open de t+2).

    execution_delay=0 : fill à l'Open de t+1 (règle de l'étape 05). execution_delay=1 : fill à l'Open de t+2 (stress de latence).
    La cible réalisée (`realized_target`) n'est JAMAIS lue par les agents : elle sert uniquement à l'évaluation a posteriori."""

    def __init__(self, root: str | Path, period: str = "test", execution_delay: int = 0):
        super().__init__(root, period)
        if execution_delay not in (0, 1): raise ValueError("execution_delay doit valoir 0 ou 1.")
        self.delay = execution_delay
        df = pd.read_csv(Path(root) / "data/processed/features_targets_unscaled.csv", parse_dates=["decision_date", "entry_date", "target_date"])
        df = df[df["split"] == period].sort_values("decision_date")
        key = df["decision_date"].dt.strftime("%Y-%m-%d")
        self._exit = dict(zip(key, df["exit_open"].astype(float)))
        self._exit_date = dict(zip(key, df["target_date"].dt.strftime("%Y-%m-%d")))
        self._target = dict(zip(key, df["target"].astype(float)))
        self.period = period

    def execution_open(self, date: str) -> float:
        return self._exit[date] if self.delay else super().execution_open(date)

    def execution_date(self, date: str) -> str:
        return self._exit_date[date] if self.delay else super().execution_date(date)

    def realized_target(self, date: str) -> float:      # POST-HOC uniquement
        return self._target[date]

    def realized_targets(self) -> pd.Series:
        return pd.Series(self._target, name="realized_target")


# ------------------------------------------------------------------ agents de prédiction utilitaires
class CachedPredictionAgent:
    """Mémoïsation d'un vrai PredictionAgent : mêmes prévisions (déterministes), évite de ré-inférer pour chaque scénario."""

    def __init__(self, inner):
        self.inner, self._cache = inner, {}
        self.kind = getattr(inner, "kind", "gru")

    def forecast(self, decision_date: str, cycle_id: str | None = None) -> ForecastMessage:
        f = self._cache.get(decision_date)
        if f is None: f = self._cache[decision_date] = self.inner.forecast(decision_date, decision_date)
        cid = cycle_id or decision_date
        return f if f.cycle_id == cid else dataclasses.replace(f, cycle_id=cid)


class ReplayPredictionAgent:
    """Rejoue des prévisions fournies par date (placebo : prévisions permutées). N'est PAS un modèle : contrôle statistique."""

    def __init__(self, forecasts: dict):
        self.forecasts, self.kind = forecasts, "replay"

    def forecast(self, decision_date, cycle_id=None):
        f = self.forecasts[decision_date]; cid = cycle_id or decision_date
        return dataclasses.replace(f, cycle_id=cid, decision_date=decision_date)


class ConstantPredictionAgent:
    """Prévision constante (benchmark « règles seules » : aucun pouvoir prédictif). Contrôle, pas une stratégie du système."""

    def __init__(self, value: float):
        self.value, self.kind = float(value), "constant"

    def forecast(self, decision_date, cycle_id=None):
        return ForecastMessage(cycle_id or decision_date, decision_date, "constant", 1, self.value, 0.0, (self.value,), notes="CONTRÔLE : prévision constante")


# ------------------------------------------------------------------ résultat
@dataclass
class BacktestResult:
    name: str
    config: ExperimentConfig
    equity: pd.DataFrame
    decisions: pd.DataFrame
    trades: pd.DataFrame
    session_index: dict
    ledger_ok: bool
    ledger_blocks: int
    elapsed_s: float
    coordinator: AgentCoordinator | None = field(default=None, repr=False)

    @property
    def capital(self) -> float:
        return self.config.trading.capital

    def lots(self):
        return M.build_lots(self.trades, self.session_index)

    def performance(self, mcfg: M.MetricsConfig) -> dict:
        return M.compute_performance(self.equity, self.trades, self.capital, mcfg, self.session_index)

    def digest(self) -> str:
        import hashlib
        return hashlib.sha256(pd.util.hash_pandas_object(self.equity[["date", "value", "cash", "shares"]], index=False).values.tobytes()).hexdigest()


TRADE_COLS = ["trade_id", "date", "cycle_id", "side", "shares", "market_price", "price", "notional", "fee", "slippage_cost",
              "total_cost", "cash_after", "shares_after"]


class BacktestEngine:
    def __init__(self, config: ExperimentConfig, prediction, market: MarketData, approval: ApprovalProvider | None = None, ledger_factory=None):
        # ledger_factory (Stage 7, optionnel) : callable(nom) -> ledger compatible AuditLedger (ex. DualLedger). None = comportement Stage 6 inchangé.
        self.cfg, self.prediction, self.market, self.approval = config, prediction, market, approval
        self.ledger_factory = ledger_factory

    def run(self, dates=None, name: str | None = None, keep_coordinator: bool = False) -> BacktestResult:
        t0 = time.time(); name = name or self.cfg.name; dates = list(dates if dates is not None else self.market.dates)
        if not dates: raise BacktestError("Aucune date à rejouer.")
        coord = AgentCoordinator(self.cfg, self.prediction, self.market, approval=self.approval,
                                 ledger=self.ledger_factory(name) if self.ledger_factory else None)
        coord.ledger.append(dates[0], name, "EXPERIMENT_STARTED", {"hash": self.cfg.config_hash(), "config": self.cfg.to_dict(), "backtest": True})
        eq, rows = [], []
        for d in dates:
            res = coord.step(d)
            if res.status == "PENDING_HUMAN": raise BacktestError(f"Cycle {d} en attente d'une décision humaine : le backtest exige un ApprovalProvider synchrone.")
            ex_date, op = self.market.execution_date(d), self.market.execution_open(d)
            snap = coord.portfolio.snapshot(); val = snap["cash"] + snap["shares"] * op
            eq.append({"date": ex_date, "decision_date": d, "value": val, "cash": snap["cash"], "shares": snap["shares"], "open": op})
            f, dc, r, h, x = res.forecast, res.decision, res.risk, res.human, res.execution
            rows.append({"decision_date": d, "execution_date": ex_date, "status": res.status, "error": res.error,
                         "predicted_return": f.predicted_return if f else None, "seed_dispersion_std": f.seed_dispersion_std if f else None,
                         "forecast_status": f.status if f else None, "action": dc.action if dc else None,
                         "proposed_shares": dc.proposed_shares if dc else 0, "risk_status": r.status if r else None,
                         "risk_reasons": "; ".join(r.reasons) if r else "", "approved_shares": r.total_shares if r else 0,
                         "human_approved": (h.approved if h else None), "exec_status": x.status if x else None,
                         "exec_reason": x.reason if x else "", "executed_shares": x.total_shares if x else 0, "fees": x.total_fees if x else 0.0,
                         "slippage_cost": x.total_slippage_cost if x else 0.0})
        coord.ledger.append(dates[-1], name, "EXPERIMENT_STOPPED", {"reason": "completed", "cycles": len(dates)})
        equity = pd.DataFrame(eq); equity["position_value"] = equity["shares"] * equity["open"]
        equity["exposure"] = equity["position_value"] / equity["value"]
        equity["ret"] = M.returns_from_values(equity["value"], self.cfg.trading.capital)
        equity["cum_return"] = M.cumulative_returns(equity["ret"])
        equity["drawdown"] = M.drawdown_series(equity["value"], self.cfg.trading.capital)
        tr = pd.DataFrame(coord.portfolio.trades)
        if len(tr):
            s = self.cfg.trading.slippage_rate
            tr["market_price"] = np.where(tr["side"] == "BUY", tr["price"] / (1 + s), tr["price"] / (1 - s))
            tr["total_cost"] = tr["fee"] + tr["slippage_cost"]; tr.insert(0, "trade_id", range(1, len(tr) + 1))
            tr = tr[TRADE_COLS]
        else:
            tr = pd.DataFrame(columns=TRADE_COLS)
        ok, _ = coord.ledger.verify()
        sess = {d: i for i, d in enumerate(equity["date"])}
        return BacktestResult(name, self.cfg, equity, pd.DataFrame(rows), tr, sess, ok, len(coord.ledger), time.time() - t0, coord if keep_coordinator else None)


# ------------------------------------------------------------------ contexte
@dataclass
class Context:
    root: Path
    bt: dict
    exp: ExperimentConfig
    market: BacktestMarket
    prediction: CachedPredictionAgent
    mcfg: M.MetricsConfig


def load_backtest_config(root: str | Path = ROOT, path: str | Path | None = None) -> dict:
    return yaml.safe_load(Path(path or Path(root) / "config/backtesting.yaml").read_text())


def build_context(root: str | Path = ROOT, bt_path: str | Path | None = None, name: str = "deeptradesim_base") -> Context:
    from ..agents.prediction_agent import PredictionAgent
    root = Path(root); bt = load_backtest_config(root, bt_path)
    exp = load_experiment_config(root / bt["trading_config"], name=name)
    market = BacktestMarket(root, bt.get("period", "test"))
    pred = CachedPredictionAgent(PredictionAgent(root, exp.model_kind, exp.seeds))
    return Context(root, bt, exp, market, pred, M.MetricsConfig.from_dict(bt["metrics"]))


def run_config(ctx: Context, cfg: ExperimentConfig, prediction=None, market=None, approval=None, **kw) -> BacktestResult:
    return BacktestEngine(cfg, prediction or ctx.prediction, market or ctx.market, approval).run(**kw)
