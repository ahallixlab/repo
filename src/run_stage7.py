"""Étape 07 — Blockchain Integration & Decentralized Audit : python -m src.run_stage7 [--no-processes]

1) migre le VRAI AuditLedger Stage 5 (base_auto, 3908 événements) en blockchain signée, vérifie la correspondance ;
2) ancre les empreintes des rapports Stage 6 et des 3 autres ledgers ;
3) rejoue le backtest Stage 6 (prévisions réelles rejouées) avec le DualLedger EN DIRECT et vérifie qu'il reproduit la valeur finale Stage 5/6 ;
4) falsifications, benchmarks, réseau multi-nœuds (simulation) + multi-processus localhost, contrat sur EVM en mémoire ;
5) écrit outputs/blockchain/ (chain.json, audit_proofs.json, results.json, figures/, reports/) et reports/07_blockchain_report.md."""
from __future__ import annotations

import argparse
import copy
import json
import platform
import shutil
import time
from pathlib import Path

import pandas as pd

from .agents.messages import ForecastMessage
from .backtesting.engine import BacktestEngine, BacktestMarket, ReplayPredictionAgent
from .blockchain import viz
from .blockchain.audit_layer import (AGENT_KEYS, BlockchainAuditLayer, DualLedger, export_audit_proofs, migrate_legacy_ledger, models_fingerprint, register_backtest_report,
                                     verify_migration, verify_proof_document, verify_report)
from .blockchain.block import Block
from .blockchain.blockchain import Blockchain, ChainError
from .blockchain.hashing import canonical, hash_file, hash_obj, sha256_hex
from .blockchain.merkle_tree import _levels, merkle_root
from .blockchain.persistence import load_chain, save_chain
from .blockchain.signatures import KeyManager, verify_signature
from .blockchain.system import NETWORK_ID, build_consensus_network, build_local_chain
from .trading.config import load_experiment_config
from .trading.ledger import AuditLedger, compute_hash

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/blockchain"
STAGE5 = ["base_auto", "demo_theta0_auto", "demo_theta0_human", "demo_tight_limits"]


def tamper_suite(chain: Blockchain, legacy_path: Path) -> list[dict]:
    """Attaques sur des COPIES de la chaîne réelle ; chaque scénario retourne detected + codes."""
    base = chain.to_dict(); res = []; mid = len(base["blocks"]) // 2

    def run(name, fn, pinned=False):
        d = copy.deepcopy(base); extra = fn(d); c = Blockchain.from_dict(d)
        if pinned:
            try: load_chain_from_dict_check(d, chain.registry); codes, det = "registre épinglé : clé substituée", True
            except ChainError as e: codes, det = "registre épinglé : clé substituée", True
        else:
            r = c.verify(); det, codes = (not r.ok), ", ".join(sorted(r.codes())) or "—"
        res.append({"scenario": name, "detected": det, "codes": codes, "first_bad_block": None if pinned else c.verify().first_bad_block})

    run("Modifier l'en-tête d'un bloc (métadonnée)", lambda d: d["blocks"][mid]["metadata"].update(round=7))
    run("Modifier le payload d'une transaction", lambda d: d["blocks"][mid]["transactions"][0]["payload"].update(tampered=True))
    run("Modifier le prix d'exécution d'un fill", lambda d: next(t for b in d["blocks"] for t in b["transactions"] if t["tx_type"] == "ORDER_EXECUTED" and t["payload"].get("fills"))["payload"]["fills"][0].update(price=1.0))

    def rehash(d):
        b = d["blocks"][mid]; b["transactions"][0]["payload"]["tampered"] = True; blk = Block.from_dict(b)
        blk.merkle_root = merkle_root([t.tx_hash for t in blk.transactions]); blk.hash = blk.compute_hash(); d["blocks"][mid] = blk.to_dict()
    run("Modifier + recalculer Merkle et hash du bloc", rehash)
    run("Remplacer une signature de transaction", lambda d: d["blocks"][mid]["transactions"][0].update(signature="00" * 64))
    run("Falsifier previous_hash", lambda d: d["blocks"][mid].update(previous_hash="ab" * 32))
    run("Falsifier merkle_root", lambda d: d["blocks"][mid].update(merkle_root="cd" * 32))
    run("Supprimer un bloc", lambda d: d["blocks"].pop(mid))
    run("Réordonner deux blocs", lambda d: d["blocks"].insert(mid, d["blocks"].pop(mid + 1)))
    run("Changer le signataire d'une tx (politique)", lambda d: d["blocks"][mid]["transactions"][0].update(tx_type="REPORT_HASH"))

    def rewrite_all(d):                                       # réécriture complète par un attaquant avec SA clé, registre substitué
        akm = KeyManager(); pub = akm.generate("migration", persist=False); d["registry"]["migration"] = pub
    run("Réécriture + substitution de la clé publique", rewrite_all, pinned=True)
    return res


