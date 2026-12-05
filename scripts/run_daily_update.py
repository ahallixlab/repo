#!/usr/bin/env python
"""Mise à jour quotidienne DeepTradeSim — UNE commande :   python scripts/run_daily_update.py [--csv FICHIER | --fetch] [options]

Enchaînement : données CSCO -> Prediction -> Strategy -> Risk -> Execution -> ajout de blocs à la blockchain -> vérification -> rapport.
Le dashboard n'a rien à recevoir : il relit les fichiers persistés (chain.json + live_segment.jsonl + anchors.log) à chaque affichage.

Ce script ORCHESTRE l'existant, il ne le remplace pas : pipeline = src/daily_pipeline.py (porte d'intégrité, agents, LiveWriter append-only, ancre),
lecture/contrôle unifiés = dashboard/unified_chain.py. Il ajoute : détection « aucune nouvelle séance » (alors AUCUN bloc), validation des données
entrantes (y compris barre future/incomplète), journal de reprise + retour arrière si un contrôle échoue, rapport avant/après.

Codes de sortie (pour le Planificateur de tâches) : 0 = OK (UPDATED, NO_NEW_DATA, NO_SESSION_EXPECTED, DRY_RUN) ; 2 = intégrité FAIL ;
3 = données invalides ; 4 = clés privées v2 absentes/incompatibles ; 5 = autre erreur (retour arrière effectué).
Ce que le script ne prétend pas : détecter n'est pas empêcher. Les fichiers restent modifiables ; sans ancre externe épinglée (DTS_EXTERNAL_ANCHOR)
un détenteur des clés qui réécrit aussi anchors.log n'est pas détecté (le rapport l'affiche)."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import traceback
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pandas as pd                                                          # noqa: E402

from dashboard import unified_chain as U                                     # noqa: E402
from src import live_data as LD                                              # noqa: E402
from src.blockchain import integrity as I                                    # noqa: E402
from src.blockchain.signatures import KeyManager                             # noqa: E402
from src.daily_pipeline import EVENTS_REL, EXPERIMENTS, START_AFTER, IntegrityGateError, chain_state, integrity_gate, run_daily  # noqa: E402

TICKER = "CSCO"
LOCK_REL = "outputs/daily_live/.update.lock"
JOURNAL_REL = "outputs/daily_live/.update_journal.json"
LOG_REL = "outputs/daily_live/update_log.jsonl"
REPORT_REL = "outputs/daily_live/last_update_report.json"
REJECTED_DIR = "outputs/daily_live/rejected_runs"
TRACKED = [I.LIVE_REL, EVENTS_REL, I.ANCHOR_REL, LD.EXT_REL]                 # les SEULS fichiers qu'une exécution peut faire croître (append-only)
EXIT = {"UPDATED": 0, "NO_NEW_DATA": 0, "NO_SESSION_EXPECTED": 0, "DRY_RUN": 0, "INTEGRITY_FAIL": 2, "DATA_INVALID": 3, "KEYS_MISSING": 4, "ERROR": 5}
CLOSE_MARGIN = dtime(16, 15)                                                 # clôture NYSE 16:00 ET (+15 min de marge de publication des données)


class Stop(Exception):
    def __init__(self, status: str, msg: str, extra: dict | None = None):
        super().__init__(msg); self.status, self.msg, self.extra = status, msg, extra or {}


# ----------------------------------------------------------------------------------------------------------------- utilitaires
def sha_file(p: Path) -> str | None:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True); tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "wb") as f: f.write(text.encode("utf-8")); f.flush(); os.fsync(f.fileno())
    os.replace(tmp, path)


def last_closed_session(now_utc: datetime) -> date:
    """Dernière séance NYSE dont la clôture est passée (lundi-vendredi ; les jours fériés sont résolus par les données : pas de barre = pas de séance)."""
    try:
        from zoneinfo import ZoneInfo
        et = now_utc.astimezone(ZoneInfo("America/New_York"))
    except Exception:                                                        # tzdata absent : EST fixe (plus tardif que EDT => conservateur)
        et = now_utc.astimezone(timezone(timedelta(hours=-5)))
    d = et.date()
    if et.weekday() >= 5 or et.time() < CLOSE_MARGIN: d -= timedelta(days=1)
    while d.weekday() >= 5: d -= timedelta(days=1)
    return d


def fetch_yahoo(ticker: str, start: date, out_csv: Path) -> Path:
    """Récupère les barres journalières (non ajustées) depuis Yahoo via `yfinance` (optionnel : pip install yfinance) et les écrit au format du projet."""
    try: import yfinance as yf
    except ImportError as e: raise LD.LiveDataError("yfinance n'est pas installé : `pip install yfinance`, ou fournir un fichier avec --csv.") from e
    df = yf.download(ticker, start=str(start), auto_adjust=False, progress=False, multi_level_index=False)
    if df is None or df.empty: raise LD.LiveDataError(f"Aucune donnée reçue pour {ticker} depuis {start}.")
    df = df.reset_index().rename(columns={df.index.name or "Date": "Date"})
    df["Date"] = pd.to_datetime(df["Date"]).dt.strftime("%Y-%m-%d")
    out_csv.parent.mkdir(parents=True, exist_ok=True); df[LD.COLS].to_csv(out_csv, index=False); return out_csv


FETCHER = fetch_yahoo                                                        # remplaçable (tests)


def snapshot(root: Path) -> dict:
    return {rel: {"exists": (root / rel).is_file(), "size": (root / rel).stat().st_size if (root / rel).is_file() else 0, "sha256": sha_file(root / rel)} for rel in TRACKED}


def rollback(root: Path, snap: dict, tag: str) -> dict:
    """Ramène chaque fichier suivi EXACTEMENT à son état d'avant l'exécution (ces fichiers sont append-only : on retire seulement la queue écrite par
    l'exécution qui a échoué, après l'avoir archivée pour analyse). Vérifie que le préfixe d'origine est intact avant de tronquer."""
    res = {}
    for rel, s in snap.items():
        p = root / rel
        if not s["exists"]:
            if p.exists(): p.unlink(); res[rel] = "supprimé (n'existait pas avant)"
            continue
        data = p.read_bytes() if p.exists() else b""
        if len(data) < s["size"] or hashlib.sha256(data[:s["size"]]).hexdigest() != s["sha256"]:
            res[rel] = "ÉCHEC : le préfixe d'origine a changé hors exécution (aucune troncature faite)"; continue
        if len(data) > s["size"]:
            d = root / REJECTED_DIR / tag; d.mkdir(parents=True, exist_ok=True); (d / (Path(rel).name + ".tail")).write_bytes(data[s["size"]:])
            with open(p, "r+b") as f: f.truncate(s["size"]); f.flush(); os.fsync(f.fileno())
            res[rel] = f"{len(data) - s['size']} octet(s) retiré(s), archivés dans {REJECTED_DIR}/{tag}/"
        else: res[rel] = "inchangé"
    ok = all(sha_file(root / r) == s["sha256"] for r, s in snap.items())
    res["_restored_exactly"] = ok; return res


