"""Pipeline quotidien DeepTradeSim (audit 2026-11-27).

Chaque exécution : 0) PORTE D'INTÉGRITÉ obligatoire (arrêt si FAIL) -> 1) nouvelles données (append-only) -> 2) prévision du modèle GELÉ ->
3) décision StrategyAgent -> 4) RiskManagementAgent -> 5) exécution simulée (frais + slippage + plafonds) -> 6) enregistrement blockchain
(segment live append-only) -> 7) ancre.

Anti look-ahead / data leakage :
  * les features de la date t sont calculées sur prices[date <= t] UNIQUEMENT (tronqué avant calcul, pas seulement 'causal') ;
  * le scaler est celui du Train (scaler.joblib), jamais ré-ajusté ; les checkpoints sont gelés (empreinte vérifiée par la porte) ;
  * l'Open de t+1 n'est lu qu'au moment de l'exécution ; s'il n'existe pas encore, l'ordre reste EN ATTENTE (pending) et sera exécuté au run suivant ;
  * aucun paramètre n'est optimisé ici : θ vient de la config (D5), identique à l'expérience officielle.
Classement honnête (métadonnée de chaque bloc) : run_kind = LIVE_DAILY si l'Open d'exécution n'existait pas encore dans les données au moment de la
décision ; REPLAY_FORWARD sinon (les données existaient déjà : rejeu hors échantillon, PAS du trading réel)."""
from __future__ import annotations

import json
import math
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .agents.execution_agent import ExecutionAgent
from .agents.messages import ForecastMessage, OrderSlice, RiskApproval, RiskCheck
from .agents.risk_management_agent import RiskManagementAgent
from .agents.strategy_agent import StrategyAgent
from .backtesting.metrics import max_drawdown, returns_from_values, sharpe_ratio, total_return
from .blockchain import integrity as I
from .blockchain.audit_layer import AGENT_KEYS, events_to_txs, models_fingerprint
from .blockchain.hashing import hash_file, hash_obj
from .blockchain.signatures import KeyManager
from .data_loading import load_config
from .features import compute_features
from .live_data import EXT_REL, load_prices, rolling_hash, update_extension
from .trading.config import load_experiment_config
from .trading.portfolio import PortfolioSimulator

PIPELINE_VERSION = "daily/1.0"
EVENTS_REL = "outputs/daily_live/events.jsonl"
EXPERIMENTS = {"live_continuation": "Suite de la stratégie officielle : portefeuille reporté de la fin du backtest (cash/actions de la dernière ligne d'equity_curve.csv)",
               "live_fresh_100k": "Départ à froid : 100 000 $ au 2026-09-28, mêmes règles"}
START_AFTER = "2026-09-25"          # dernière date de décision du backtest historique (outputs/backtesting/decisions.csv)
SEAL_DIRS = ["outputs/backtesting", "outputs/blockchain/chain.json", "outputs/blockchain/chain_live_replay.json", "outputs/blockchain/ledger_live_replay.jsonl",
             "outputs/blockchain/registry.json", "outputs/blockchain/audit_proofs.json", "outputs/blockchain/results.json", "outputs/multi_agent", "outputs/robustness",
             "outputs/training", "outputs/optimization", "data/raw", "data/processed", "models", "config"]


class IntegrityGateError(RuntimeError):
    pass


# =============================================================================== porte d'intégrité (obligatoire)
def integrity_gate(root: str | Path, external_pin: str | Path | None = None, verbose: bool = True) -> I.Report:
    """Appelée au début de CHAQUE exécution (notebook, CLI). Lève IntegrityGateError au moindre FAIL : aucun ordre n'est alors généré."""
    rep = I.verify_ledger_strict(root, external_pin)
    root = Path(root); anchors = I.read_anchors(root / I.ANCHOR_REL)
    if anchors:                                                  # modèle / scaler / config gelés (déjà couverts par fichiers scellés) + empreinte de modèle
        fz = anchors[0]["payload"].get("frozen", {}); mf = models_fingerprint(root / "models/stage4/gru")
        rep.add("modèle GRU gelé (empreinte des checkpoints)", "PASS" if mf == fz.get("model_fingerprint") else "FAIL", mf[:16])
    # events.jsonl (payloads complets) <-> hashes on-chain : un payload modifié hors chaîne est détecté
    try:
        onchain = {t.payload.get("payload_hash") for b in I.combined_blocks(root)[0][984 - 1:] for t in b.transactions}
        bad = [e["cycle"] + ":" + e["event"] for e in read_events(root) if hash_obj(e["payload"]) != e["payload_hash"] or e["payload_hash"] not in onchain]
        rep.add("events.jsonl : payloads complets == payload_hash on-chain", "FAIL" if bad else "PASS", ", ".join(bad[:4]))
    except Exception as e: rep.add("events.jsonl", "FAIL", str(e))
    if verbose: print(rep.text())
    if not rep.ok: raise IntegrityGateError("Porte d'intégrité FAIL : exécution interrompue, aucune donnée ni transaction écrite.\n" + rep.text())
    return rep


