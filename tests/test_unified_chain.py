"""Couche de lecture unifiée + dashboard (cinq sections). Toutes les falsifications se font sur une COPIE temporaire (3 fichiers) ;
le projet réel n'est jamais modifié (test de non-écriture inclus)."""
import copy, hashlib, json, os, shutil, sys
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dashboard import unified_chain as U   # noqa: E402

FILES = ["outputs/blockchain/chain.json", "outputs/blockchain/live/live_segment.jsonl", "outputs/blockchain/anchors/anchors.log"]
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()  # noqa: E731


def _raw_expect():
    """Valeurs attendues relues DIRECTEMENT dans les fichiers (pas d'état codé en dur : elles évoluent à chaque mise à jour quotidienne)."""
    h = json.loads((ROOT / FILES[0]).read_text(encoding="utf-8"))["blocks"]
    live = [json.loads(x) for x in (ROOT / FILES[1]).read_text(encoding="utf-8").splitlines() if x.strip()]
    lb = [x.get("block", x) for x in live if x.get("record") == "BLOCK"]
    allb = list(h) + lb
    return {"blocks": len(allb), "tx": sum(len(b["transactions"]) for b in allb),
            "decisions": sum(1 for b in allb for t in b["transactions"] if t["tx_type"] == "STRATEGY_DECISION"),
            "live": sum(1 for b in lb if b.get("run_kind") == "LIVE_DAILY" or any(t.get("payload", {}).get("run_kind") == "LIVE_DAILY" for t in b["transactions"]))}


EXP = _raw_expect()
fmt = lambda n: f"{n:,}".replace(",", " ")  # noqa: E731


@pytest.fixture()
def proj(tmp_path):
    for f in FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True); shutil.copy(ROOT / f, tmp_path / f)
    return tmp_path


def verify(p):
    return U.verify_unified(p, U.load_unified(p))


def failing(r):
    return [c for c in r["checks"] if c["status"] == "FAIL"]


# --- 1. lecture unifiée ---------------------------------------------------------------------------------------------------------------
def test_unified_reads_one_logical_chain():
    c = U.load_unified(ROOT); n = len(c["blocks"])
    assert n == EXP["blocks"] and sum(len(b["transactions"]) for b in c["blocks"]) == EXP["tx"]
    assert [b["index"] for b in c["blocks"]] == list(range(n)) and c["registry_split"] == 983
    assert [a["registre"] for a in c["annotations"]].count("v1") == 983 and [a["registre"] for a in c["annotations"]].count("v2") == EXP["blocks"] - 983
    assert c["blocks"][983]["previous_hash"] == c["blocks"][982]["hash"]


def test_unified_preserves_original_hashes_and_order():
    c = U.load_unified(ROOT); raw = json.loads((ROOT / FILES[0]).read_text())["blocks"]
    live = [json.loads(l)["block"] for l in (ROOT / FILES[1]).read_text().splitlines()[1:]]
    assert [b["hash"] for b in c["blocks"]] == [b["hash"] for b in raw + live]


def test_provenance_is_exposed_for_every_block():
    c = U.load_unified(ROOT); prov = Counter(a["provenance"] for a in c["annotations"])
    assert prov["REPLAY_HISTORIQUE"] == 983 and prov["LIVE_DAILY"] >= 4 and sum(prov.values()) == EXP["blocks"] and "INCONNU" not in prov


def test_reading_and_verifying_never_writes_files():
    before = {f: sha(ROOT / f) for f in FILES}; verify(ROOT); U.decisions_df(U.load_unified(ROOT))
    assert before == {f: sha(ROOT / f) for f in FILES}


# --- 2. vérification cryptographique (deux registres) ---------------------------------------------------------------------------------
def test_full_verification_passes_with_both_registries():
    r = verify(ROOT)
    assert r["result"] == "PASS" and r["stats"]["blocks"] == EXP["blocks"] and r["stats"]["transactions"] == EXP["tx"] and r["stats"]["signatures_verified"] >= 6421 and not failing(r)
    ids = {c["id"] for c in r["checks"]}
    assert {"chain", "junction", "keys_distinct", "rotation", "anchor_chain", "anchor_prefix", "sealed", "external"} <= ids


