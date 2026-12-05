"""Configuration centrale : racine du projet, sections, registre des sources et des expériences.

Toute valeur affichée doit pouvoir être reliée à un fichier de `SOURCES` et à un identifiant d'expérience."""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_ROOT = PACKAGE_DIR.parent


def project_root() -> Path:
    """Racine du projet ; surchargeable par DTS_PROJECT_ROOT (tests, exécution hors dépôt)."""
    env = os.environ.get("DTS_PROJECT_ROOT")
    return Path(env).resolve() if env else DEFAULT_ROOT


# 5 sections principales (ordre de navigation). Les pages Market Data et Research & Audit sont conservées comme ANNEXES (menu secondaire).
SECTIONS: list[tuple[str, str]] = [
    ("overview", "Overview"),
    ("deep_learning", "Deep Learning"),
    ("agents", "Multi-Agent System"),
    ("backtest_risk", "Portfolio & Backtesting"),
    ("blockchain", "Blockchain Explorer"),
]
ANNEX_SECTIONS: list[tuple[str, str]] = [("market_data", "Market Data"), ("research_audit", "Research & Audit")]
SECTION_ICONS = {"overview": "dashboard", "market_data": "candlestick_chart", "deep_learning": "psychology", "agents": "hub",
                 "backtest_risk": "monitoring", "blockchain": "link", "research_audit": "fact_check"}
IMPLEMENTED_SECTIONS = {s for s, _ in SECTIONS} | {s for s, _ in ANNEX_SECTIONS}

# Expériences existantes (identifiants inchangés, issus de outputs/multi_agent/).
HISTORICAL_EXPERIMENT = "base_auto"   # configuration historique : plafond 50 % appliqué à l'ORDRE
BUY_AND_HOLD_ID = "BUY_AND_HOLD"      # référence passive (même période, mêmes coûts)
EXPOSURE_MODE_HISTORICAL = "order_time_cap"

# Fichiers lus par la page Vue d'ensemble (chemins relatifs à la racine du projet).
PERF = "outputs/backtesting/performance_metrics.csv"
BENCH = "outputs/backtesting/benchmark_comparison.csv"
EQUITY = "outputs/backtesting/equity_curve.csv"
STAGE5_CHECK = "outputs/backtesting/stage5_check.csv"
RISK_PROFILE = "outputs/backtesting/risk_profile.csv"
ALPHA_BETA = "outputs/backtesting/alpha_beta.csv"
SPLITS = "outputs/backtesting/splits.csv"
MA_METRICS = f"outputs/multi_agent/{HISTORICAL_EXPERIMENT}/metrics.json"
MA_COMPARISON = "outputs/multi_agent/comparison.csv"
BC_RESULTS = "outputs/blockchain/results.json"
TRADING_YAML = "config/trading.yaml"

OVERVIEW_SOURCES = [PERF, BENCH, EQUITY, STAGE5_CHECK, RISK_PROFILE, ALPHA_BETA, SPLITS, MA_METRICS, MA_COMPARISON, BC_RESULTS]

# Artefacts attendus par étape (présence uniquement ; le contenu est lu par les pages dédiées).
STAGE_ARTIFACTS: dict[str, list[str]] = {
    "Étape 2 — Preprocessing": ["data/processed/preprocessing_metadata.json", "data/processed/train_scaled.csv", "data/processed/test_scaled.csv"],
    "Étape 3 — LSTM/GRU": ["outputs/training/metrics.csv", "outputs/training/selection.json", "models/lstm/best_model.pt", "models/gru/best_model.pt"],
    "Étape 4 — Optimisation": ["outputs/optimization/final_selection.json", "outputs/optimization/test_metrics_summary.csv", "models/stage4/gru/best_model.pt"],
    "Étape 5 — Multi-agents": [MA_COMPARISON, MA_METRICS, f"outputs/multi_agent/{HISTORICAL_EXPERIMENT}/ledger.jsonl"],
    "Étape 6 — Backtesting": [PERF, BENCH, EQUITY, "reports/06_backtesting_report.md"],
    "Étape 7 — Blockchain": [BC_RESULTS, "outputs/blockchain/chain.json", "outputs/blockchain/registry.json", "outputs/blockchain/audit_proofs.json"],
}