# =============================================================================== features / prévision (causal, tronqué)
class FeatureBuilder:
    def __init__(self, root: str | Path):
        root = Path(root); meta = json.loads((root / "data/processed/feature_columns.json").read_text())
        self.fcols, self.scols = meta["feature_columns"], meta["scaled_columns"]
        sc = joblib.load(root / "data/processed/scaler.joblib"); self.scaler = sc["scaler"]
        if sc["feature_columns"] != self.fcols: raise ValueError("scaler.joblib incohérent avec feature_columns.json")
        self.fcfg = load_config(root / "config/preprocessing.yaml").get("features", {})

    def window(self, prices: pd.DataFrame, date: str, lookback: int) -> np.ndarray:
        """Fenêtre [t-L+1, t] de features scalées, calculées sur prices[Date <= t] UNIQUEMENT."""
        p = prices[prices["Date"] <= pd.Timestamp(date)].reset_index(drop=True)
        if p.empty or p["Date"].iloc[-1] != pd.Timestamp(date): raise ValueError(f"date de décision {date} absente des données")
        f = compute_features(p, self.fcfg)[self.fcols].iloc[-lookback:]
        if len(f) < lookback or not np.isfinite(f.to_numpy()).all(): raise ValueError("fenêtre de features incomplète ou non finie")
        return self.scaler.transform(f.to_numpy(dtype="float64")).astype(np.float32)


class FrozenPredictor:
    """Même chargement de checkpoints que PredictionAgent ; la fenêtre vient du FeatureBuilder (pas de l'historique figé)."""

    def __init__(self, root: str | Path, kind: str = "gru", seeds=(42, 43, 44)):
        import torch                                    # import PARESSEUX : la vérification de chaîne / le dashboard n'ont pas besoin de PyTorch
        from .models import MODELS
        root = Path(root); cfg = json.loads((root / "models/stage4" / kind / "config.json").read_text())
        self.kind, self.lookback, self.models = kind, int(cfg["spec"]["lookback"]), {}
        for s in seeds:
            ck = torch.load(root / cfg["seed_checkpoints"][str(s)], map_location="cpu", weights_only=False)
            m = MODELS[kind](**ck["model_config"]); m.load_state_dict(ck["state_dict"]); m.eval(); self.models[int(s)] = m

    def forecast(self, cid: str, date: str, window: np.ndarray) -> ForecastMessage:
        import torch
        x = torch.from_numpy(window[None])
        with torch.no_grad(): preds = [float(m(x).item()) for m in self.models.values()]
        if not all(math.isfinite(p) for p in preds):
            return ForecastMessage(cid, date, self.kind, len(preds), None, None, (), status="INVALID", notes="prédiction non finie")
        return ForecastMessage(cid, date, self.kind, len(preds), float(np.mean(preds)), float(np.std(preds)), tuple(preds),
                               notes="seed_dispersion_std = désaccord entre graines, pas une confiance")


# =============================================================================== reconstruction de l'état depuis la chaîne
def approval_from_dict(d: dict) -> RiskApproval:
    return RiskApproval(d["cycle_id"], d["status"], d["action"], tuple(OrderSlice(s["side"], s["shares"], s["reference_price"]) for s in d["slices"]),
                        tuple(RiskCheck(c["name"], c["value"], c["limit"], c["passed"], c.get("detail", "")) for c in d["checks"]), tuple(d["reasons"]))


