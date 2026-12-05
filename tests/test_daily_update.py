"""Mise à jour quotidienne : scripts/run_daily_update.py. Tout se passe sur des COPIES temporaires d'un bac à sable à clés de TEST
(voir daily_update_sandbox.py) ; le projet réel et ses fichiers de chaîne ne sont jamais écrits (test final de non-écriture).
Les barres de marché « nouvelles » sont SYNTHÉTIQUES (test uniquement)."""
import hashlib, importlib.util, json, shutil, stat, sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pytest

import hashlib as _hl
_PROTECTED = ["outputs/blockchain/chain.json", "outputs/blockchain/live/live_segment.jsonl", "outputs/blockchain/anchors/anchors.log", "outputs/daily_live/events.jsonl", "data/live/CSCO_live_extension.csv"]
_sha = lambda p: _hl.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None  # noqa: E731
_PROTECTED_AT_IMPORT = {f: _sha(Path(__file__).resolve().parents[1] / f) for f in _PROTECTED}   # empreintes AVANT toute exécution de la suite
ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests"), str(ROOT / "scripts")]
import daily_update_sandbox as SB                                              # noqa: E402
import run_daily_update as RDU                                                 # noqa: E402
from dashboard import unified_chain as U                                       # noqa: E402
from src.blockchain import integrity as I                                      # noqa: E402

SUN = datetime(2026, 11, 29, 18, 0, tzinfo=timezone.utc)      # dimanche : dernière séance close = vendredi 2026-11-27
MON = datetime(2026, 11, 30, 22, 0, tzinfo=timezone.utc)      # lundi 22:00 UTC : séance du 11-30 close
MON_EARLY = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)  # lundi avant l'ouverture : la barre du 11-30 n'existe pas encore
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest() if Path(p).exists() else None      # noqa: E731
CHAIN_FILES = ["outputs/blockchain/chain.json", I.LIVE_REL, I.ANCHOR_REL]


@pytest.fixture(scope="session")
def base(tmp_path_factory):
    d = tmp_path_factory.mktemp("sandbox"); keys = d / "keys"
    return SB.build_sandbox(d / "proj", keys), keys


@pytest.fixture()
def env(base, tmp_path):
    src, keys = base; dst = tmp_path / "p"; shutil.copytree(src, dst)
    for f in dst.rglob("*"):
        if f.is_file(): f.chmod(f.stat().st_mode | stat.S_IWUSR)
    return dst, keys, tmp_path


def run(proj, keys, args, now=SUN, capsys=None):
    rc = RDU.main([*args, "--keys-dir", str(keys), "--json"], root=proj, now=now)
    out = capsys.readouterr().out if capsys else ""
    return rc, json.loads(out) if out.strip().startswith("{") else None


def state(proj):
    return {r: sha(proj / r) for r in RDU.TRACKED + ["outputs/blockchain/chain.json"]}


def facts(proj):
    c = U.load_unified(proj); return U.overview(c), c


def inc(proj, tmp, dates, name="inc.csv", **kw):
    return str(SB.incremental_csv(proj, dates, tmp / name, **kw))


# ------------------------------------------------------------------------------------------------ 1. première mise à jour
def test_first_daily_update_appends_blocks_and_preserves_history(env, capsys):
    proj, keys, tmp = env; ov0, c0 = facts(proj); s0 = state(proj); hashes0 = [b["hash"] for b in c0["blocks"]]; anchors0 = len(I.read_anchors(proj / I.ANCHOR_REL))
    rc, R = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)
    assert rc == 0 and R["status"] == "UPDATED"
    ov1, c1 = facts(proj)
    assert ov1["blocks"] == ov0["blocks"] + 3 and R["before"]["blocks"] == ov0["blocks"] and R["after"]["blocks"] == ov1["blocks"]   # 2 expériences + bloc DAILY_RUN
    assert [b["hash"] for b in c1["blocks"]][:ov0["blocks"]] == hashes0                                  # historique intact, ordre intact
    assert c1["blocks"][ov0["blocks"]]["previous_hash"] == ov0["head_hash"]                              # chaînage sur la VRAIE tête précédente
    assert [b["index"] for b in c1["blocks"]] == list(range(ov1["blocks"])) and c1["registry_split"] == 983
    assert ov1["last_event_date"] == "2026-11-27" and ov1["head_index"] == ov0["head_index"] + 3
    assert sha(proj / "outputs/blockchain/chain.json") == s0["outputs/blockchain/chain.json"]            # chain.json jamais touché
    assert len(I.read_anchors(proj / I.ANCHOR_REL)) == anchors0 + 1
    assert "2026-11-27" in (proj / "data/live/CSCO_live_extension.csv").read_text()
    assert U.verify_unified(proj, c1)["result"] == "PASS" and I.verify_ledger_strict(proj).ok
    assert all(c["status"] == "PASS" for c in R["verification_after"]["checks"]) and not (proj / RDU.JOURNAL_REL).exists()
    assert {x["experiment"] for x in R["decisions"]} == {"live_continuation", "live_fresh_100k"}