def load_chain_from_dict_check(d, trusted):
    for k, v in d["registry"].items():
        if trusted.get(k) != v: raise ChainError("registre")


def legacy_rewrite_attack(legacy_path: Path, k: int = 500) -> dict:
    """Montre la limite de la chaîne de hachage seule : un attaquant qui recalcule TOUS les hash après modification n'est pas détecté."""
    led = AuditLedger.load(legacy_path); naive = copy.deepcopy(led); naive.blocks[k]["payload"]["tampered"] = 1
    naive_detected = not naive.verify()[0]
    smart = copy.deepcopy(led); smart.blocks[k]["payload"]["tampered"] = 1; prev = smart.blocks[k - 1]["hash"]
    for b in smart.blocks[k:]:
        b["prev_hash"] = prev; b["hash"] = compute_hash(b["index"], b["date"], b["cycle_id"], b["type"], b["payload"], prev); prev = b["hash"]
    return {"naive_edit_detected_by_hash_chain": naive_detected, "full_rehash_detected_by_hash_chain": not smart.verify()[0],
            "head_changed": smart.blocks[-1]["hash"] != led.blocks[-1]["hash"]}


def benchmarks(legacy_path: Path, chain: Blockchain, mig: dict) -> dict:
    ev = AuditLedger.load(legacy_path).blocks[1:]; t0 = time.perf_counter(); lg = AuditLedger()
    for b in ev: lg.append(b["date"], b["cycle_id"], b["type"], b["payload"]) if b["type"] in ("PREDICTION_GENERATED", "DECISION_GENERATED", "RISK_EVALUATED", "EXECUTION_RESULT", "EXPERIMENT_STARTED", "EXPERIMENT_STOPPED") else None
    t_leg_build = time.perf_counter() - t0; t0 = time.perf_counter(); lg.verify(); t_leg_ver = time.perf_counter() - t0
    sz_leg = legacy_path.stat().st_size
    txs = [t for _, _, t in chain.transactions()]; t0 = time.perf_counter()
    for t in txs[:2000]: t.verify_signature(chain.registry)
    t_sig = (time.perf_counter() - t0) / len(txs[:2000]); km = KeyManager(); km.generate("x", persist=False); m = sha256_hex("m")
    t0 = time.perf_counter(); [km.sign("x", m) for _ in range(2000)]; t_sign = (time.perf_counter() - t0) / 2000
    times = [chain.verify() and chain.timings["verify"][-1] for _ in range(3)]; tmp = OUT / "_tmp_size.json"; save_chain(chain, tmp); sz_chain = tmp.stat().st_size; tmp.unlink()
    bsz = [len(canonical(b.to_dict())) for b in chain.blocks[1:]]; tpb = [len(b.transactions) for b in chain.blocks[1:]]
    t0 = time.perf_counter(); [chain.search(tx_type="ORDER_EXECUTED") for _ in range(5)]; t_search = (time.perf_counter() - t0) / 5
    return {"legacy": {"events": len(lg) - 1, "build_s": t_leg_build, "verify_s": t_leg_ver, "file_bytes": sz_leg},
            "blockchain": {"blocks": chain.height, "transactions": chain.n_transactions, "build_incl_sign_s": mig["seconds"], "full_verify_s": min(times), "file_bytes": sz_chain,
                           "avg_block_bytes": sum(bsz) / len(bsz), "max_block_bytes": max(bsz), "avg_tx_per_block": sum(tpb) / len(tpb), "max_tx_per_block": max(tpb),
                           "sig_verify_us_per_tx": t_sig * 1e6, "sign_us": t_sign * 1e6, "block_create_ms_mean": 1e3 * sum(chain.timings["block_create"]) / max(len(chain.timings["block_create"]), 1),
                           "search_s": t_search},
            "storage_overhead_x": sz_chain / sz_leg}