def read_events(root: Path) -> list[dict]:
    p = root / EVENTS_REL
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def chain_state(root: Path, exp: str) -> dict:
    """État d'une expérience reconstruit UNIQUEMENT depuis le segment live (source de vérité)."""
    blocks, hdr, hist = I.combined_blocks(root); st = {"cash": None, "shares": None, "last_decided": None, "pending": None, "cycles": 0}
    decided, executed, risk = {}, set(), {}
    for b in blocks[len(hist.blocks):]:
        for t in b.transactions:
            if t.payload.get("experiment_id") != exp: continue
            if t.tx_type == "PORTFOLIO_UPDATE": st["cash"], st["shares"] = t.payload["cash"], t.payload["shares"]
            elif t.tx_type == "STRATEGY_DECISION": decided[t.cycle_id] = t
            elif t.tx_type == "RISK_EVALUATION": risk[t.cycle_id] = t
            elif t.tx_type == "ORDER_EXECUTED": executed.add(t.cycle_id)
    if decided: st["last_decided"] = max(decided); st["cycles"] = len(decided)
    for cid, t in sorted(risk.items()):
        if t.payload.get("status") in ("APPROVED", "MODIFIED") and t.payload.get("slices") and cid not in executed: st["pending"] = (cid, t)
    return st


def initial_state(root: Path, exp: str, cfg) -> tuple[float, int, float]:
    """(cash, shares, capital de référence pour les rendements)."""
    if exp == "live_fresh_100k": return cfg.trading.capital, 0, cfg.trading.capital
    eq = pd.read_csv(root / "outputs/backtesting/equity_curve.csv").iloc[-1]
    return float(eq["cash"]), int(eq["shares"]), float(eq["value"])


# =============================================================================== exécution du pipeline
def _store_events(root: Path, rows: list[dict]):
    p = root / EVENTS_REL
    for r in rows: I.append_line_locked(p, json.dumps(r, sort_keys=True, separators=(",", ":"), default=str))


def _record(writer: I.LiveWriter, root: Path, exp: str, cid: str, date: str, event: str, payload: dict, extra: dict, model_version: str) -> None:
    payload = json.loads(json.dumps(payload, default=str))                        # forme canonique JSON : même hash dans events.jsonl et sur la chaîne
    _store_events(root, [{"experiment": exp, "cycle": cid, "event": event, "event_date": date, "payload": payload, "payload_hash": hash_obj(payload)}])
    for tx_type, signer, pl in events_to_txs(event, payload, model_version):
        writer.add(tx_type, cid, date, {**pl, "experiment_id": exp, **extra}, signer)


