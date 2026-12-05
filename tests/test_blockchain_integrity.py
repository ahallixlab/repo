"""Tests d'intégrité (audit 2026-11-27) : points 3 à 9 du cahier des charges + garde-fous du pipeline quotidien.
Toutes les falsifications se font sur une COPIE temporaire du projet ; le projet réel n'est jamais modifié.
Clés privées du segment live : variable DTS_TEST_KEYS (défaut ../keys) — les tests qui signent sont ignorés si absentes."""
import copy, json, os, shutil, stat, sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from src.blockchain import integrity as I                                    # noqa: E402
from src.blockchain.block import Block                                       # noqa: E402
from src.blockchain.blockchain import Blockchain, ChainError                 # noqa: E402
from src.blockchain.hashing import hash_obj, sha256_hex                      # noqa: E402
from src.blockchain.persistence import load_chain, save_chain                # noqa: E402
from src.blockchain.signatures import KeyManager                             # noqa: E402
from src.blockchain.validation import verify_block                           # noqa: E402
from src.daily_pipeline import IntegrityGateError, integrity_gate            # noqa: E402

KEYS = Path(os.environ.get("DTS_TEST_KEYS", ROOT / "keys"))
needs_keys = pytest.mark.skipif(not KEYS.exists(), reason="clés privées du segment live absentes (DTS_TEST_KEYS)")


@pytest.fixture()
def proj(tmp_path):
    dst = tmp_path / "p"; shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns("__pycache__", "keys", ".pytest_cache"))
    for f in dst.rglob("*"):
        if f.is_file(): f.chmod(f.stat().st_mode | stat.S_IWUSR)               # l'attaquant a les droits d'écriture
    return dst


def gate_ok(p, pin=None):
    return I.verify_ledger_strict(p, pin)


def rewrite_json(path, fn):
    d = json.loads(Path(path).read_text()); fn(d); Path(path).write_text(json.dumps(d))


# --------------------------------------------------------------------------- 3, 4 : SHA-256 et previous_hash (recalcul indépendant)
def test_sha256_of_every_block_recomputed_independently():
    d = json.loads((ROOT / I.HIST_REL).read_text()); bad = 0
    for b in d["blocks"]:
        hdr = {k: b[k] for k in ("index", "timestamp", "previous_hash", "merkle_root", "metadata")}; hdr["version"] = 1
        if sha256_hex(json.dumps(hdr, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False)) != b["hash"]: bad += 1
    assert len(d["blocks"]) == 983 and bad == 0


def test_previous_hash_links_historical_and_live():
    blocks, hdr, hist = I.combined_blocks(ROOT)
    assert all(blocks[i].previous_hash == blocks[i - 1].hash for i in range(1, len(blocks)))
    assert blocks[0].previous_hash == "0" * 64 and blocks[983].previous_hash == hist.head.hash


def test_gate_passes_on_untouched_project(proj):
    assert gate_ok(proj).ok


# --------------------------------------------------------------------------- 7 : modification d'une transaction
def test_modified_transaction_detected_historical(proj):
    rewrite_json(proj / I.HIST_REL, lambda d: d["blocks"][500]["transactions"][0]["payload"].__setitem__("x", 1))
    r = gate_ok(proj); assert not r.ok
    assert any("historique" in c["check"] and c["status"] == "FAIL" for c in r.checks)


def test_modified_fill_price_detected(proj):
    def f(d):
        for b in d["blocks"]:
            for t in b["transactions"]:
                if t["tx_type"] == "ORDER_EXECUTED" and t["payload"].get("fills"): t["payload"]["fills"][0]["price"] = 1.0; return
    rewrite_json(proj / I.HIST_REL, f); assert not gate_ok(proj).ok


# --------------------------------------------------------------------------- 8 : suppression / réorganisation / troncature
def test_deleted_block_detected(proj):
    rewrite_json(proj / I.HIST_REL, lambda d: d["blocks"].pop(400)); assert not gate_ok(proj).ok