def test_prefix_of_live_segment_file_is_byte_identical(env, capsys):
    proj, keys, tmp = env; before = (proj / I.LIVE_REL).read_bytes()
    run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)
    after = (proj / I.LIVE_REL).read_bytes(); assert after.startswith(before) and len(after) > len(before)


# ------------------------------------------------------------------------------------------------ 2. même date deux fois
def test_second_run_same_date_creates_no_blocks(env, capsys):
    proj, keys, tmp = env; csv = inc(proj, tmp, ["2026-11-27"])
    assert run(proj, keys, ["--csv", csv], capsys=capsys)[0] == 0
    s1 = state(proj); ov1, _ = facts(proj)
    rc, R = run(proj, keys, ["--csv", csv], capsys=capsys)                       # même fichier, même date
    assert rc == 0 and R["status"] == "NO_NEW_DATA" and state(proj) == s1
    pd.read_csv(proj / "data/live/CSCO_live_extension.csv").tail(2).to_csv(tmp / "again.csv", index=False)  # re-téléchargement : mêmes barres déjà enregistrées
    rc, R = run(proj, keys, ["--csv", str(tmp / "again.csv")], capsys=capsys)
    assert R["status"] == "NO_NEW_DATA" and state(proj) == s1
    ov2, c2 = facts(proj); assert ov2["blocks"] == ov1["blocks"] and U.duplicate_events(c2)["duplicates"] == 0


# ------------------------------------------------------------------------------------------------ 3. aucune nouvelle donnée / week-end / férié
def test_no_new_data_creates_nothing(env, capsys):
    proj, keys, tmp = env; s0 = state(proj)
    rc, R = run(proj, keys, [], capsys=capsys)                                    # aucune source, rien de nouveau dans les fichiers
    assert rc == 0 and R["status"] == "NO_NEW_DATA" and state(proj) == s0
    old = pd.read_csv(proj / "data/live/CSCO_live_extension.csv").tail(3); old.to_csv(tmp / "old.csv", index=False)
    rc, R = run(proj, keys, ["--csv", str(tmp / "old.csv")], capsys=capsys)       # CSV ne contenant que des dates déjà connues
    assert R["status"] == "NO_NEW_DATA" and state(proj) == s0


def test_weekend_skips_without_fetching(env, capsys, monkeypatch):
    proj, keys, tmp = env; run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys); s1 = state(proj)
    monkeypatch.setattr(RDU, "FETCHER", lambda *a, **k: pytest.fail("aucun accès réseau attendu un week-end"))
    rc, R = run(proj, keys, ["--fetch"], now=SUN, capsys=capsys)                  # dimanche, dernière séance (vendredi) déjà traitée
    assert rc == 0 and R["status"] == "NO_SESSION_EXPECTED" and state(proj) == s1


def test_last_closed_session_logic():
    f = lambda y, m, d, h: RDU.last_closed_session(datetime(y, m, d, h, 0, tzinfo=timezone.utc)).isoformat()   # noqa: E731
    assert f(2026, 11, 28, 15) == "2026-11-27" and f(2026, 11, 29, 18) == "2026-11-27"      # samedi, dimanche
    assert f(2026, 11, 30, 12) == "2026-11-27"                                                # lundi avant la clôture (16:15 ET = 21:15 UTC)
    assert f(2026, 11, 30, 22) == "2026-11-30" and f(2026, 12, 1, 3) == "2026-11-30"