def test_rotation_is_reported_as_not_authenticated_and_external_anchor_as_missing():
    r = verify(ROOT); by = {c["id"]: c for c in r["checks"]}
    assert by["rotation"]["status"] == "SKIP" and "NON" in by["rotation"]["detail"]
    assert by["external"]["status"] == "SKIP"            # sans DTS_EXTERNAL_ANCHOR : limite affichée, pas masquée


def test_external_anchor_pin_is_enforced(proj, tmp_path, monkeypatch):
    pin = ROOT.parent / "ext_pin" / "DTS_external_pin.json"
    pin = pin if pin.exists() else Path(os.environ.get("DTS_TEST_PIN", ""))
    if not pin.is_file(): pytest.skip("épinglage externe de référence absent")
    monkeypatch.setenv("DTS_EXTERNAL_ANCHOR", str(pin))
    assert {c["id"]: c for c in verify(proj)["checks"]}["external"]["status"] == "PASS"
    d = json.loads(pin.read_text()); d["anchor_hash"] = "0" * 64; bad = tmp_path / "bad.json"; bad.write_text(json.dumps(d)); monkeypatch.setenv("DTS_EXTERNAL_ANCHOR", str(bad))
    assert {c["id"]: c for c in verify(proj)["checks"]}["external"]["status"] == "FAIL"


def test_cross_check_with_pipeline_gate_agrees():
    x = U.cross_check(ROOT)
    assert x["ok"] is True and x["n_blocks"] == EXP["blocks"]


# --- 3. détection de modification / suppression / réordonnancement / troncature ----------------------------------------------------------
def _edit_hist(p, fn):
    f = p / FILES[0]; d = json.loads(f.read_text()); fn(d); f.write_text(json.dumps(d))


def _edit_live(p, fn):
    f = p / FILES[1]; L = f.read_text().splitlines(); fn(L); f.write_text("\n".join(L) + "\n")


def test_modified_historical_transaction_detected(proj):
    _edit_hist(proj, lambda d: d["blocks"][500]["transactions"][0]["payload"].__setitem__("x", 1)); r = verify(proj)
    assert r["result"] == "FAIL" and 500 in {i["block"] for i in r["issues"]}


def test_modified_live_transaction_detected(proj):
    def f(L): b = json.loads(L[20]); b["block"]["transactions"][0]["payload"]["x"] = 1; L[20] = json.dumps(b)
    _edit_live(proj, f); r = verify(proj); assert r["result"] == "FAIL" and any(i["code"] in ("BAD_MERKLE_ROOT", "BAD_TX_HASH", "BAD_TX_SIGNATURE") for i in r["issues"])


def test_deleted_blocks_detected(proj):
    _edit_hist(proj, lambda d: d["blocks"].pop(400)); assert verify(proj)["result"] == "FAIL"
    p2 = proj / "b"; [(p2 / f).parent.mkdir(parents=True, exist_ok=True) or shutil.copy(ROOT / f, p2 / f) for f in FILES]
    _edit_live(p2, lambda L: L.pop(30)); assert verify(p2)["result"] == "FAIL"


def test_reordered_blocks_detected(proj):
    _edit_live(proj, lambda L: L.insert(10, L.pop(11))); assert verify(proj)["result"] == "FAIL"


def test_truncation_detected_by_anchors(proj):
    _edit_live(proj, lambda L: L.__delitem__(slice(-5, None))); r = verify(proj)
    assert r["result"] == "FAIL" and any("TRONCATURE" in c["detail"] for c in r["checks"])
    p2 = proj / "h"; [(p2 / f).parent.mkdir(parents=True, exist_ok=True) or shutil.copy(ROOT / f, p2 / f) for f in FILES]
    _edit_hist(p2, lambda d: d.__setitem__("blocks", d["blocks"][:-100])); assert verify(p2)["result"] == "FAIL"