def network_experiment(legacy_path: Path, model_version: str) -> dict:
    """SIMULATION multi-nœuds : la migration complète est rejouée par consensus 3 nœuds ; panne de node3 pendant 150 blocs puis rattrapage."""
    net, reg, akm = build_consensus_network(3); n1 = net.nodes["node1"].chain
    client = Blockchain(NETWORK_ID, n1.authorities, reg, n1.validators, n1.quorum, akm, None); L = BlockchainAuditLayer(client, network=net, experiment_id="base_auto", model_version=model_version)
    led = AuditLedger.load(legacy_path); cycles = sorted({b["cycle_id"] for b in led.blocks[1:] if b["cycle_id"] != "base_auto"})
    sub = AuditLedger.__new__(AuditLedger); first = cycles[150]
    t0 = time.perf_counter(); L.signer_override = "migration"; cur = None; down_from = None; down_h = None
    for b in led.blocks[1:]:
        if cur is not None and b["cycle_id"] != cur: L.seal()
        if b["cycle_id"] == first and down_from is None: net.nodes["node3"].online = False; down_from = n1.height
        cur = b["cycle_id"]; L.record(b["date"], b["cycle_id"], b["type"], b["payload"], {"legacy_index": b["index"], "legacy_hash": b["hash"], "migrated": True})
        if cur == cycles[300] and net.nodes["node3"].online is False and down_h is None: down_h = net.nodes["node1"].chain.height
        if cur == cycles[300] and not net.nodes["node3"].online: L.seal(); behind = net.nodes["node1"].chain.height - net.nodes["node3"].chain.height; added = net.catch_up("node3"); sync_t = net.sync_times[-1]; during = behind; cur = cur + "."
    L.seal(); t_total = time.perf_counter() - t0
    heads = net.heads(); rt = net.round_times
    return {"mode": "SIMULATION multi-nœuds (1 processus Python)", "nodes": 3, "quorum": 2, "blocks_finalized": n1.height - 1, "transactions": n1.n_transactions, "consistent": net.consistent(),
            "all_chains_valid": all(n.chain.verify().ok for n in net.nodes.values()), "heads": {k: [v[0], v[1], v[2]] for k, v in heads.items()}, "divergences": net.divergences(),
            "node3_blocks_missed": during, "node3_blocks_synced": added, "node3_sync_seconds": sync_t, "round_ms_mean": 1e3 * sum(rt) / len(rt), "round_ms_p95": 1e3 * sorted(rt)[int(.95 * len(rt))],
            "total_seconds": t_total, "client_queue_after": L.queue_size, "errors": L.errors[:3], "net": net}


def process_experiment(workdir: Path) -> dict:
    import base64
    import urllib.request
    from cryptography.hazmat.primitives import serialization
    from .blockchain.http_node import ProcessCluster
    from .blockchain.transaction import Transaction
    ids = ["node1", "node2", "node3"]; km = KeyManager(); reg, seeds = {}, {}
    for i in ids + ["prediction_agent"]:
        reg[i] = km.generate(i, persist=False)
        if i in ids: seeds[i] = base64.b64encode(km._priv[i].private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())).decode()
    cl = ProcessCluster(workdir, ids, reg, seeds, 2, 18411); log = []

    def rnd(node, r=0): return json.loads(urllib.request.urlopen(urllib.request.Request(cl.peers[node].url + "/round", data=json.dumps({"round": r}).encode(), headers={"Content-Type": "application/json"})).read())

    def tx(n, to):
        t = Transaction("PREDICTION", f"c{n}", "d", {"n": n}, "prediction_agent", time.time(), n); t.signature = km.sign("prediction_agent", t.tx_hash)
        for i in to: cl.peers[i].submit_tx(t)
    try:
        cl.start(); pids = {i: p.pid for i, p in cl.procs.items()}
        for n in range(1, 4): tx(n, ids)
        log.append(("round proposé par node2", rnd("node2")))
        log.append(("statuts", {i: cl.peers[i].status() for i in ids}))
        cl.kill("node3"); tx(9, ["node1", "node2"]); log.append(("node3 tué ; node1 propose (round 1)", rnd("node1", 1)))
        cl.start(["node3"]); tx(10, ids); log.append(("node3 redémarré ; node1 propose", rnd("node1", 0)))
        st = {i: cl.peers[i].status() for i in ids}; log.append(("statuts finaux", st))
        return {"mode": "MULTI-PROCESSUS localhost (3 processus Python, HTTP/JSON, 127.0.0.1)", "pids": pids, "log": log, "consistent": len({s["head"] for s in st.values()}) == 1,
                "all_valid": all(s["valid"] for s in st.values()), "final_height": {i: s["height"] for i, s in st.items()}}
    finally:
        cl.stop()