def test_fetch_path_with_stub_provider(env, capsys, monkeypatch):
    proj, keys, tmp = env
    monkeypatch.setattr(RDU, "FETCHER", lambda t, start, out: SB.incremental_csv(proj, ["2026-11-27"], out))
    rc, R = run(proj, keys, ["--fetch"], capsys=capsys)
    assert rc == 0 and R["status"] == "UPDATED" and R["data"]["source"] == "fetch" and R["data"]["new_sessions"] == ["2026-11-27"]


# ------------------------------------------------------------------------------------------------ 4. données invalides / incomplètes
def _bad(proj, tmp, how):
    good = pd.read_csv(inc(proj, tmp, ["2026-11-27"]))
    if how == "missing_column": good = good.drop(columns=["Volume"])
    if how == "nan_value": good.loc[1, "Close"] = float("nan")
    if how == "high_below_low": good.loc[1, "High"] = good.loc[1, "Low"] - 1
    if how == "negative_price": good.loc[1, "Open"] = -5
    if how == "zero_volume": good.loc[1, "Volume"] = 0
    if how == "duplicate_date": good = pd.concat([good, good.tail(1)])
    if how == "contradicts_history": good.loc[0, "Close"] = good.loc[0, "Close"] * 1.2; good.loc[0, "High"] *= 1.3
    if how == "no_anchor_row": good = good.iloc[1:]
    if how == "future_bar": good = pd.concat([good, pd.DataFrame([{**good.iloc[1].to_dict(), "Date": "2026-11-30"}])])
    out = tmp / f"bad_{how}.csv"; good.to_csv(out, index=False); return str(out)


@pytest.mark.parametrize("how", ["missing_column", "nan_value", "high_below_low", "negative_price", "zero_volume", "duplicate_date", "contradicts_history", "no_anchor_row", "future_bar"])
def test_invalid_or_incomplete_data_is_refused_and_writes_nothing(env, capsys, how):
    proj, keys, tmp = env; s0 = state(proj)
    rc, R = run(proj, keys, ["--csv", _bad(proj, tmp, how)], capsys=capsys)
    assert rc == 3 and R["status"] == "DATA_INVALID", R.get("message")
    assert state(proj) == s0 and not (proj / RDU.JOURNAL_REL).exists()


def test_empty_file_is_refused(env, capsys):
    proj, keys, tmp = env; (tmp / "empty.csv").write_text(""); s0 = state(proj)
    rc, R = run(proj, keys, ["--csv", str(tmp / "empty.csv")], capsys=capsys); assert rc == 3 and state(proj) == s0


def test_partial_bar_before_close_is_refused(env, capsys):
    proj, keys, tmp = env; s0 = state(proj)                                      # lundi 12:00 UTC : la séance du 11-30 n'est pas ouverte
    rc, R = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27", "2026-11-30"])], now=MON_EARLY, capsys=capsys)
    assert rc == 3 and "séance future ou incomplète" in R["message"] and state(proj) == s0


# ------------------------------------------------------------------------------------------------ 5. intégrité après ajout / refus si altération
def test_integrity_after_two_consecutive_updates(env, capsys):
    proj, keys, tmp = env; ov0, _ = facts(proj)
    assert run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)[0] == 0
    assert run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-30"], name="m.csv")], now=MON, capsys=capsys)[1]["status"] == "UPDATED"
    ov, c = facts(proj); r = U.verify_unified(proj, c)
    assert ov["blocks"] == ov0["blocks"] + 6 and ov["last_event_date"] == "2026-11-30" and r["result"] == "PASS" and I.verify_ledger_strict(proj).ok
    assert U.duplicate_events(c)["duplicates"] == 0
    rep = I.verify_ledger_strict(proj); assert not [c_ for c_ in rep.checks if c_["status"] == "FAIL"]


@pytest.mark.parametrize("target", ["hist", "live"])
def test_tampered_chain_stops_update_and_writes_nothing(env, capsys, target):
    proj, keys, tmp = env
    if target == "hist":
        p = proj / "outputs/blockchain/chain.json"; d = json.loads(p.read_text()); d["blocks"][500]["transactions"][0]["payload"]["x"] = 1; p.write_text(json.dumps(d))
    else:
        p = proj / I.LIVE_REL; lines = p.read_text().splitlines(); r = json.loads(lines[5]); r["block"]["transactions"][0]["payload"]["x"] = 1; lines[5] = json.dumps(r); p.write_text("\n".join(lines) + "\n")
    s0 = state(proj)
    rc, R = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)
    assert rc == 2 and R["status"] == "INTEGRITY_FAIL" and state(proj) == s0