def run_daily(root: str | Path, keys_dir: str | Path | None = None, new_csv: str | Path | None = None, external_pin: str | Path | None = None,
              verbose: bool = True) -> dict:
    root = Path(root); t0 = time.time()
    integrity_gate(root, external_pin, verbose)                                    # 0) OBLIGATOIRE — avant toute lecture/écriture de données
    added = update_extension(root, new_csv) if new_csv else {"added": 0}           # 1) nouvelles données, append-only
    prices = load_prices(root); last_date = str(prices["Date"].max().date())
    dates = [d.strftime("%Y-%m-%d") for d in prices["Date"]]; nxt = {d: (dates[i + 1] if i + 1 < len(dates) else None) for i, d in enumerate(dates)}
    open_of = dict(zip(dates, prices["Open"].astype(float))); close_of = dict(zip(dates, prices["Close"].astype(float)))
    cfg = load_experiment_config(root / "config/trading.yaml", name="base_auto"); tcfg = cfg.trading
    km = KeyManager(keys_dir or root / "keys")
    for k in I.load_live_segment(root)[0]["registry"]: km.load(k)                  # C7 : clés requises, jamais générées ici (KeyError sinon)
    writer = I.LiveWriter(root, km); fb = FeatureBuilder(root); pred = FrozenPredictor(root, cfg.model_kind, cfg.seeds)
    mver = models_fingerprint(root / "models/stage4/gru"); strat, riskag = StrategyAgent(tcfg), RiskManagementAgent(tcfg)
    n_live = n_replay = n_settled = 0; summary = {}
    ctx = {}
    for exp in EXPERIMENTS:
        st = chain_state(root, exp); cash0, sh0, _ = initial_state(root, exp, cfg)
        pf = PortfolioSimulator(tcfg); pf.cash, pf.shares = (st["cash"], st["shares"]) if st["cash"] is not None else (cash0, sh0)
        ctx[exp] = {"st": st, "pf": pf, "ex": ExecutionAgent(tcfg, pf)}
    # --- 6a) règlement des ordres en attente dont l'Open est désormais connu (avant toute nouvelle décision : event_date monotone)
    for exp, c in ctx.items():
        if c["st"]["pending"]:
            cid, rtx = c["st"]["pending"]; ed = nxt.get(cid)
            if ed is not None:
                rec = next(e for e in read_events(root) if e["experiment"] == exp and e["cycle"] == cid and e["event"] == "RISK_EVALUATED")
                if hash_obj(rec["payload"]) != rtx.payload["payload_hash"]: raise IntegrityGateError(f"payload de l'ordre en attente {cid} ≠ hash on-chain")
                rep = c["ex"].execute(approval_from_dict(rec["payload"]), open_of[ed], ed)
                _record(writer, root, exp, cid, ed, "EXECUTION_RESULT", {**rep.to_dict(), "execution_date": ed, "open_used": open_of[ed]},
                        {"run_kind": "LIVE_DAILY", "settled_pending": True}, mver)
                writer.seal({"run_kind": "LIVE_DAILY", "experiment_id": exp, "cycle": cid, "settled_pending": True}); n_settled += 1
    # --- 2-6) nouveaux cycles : DATE en boucle externe, expériences en boucle interne (event_date non décroissant sur toute la chaîne)
    starts = {exp: (c["st"]["last_decided"] or START_AFTER) for exp, c in ctx.items()}
    for d in [d for d in dates if d > min(starts.values()) and d <= last_date]:
        run_kind = "LIVE_DAILY" if nxt[d] is None else "REPLAY_FORWARD"
        win = fb.window(prices, d, pred.lookback)                                  # features de [t-L+1, t] calculées sur données <= t
        f = pred.forecast(d, d, win); ref = close_of[d]
        for exp, c in ctx.items():
            if d <= starts[exp]: continue
            pf = c["pf"]; view = {"cash": pf.cash, "shares": pf.shares, "value": pf.value(ref)}
            dec = strat.decide(f, ref, view); rsk = riskag.evaluate(dec, view)
            extra = {"run_kind": run_kind, "data_last_date": d}
            for ev, obj in (("PREDICTION_GENERATED", f), ("DECISION_GENERATED", dec), ("RISK_EVALUATED", rsk)):
                _record(writer, root, exp, d, d, ev, obj.to_dict(), extra, mver)
            if nxt[d] is not None:                                                 # l'Open de t+1 existe déjà : exécution simulée immédiate (REPLAY)
                rep = c["ex"].execute(rsk, open_of[nxt[d]], nxt[d])
                _record(writer, root, exp, d, d, "EXECUTION_RESULT", {**rep.to_dict(), "execution_date": nxt[d], "open_used": open_of[nxt[d]]}, extra, mver); n_replay += 1
            else: n_live += 1                                                      # ordre éventuel EN ATTENTE : exécuté au run suivant
            writer.seal({"run_kind": run_kind, "experiment_id": exp, "cycle": d, "pending": nxt[d] is None})
    for exp, c in ctx.items(): summary[exp] = {"cycles_total": chain_state(root, exp)["cycles"], "cash": c["pf"].cash, "shares": c["pf"].shares}
    # --- 7) bloc de run + ancre
    meta = {"run_id": I.utc_now(), "pipeline_version": PIPELINE_VERSION, "model_fingerprint": mver, "theta": tcfg.threshold, "config_hash": cfg.config_hash(),
            "data": {"n_rows": len(prices), "last_date": last_date, "rolling_hash": rolling_hash(prices), "extension_sha256": hash_file(root / EXT_REL) if (root / EXT_REL).exists() else None},
            "n_replay_cycles": n_replay, "n_live_cycles": n_live, "n_settled_pending": n_settled, "data_added": added,
            "code_sha256": {"daily_pipeline.py": hash_file(Path(__file__)), "integrity.py": hash_file(Path(I.__file__))}}
    kind = "LIVE_DAILY" if (n_live or n_settled) else "REPLAY_FORWARD"
    writer.add("DAILY_RUN", f"RUN_{meta['run_id']}", last_date, meta, "coordinator")
    writer.seal({"run_kind": kind, "experiment_id": "daily_run"})
    anchor = I.append_anchor(root / I.ANCHOR_REL, I.build_anchor_payload(root, "DAILY", {"run": {k: meta[k] for k in ("run_id", "data", "model_fingerprint", "n_replay_cycles", "n_live_cycles")}}))
    post = I.verify_ledger_strict(root, external_pin)
    return {"run_kind": kind, "n_replay": n_replay, "n_live": n_live, "n_settled": n_settled, "data": meta["data"], "anchor_seq": anchor["seq"],
            "anchor_hash": anchor["anchor_hash"], "height": anchor["payload"]["height"], "post_verify_ok": post.ok, "seconds": round(time.time() - t0, 1), "experiments": summary}