def chain_facts(root: Path) -> dict:
    c = U.load_unified(root); ov = U.overview(c)
    return {"blocks": ov["blocks"], "transactions": ov["transactions"], "head_index": ov["head_index"], "head_hash": ov["head_hash"], "head_timestamp_utc": ov["head_timestamp_utc"],
            "last_event_date": ov["last_event_date"], "provenance": ov["provenance"], "hashes": [b["hash"] for b in c["blocks"]], "chain": c}


def public(f: dict) -> dict:
    return {k: v for k, v in f.items() if k not in ("hashes", "chain")}


# ----------------------------------------------------------------------------------------------------------------- étapes
def check_keys(root: Path, keys_dir: Path) -> None:
    hdr, _ = I.load_live_segment(root)
    if hdr is None: raise Stop("KEYS_MISSING", "Segment live absent : initialisation (src.run_daily --init-live) non faite.")
    km = KeyManager(keys_dir); missing, wrong = [], []
    for k, pub in hdr["registry"].items():
        try:
            if km.load(k) != pub: wrong.append(k)
        except KeyError: missing.append(k)
    if missing or wrong:
        raise Stop("KEYS_MISSING", f"Clés privées du registre v2 absentes {missing} ou différentes {wrong} (dossier {keys_dir}). Aucune clé n'est générée : "
                   "ce serait une nouvelle identité. Rien n'a été écrit.")


