"""Logique pure (sans Streamlit) de l'explorateur Blockchain (GATE 5) : lecture seule, aucune donnée fabriquée.

La vérification réutilise `audit_bundle.verify_ledger` — le MÊME code que le script autonome livré dans l'Audit Bundle —
et la recoupe avec l'implémentation du projet (`src/blockchain`) lorsqu'elle est importable."""
from __future__ import annotations

import copy
import csv
import io
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from audit_bundle import verify_ledger as V
from audit_bundle.builder import PUBLIC_KEYS_FORMAT, assert_no_secrets

from . import config as C
from .data_access import LoadResult, SourceLog, load_json

CHAINS = {"unified": ("Blockchain unifiée — blocs 0 → N (historique + segment live)", C.LIVE_SEGMENT),
          "main": ("Chaîne principale — historique Étape 5 migré + empreintes des rapports", C.CHAIN_MAIN),
          "live": ("Rejeu en direct — transactions signées par les agents", C.CHAIN_LIVE)}
SIGNER_ROLE = {
    "authority1": "Autorité de scellement (propose et signe les blocs ; mode local)", "prediction_agent": "PredictionAgent", "strategy_agent": "StrategyAgent",
    "risk_agent": "RiskManagementAgent", "execution_agent": "ExecutionAgent", "portfolio": "PortfolioSimulator", "coordinator": "Coordinateur de cycle",
    "human_reviewer": "Relecteur humain (mode HUMAN_APPROVAL)", "backtest_engine": "Moteur de backtest (enregistre les empreintes de rapports)",
    "migration": "Outil de migration (ré-enregistre et signe l'historique de l'Étape 5)"}
TYPE_AGENT = {"PREDICTION": "PredictionAgent", "STRATEGY_DECISION": "StrategyAgent", "RISK_EVALUATION": "RiskManagementAgent", "ORDER_SUBMITTED": "ExecutionAgent",
              "ORDER_EXECUTED": "ExecutionAgent", "PORTFOLIO_UPDATE": "PortfolioSimulator", "HUMAN_REVIEW": "Relecteur humain", "CYCLE_ERROR": "Coordinateur",
              "EXPERIMENT_STARTED": "Coordinateur / moteur de backtest", "EXPERIMENT_FINISHED": "Coordinateur / moteur de backtest",
              "REPORT_HASH": "Moteur de backtest", "LEGACY_MIGRATION": "Outil de migration"}
TYPE_FR = {"PREDICTION": "Prédiction", "STRATEGY_DECISION": "Décision de stratégie", "RISK_EVALUATION": "Évaluation du risque", "ORDER_SUBMITTED": "Ordre soumis",
           "ORDER_EXECUTED": "Ordre exécuté", "PORTFOLIO_UPDATE": "Mise à jour du portefeuille", "HUMAN_REVIEW": "Revue humaine", "CYCLE_ERROR": "Erreur de cycle",
           "EXPERIMENT_STARTED": "Début d'expérience", "EXPERIMENT_FINISHED": "Fin d'expérience", "REPORT_HASH": "Empreinte de rapport", "LEGACY_MIGRATION": "Migration de l'historique"}
CODE_FR = {"BAD_INDEX": "index de bloc incohérent", "BAD_PREV_HASH": "chaînage rompu (previous_hash)", "BAD_HASH": "hash de bloc ≠ recalcul", "BAD_MERKLE_ROOT": "racine de Merkle ≠ recalcul",
           "BAD_TX_HASH": "hash de transaction ≠ recalcul", "BAD_TX_SIGNATURE": "signature de transaction invalide", "UNKNOWN_SIGNER": "signataire inconnu du registre",
           "BAD_BLOCK_SIGNATURE": "signature de bloc invalide", "UNAUTHORIZED_PROPOSER": "proposeur non autorisé", "UNAUTHORIZED_SIGNER": "signataire non autorisé pour ce type",
           "INSUFFICIENT_QUORUM": "quorum insuffisant", "BAD_TX_FORMAT": "format de transaction invalide", "DUPLICATE_TX": "transaction en double", "BAD_GENESIS": "bloc Genesis non conforme",
           "BAD_PROOF": "preuve d'inclusion invalide", "BAD_LEGACY": "chaîne héritée incohérente", "BAD_SOURCE_HASH": "empreinte de fichier source ≠ chaîne",
           "REGISTRY_MISMATCH": "registre de clés ≠ référence", "BAD_ANCHOR": "tête de chaîne ≠ référence"}
