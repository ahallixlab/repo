"""G10 — Rejeu de l'étape 05 sur la période Test : python -m src.run_stage5
Règles et paramètres fixés AVANT le rejeu (D7). Expériences « demo_* » = démonstrations de MÉCANIQUE (seuil/limites choisis a priori,
pas optimisés sur le Test), explicitement non interprétables comme stratégies."""
from pathlib import Path

from .agents.human_approval import CallbackApprovalProvider
from .agents.prediction_agent import PredictionAgent
from .experiments.manager import ExperimentManager
from .trading.config import load_experiment_config
from .trading.market import MarketData

ROOT = Path(__file__).resolve().parents[1]


def build_manager(root=ROOT, out_dir=None):
    cfg = load_experiment_config(Path(root) / "config/trading.yaml", name="base_auto")
    pred, market = PredictionAgent(root, cfg.model_kind, cfg.seeds), MarketData(root)
    M = ExperimentManager(root, pred, market, out_dir)
    return M, cfg


def human_rule(counter={"n": 0}):
    def fn(req):
        counter["n"] += 1
        ok = counter["n"] % 2 == 1          # règle déterministe de démonstration : 1 requête sur 2 rejetée
        return ok, "approuvé (démo)" if ok else "rejeté (démo)"
    return fn


def create_experiments(M, base):
    M.create(base)                                                                   # 1) référence : règles D1-D9 telles que validées
    demo = base.with_trading(signal_threshold=0.0)                                   # θ=0 : force des BUY/SELL pour montrer la mécanique
    import dataclasses
    M.create(dataclasses.replace(demo, name="demo_theta0_auto", description="MÉCANIQUE : θ=0, non optimisé"))
    M.create(dataclasses.replace(demo, name="demo_theta0_human", mode="HUMAN_APPROVAL", description="MÉCANIQUE + contrôle humain"),
             CallbackApprovalProvider(human_rule({"n": 0})))
    tight = demo.with_trading(max_order_value=5000.0, max_exposure_fraction=0.2, order_fraction=0.15)
    M.create(dataclasses.replace(tight, name="demo_tight_limits", description="MÉCANIQUE : limites serrées => MODIFIED/REJECTED"))
    return ["base_auto", "demo_theta0_auto", "demo_theta0_human", "demo_tight_limits"]


def main():
    M, base = build_manager()
    names = create_experiments(M, base)
    for n in names:
        print(M.run(n), flush=True); M.save(n)
    df = M.compare(); df.to_csv(ROOT / "outputs/multi_agent/comparison.csv", index=False)
    print(df.to_string())


if __name__ == "__main__":
    main()