def test_reordered_blocks_detected(proj):
    rewrite_json(proj / I.HIST_REL, lambda d: d["blocks"].insert(300, d["blocks"].pop(301))); assert not gate_ok(proj).ok


def test_truncated_tail_of_history_detected_by_anchor(proj):
    rewrite_json(proj / I.HIST_REL, lambda d: d.__setitem__("blocks", d["blocks"][:-100])); r = gate_ok(proj); assert not r.ok


def test_truncated_live_segment_detected_by_anchor(proj):
    p = proj / I.LIVE_REL; lines = p.read_text().splitlines(); p.write_text("\n".join(lines[:-5]) + "\n")
    r = gate_ok(proj); assert not r.ok and any("TRONCATURE" in c["detail"] for c in r.checks)


def test_live_blocks_reordered_detected(proj):
    p = proj / I.LIVE_REL; L = p.read_text().splitlines(); L[10], L[11] = L[11], L[10]; p.write_text("\n".join(L) + "\n"); assert not gate_ok(proj).ok


# --------------------------------------------------------------------------- 9 : modification + recalcul des hashes (ancre indépendante)
@needs_keys
def test_insider_rewrite_with_real_keys_and_rebuilt_anchors_needs_external_pin(proj, tmp_path):
    """Pire cas : un acteur qui possède les clés v2 ET peut réécrire anchors.log. Sans ancre EXTERNE, la vérification interne passe (limite assumée)."""
    pin = tmp_path / "pin.json"; real_pin = Path(os.environ.get("DTS_TEST_PIN", ROOT.parent / "ext_pin" / "DTS_external_pin.json"))
    if not real_pin.exists(): pytest.skip("épinglage externe de référence absent")
    shutil.copy(real_pin, pin)
    km = KeyManager(KEYS); hdr, live = I.load_live_segment(proj); reg = hdr["registry"]
    for k in reg: km.load(k)
    k0 = 20; blocks = [Block.from_dict(b.to_dict()) for b in live]
    tx = next(t for t in blocks[k0].transactions if t.tx_type == "ORDER_EXECUTED"); tx.payload["status"] = "FORGED"; tx.signature = km.sign(tx.signer_id, tx.tx_hash)
    prev = blocks[k0 - 1]
    for i in range(k0, len(blocks)):                                    # recalcul complet en cascade + re-signature
        b = blocks[i]; nb = Block.build(b.index, b.timestamp, prev.hash, b.transactions, {k: v for k, v in b.metadata.items() if k not in ("tx_count", "proposer")}, b.proposer)
        nb.signature = km.sign("authority1", nb.hash); blocks[i] = nb; prev = nb
    out = [json.dumps(hdr, sort_keys=True, separators=(",", ":"))] + [json.dumps({"record": "BLOCK", "block": b.to_dict()}, sort_keys=True, separators=(",", ":")) for b in blocks]
    (proj / I.LIVE_REL).write_text("\n".join(out) + "\n")
    allb = I.combined_blocks(proj)[0]; anchors = I.read_anchors(proj / I.ANCHOR_REL); prevh = "0" * 64; new = []
    for a in anchors:                                                    # l'attaquant reconstruit un journal d'ancres cohérent
        pl = copy.deepcopy(a["payload"]); pl["head_hash"] = allb[pl["height"] - 1].hash
        body = {"seq": a["seq"], "utc": a["utc"], "prev_anchor_hash": prevh, "payload": pl}; prevh = hash_obj(body); new.append({**body, "anchor_hash": prevh})
    (proj / I.ANCHOR_REL).write_text("\n".join(json.dumps(x, sort_keys=True, separators=(",", ":")) for x in new) + "\n")
    internal = I.verify_ledger_strict(proj)                              # sans ancre externe
    assert internal.ok, "attendu : non détecté en interne (c'est exactement la limite que l'ancre externe comble)"
    external = I.verify_ledger_strict(proj, pin)
    assert not external.ok and any("EXTERNE" in c["check"] and c["status"] == "FAIL" for c in external.checks)