_SKIP_KEYS = {"payload_hash", "legacy_hash", "legacy_index", "migrated", "experiment_id", "model_version", "prediction_ref", "sha256", "size"}
_PRIO = ["action", "status", "predicted_return", "proposed_shares", "approved_shares", "executed_shares", "reference_price", "n_members", "n_checks", "n_failed", "path", "role", "kind", "cash", "equity"]


# ------------------------------------------------------------------ chargement
def structure_problem(chain) -> str | None:
    """None si la structure permet l'exploration ; sinon la raison (la page signale et ne plante pas)."""
    if not isinstance(chain, dict) or not isinstance(chain.get("blocks"), list) or not chain["blocks"]:
        return "clé « blocks » absente ou vide"
    need = {"index", "timestamp", "previous_hash", "merkle_root", "metadata", "hash", "transactions"}
    for k, b in enumerate(chain["blocks"]):
        if not isinstance(b, dict) or need - set(b) or not isinstance(b["transactions"], list):
            return f"bloc #{k} de structure inattendue"
        for t in b["transactions"]:
            if not isinstance(t, dict) or {"tx_type", "cycle_id", "event_date", "payload", "signer_id", "created_at"} - set(t) or not isinstance(t["payload"], dict):
                return f"transaction invalide dans le bloc #{k}"
    if not isinstance(chain.get("registry"), dict):
        return "registre de clés absent"
    return None


def load_chain(root: Path, key: str, log: SourceLog) -> tuple[dict | None, LoadResult]:
    if key == "unified":                      # une seule chaîne logique bâtie sur chain.json + live_segment.jsonl (lecture seule)
        from . import unified_chain as U
        r = log.add(load_json(root, C.CHAIN_MAIN, ["blocks", "registry", "network_id"]))
        if not r.ok:
            return None, r
        try:
            chain = U.load_unified(root)
        except (OSError, ValueError, KeyError) as e:
            bad = LoadResult(r.status.CORRUPTED, r.rel_path, {}, r.sha256, f"Segment live illisible : {type(e).__name__}: {e}")
            log.items[r.rel_path] = bad
            return None, bad
        p = structure_problem(chain)
        if p:
            bad = LoadResult(r.status.CORRUPTED, r.rel_path, {}, r.sha256, f"Structure de chaîne invalide : {p}.")
            log.items[r.rel_path] = bad
            return None, bad
        return chain, r
    r = log.add(load_json(root, CHAINS[key][1], ["blocks", "registry", "network_id"]))
    if not r.ok:
        return None, r
    p = structure_problem(r.data)
    if p:
        bad = LoadResult(r.status.CORRUPTED, r.rel_path, {}, r.sha256, f"Structure de chaîne invalide : {p}.")
        log.items[r.rel_path] = bad
        return None, bad
    return r.data, r


def references(root: Path, log: SourceLog) -> dict:
    """Références ÉPINGLÉES, lues dans des fichiers distincts de la chaîne (Étape 7) : registre de clés, hash Genesis, hauteur et tête ancrées."""
    reg = log.add(load_json(root, C.BC_REGISTRY))
    pr = log.add(load_json(root, C.BC_PROOFS))
    res = log.add(load_json(root, C.BC_RESULTS))
    keys = {"network_id": reg.data.get("network_id"), "registry": reg.data.get("registry")} if reg.ok and isinstance(reg.data.get("registry"), dict) else None
    ref = None
    anchored = (res.data.get("onchain") or {}).get("anchored_head") if res.ok and isinstance(res.data.get("onchain"), dict) else None
    if pr.ok and pr.data.get("head_hash"):
        ref = {"height": pr.data.get("chain_height"), "head_hash": anchored or pr.data["head_hash"]}
    return {"keys": keys, "genesis": reg.data.get("genesis_hash") if reg.ok else None, "proofs": pr.data if pr.ok else None, "reference": ref,
            "head_source": "ancrage Étape 7 (results.json)" if anchored else ("audit_proofs.json" if ref else None), "results": res.data if res.ok else None}


# ------------------------------------------------------------------ tables
def summary(chain: dict) -> dict:
    bl = chain["blocks"]
    txs = [t for b in bl for t in b["transactions"]]
    ts = [b["timestamp"] for b in bl if b["timestamp"]]
    return {"network_id": chain.get("network_id"), "blocks": len(bl), "transactions": len(txs), "signers": len(chain.get("registry", {})), "authorities": chain.get("authorities") or [],
            "quorum": chain.get("quorum", 0), "validators": chain.get("validators") or [], "genesis": bl[0]["hash"], "head": bl[-1]["hash"], "pending": len(chain.get("pending") or []),
            "first_ts": min(ts) if ts else None, "last_ts": max(ts) if ts else None, "types": Counter(t["tx_type"] for t in txs), "mode": "local (mono-autorité)" if not chain.get("quorum") else "réseau (quorum)"}