def test_wrong_registry_for_a_segment_is_detected(proj):
    f = proj / FILES[1]; L = f.read_text().splitlines(); h = json.loads(L[0]); h["registry"] = json.loads((ROOT / FILES[0]).read_text())["registry"]; L[0] = json.dumps(h); f.write_text("\n".join(L) + "\n")
    assert verify(proj)["result"] == "FAIL"


# --- 4. décisions des agents ---------------------------------------------------------------------------------------------------------
def test_agent_decisions_are_traceable_including_hold_and_rejections():
    c = U.load_unified(ROOT); d = U.decisions_df(c)
    st_ = d[d["Type"] == "STRATEGY_DECISION"]; rk = d[d["Type"] == "RISK_EVALUATION"]
    assert len(st_) == EXP["decisions"] and {"BUY", "SELL", "HOLD"} <= set(st_["Décision"])
    assert (rk["Décision"].str.startswith("REJECTED")).sum() == 44 and rk[rk["Décision"].str.startswith("REJECTED")]["Détail / justification"].str.contains("PLAFOND").any()
    assert set(d["Agent"]) == {"PredictionAgent", "StrategyAgent", "RiskManagementAgent", "ExecutionAgent"} and d["Hash de transaction"].notna().all()


def test_no_duplicate_agent_events_and_pending_orders_explain_gap():
    c = U.load_unified(ROOT); assert U.duplicate_events(c)["duplicates"] == 0
    d = U.decisions_df(c); live = d[d["Provenance"] != "REPLAY_HISTORIQUE"]
    ns, ne = (live["Type"] == "STRATEGY_DECISION").sum(), (live["Type"] == "ORDER_EXECUTED").sum()
    assert ns - ne == len(U.pending_cycles(c)) + len(U.hold_cycles(c))   # décisions − exécutions = ordres réels en attente + cycles HOLD (aucun ordre)
    assert all(h["action"] == "HOLD" for h in U.hold_cycles(c)) and all(p["action"] != "HOLD" for p in U.pending_cycles(c))


def test_signers_by_segment():
    d = U.decisions_df(U.load_unified(ROOT))
    assert set(d[d["Provenance"] == "REPLAY_HISTORIQUE"]["Signataire"]) == {"migration"}
    assert {"prediction_agent", "strategy_agent", "risk_agent", "execution_agent"} <= set(d[d["Provenance"] != "REPLAY_HISTORIQUE"]["Signataire"])


# --- 5. dashboard : les cinq sections (+ annexes) se rendent sans erreur --------------------------------------------------------------
@pytest.mark.parametrize("section", ["overview", "deep_learning", "agents", "backtest_risk", "blockchain", "market_data", "research_audit"])
def test_dashboard_section_renders(section, monkeypatch):
    from streamlit.testing.v1 import AppTest
    monkeypatch.setenv("DTS_PROJECT_ROOT", str(ROOT))
    at = AppTest.from_file(str(ROOT / "dashboard/app.py"), default_timeout=180)
    if section in ("market_data", "research_audit"): at.session_state["annex"] = section
    else: at.session_state["section"] = section
    at.run()
    assert not at.exception, [e.value for e in at.exception]
    import html, re
    text = html.unescape(re.sub(r"<[^>]+>", " ", " ".join(m.value for m in at.markdown) + " " + " ".join(e.value for e in at.error)))
    text = text.replace("\u202f", " ").replace("\xa0", " ")
    assert "Erreur inattendue" not in text
    if section == "blockchain":
        assert "Une seule blockchain logique" in text and "Rotation de clés au bloc 983" in text and "pas authentifiée par les anciennes clés" in text
        assert fmt(EXP["blocks"]) in text and fmt(EXP["tx"]) in text and "CHAÎNE VALIDE" in text
    if section == "agents":
        assert "Decision Ledger" in text or "Decision ledger" in text.title() or "Ordres réels en attente d'exécution" in text or "Cycles HOLD sans exécution" in text
    if section == "overview":
        assert "Blockchain unifiée" in text and "REPLAY" in text


def test_dashboard_navigation_has_exactly_five_main_sections():
    from dashboard import config as C
    assert [s for s, _ in C.SECTIONS] == ["overview", "deep_learning", "agents", "backtest_risk", "blockchain"]