# --------------------------------------------------------------------------- 5 : API
def test_api_has_no_mutation_method_and_rejects_old_block():
    c = Blockchain.from_dict(json.loads((ROOT / I.HIST_REL).read_text()))
    pub = [m for m in dir(c) if not m.startswith("_") and callable(getattr(c, m))]
    assert not [m for m in pub if any(w in m for w in ("update", "delete", "remove", "modify", "edit", "replace", "rewrite", "pop"))]
    with pytest.raises(Exception): c.append_block(c.blocks[5])


def test_snapshot_is_detached_copy():
    c = Blockchain.from_dict(json.loads((ROOT / I.HIST_REL).read_text())); snap = c.blocks_snapshot()
    snap[10].transactions[0].payload["x"] = 1
    assert c.verify().ok


def test_in_memory_mutation_is_only_detected_by_verify():
    c = Blockchain.from_dict(json.loads((ROOT / I.HIST_REL).read_text())); c.blocks[10].transactions[0].payload["x"] = 1
    assert not c.verify().ok                                             # immutabilité LOGIQUE = détection, pas interdiction (Python)


def test_unauthorized_proposer_is_checked():
    c = Blockchain.from_dict(json.loads((ROOT / I.HIST_REL).read_text()))
    r = verify_block(c.blocks[5], c.blocks[4], c.registry, [], 0, ["someone_else"], policy=c.policy)
    assert not r.ok and "UNAUTHORIZED_PROPOSER" in r.codes()


# --------------------------------------------------------------------------- 6 : persistance / chargement
def test_load_chain_verifies_by_default(proj):
    rewrite_json(proj / I.HIST_REL, lambda d: d["blocks"][100]["transactions"][0]["payload"].__setitem__("x", 1))
    with pytest.raises(ChainError): load_chain(proj / I.HIST_REL)
    assert load_chain(proj / I.HIST_REL, verify=False) is not None       # réservé aux outils d'analyse


def test_save_load_roundtrip(tmp_path):
    c = load_chain(ROOT / I.HIST_REL); save_chain(c, tmp_path / "c.json"); c2 = load_chain(tmp_path / "c.json")
    assert c2.head.hash == c.head.hash and len(c2.blocks) == 983 and c2.verify().ok


def test_key_generation_forbidden_when_chain_exists(tmp_path, monkeypatch):
    with pytest.raises(KeyError): KeyManager(tmp_path).load_or_generate("prediction_agent", allow_generate=False)
    monkeypatch.setenv("DTS_FORBID_KEY_GENERATION", "1")
    with pytest.raises(KeyError): KeyManager(tmp_path).load_or_generate("prediction_agent")


@needs_keys
def test_live_append_refuses_stale_head(proj):
    km = KeyManager(KEYS)
    for k in I.load_live_segment(proj)[0]["registry"]: km.load(k)
    w1, w2 = I.LiveWriter(proj, km), I.LiveWriter(proj, km)
    w1.add("DAILY_RUN", "T1", "report", {"a": 1}, "coordinator"); w1.seal({"run_kind": "LIVE_DAILY"})
    w2.add("DAILY_RUN", "T2", "report", {"a": 2}, "coordinator")
    with pytest.raises(ChainError): w2.seal({"run_kind": "LIVE_DAILY"})


@needs_keys
def test_writer_refuses_wrong_keys(proj, tmp_path):
    other = KeyManager(tmp_path / "k")
    for k in json.loads((proj / I.LIVE_REL).read_text().splitlines()[0])["registry"]: other.generate(k, persist=True)
    with pytest.raises(ChainError): I.LiveWriter(proj, other)


# --------------------------------------------------------------------------- C3 : contrôles inter-blocs
def test_cross_block_duplicate_nonce_backdating_flagged():
    blocks = list(Blockchain.from_dict(json.loads((ROOT / I.HIST_REL).read_text())).blocks)[:50]
    b = Block.from_dict(blocks[-1].to_dict()); t = copy.deepcopy(blocks[10].transactions[0]); b.transactions = [t]
    ex = I.strict_extra_issues(blocks[:-1] + [b]); assert ex["duplicate_tx"] and ex["nonce"]
    t2 = copy.deepcopy(blocks[-2].transactions[0]); t2.event_date = "2000-01-01"; t2.nonce = 10 ** 9; b2 = Block.from_dict(blocks[-1].to_dict()); b2.transactions = [t2]
    assert I.strict_extra_issues(blocks[:-1] + [b2])["event_date"]