# ------------------------------------------------------------------------------------------------ 6. visibilité dans le dashboard
def test_dashboard_reads_new_blocks(env, capsys, monkeypatch):
    from streamlit.testing.v1 import AppTest
    import html, re
    proj, keys, tmp = env
    def page(section):
        monkeypatch.setenv("DTS_PROJECT_ROOT", str(proj))
        at = AppTest.from_file(str(ROOT / "dashboard/app.py"), default_timeout=180); at.session_state["section"] = section; at.run()
        assert not at.exception, [e.value for e in at.exception]
        t = html.unescape(re.sub(r"<[^>]+>", " ", " ".join(m.value for m in at.markdown))); return t.replace(" ", " ").replace("\xa0", " ")
    ov0, _ = facts(proj); t0 = page("overview")
    assert f"#{ov0['head_index']}" in t0 and ov0["head_timestamp_utc"] in t0 and f"{ov0['blocks']:,}".replace(",", " ") in t0
    rc, R = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys); assert rc == 0
    ov1, _ = facts(proj); t1 = page("overview")                                  # nouvelle session Streamlit : relit les fichiers
    assert f"#{ov1['head_index']}" in t1 and ov1["head_timestamp_utc"] in t1 and "2026-11-27" in t1 and "CHAÎNE VALIDE" in t1
    assert f"{ov1['blocks']:,}".replace(",", " ") in t1 and f"{ov1['transactions']:,}".replace(",", " ") in t1 and "LIVE_DAILY : 7" in t1
    ta = page("agents"); assert "2026-11-27" in ta
    tb = page("blockchain"); assert f"{ov1['blocks']:,}".replace(",", " ") in tb and "CHAÎNE VALIDE" in tb


# ------------------------------------------------------------------------------------------------ 7. échecs sans corruption
def test_missing_private_keys_stop_before_any_write(env, capsys):
    proj, keys, tmp = env; s0 = state(proj)
    rc, R = run(proj, tmp / "no_keys_here", ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)
    assert rc == 4 and R["status"] == "KEYS_MISSING" and state(proj) == s0 and not (tmp / "no_keys_here").exists()


def test_crash_in_the_middle_rolls_back_exactly(env, capsys, monkeypatch):
    proj, keys, tmp = env; s0 = state(proj); real = RDU.run_daily
    def crash(root, *a, **k):
        w = real.__globals__["I"].LiveWriter; orig = w.seal; n = {"i": 0}
        def seal(self, meta):
            b = orig(self, meta); n["i"] += 1
            if n["i"] == 2: raise RuntimeError("panne simulée après l'écriture de 2 blocs")
            return b
        monkeypatch.setattr(w, "seal", seal); return real(root, *a, **k)
    monkeypatch.setattr(RDU, "run_daily", crash)
    rc, R = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)
    assert rc == 5 and R["status"] == "ERROR" and R["rollback"]["_restored_exactly"] is True
    assert state(proj) == s0 and not (proj / RDU.JOURNAL_REL).exists() and list((proj / RDU.REJECTED_DIR).rglob("*.tail"))   # queue archivée
    assert I.verify_ledger_strict(proj).ok                                         # la chaîne est exactement celle d'avant : valide
    monkeypatch.setattr(RDU, "run_daily", real)
    assert run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)[1]["status"] == "UPDATED"          # reprise normale ensuite


def test_post_verification_failure_rolls_back(env, capsys, monkeypatch):
    proj, keys, tmp = env; s0 = state(proj); real = RDU.verify_after
    def bad(*a, **k): v = real(*a, **k); v["ok"] = False; v["checks"][0]["status"] = "FAIL"; return v
    monkeypatch.setattr(RDU, "verify_after", bad)
    rc, R = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"])], capsys=capsys)
    assert rc == 2 and R["status"] == "INTEGRITY_FAIL" and R["rollback"]["_restored_exactly"] is True and state(proj) == s0