def acquire_incoming(root: Path, a, now: datetime, last_known: date) -> tuple[Path | None, str]:
    if a.csv: return Path(a.csv), "csv"
    if a.fetch:
        return FETCHER(TICKER, last_known - timedelta(days=7), root / "outputs/daily_live/_fetched_latest.csv"), "fetch"
    return None, "none"


def plan_work(root: Path, prices: pd.DataFrame) -> dict:
    """Ce que le pipeline va traiter, calculé SANS écrire : dates à décider et ordres en attente dont l'Open d'exécution est maintenant connu."""
    dates = [d.strftime("%Y-%m-%d") for d in prices["Date"]]; nxt = {d: (dates[i + 1] if i + 1 < len(dates) else None) for i, d in enumerate(dates)}
    last = dates[-1]; out = {}
    for exp in EXPERIMENTS:
        st = chain_state(root, exp); start = st["last_decided"] or START_AFTER
        settle = None
        if st["pending"]:
            cid = st["pending"][0]
            if nxt.get(cid): settle = {"cycle": cid, "execution_date": nxt[cid]}
        out[exp] = {"new_decision_dates": [d for d in dates if start < d <= last], "settle_pending": settle}
    return {"last_date": last, "experiments": out, "has_work": any(v["new_decision_dates"] or v["settle_pending"] for v in out.values())}


def decisions_summary(chain: dict, first_new_block: int) -> list[dict]:
    df = U.decisions_df(chain)
    if df.empty: return []
    df = df[df["Bloc"] >= first_new_block]; rows = {}
    for r in df.itertuples():
        k = (r.Expérience, r.Cycle); d = rows.setdefault(k, {"experiment": r.Expérience, "cycle": r.Cycle, "blocks": set()}); d["blocks"].add(int(r.Bloc))
        key = {"PREDICTION": "prediction", "STRATEGY_DECISION": "strategy", "RISK_EVALUATION": "risk", "ORDER_SUBMITTED": "order", "ORDER_EXECUTED": "execution"}[r.Type]
        d[key] = r.Décision
    pend = {(p["experiment"], p["cycle"]) for p in U.pending_cycles(chain)}
    out = []
    for k, d in sorted(rows.items(), key=lambda x: (x[0][1], x[0][0])):
        d["blocks"] = sorted(d["blocks"])
        if "execution" not in d:
            d["execution"] = "AUCUN ORDRE À EXÉCUTER (HOLD)" if d.get("strategy") == "HOLD" else ("EN ATTENTE (Open suivant inconnu)" if k in pend else "—")
        out.append(d)
    return out


def verify_after(root: Path, before: dict, pin: str | None) -> dict:
    """Toutes les preuves post-écriture ; 'ok' est faux au moindre FAIL."""
    after = chain_facts(root); n = before["blocks"]; checks = []
    add = lambda name, ok, detail="": checks.append({"check": name, "status": "PASS" if ok else "FAIL", "detail": detail})   # noqa: E731
    add("historique préservé : les hashes des blocs 0..N-1 sont identiques à ceux d'avant", after["hashes"][:n] == before["hashes"], f"{n} blocs comparés")
    add("indices continus 0..N", [b["index"] for b in after["chain"]["blocks"]] == list(range(after["blocks"])))
    if after["blocks"] > n: add("1er nouveau bloc référence la tête précédente (previous_hash)", after["chain"]["blocks"][n]["previous_hash"] == before["head_hash"])
    add("registre v1/v2 : frontière inchangée", after["chain"]["registry_split"] == before["chain"]["registry_split"], f"registre v2 dès le bloc {after['chain']['registry_split']}")
    strict = I.verify_ledger_strict(root, pin); st = strict.to_dict()
    add("vérification stricte du pipeline (hashes, signatures, Merkle, ancres, registres)", st["ok"], f"{st['n_fail']} FAIL, {st['n_warn']} WARN")
    uv = U.verify_unified(root, after["chain"])
    add("vérification unifiée du dashboard (2 registres, nonce, horodatage, event_date)", uv["result"] == "PASS", f"{uv['stats']['signatures_verified']} signatures")
    dup = U.duplicate_events(after["chain"]); add("aucun doublon d'événement (expérience, cycle, type)", dup["duplicates"] == 0, f"{dup['events']} événements ; exemples {dup['examples']}" if dup["duplicates"] else f"{dup['events']} événements")
    warns = [c for c in st["checks"] if c["status"] == "WARN"]
    return {"ok": all(c["status"] == "PASS" for c in checks), "checks": checks, "strict_warnings": [f"{w['check']} — {w['detail']}" for w in warns], "after": after,
            "unified": {"result": uv["result"], "stats": uv["stats"], "failing": [c for c in uv["checks"] if c["status"] == "FAIL"]},
            "strict_failing": [c for c in st["checks"] if c["status"] == "FAIL"]}