def utc(ts) -> str:
    return datetime.fromtimestamp(float(ts), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC") if ts else "—"


def blocks_df(chain: dict) -> pd.DataFrame:
    rows = []
    for b in chain["blocks"]:
        dates = sorted(t["event_date"] for t in b["transactions"] if str(t["event_date"])[:2] == "20")
        rows.append({"Bloc": b["index"], "Horodatage": utc(b["timestamp"]), "Proposeur": b.get("proposer") or "—", "Transactions": len(b["transactions"]),
                     "Types": ", ".join(f"{k}×{v}" for k, v in Counter(t["tx_type"] for t in b["transactions"]).most_common(3)) or "—",
                     "Date marché début": dates[0] if dates else "—", "Date marché fin": dates[-1] if dates else "—", "Hash": b["hash"], "Hash précédent": b["previous_hash"],
                     "Racine de Merkle": b["merkle_root"], "_ts": b["timestamp"]})
    return pd.DataFrame(rows)


def summarize_payload(p: dict, n: int = 5) -> str:
    keys = [k for k in _PRIO if k in p] + [k for k in p if k not in _PRIO and k not in _SKIP_KEYS and not isinstance(p[k], (dict, list))]
    out = []
    for k in keys:
        if k in _SKIP_KEYS and k not in _PRIO:
            continue
        v = p[k]
        out.append(f"{k}={v:.6g}" if isinstance(v, float) else f"{k}={str(v)[:60]}")
        if len(out) >= n:
            break
    return " · ".join(out)


def tx_df(chain: dict) -> pd.DataFrame:
    rows = []
    for b in chain["blocks"]:
        for k, t in enumerate(b["transactions"]):
            p = t["payload"]
            rows.append({"Bloc": b["index"], "Pos.": k, "Type": t["tx_type"], "Événement": TYPE_FR.get(t["tx_type"], t["tx_type"]), "Signataire": t["signer_id"],
                         "Agent concerné (conception)": TYPE_AGENT.get(t["tx_type"], "—"), "Cycle": str(t["cycle_id"]), "Date de marché": str(t["event_date"]),
                         "Expérience": p.get("experiment_id", "—"), "Migré": bool(p.get("migrated")), "Résumé": summarize_payload(p), "Hash de transaction": t.get("tx_hash") or V.hash_obj(V.tx_body(t)),
                         "Nonce": t.get("nonce", 0)})
    return pd.DataFrame(rows)


def agent_activity(df: pd.DataFrame, registry: dict) -> pd.DataFrame:
    g = df.groupby("Signataire").agg(Transactions=("Type", "size"), Types=("Type", "nunique")).reset_index()
    g["Rôle"] = g["Signataire"].map(lambda s: SIGNER_ROLE.get(s, "n/d"))
    g["Clé publique (début)"] = g["Signataire"].map(lambda s: (registry.get(s) or "non enregistrée")[:16] + ("…" if registry.get(s) else ""))
    return g.sort_values("Transactions", ascending=False)


def chronology(df: pd.DataFrame) -> pd.DataFrame:
    d = df[df["Date de marché"].str.match(r"^\d{4}-\d{2}-\d{2}$")].copy()
    d["Mois"] = d["Date de marché"].str[:7]
    return d.groupby(["Mois", "Type"]).size().reset_index(name="Transactions")


# ------------------------------------------------------------------ détail / traçabilité
def merkle_proof(hashes: list[str], index: int) -> list[dict]:
    lvl, proof, i = [V._leaf(h) for h in hashes], [], index
    while len(lvl) > 1:
        sib = i ^ 1
        if sib < len(lvl):
            proof.append({"side": "right" if sib > i else "left", "hash": lvl[sib]})
        lvl = [V._node(lvl[j], lvl[j + 1]) if j + 1 < len(lvl) else lvl[j] for j in range(0, len(lvl), 2)]
        i //= 2
    return proof


def find_tx(chain: dict, prefix: str):
    prefix = prefix.strip().lower()
    if len(prefix) < 6:
        return None
    for b in chain["blocks"]:
        for k, t in enumerate(b["transactions"]):
            if (t.get("tx_hash") or "").startswith(prefix):
                return b, k, t
    return None


def trace_tx(chain: dict, block: dict, pos: int, force_pure: bool = False) -> dict:
    """Preuve d'inclusion RECALCULÉE à la demande (rien n'est lu d'un résultat précalculé)."""
    verify, engine = V.make_verifier(force_pure)
    t = block["transactions"][pos]
    h = V.hash_obj(V.tx_body(t))
    hashes = [V.hash_obj(V.tx_body(x)) for x in block["transactions"]]
    proof = merkle_proof(hashes, pos)
    reg = _registry_for(chain, block["index"])
    pub = reg.get(t["signer_id"])
    prop = reg.get(block.get("proposer", ""))
    return {"tx_hash_recomputed": h, "tx_hash_declared": t.get("tx_hash"), "tx_hash_ok": h == t.get("tx_hash"), "merkle_proof": proof,
            "merkle_ok": V.merkle_verify(h, proof, block["merkle_root"]), "merkle_root": block["merkle_root"], "signer": t["signer_id"], "signer_public_key": pub,
            "tx_signature_ok": bool(pub and verify(pub, h, t.get("signature", ""))), "block_hash_recomputed": V.hash_obj(V.header_of(block)), "block_hash_ok": V.hash_obj(V.header_of(block)) == block["hash"],
            "block_signature_ok": bool(prop and block.get("signature") and verify(prop, block["hash"], block["signature"])) if block["index"] else None, "engine": engine}


def _registry_for(chain: dict, block_index: int) -> dict:
    """Registre de clés du segment du bloc (v1 avant la rotation, v2 après) ; chaîne non unifiée : registre unique."""
    split = chain.get("registry_split")
    return chain["registry_v1"] if (split is not None and block_index < split and chain.get("registry_v1")) else chain.get("registry", {})


def cycle_events(df: pd.DataFrame, cycle: str, experiment: str | None = None) -> pd.DataFrame:
    d = df[df["Cycle"] == str(cycle)]
    if experiment and experiment != "—":
        d = d[d["Expérience"] == experiment]
    return d


# ------------------------------------------------------------------ vérification
def run_verification(chain: dict, key: str, refs: dict, root: Path | None = None) -> dict:
    """Vérification complète (code identique au script autonome). Chaîne principale : registre, Genesis, tête, preuves, chaîne héritée, fichiers sources."""
    if key == "unified":
        from . import unified_chain as U
        return U.verify_unified(root, chain)
    if key == "main":
        legacy = (root / C.LEDGER) if root else None
        return V.verify_all(chain, refs["keys"], refs["genesis"], refs["proofs"], refs["reference"], legacy if legacy and legacy.is_file() else None, root)
    return V.verify_all(chain, refs["keys"], refs["genesis"], None, None, None, None)


def crosscheck_project_lib(chain: dict) -> dict | None:
    """Seconde implémentation : `src.blockchain` (Étape 7). None si non importable (absence de dépendance) — jamais simulé."""
    try:
        from src.blockchain.blockchain import Blockchain
        r = Blockchain.from_dict(copy.deepcopy(chain)).verify()
        return {"ok": r.ok, "n_blocks": r.n_blocks, "issues": r.issues[:10]}
    except Exception as e:  # noqa: BLE001 — la raison est affichée
        return {"ok": None, "error": f"{type(e).__name__}: {e}"}


def reconcile_with_stage7(rep: dict, results: dict | None) -> list[dict]:
    """Recoupe la vérification EN DIRECT avec ce que l'Étape 7 avait enregistré dans results.json."""
    if not results or not isinstance(results.get("verification"), dict):
        return []
    v = results["verification"]
    return [{"Contrôle": "Résultat (Étape 7 → maintenant)", "Étape 7": "valide" if v.get("ok") else "invalide", "Maintenant": "valide" if rep["result"] == "PASS" else "ANOMALIES",
             "Statut": "✅" if (v.get("ok") is True) == (rep["result"] == "PASS") else "❌"},
            {"Contrôle": "Nombre de blocs", "Étape 7": str(v.get("n_blocks")), "Maintenant": str(rep["stats"].get("blocks")), "Statut": "✅" if v.get("n_blocks") == rep["stats"].get("blocks") else "❌"}]


TAMPER_SCENARIOS = {"payload": "Modifier la valeur d'une transaction (sans recalcul)", "header": "Modifier l'en-tête d'un bloc (métadonnée)",
                    "rehash": "Modifier une transaction et recalculer Merkle + hash du bloc"}


def simulate_tamper(chain: dict, refs: dict, scenario: str, block_index: int) -> dict:
    """Falsifie une COPIE EN MÉMOIRE (aucun fichier touché) puis exécute la vraie vérification ; retourne rapport + description."""
    c = copy.deepcopy(chain)
    b = c["blocks"][block_index]
    if scenario == "header":
        b["metadata"]["tampered"] = True
        what = f"bloc {block_index} : champ « tampered » ajouté à l'en-tête"
    else:
        if not b["transactions"]:
            return {"error": "Ce bloc n'a aucune transaction (Genesis) : choisir un autre bloc."}
        t = b["transactions"][0]
        t["payload"]["_falsifie"] = 1
        what = f"bloc {block_index}, tx 0 ({t['tx_type']}) : champ « _falsifie » ajouté au contenu"
        if scenario == "rehash":
            t["tx_hash"] = V.hash_obj(V.tx_body(t))
            b["merkle_root"] = V.merkle_root([V.hash_obj(V.tx_body(x)) for x in b["transactions"]])
            b["hash"] = V.hash_obj(V.header_of(b))
            what += " ; Merkle et hash du bloc recalculés par l'attaquant"
    if chain.get("unified"):
        from . import unified_chain as U
        rep = U.verify_unified(Path(chain.get("_root") or "."), c) if chain.get("_root") else None
        if rep is None:
            return {"error": "Simulation indisponible (racine du projet inconnue)."}
    else:
        rep = V.verify_all(c, refs["keys"], refs["genesis"], None, None, None, None)
    return {"what": what, "report": rep, "detected": rep["result"] == "FAIL", "codes": sorted({i["code"] for i in rep["issues"]}),
            "first_bad": min((i["block"] for i in rep["issues"] if isinstance(i["block"], int)), default=None)}


# ------------------------------------------------------------------ exports (en mémoire ; jamais de clé privée)
def _csv_bytes(df: pd.DataFrame, cols: list[str]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for row in df[cols].itertuples(index=False):
        w.writerow(row)
    return buf.getvalue().encode("utf-8")


def export_tx_csv(df: pd.DataFrame) -> bytes:
    return _csv_bytes(df, [c for c in df.columns if not c.startswith("_")])


def export_blocks_csv(bdf: pd.DataFrame) -> bytes:
    return _csv_bytes(bdf, [c for c in bdf.columns if not c.startswith("_")])


def export_ledger_jsonl(chain: dict) -> bytes:
    """Une transaction complète (avec signature et clé publique du signataire) par ligne, contexte de bloc inclus."""
    lines = []
    for b in chain["blocks"]:
        for k, t in enumerate(b["transactions"]):
            lines.append(json.dumps({"block_index": b["index"], "block_hash": b["hash"], "position": k, "tx": t, "signer_public_key": _registry_for(chain, b["index"]).get(t["signer_id"])}, sort_keys=True, ensure_ascii=False))
    out = ("\n".join(lines) + "\n").encode("utf-8")
    assert_no_secrets({"ledger.jsonl": out})
    return out


def export_tx_proof(chain: dict, block: dict, pos: int) -> bytes:
    tr = trace_tx(chain, block, pos)
    doc = {"format": "deeptradesim-tx-proof/1", "network_id": chain.get("network_id"), "tx": block["transactions"][pos], "block_index": block["index"], "position": pos,
           "block_header": V.header_of(block), "block_hash": block["hash"], "proposer": block.get("proposer"), "block_signature": block.get("signature"),
           "merkle_root": block["merkle_root"], "merkle_proof": tr["merkle_proof"], "signer_public_key": tr["signer_public_key"],
           "verify": "Recalculer SHA-256 canonique du corps de la transaction → vérifier la signature Ed25519 avec la clé publique, puis la preuve de Merkle jusqu'à merkle_root, puis le hash d'en-tête et la signature du bloc (voir verify_ledger.py)."}
    out = json.dumps(doc, indent=2, ensure_ascii=False).encode("utf-8")
    assert_no_secrets({"proof.json": out})
    return out


def public_keys_bytes(chain: dict) -> bytes:
    out = json.dumps({"format": PUBLIC_KEYS_FORMAT, "network_id": chain.get("network_id"), "authorities": chain.get("authorities"), "registry": chain["registry"],
                      **({"registry_v1": chain["registry_v1"], "registry_split": chain["registry_split"], "registry_note": "v1 : blocs 0 à split-1 ; v2 (champ registry) : blocs split et suivants"} if chain.get("registry_split") is not None else {}),
                      "note": "Clés PUBLIQUES Ed25519 (hex) uniquement."}, indent=2, ensure_ascii=False).encode("utf-8")
    assert_no_secrets({"public_keys.json": out})
    return out