def test_hard_kill_is_recovered_at_next_start(env, capsys):
    proj, keys, tmp = env; s0 = state(proj); snap = RDU.snapshot(proj)
    RDU.atomic_write(proj / RDU.JOURNAL_REL, json.dumps({"started_utc": "KILLED", "snapshot": snap}))             # journal écrit, puis coupure en plein ajout :
    with open(proj / I.LIVE_REL, "ab") as f: f.write(b'{"record":"BLOCK","block":{"index":1071,"hash":"PARTIEL')   # ligne tronquée
    with open(proj / RDU.EVENTS_REL, "ab") as f: f.write(b'{"experiment":"live_continuation"}\n')
    rc, R = run(proj, keys, [], capsys=capsys)
    assert rc == 0 and R["recovery"]["result"]["_restored_exactly"] is True and state(proj) == s0 and not (proj / RDU.JOURNAL_REL).exists()


def test_dry_run_writes_nothing(env, capsys):
    proj, keys, tmp = env; s0 = state(proj); listing = sorted(str(p) for p in proj.rglob("*") if "__pycache__" not in str(p))
    rc, R = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"]), "--dry-run"], capsys=capsys)
    assert rc == 0 and R["status"] == "DRY_RUN" and R["plan"]["has_work"] and state(proj) == s0
    assert sorted(str(p) for p in proj.rglob("*") if "__pycache__" not in str(p)) == listing


# ------------------------------------------------------------------------------------------------ 8. VRAI ordre puis règlement à l'Open suivant
def test_real_order_is_pending_then_settled_next_session(env, capsys):
    proj, keys, tmp = env
    rc, R1 = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-27"], shock_first=-0.12)], capsys=capsys)
    assert R1["status"] == "UPDATED" and R1["pending_orders"], "un signal BUY doit produire un ordre en attente"
    assert any(x["strategy"] == "BUY" for x in R1["decisions"])
    cyc = R1["pending_orders"][0]["cycle"]; ov1, _ = facts(proj)
    rc, R2 = run(proj, keys, ["--csv", inc(proj, tmp, ["2026-11-30"], name="m.csv")], now=MON, capsys=capsys)
    assert R2["status"] == "UPDATED" and not R2["pending_orders"] or all(p["cycle"] != cyc for p in R2["pending_orders"])
    ov2, c2 = facts(proj); ex = [t for b in c2["blocks"][ov1["blocks"]:] for t in b["transactions"] if t["tx_type"] == "ORDER_EXECUTED" and str(t["cycle_id"]) == cyc]
    assert ex and all(t["event_date"] == "2026-11-30" for t in ex)                  # l'ordre du 27 est exécuté à l'Open du 30, enregistré une seule fois par expérience
    assert U.duplicate_events(c2)["duplicates"] == 0 and U.verify_unified(proj, c2)["result"] == "PASS" and I.verify_ledger_strict(proj).ok


# ------------------------------------------------------------------------------------------------ 9. données : écriture atomique et mode incrémental
def test_incremental_requires_anchor_row_and_extension_write_is_atomic(env):
    from src import live_data as LD
    proj, keys, tmp = env; good = pd.read_csv(inc(proj, tmp, ["2026-11-27"]))
    good.iloc[1:].to_csv(tmp / "noanchor.csv", index=False)
    with pytest.raises(LD.LiveDataError, match="ancrage"): LD.update_extension(proj, tmp / "noanchor.csv", require_full_history=False)
    with pytest.raises(LD.LiveDataError, match="couvre pas tout"): LD.update_extension(proj, tmp / "inc.csv", require_full_history=True)
    r = LD.update_extension(proj, tmp / "inc.csv", require_full_history=False); assert r["added"] == 1 and not list(proj.glob("data/live/*.tmp"))


# ------------------------------------------------------------------------------------------------ 10. le projet réel n'a pas été écrit
def test_real_project_chain_files_untouched_by_this_suite():
    c = U.load_unified(ROOT); assert len(c["blocks"]) >= 1072                     # état livré ou plus récent (mises à jour réelles)
    assert not (ROOT / RDU.JOURNAL_REL).exists()                                  # aucun journal de transaction laissé par une exécution interrompue
    now = {f: _sha(ROOT / f) for f in _PROTECTED}; assert now == _PROTECTED_AT_IMPORT, "un test a modifié un fichier protégé du projet réel"