# --- GATES 3-4 : fichiers lus (relatifs à la racine)
RAW_CSV = "data/raw/CSCO_dataset.csv"
PREPROC_META = "data/processed/preprocessing_metadata.json"
FEATURES_JSON = "data/processed/feature_columns.json"
AUDIT_REPORT = "reports/01_dataset_audit.md"
TRAIN_METRICS = "outputs/training/metrics.csv"
TRAIN_SELECTION = "outputs/training/selection.json"
TRAIN_PRED = "outputs/training/predictions.csv"
OPT_SUMMARY = "outputs/optimization/test_metrics_summary.csv"
OPT_BY_SEED = "outputs/optimization/test_metrics_by_seed.csv"
OPT_FINAL = "outputs/optimization/final_selection.json"
MODEL_CONFIGS = {"LSTM (Étape 3)": "models/lstm/config.json", "GRU (Étape 3)": "models/gru/config.json",
                 "LSTM (Étape 4)": "models/stage4/lstm/config.json", "GRU (Étape 4)": "models/stage4/gru/config.json"}
FORECAST_QUALITY = "outputs/backtesting/forecast_quality.json"
DECISIONS = "outputs/backtesting/decisions.csv"
TRADES = "outputs/backtesting/trades.csv"
AGENT_ACTIVITY = "outputs/backtesting/agent_activity.json"
LEDGER = f"outputs/multi_agent/{HISTORICAL_EXPERIMENT}/ledger.jsonl"
BENCH_EXT = "outputs/backtesting/benchmark_comparison_extended.csv"
RISK_PERIODS = "outputs/backtesting/risk_periods.csv"
STRESS = "outputs/backtesting/stress_tests.csv"
SENS_EXPO = "outputs/backtesting/sensitivity_threshold_exposure.csv"
YEARLY = "outputs/backtesting/yearly.csv"
BASELINE = "zero_return"
# Règle d'étiquetage (D14) : un modèle n'est dit « meilleur » que si son MSE Test est inférieur de >= 1 % au baseline ET d'au moins 2 écarts-types inter-graines.
BETTER_REL_MARGIN = 0.01

# --- GATES 5-6 : Blockchain Explorer et Audit Professeur
CHAIN_MAIN = "outputs/blockchain/chain.json"
CHAIN_LIVE = "outputs/blockchain/chain_live_replay.json"
LIVE_SEGMENT = "outputs/blockchain/live/live_segment.jsonl"        # segment append-only (blocs 983+), registre v2
ANCHOR_LOG = "outputs/blockchain/anchors/anchors.log"
BC_REGISTRY = "outputs/blockchain/registry.json"
BC_PROOFS = "outputs/blockchain/audit_proofs.json"
BC_REPORT = "reports/07_blockchain_report.md"
CHAINS_ALL = {"unified": LIVE_SEGMENT, "main": CHAIN_MAIN, "live": CHAIN_LIVE}

# --- Refonte UX : fichiers supplémentaires lus par les nouvelles pages (lecture seule)
FEATURES_UNSCALED = "data/processed/features_targets_unscaled.csv"
BOOTSTRAP = "outputs/backtesting/bootstrap.csv"
DD_EPISODES = "outputs/backtesting/drawdown_episodes_deeptradesim.csv"
CLOSED_TRADES = "outputs/backtesting/closed_trades_fifo.csv"
SENS_PARAMS = "outputs/backtesting/sensitivity_parameters.csv"
SENS_COSTS = "outputs/backtesting/sensitivity_costs_fixed_theta.csv"
PLACEBO = "outputs/backtesting/placebo_perm_summary.csv"
LSTM_HISTORY = "outputs/training/lstm_history.csv"
GRU_HISTORY = "outputs/training/gru_history.csv"
TRAIN_CONFIG = "outputs/training/training_config_used.json"
OPT_FINAL_JSON = OPT_FINAL
MA_EXPERIMENTS = ["base_auto", "demo_theta0_auto", "demo_theta0_human", "demo_tight_limits"]


def ma_equity_path(experiment: str) -> str:
    return f"outputs/multi_agent/{experiment}/equity.csv"

# --- ÉTAPE 8 (ajout) : robustesse statistique et puissance — fichiers lus en lecture seule
ROBUST_PAIRED = "outputs/robustness/paired_tests_vs_zero_baseline.csv"
ROBUST_POWER = "outputs/robustness/power_analysis.csv"
ROBUST_SUMMARY = "outputs/robustness/summary.json"
ROBUST_TECH = "outputs/robustness/technical_rule_benchmark.csv"
ROBUST_HITS = "outputs/robustness/trade_hit_rates.csv"
