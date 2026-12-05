"""Logique de la page « Système multi-agents » : uniquement des données réellement exportées (aucune décision fictive)."""
from __future__ import annotations

from collections import Counter
from pathlib import Path

import pandas as pd

from . import config as C
from .data_access import SourceLog, load_csv, load_json, load_jsonl

# Description fixe des rôles (conception Étape 5 : src/agents/*.py) — pas une donnée de simulation.
AGENTS = [
    ("PredictionAgent", "src/agents/prediction_agent.py", "Produit la prévision du rendement Open→Open à partir du modèle GRU (3 graines) ; transmet aussi la dispersion inter-graines."),
    ("StrategyAgent", "src/agents/strategy_agent.py", "Transforme la prévision en décision BUY / SELL / HOLD selon un seuil dérivé des coûts (frais + slippage)."),
    ("RiskManagementAgent", "src/agents/risk_management_agent.py", "Approuve, modifie ou rejette l'ordre (plafond d'exposition, montant min/max par ordre)."),
    ("ExecutionAgent", "src/agents/execution_agent.py", "Exécute l'ordre approuvé à l'Open de la séance suivante avec frais et slippage ; met à jour le PortfolioSimulator."),
]
PIPELINE = "PredictionAgent → StrategyAgent → RiskManagementAgent → [porte d'approbation humaine, mode HUMAN_APPROVAL] → ExecutionAgent → PortfolioSimulator → AuditLedger"


def decisions(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.DECISIONS, ["decision_date", "action", "risk_status", "exec_status", "predicted_return"]))
    return r.data if r.ok else None


def activity(root: Path, log: SourceLog) -> dict | None:
    r = log.add(load_json(root, C.AGENT_ACTIVITY)); return r.data if r.ok else None


def experiments(root: Path, log: SourceLog) -> pd.DataFrame | None:
    r = log.add(load_csv(root, C.MA_COMPARISON, ["experiment", "mode", "final_value", "return"])); return r.data if r.ok else None


def ledger_events(root: Path, log: SourceLog) -> list[dict] | None:
    r = log.add(load_jsonl(root, C.LEDGER, ["cycle_id", "type", "hash", "index"])); return r.data if r.ok else None


def ledger_summary(events: list[dict] | None) -> dict:
    if not events:
        return {"n": None, "types": {}, "head": None}
    return {"n": len(events), "types": dict(Counter(e["type"] for e in events)), "head": events[-1]["hash"]}


def events_for_cycle(events: list[dict] | None, cycle: str) -> list[dict]:
    return [e for e in (events or []) if e.get("cycle_id") == cycle]


def consistency(dec: pd.DataFrame | None, act: dict | None) -> list[tuple[str, int | None, int | None, str]]:
    """Recoupe decisions.csv et agent_activity.json (deux exports indépendants de la même expérience)."""
    if dec is None or act is None:
        return []
    rows = []
    for k in ("BUY", "SELL", "HOLD"):
        rows.append((f"Décisions {k}", int((dec["action"] == k).sum()), int(act.get("decisions", {}).get(k, 0)), ""))
    for k in ("APPROVED", "REJECTED", "MODIFIED"):
        rows.append((f"Risque {k}", int((dec["risk_status"] == k).sum()), int(act.get("risk_status", {}).get(k, 0)), ""))
    rows.append(("Ordres exécutés", int((dec["exec_status"] == "EXECUTED").sum()), int(act.get("exec_status", {}).get("EXECUTED", 0)), ""))
    return [(a, b, c, "✅" if b == c else "❌ écart") for a, b, c, _ in rows]