# --------------------------------------------------------------------------- pipeline : porte, modèle gelé, données
def test_gate_blocks_pipeline_when_sealed_model_is_modified(proj):
    ck = next((proj / "models/stage4/gru").rglob("*.pt")); ck.write_bytes(ck.read_bytes() + b"0")
    with pytest.raises(IntegrityGateError): integrity_gate(proj, verbose=False)


def test_gate_blocks_pipeline_when_backtest_result_modified(proj):
    p = proj / "outputs/backtesting/trades.csv"; p.write_text(p.read_text().replace("213", "214", 1))
    with pytest.raises(IntegrityGateError): integrity_gate(proj, verbose=False)


def test_gate_blocks_when_events_payload_modified(proj):
    p = proj / "outputs/daily_live/events.jsonl"; L = p.read_text().splitlines(); e = json.loads(L[5]); e["payload"]["x"] = 1; L[5] = json.dumps(e); p.write_text("\n".join(L) + "\n")
    with pytest.raises(IntegrityGateError): integrity_gate(proj, verbose=False)


def test_live_data_refuses_to_rewrite_known_history(proj, tmp_path):
    import pandas as pd
    from src.live_data import LiveDataError, parse_price_csv, update_extension
    src = ROOT.parent.parent / "CSCO_historical1.csv"
    csv = Path(os.environ.get("DTS_TEST_CSV", "/mnt/user-data/uploads/CSCO_historical1.csv"))
    if not csv.exists(): pytest.skip("CSV d'origine absent")
    df = parse_price_csv(csv); df.loc[df["Date"] == "2024-04-04", "Close"] *= 1.5; df.to_csv(tmp_path / "bad.csv", index=False)
    with pytest.raises(LiveDataError): update_extension(proj, tmp_path / "bad.csv")


def test_features_causal_no_lookahead_and_match_history():
    import numpy as np, pandas as pd
    from src.daily_pipeline import FeatureBuilder
    from src.live_data import load_prices
    P = load_prices(ROOT); fb = FeatureBuilder(ROOT); t = "2026-06-15"
    a = fb.window(P, t, 30)
    Q = P.copy(); m = Q["Date"] > pd.Timestamp(t); Q.loc[m, ["Open", "High", "Low", "Close"]] *= 7.0; Q.loc[m, "Volume"] *= 3     # futur saboté
    assert np.array_equal(a, fb.window(Q, t, 30))                            # aucune dépendance au futur
    ref = pd.read_csv(ROOT / "data/processed/features_scaled_all.csv", parse_dates=["decision_date"]).set_index(fb_date := "decision_date")
    d = ref.index[-5]; w = fb.window(P, d.strftime("%Y-%m-%d"), 30)
    assert np.allclose(w[-1], ref.loc[d, fb.scols].to_numpy(float), atol=1e-5)  # même pipeline que l'historique figé


def test_frozen_model_reproduces_historical_forecasts():
    import pandas as pd
    from src.daily_pipeline import FeatureBuilder, FrozenPredictor
    from src.live_data import load_prices
    P = load_prices(ROOT); fb, pr = FeatureBuilder(ROOT), FrozenPredictor(ROOT)
    d = pd.read_csv(ROOT / "outputs/backtesting/decisions.csv").iloc[::150]
    for dt, r in zip(d.decision_date, d.predicted_return):
        assert abs(pr.forecast(dt, dt, fb.window(P, dt, pr.lookback)).predicted_return - r) < 1e-7


@needs_keys
def test_second_run_without_new_data_is_idempotent(proj):
    from src.daily_pipeline import run_daily
    r = run_daily(proj, KEYS, verbose=False); assert r["post_verify_ok"] and r["n_replay"] == 0 and r["n_live"] == 0