# ----------------------------------------------------------------------------------------------------------------- orchestration
def execute(a, root: Path, now: datetime, R: dict) -> str:
    keys_dir = Path(a.keys_dir) if a.keys_dir else root / "keys"; pin = a.external_pin
    # 0) porte d'intégrité en lecture seule AVANT toute donnée / écriture
    try: integrity_gate(root, pin, verbose=False)
    except IntegrityGateError as e: raise Stop("INTEGRITY_FAIL", "Porte d'intégrité FAIL : mise à jour interrompue, rien écrit.", {"detail": str(e)})
    R["integrity_before"] = "PASS"
    cur = LD.load_prices(root); last_known = cur["Date"].max().date(); R["data"] = {"last_known_date_before": str(last_known)}
    # 1) quelle séance devrait exister ?
    expected = last_closed_session(now); R["data"]["last_closed_session_expected"] = str(expected)
    if not a.csv and expected <= last_known and not plan_work(root, cur)["has_work"]:
        R["message"] = f"Aucune nouvelle séance attendue (dernière séance close : {expected}, dernière donnée : {last_known}). Aucun bloc créé."; return "NO_SESSION_EXPECTED"
    # 2) données entrantes : validation sans écriture
    try:
        inc, source = acquire_incoming(root, a, now, last_known); R["data"]["source"] = source
        add = cur.iloc[0:0].copy()                                                       # aucune nouvelle ligne (même schéma/dtypes que les prix)
        if inc is not None:
            cur, add = LD.prepare_extension(root, inc, require_full_history=a.full_history)
            late = add[add["Date"].dt.date > expected]
            if len(late): raise LD.LiveDataError(f"Barre(s) postérieure(s) à la dernière séance close ({expected}) : {late['Date'].dt.strftime('%Y-%m-%d').tolist()} — séance future ou incomplète, refusée.")
    except (LD.LiveDataError, pd.errors.EmptyDataError, pd.errors.ParserError, OSError, ValueError, KeyError) as e:
        raise Stop("DATA_INVALID", f"Données invalides : {e}. Rien n'a été écrit.")
    R["data"]["new_sessions"] = add["Date"].dt.strftime("%Y-%m-%d").tolist()
    prices_after = pd.concat([cur, add]).sort_values("Date").reset_index(drop=True); plan = plan_work(root, prices_after); R["plan"] = plan
    if not plan["has_work"]:
        R["message"] = "Aucune nouvelle séance à traiter (date déjà traitée ou aucune donnée nouvelle). Aucun bloc créé, aucun fichier modifié."; return "NO_NEW_DATA"
    try: check_keys(root, keys_dir)
    except Stop as e:
        if not a.dry_run: raise
        R["keys_warning"] = e.msg                                                        # simulation : on montre le plan, mais on signale que l'exécution réelle échouerait
    if a.dry_run:
        R["message"] = "Simulation : aucune écriture. Le pipeline traiterait le plan ci-dessus."; return "DRY_RUN"
    # 3) transaction : journal -> écriture -> vérification -> validation, sinon retour arrière
    before = chain_facts(root); R["before"] = public(before); snap = snapshot(root); tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    atomic_write(root / JOURNAL_REL, json.dumps({"started_utc": tag, "snapshot": snap}, indent=1))
    try:
        if inc is not None and len(add): R["data"]["extension"] = LD.update_extension(root, inc, require_full_history=a.full_history)
        run = run_daily(root, keys_dir, None, pin, verbose=False); R["pipeline"] = {k: v for k, v in run.items() if k not in ("experiments",)}; R["portfolios"] = run["experiments"]
        v = verify_after(root, before, pin)
        R["verification_after"] = {k: v[k] for k in ("ok", "checks", "strict_warnings", "unified", "strict_failing")}
        if not v["ok"]: raise Stop("INTEGRITY_FAIL", "Vérification après écriture FAIL : mise à jour annulée.", {"detail": R["verification_after"]})
    except BaseException as e:
        R["rollback"] = rollback(root, snap, tag)
        if R["rollback"].get("_restored_exactly"): (root / JOURNAL_REL).unlink(missing_ok=True)
        else: R["rollback_warning"] = f"Restauration incomplète : journal conservé ({JOURNAL_REL}), voir 'rollback'."
        if isinstance(e, Stop): raise
        if isinstance(e, IntegrityGateError): raise Stop("INTEGRITY_FAIL", f"Intégrité FAIL pendant l'exécution : {e}")
        if isinstance(e, KeyError): raise Stop("KEYS_MISSING", f"Clé privée absente pendant l'exécution : {e}")
        if isinstance(e, (LD.LiveDataError,)): raise Stop("DATA_INVALID", f"{e}")
        if isinstance(e, KeyboardInterrupt): raise
        raise Stop("ERROR", f"{type(e).__name__}: {e}", {"trace": traceback.format_exc(limit=6)})
    (root / JOURNAL_REL).unlink(missing_ok=True)
    after = v["after"]
    R["after"] = public(after); R["delta"] = {"blocks": after["blocks"] - before["blocks"], "transactions": after["transactions"] - before["transactions"]}
    R["new_blocks"] = [{"index": b["index"], "run_kind": (b.get("metadata") or {}).get("run_kind"), "experiment": (b.get("metadata") or {}).get("experiment_id"),
                        "cycle": (b.get("metadata") or {}).get("cycle"), "transactions": len(b["transactions"]), "hash": b["hash"][:16]} for b in after["chain"]["blocks"][before["blocks"]:]]
    R["decisions"] = decisions_summary(after["chain"], before["blocks"]); R["pending_orders"] = [{"experiment": e, "cycle": c} for e in EXPERIMENTS for c in [(chain_state(root, e)["pending"] or [None])[0]] if c]
    return "UPDATED"