# =============================================================================== initialisation unique (cérémonie)
def init_live(root: str | Path, keys_dir: str | Path) -> dict:
    """UNE FOIS : ancre baseline de l'historique (hashes de ~400 fichiers) + cérémonie de rotation de clés + 1re ancre live. Refuse de s'exécuter deux fois."""
    root = Path(root)
    if (root / I.ANCHOR_REL).exists() or (root / I.LIVE_REL).exists(): raise I.ChainError("Déjà initialisé : l'historique ne se ré-ancre jamais.")
    sealed = {}
    for s in SEAL_DIRS:
        p = root / s
        files = [p] if p.is_file() else sorted(x for x in p.rglob("*") if x.is_file())
        for f in files: sealed[f.relative_to(root).as_posix()] = hash_file(f)
    frozen = {"model_fingerprint": models_fingerprint(root / "models/stage4/gru"), "scaler_sha256": hash_file(root / "data/processed/scaler.joblib"),
              "trading_yaml_sha256": hash_file(root / "config/trading.yaml"), "raw_csv_sha256": hash_file(root / "data/raw/CSCO_dataset.csv")}
    hist = I.load_hist(root); assert hist.verify().ok
    base = I.append_anchor(root / I.ANCHOR_REL, I.build_anchor_payload(root, "BASELINE", {"frozen": frozen, "note": "Historique = REPLAY (blocs 0..982, event_date 2022-11-03..2026-09-25, timestamps de bloc étalés sur ~2,5 s). Jamais réécrit."}, sealed))
    I.make_read_only(root, [r for r in sealed if r.startswith(("outputs/blockchain/chain", "outputs/multi_agent", "outputs/backtesting"))])
    hdr = I.init_live_segment(root, keys_dir, "clés privées d'origine introuvables (keys/ non livré dans l'archive) — nouveau registre v2", AGENT_KEYS + ["authority1"])
    live = I.append_anchor(root / I.ANCHOR_REL, I.build_anchor_payload(root, "LIVE_INIT"))
    return {"baseline_anchor": base["anchor_hash"], "live_init_anchor": live["anchor_hash"], "height": live["payload"]["height"], "sealed_files": len(sealed)}


# =============================================================================== rapport de performance (depuis la chaîne + events.jsonl)
def build_report(root: str | Path) -> dict:
    root = Path(root); prices = load_prices(root); ev = read_events(root)
    cfg = load_experiment_config(root / "config/trading.yaml", name="base_auto"); out = {}
    op = dict(zip(prices["Date"].dt.strftime("%Y-%m-%d"), prices["Open"].astype(float)))
    for exp in EXPERIMENTS:
        cash0, sh0, base = initial_state(root, exp, cfg)
        ex = [e for e in ev if e["experiment"] == exp and e["event"] == "EXECUTION_RESULT"]; ex.sort(key=lambda e: e["payload"]["execution_date"])
        dec = [e for e in ev if e["experiment"] == exp and e["event"] == "DECISION_GENERATED"]
        if not ex: out[exp] = {"n_exec_cycles": 0}; continue
        vals = np.array([e["payload"]["value_after"] for e in ex], float); dts = [e["payload"]["execution_date"] for e in ex]
        fills = [f for e in ex for f in e["payload"]["fills"]]; buys = [f for f in fills if f["side"] == "BUY"]; sells = [f for f in fills if f["side"] == "SELL"]
        r = returns_from_values(vals, base); s0 = op[dec[0]["cycle"]]                       # B&H : tout investi à l'Open de la 1re date de décision
        bh_vals = np.array([op[d] * (base / s0) for d in dts], float)                       # même capital, même fenêtre, sans frais
        out[exp] = {"description": EXPERIMENTS[exp], "window": [dts[0], dts[-1]], "n_exec_cycles": len(ex), "initial_value": base, "final_value": float(vals[-1]),
                    "net_return": float(vals[-1] / base - 1), "sharpe": float(sharpe_ratio(r)), "max_drawdown": float(max_drawdown(vals, base)),
                    "buys": len(buys), "sells": len(sells), "shares_bought": int(sum(f["shares"] for f in buys)), "fees": float(sum(f["fee"] for f in fills)),
                    "slippage": float(sum(f["slippage_cost"] for f in fills)), "buy_and_hold_return": float(bh_vals[-1] / base - 1),
                    "buy_and_hold_max_drawdown": float(max_drawdown(bh_vals, base)), "buy_and_hold_sharpe": float(sharpe_ratio(returns_from_values(bh_vals, base))),
                    "n_decisions": len(dec), "decisions": {a: sum(1 for e in dec if e["payload"]["action"] == a) for a in ("BUY", "SELL", "HOLD")},
                    "closed_trades": 0 if not sells else None}
    return out