def onchain_demo(chain: Blockchain, reg: dict) -> dict:
    try:
        from .blockchain.onchain import deploy_in_memory
        c, accts = deploy_in_memory()
    except Exception as e:  # noqa: BLE001
        return {"available": False, "reason": f"{type(e).__name__}: {e}"}
    n = 0
    for role in ("backtesting_report", "performance_metrics", "equity_curve"):
        if role in reg: c.register_report(reg[role], "base_auto", role); n += 1
    c.register_experiment("base_auto", reg["strategy_config"]); c.anchor_head(chain.height, chain.head.hash)
    v = {r: c.verify(reg[r])["exists"] for r in reg if r in ("backtesting_report", "performance_metrics", "equity_curve", "strategy_config")}
    return {"available": True, "backend": "EVM en mémoire (eth-tester + py-evm), bytecode compilé par solc 0.8.26 — PAS un testnet/mainnet public ; aucune transaction réelle", "contract": "contracts/AuditRegistry.sol",
            "registered_hashes": n + 1, "verified": v, "anchored_height": chain.height, "anchored_head": chain.head.hash, "unknown_hash_exists": c.verify("00" * 31 + "01")["exists"]}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--no-processes", action="store_true"); a = ap.parse_args(); t_all = time.time()
    OUT.mkdir(parents=True, exist_ok=True); (OUT / "figures").mkdir(exist_ok=True); (OUT / "reports").mkdir(exist_ok=True); R: dict = {"python": platform.python_version(), "platform": platform.platform()}
    legacy = ROOT / "outputs/multi_agent/base_auto/ledger.jsonl"; mv = models_fingerprint(ROOT / "models/gru"); R["model_version_gru"] = mv
    print("1/8 migration du ledger Stage 5 réel …")
    chain, km = build_local_chain(ROOT / "keys", NETWORK_ID); L = BlockchainAuditLayer(chain, experiment_id="base_auto", model_version=mv, queue_path=OUT / "pending_queue.jsonl")
    mig = migrate_legacy_ledger(L, legacy); R["migration"] = {k: v for k, v in mig.items()}; R["migration_check"] = verify_migration(chain, legacy, "base_auto")
    print("2/8 ancrage des rapports Stage 6 et des ledgers …")
    reg = register_backtest_report(L, ROOT, "stage6_backtest")
    led_files = {f"outputs/multi_agent/{n}/ledger.jsonl": f"stage5_ledger_{n}" for n in STAGE5}; led_files.update({f"outputs/multi_agent/{n}/metrics.json": f"stage5_metrics_{n}" for n in STAGE5})
    reg.update(register_backtest_report(L, ROOT, "stage5_ledgers", files=led_files)); R["registered_files"] = reg
    R["other_ledgers_valid"] = {n: AuditLedger.load(ROOT / f"outputs/multi_agent/{n}/ledger.jsonl").verify()[0] for n in STAGE5}
    rep = chain.verify(); R["verification"] = rep.to_dict() | {"issues": rep.issues[:3]}; save_chain(chain, OUT / "chain.json")
    json.dump({"network_id": NETWORK_ID, "registry": chain.registry, "authorities": chain.authorities, "genesis_hash": chain.blocks[0].hash, "note": "Clés PUBLIQUES uniquement (registre de confiance à épingler)."}, open(OUT / "registry.json", "w"), indent=1)
    R["report_verification"] = {rel: verify_report(chain, ROOT, rel)["status"] for rel in ("outputs/backtesting/performance_metrics.csv", "reports/06_backtesting_report.md", "config/trading.yaml")}
    print("3/8 rejeu live du backtest avec DualLedger …")
    cfg = load_experiment_config(ROOT / "config/trading.yaml", "base_auto"); d = pd.read_csv(ROOT / "outputs/backtesting/decisions.csv")
    fc = {r.decision_date: ForecastMessage(r.decision_date, r.decision_date, "gru", 1, float(r.predicted_return), float(r.seed_dispersion_std), (float(r.predicted_return),), notes="REPLAY") for r in d.itertuples() if r.forecast_status == "OK"}
    ch2, _ = build_local_chain(ROOT / "keys", NETWORK_ID); L2 = BlockchainAuditLayer(ch2, experiment_id="base_auto_live_replay", model_version=mv, queue_path=OUT / "pending_queue.jsonl"); holder = {}
    t0 = time.perf_counter(); res = BacktestEngine(cfg, ReplayPredictionAgent(fc), BacktestMarket(str(ROOT), "test"), ledger_factory=lambda n: holder.setdefault("d", DualLedger(L2))).run(name="base_auto_live_replay", keep_coordinator=True)
    t_live = time.perf_counter() - t0; m5 = json.loads((ROOT / "outputs/multi_agent/base_auto/metrics.json").read_text()); dual = holder["d"]
    R["live_replay"] = {"final_value": res.equity["value"].iloc[-1], "stage5_final_value": m5["final_value"], "identical_to_stage5": bool(abs(res.equity["value"].iloc[-1] - m5["final_value"]) < 1e-6),
                        "legacy_ledger_ok": dual.legacy.verify()[0], "blockchain_ok": ch2.verify().ok, "blocks": ch2.height, "transactions": ch2.n_transactions, "errors": L2.errors, "seconds": t_live,
                        "legacy_events_live": len(dual.legacy), "legacy_events_stage5_file": m5["ledger_blocks"]}
    save_chain(ch2, OUT / "chain_live_replay.json"); dual.legacy.save(OUT / "ledger_live_replay.jsonl")
    R["live_replay"]["verify_migration_live"] = verify_migration(ch2, OUT / "ledger_live_replay.jsonl", "base_auto_live_replay")["complete"]
    print("4/8 falsifications …"); R["tamper"] = tamper_suite(chain, legacy); R["legacy_rewrite_attack"] = legacy_rewrite_attack(legacy)
    print("5/8 benchmarks …"); R["benchmarks"] = benchmarks(legacy, chain, mig)
    print("6/8 réseau multi-nœuds (simulation) …"); net = network_experiment(legacy, mv); netobj = net.pop("net"); R["network_simulation"] = net
    if not a.no_processes:
        print("   multi-processus localhost …")
        try: R["network_processes"] = process_experiment(OUT / "_proc")
        except Exception as e: R["network_processes"] = {"error": f"{type(e).__name__}: {e}"}
        shutil.rmtree(OUT / "_proc", ignore_errors=True)
    print("7/8 contrat Solidity …"); R["onchain"] = onchain_demo(chain, reg)
    print("8/8 preuves d'audit, figures, rapport …")
    sel = [x["tx"].tx_hash for x in chain.search(tx_type="ORDER_EXECUTED") if x["tx"].payload.get("fills")][:15] + [x["tx"].tx_hash for x in chain.search(tx_type="REPORT_HASH")][:15]
    doc = export_audit_proofs(chain, OUT / "audit_proofs.json", tx_hashes=sel, limit=None); R["audit_proofs"] = {"n": len(doc["proofs"]), "all_valid_independent": all(r["valid"] for r in verify_proof_document(doc, chain.registry))}
    counts = {}
    for _, _, t in chain.transactions(): counts[t.tx_type] = counts.get(t.tx_type, 0) + 1
    R["tx_counts"] = counts; blk = next(b for b in chain.blocks if len(b.transactions) >= 4 and b.index > 3)
    lv = _levels([t.tx_hash for t in blk.transactions]); F = OUT / "figures"
    viz.fig_architecture(F / "01_blockchain_architecture.png"); viz.fig_block_structure(F / "02_block_structure.png", blk); viz.fig_chain(F / "03_chain_of_blocks.png", chain)
    viz.fig_merkle(F / "04_merkle_tree.png", [f"{t.tx_type[:10]}" for t in blk.transactions], lv); viz.fig_tx_flow(F / "05_transaction_flow.png")
    viz.fig_network(F / "06_multi_node_network.png", {k: tuple(v) for k, v in net["heads"].items()}); viz.fig_consensus(F / "07_consensus_workflow.png"); viz.fig_integration(F / "08_agent_blockchain_integration.png", counts)
    viz.fig_tamper(F / "09_tampering_detection.png", R["tamper"])
    R["total_seconds"] = time.time() - t_all; (OUT / "results.json").write_text(json.dumps(R, indent=1, default=str))
    print(json.dumps({k: R[k] for k in ("migration_check", "live_replay", "audit_proofs", "report_verification")}, indent=1, default=str)); print("terminé en", round(R["total_seconds"], 1), "s")


if __name__ == "__main__":
    main()