def recover_if_needed(root: Path, R: dict) -> None:
    """Un journal présent = une exécution précédente interrompue (coupure, kill) : on ramène les fichiers suivis à l'état d'avant, puis on continue."""
    jp = root / JOURNAL_REL
    if not jp.exists(): return
    j = json.loads(jp.read_text(encoding="utf-8")); res = rollback(root, j["snapshot"], "recovered_" + j["started_utc"])
    R["recovery"] = {"journal": j["started_utc"], "result": res}
    if not res.get("_restored_exactly"): raise Stop("INTEGRITY_FAIL", "Reprise impossible : les fichiers suivis ont changé hors exécution. Intervention manuelle requise.", {"detail": res})
    jp.unlink(missing_ok=True)


def render(R: dict) -> str:
    L = ["=" * 78, f"DeepTradeSim — mise à jour quotidienne   [{R['started_utc']}]", f"STATUT : {R['status']}   (code de sortie {EXIT[R['status']]})", "=" * 78]
    if R.get("message"): L.append(R["message"])
    d = R.get("data", {})
    if d: L.append(f"Données : dernière date avant = {d.get('last_known_date_before')} ; dernière séance close attendue = {d.get('last_closed_session_expected')} ; nouvelles séances = {d.get('new_sessions', [])}")
    if "recovery" in R: L.append(f"REPRISE : exécution précédente interrompue ({R['recovery']['journal']}) annulée avant de continuer.")
    if "integrity_before" in R: L.append(f"Intégrité avant : {R['integrity_before']}")
    if R["status"] == "UPDATED":
        b, a_ = R["before"], R["after"]
        L += [f"Blocs : {b['blocks']} -> {a_['blocks']} (+{R['delta']['blocks']}) ; transactions : {b['transactions']} -> {a_['transactions']} (+{R['delta']['transactions']})",
              f"Dernier bloc : #{a_['head_index']}  date d'événement {a_['last_event_date']}  horodatage {a_['head_timestamp_utc']}  hash {a_['head_hash'][:16]}…",
              f"Provenance : {a_['provenance']}", "Nouveaux blocs : " + ", ".join(f"#{x['index']}[{x['run_kind']}|{x['experiment']}|{x['cycle']}]" for x in R["new_blocks"][:12]) + (" …" if len(R["new_blocks"]) > 12 else ""),
              "Décisions / exécutions enregistrées :"]
        for x in R["decisions"]: L.append(f"  {x['cycle']} {x['experiment']:<16} stratégie={x.get('strategy', '—'):<5} risque={x.get('risk', '—'):<22} exécution={x.get('execution', '—')}")
        if R["pending_orders"]: L.append("Ordres réels en attente d'Open (exécutés au prochain run) : " + ", ".join(f"{p['experiment']}@{p['cycle']}" for p in R["pending_orders"]))
        L.append("Vérifications après écriture :")
        for c in R["verification_after"]["checks"]: L.append(f"  [{c['status']}] {c['check']} — {c['detail']}")
        for w in R["verification_after"]["strict_warnings"]: L.append(f"  [WARN] {w}")
    elif "detail" in R:
        L.append(str(R["detail"])[:1500])
    if "rollback" in R: L.append(f"Retour arrière : {json.dumps(R['rollback'], ensure_ascii=False)}")
    L.append("Rappel : la détection d'altération n'est pas une impossibilité d'altération (voir limites dans le dashboard).")
    return "\n".join(L)


def main(argv=None, root: Path | None = None, now: datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--csv", help="CSV de nouvelles barres (format projet ou export Yahoo). Incrémental accepté s'il contient la dernière date connue.")
    ap.add_argument("--fetch", action="store_true", help="télécharge les barres via yfinance (optionnel)")
    ap.add_argument("--full-history", action="store_true", help="exige que le CSV couvre tout l'historique (export complet)")
    ap.add_argument("--keys-dir", help="dossier des clés privées v2 (défaut : <projet>/keys, ou variables DTS_KEY_<ID>)")
    ap.add_argument("--external-pin", help="épinglage externe de l'ancre (sinon variable DTS_EXTERNAL_ANCHOR)")
    ap.add_argument("--refresh-offline", action="store_true", help="après un UPDATED réussi, régénère outputs/blockchain/verifier_blockchain_hors_ligne.html (vérificateur autonome pour la présentation)")
    ap.add_argument("--dry-run", action="store_true", help="valide et affiche le plan sans rien écrire")
    ap.add_argument("--json", action="store_true", help="affiche le rapport en JSON")
    a = ap.parse_args(argv); root = Path(root or ROOT).resolve(); now = now or datetime.now(timezone.utc)
    R: dict = {"started_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "root": str(root), "dry_run": a.dry_run}
    lock = None
    try:
        if not a.dry_run:                                                                   # un seul exécutant à la fois (les suivants attendent, puis constatent « rien de nouveau »)
            (root / LOCK_REL).parent.mkdir(parents=True, exist_ok=True); lock = open(root / LOCK_REL, "a+b")
            if lock.tell() == 0 and (root / LOCK_REL).stat().st_size == 0: lock.write(b"L"); lock.flush()
            I._lock(lock); recover_if_needed(root, R)
        R["status"] = execute(a, root, now, R)
    except Stop as e:
        R["status"], R["message"] = e.status, e.msg; R.update(e.extra)
    except Exception as e:                                                                  # filet de sécurité : jamais d'échec silencieux
        R["status"], R["message"], R["trace"] = "ERROR", f"{type(e).__name__}: {e}", traceback.format_exc(limit=6)
    finally:
        if lock is not None:
            try: I._unlock(lock)
            finally: lock.close()
    if not a.dry_run:
        slim = json.loads(json.dumps(R, default=str)); slim.pop("trace", None)
        try:
            I.append_line_locked(root / LOG_REL, json.dumps({k: slim.get(k) for k in ("started_utc", "status", "message", "delta", "data")} | {"head": (slim.get("after") or {}).get("head_index")}, default=str, sort_keys=True))
            atomic_write(root / REPORT_REL, json.dumps(slim, indent=1, ensure_ascii=False, default=str))
        except OSError as e: R["log_error"] = str(e)
    if a.refresh_offline and R["status"] == "UPDATED" and not a.dry_run:                    # meilleur effort : n'influence jamais le statut ni le code de sortie
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent / "offline")); import build_offline_verifier as BO
            R["offline_verifier"] = BO.build(root, root / "outputs/blockchain/verifier_blockchain_hors_ligne.html")
        except Exception as e: R["offline_verifier"] = {"error": f"{type(e).__name__}: {e}"}
    print(json.dumps(R, indent=1, ensure_ascii=False, default=str) if a.json else render(R))
    return EXIT[R["status"]]


if __name__ == "__main__":
    sys.exit(main())
