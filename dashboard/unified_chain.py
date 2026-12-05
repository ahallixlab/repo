"""Couche de lecture UNIFIÉE (lecture seule) : une seule chaîne logique Block 0 → Block N, bâtie sur deux fichiers physiques.

  * `outputs/blockchain/chain.json`                 blocs 0–982    historique REPLAY, registre de clés v1 (scellé, jamais réécrit)
  * `outputs/blockchain/live/live_segment.jsonl`    blocs 983–…    segment append-only, registre de clés v2
  * `outputs/blockchain/anchors/anchors.log`        journal d'ancres chaîné par hash

Garanties : les blocs gardent leur ordre et leurs hashes d'origine (les dictionnaires lus ne sont ni modifiés ni recalculés) ; chaque bloc est
vérifié avec le registre de SON segment ; la provenance de chaque bloc (REPLAY historique / REPLAY_FORWARD / LIVE_DAILY) est exposée.

LIMITES (affichées dans le dashboard, jamais masquées) :
  1. La rotation de clés au bloc 983 N'EST PAS authentifiée par les anciennes clés (perdues) : elle n'est attestée que par l'ancre.
  2. Une ancre stockée dans le projet n'est pas indépendante : seule une copie hors projet (DTS_EXTERNAL_ANCHOR) l'est.
  3. La détection de modification n'est pas une impossibilité physique de modification : les fichiers restent modifiables.
  4. Les événements historiques sont signés par l'outil `migration` (attestation d'enregistrement), pas par les agents eux-mêmes."""
from __future__ import annotations

import json
import os
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from audit_bundle import verify_ledger as V

from . import config as C

RUN_KINDS = ("REPLAY_FORWARD", "LIVE_DAILY")
POLICY = {**V.POLICY, "KEY_ROTATION": {"coordinator"}, "DAILY_RUN": {"coordinator"}}
AGENT_OF = {"PREDICTION": "PredictionAgent", "STRATEGY_DECISION": "StrategyAgent", "RISK_EVALUATION": "RiskManagementAgent", "ORDER_SUBMITTED": "ExecutionAgent",
            "ORDER_EXECUTED": "ExecutionAgent"}
EVENT_FR = {"PREDICTION": "Prédiction", "STRATEGY_DECISION": "Décision de stratégie", "RISK_EVALUATION": "Évaluation du risque", "ORDER_SUBMITTED": "Ordre soumis",
            "ORDER_EXECUTED": "Résultat d'exécution"}
LIMITS = ["La rotation de clés au bloc 983 n'est PAS authentifiée par les anciennes clés (perdues) : elle n'est attestée que par l'ancre.",
          "Une ancre située dans le projet n'est pas indépendante ; seule une copie conservée hors projet (DTS_EXTERNAL_ANCHOR) l'est.",
          "Détecter une modification n'est pas l'empêcher : les fichiers restent physiquement modifiables.",
          "Blocs 0–982 : événements signés par l'outil de migration (rejeu), pas par les agents ; horodatages de bloc non représentatifs de la date de décision."]


class UnifiedChainError(ValueError):
    pass


def paths(root: Path) -> dict[str, Path]:
    return {"hist": Path(root) / C.CHAIN_MAIN, "live": Path(root) / C.LIVE_SEGMENT, "anchors": Path(root) / C.ANCHOR_LOG}


def available(root: Path) -> bool:
    return paths(root)["hist"].is_file()


def _read_live(p: Path) -> tuple[dict | None, list[dict]]:
    if not p.is_file():
        return None, []
    rows = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not rows or rows[0].get("record") != "SEGMENT_HEADER":
        raise UnifiedChainError("segment live sans en-tête SEGMENT_HEADER")
    return rows[0], [r["block"] for r in rows[1:] if r.get("record") == "BLOCK"]


def load_unified(root: Path) -> dict:
    """Charge les deux segments en une seule chaîne logique. Lecture seule ; les blocs sont les objets lus, jamais recalculés."""
    p = paths(root)
    hist_doc = json.loads(p["hist"].read_text(encoding="utf-8"))
    hist = hist_doc["blocks"]
    header, live = _read_live(p["live"])
    blocks = hist + live
    split = len(hist)
    ann = [{"segment": "historique", "registre": "v1", "provenance": "REPLAY_HISTORIQUE"} for _ in hist]
    ann += [{"segment": "live", "registre": "v2", "provenance": (b.get("metadata") or {}).get("run_kind", "INCONNU")} for b in live]
    segs = [{"name": "historique", "file": C.CHAIN_MAIN, "first": 0, "last": split - 1, "registry": "v1", "kind": "REPLAY historique (scellé)"}]
    if header:
        segs.append({"name": "live", "file": C.LIVE_SEGMENT, "first": split, "last": len(blocks) - 1, "registry": "v2", "kind": "append-only (REPLAY_FORWARD + LIVE_DAILY)"})
    return {"network_id": hist_doc.get("network_id"), "blocks": blocks, "registry": (header or hist_doc)["registry"], "registry_v1": hist_doc["registry"], "registry_split": split if header else None,
            "authorities": (header or hist_doc).get("authorities") or hist_doc.get("authorities") or [], "validators": [], "quorum": 0, "pending": [], "unified": True,
            "segments": segs, "rotation": ({**header["key_rotation"], "at_block": split, "parent": header["parent"], "header_hash": header["header_hash"], "header": header} if header else None),
            "annotations": ann}


def registry_for(chain: dict, block_index: int) -> dict:
    split = chain.get("registry_split")
    return chain["registry_v1"] if (split is not None and block_index < split and chain.get("registry_v1")) else chain["registry"]


# --------------------------------------------------------------------------- vérification (une seule chaîne, registre propre à chaque segment)
def _anchor_checks(root: Path, chain: dict, rep: V.Report) -> None:
    p = paths(root)["anchors"]
    if not p.is_file():
        rep.check("anchors", "Journal d'ancres", "SKIP", "anchors.log absent : aucune ancre à contrôler.")
        return
    an = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    bad, prev = [], "0" * 64
    for i, e in enumerate(an):
        body = {k: e[k] for k in ("seq", "utc", "prev_anchor_hash", "payload")}
        if e.get("seq") != i or e.get("prev_anchor_hash") != prev or e.get("anchor_hash") != V.hash_obj(body):
            bad.append(i)
        prev = e.get("anchor_hash")
    rep.check("anchor_chain", f"Journal d'ancres chaîné par hash ({len(an)} ancres)", "FAIL" if bad else "PASS", f"ancre(s) incohérente(s) : {bad}" if bad else "seq, prev_anchor_hash et anchor_hash cohérents.")
    blocks = chain["blocks"]; pref = []
    for e in an:
        h, hh = e["payload"]["height"], e["payload"]["head_hash"]
        if len(blocks) < h:
            pref.append(f"ancre {e['seq']} : chaîne plus courte ({len(blocks)} < {h}) → TRONCATURE")
        elif blocks[h - 1]["hash"] != hh:
            pref.append(f"ancre {e['seq']} : bloc {h - 1} ≠ hash ancré")
    last_h = an[-1]["payload"]["height"] if an else 0
    rep.check("anchor_prefix", "Préfixe de la chaîne conforme à TOUTES les ancres", "FAIL" if pref else "PASS",
              "; ".join(pref[:3]) if pref else f"hauteur {len(blocks)} ; dernière ancre à {last_h}" + (f" ; {len(blocks) - last_h} bloc(s) postérieur(s) à la dernière ancre" if len(blocks) > last_h else ""))
    hs = an[0]["payload"].get("segments", {}).get("historical", {}).get("sha256")
    if hs:
        import hashlib
        ok = hashlib.sha256(paths(root)["hist"].read_bytes()).hexdigest() == hs
        rep.check("sealed", "chain.json identique à la baseline scellée (SHA-256)", "PASS" if ok else "FAIL", "SHA-256 du fichier historique = ancre BASELINE." if ok else "chain.json a été modifié depuis la baseline.")
    pin = os.environ.get("DTS_EXTERNAL_ANCHOR")
    if pin and Path(pin).is_file():
        try:
            d = json.loads(Path(pin).read_text(encoding="utf-8")); i = d["anchor_seq"]
            ok = i < len(an) and an[i]["anchor_hash"] == d["anchor_hash"]
            rep.check("external", "Ancre EXTERNE (épinglée hors projet) retrouvée dans le journal", "PASS" if ok else "FAIL", f"ancre n°{i}" if ok else "ancre externe absente ou différente : réécriture/troncature probable.")
        except (OSError, KeyError, ValueError, TypeError) as ex:
            rep.check("external", "Ancre EXTERNE", "FAIL", f"épinglage illisible : {ex}")
    else:
        rep.check("external", "Ancre EXTERNE (indépendante du projet)", "SKIP", "non épinglée : l'ancre est dans le projet seulement ; une réécriture complète par un détenteur des clés ne serait pas détectée.")


def verify_unified(root: Path, chain: dict) -> dict:
    """Rapport au format de `audit_bundle.verify_ledger` (compatible avec l'affichage existant)."""
    rep = V.Report(); verify, engine = V.make_verifier()
    blocks, split = chain["blocks"], chain.get("registry_split")
    n_tx = n_sig = 0; seen: set[str] = set(); last_nonce = 0; last_ts = -1.0; last_date = ""
    auth = set(chain.get("authorities") or [])
    for k, b in enumerate(blocks):
        i = b.get("index", k); reg = registry_for(chain, k)
        try:
            prev = blocks[k - 1] if k else None
            if b["index"] != k: rep.issue(i, "BAD_INDEX", f"index={b['index']} attendu {k}")
            if b["previous_hash"] != ("0" * 64 if prev is None else prev["hash"]): rep.issue(i, "BAD_PREV_HASH", "previous_hash ≠ hash du bloc précédent")
            if b["hash"] != V.hash_obj(V.header_of(b)): rep.issue(i, "BAD_HASH", "hash ≠ SHA-256(en-tête)")
            txs = b["transactions"]; hs = [V.hash_obj(V.tx_body(t)) for t in txs]
            if b["merkle_root"] != V.merkle_root(hs): rep.issue(i, "BAD_MERKLE_ROOT", "racine de Merkle ≠ recalcul")
            if (b.get("metadata") or {}).get("tx_count") != len(txs): rep.issue(i, "BAD_TX_FORMAT", "tx_count incohérent")
            if k and b["timestamp"] + 1e-3 < last_ts: rep.issue(i, "BAD_TIMESTAMP", "horodatage décroissant")
            last_ts = max(last_ts, b["timestamp"]) if k else last_ts
            if split is not None and k >= split and (b.get("metadata") or {}).get("run_kind") not in RUN_KINDS: rep.issue(i, "BAD_TX_FORMAT", "run_kind absent (provenance inconnue)")
            for p, (t, h) in enumerate(zip(txs, hs)):
                n_tx += 1; s = t["signer_id"]
                if t.get("tx_hash") != h: rep.issue(i, "BAD_TX_HASH", f"tx #{p}")
                if h in seen: rep.issue(i, "DUPLICATE_TX", f"tx #{p} déjà présente dans un bloc précédent")
                seen.add(h)
                if t.get("nonce", 0) <= last_nonce: rep.issue(i, "BAD_NONCE", f"tx #{p} nonce {t.get('nonce')} ≤ {last_nonce}")
                last_nonce = max(last_nonce, t.get("nonce", 0))
                ed = str(t["event_date"])
                if split is not None and k >= split and len(ed) == 10 and ed[:2] == "20":
                    if ed < last_date: rep.issue(i, "BAD_EVENT_DATE", f"tx #{p} {ed} < {last_date}")
                    last_date = max(last_date, ed)
                if s not in reg: rep.issue(i, "UNKNOWN_SIGNER", f"tx #{p} signer={s}")
                else:
                    n_sig += 1
                    if not t.get("signature") or not verify(reg[s], h, t["signature"]): rep.issue(i, "BAD_TX_SIGNATURE", f"tx #{p} (registre {'v1' if reg is chain.get('registry_v1') and split is not None and k < split else 'v2'})")
                    if t["tx_type"] in POLICY and s not in POLICY[t["tx_type"]]: rep.issue(i, "UNAUTHORIZED_SIGNER", f"tx #{p}: {s} / {t['tx_type']}")
            if k:
                pr = b.get("proposer", "")
                if pr not in reg: rep.issue(i, "UNKNOWN_SIGNER", f"proposeur {pr}")
                else:
                    n_sig += 1
                    if not verify(reg[pr], b["hash"], b.get("signature", "")): rep.issue(i, "BAD_BLOCK_SIGNATURE", f"proposeur {pr}")
                if auth and pr not in auth: rep.issue(i, "UNAUTHORIZED_PROPOSER", pr)
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            rep.issue(i, "BAD_TX_FORMAT", f"structure illisible ({type(e).__name__}: {e})")
    rep.stats.update({"blocks": len(blocks), "transactions": n_tx, "signatures_verified": n_sig})
    codes = sorted({x["code"] for x in rep.issues}); first = min((x["block"] for x in rep.issues if isinstance(x["block"], int)), default=None)
    rep.check("chain", f"Chaîne unifiée bloc par bloc ({len(blocks)} blocs, {n_tx} transactions, {n_sig} signatures ; registre v1 pour 0–{(split or len(blocks)) - 1}"
              + (f", v2 pour {split}–{len(blocks) - 1})" if split is not None else ")"), "FAIL" if rep.issues else "PASS",
              f"{len(rep.issues)} anomalie(s) ; codes : {', '.join(codes)} ; premier bloc fautif : {first}" if rep.issues else "index, previous_hash, SHA-256, Merkle, signatures, politique, monotonie : aucune anomalie.")
    rot = chain.get("rotation")
    if rot:
        h0 = chain["blocks"][split - 1]
        hdr_ok = rot["header"]["header_hash"] == V.hash_obj({k: v for k, v in rot["header"].items() if k != "header_hash"})
        junction = (blocks[split]["previous_hash"] == h0["hash"] and rot["parent"]["head_hash"] == h0["hash"] and rot["parent"]["height"] == split and hdr_ok
                    and rot["old_registry_sha256"] == V.hash_obj(dict(sorted(chain["registry_v1"].items()))) and rot["new_registry_sha256"] == V.hash_obj(dict(sorted(chain["registry"].items()))))
        rep.check("junction", f"Jonction des segments au bloc {split} (previous_hash, en-tête, empreintes des registres v1/v2)", "PASS" if junction else "FAIL",
                  "bloc 983.previous_hash = hash du bloc 982 ; empreintes des deux registres conformes." if junction else "la jonction entre chain.json et le segment live est incohérente.")
        sig_v1 = sum(1 for b in blocks[split:] if verify(chain["registry_v1"].get(b.get("proposer", ""), "00" * 32), b["hash"], b.get("signature", "")))
        rep.check("keys_distinct", "Registres v1 et v2 distincts (aucun bloc live ne se vérifie avec v1)", "PASS" if sig_v1 == 0 else "FAIL", f"{sig_v1} bloc(s) live valides avec v1" if sig_v1 else "les clés ont été remplacées.")
        rep.check("rotation", "Rotation de clés au bloc 983 : authentifiée par les anciennes clés ?", "SKIP", "NON : les clés privées d'origine sont perdues ; la rotation n'est attestée que par l'ancre (limite assumée).")
    _anchor_checks(root, chain, rep)
    out = rep.to_dict(engine)
    out["segments"] = chain["segments"]
    return out


def cross_check(root: Path) -> dict:
    """Seconde implémentation : `src.blockchain.integrity.verify_ledger_strict` (même vérification que la porte d'intégrité du pipeline)."""
    try:
        from src.blockchain.integrity import verify_ledger_strict
        r = verify_ledger_strict(root, os.environ.get("DTS_EXTERNAL_ANCHOR"))
        return {"ok": r.ok, "n_blocks": len(load_unified(root)["blocks"]), "issues": [c for c in r.checks if c["status"] == "FAIL"][:10]}
    except Exception as e:  # noqa: BLE001 — la raison est affichée, jamais simulée
        return {"ok": None, "error": f"{type(e).__name__}: {e}"}


# --------------------------------------------------------------------------- tables pour le dashboard
def annotate_frames(chain: dict, bdf: pd.DataFrame, df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    a = chain["annotations"]
    bdf = bdf.copy(); df = df.copy()
    for col, key in (("Segment", "segment"), ("Registre", "registre"), ("Provenance", "provenance")):
        bdf[col] = [a[i][key] for i in bdf["Bloc"]]
        df[col] = [a[i][key] for i in df["Bloc"]]
    def decision(t: dict) -> str:
        p = t["payload"]
        return str(p.get("action") or p.get("status") or "—") if t["tx_type"] in AGENT_OF else "—"
    df["Décision"] = [decision(chain["blocks"][b]["transactions"][p]) for b, p in zip(df["Bloc"], df["Pos."])]
    return bdf, df


def decisions_df(chain: dict) -> pd.DataFrame:
    """Un enregistrement par événement d'agent (HOLD et rejets inclus). Aucune donnée fabriquée : tout vient de la chaîne."""
    rows = []
    for b in chain["blocks"]:
        for pos, t in enumerate(b["transactions"]):
            if t["tx_type"] not in AGENT_OF: continue
            p = t["payload"]; a = chain["annotations"][b["index"]]
            if t["tx_type"] == "PREDICTION": dec, det = f"{p.get('predicted_return', float('nan')):+.4%}", f"graines={p.get('n_members')} ; dispersion={p.get('seed_dispersion_std')}"
            elif t["tx_type"] == "STRATEGY_DECISION": dec, det = p.get("action"), f"actions proposées={p.get('proposed_shares')} ; prix réf.={p.get('reference_price')}"
            elif t["tx_type"] == "RISK_EVALUATION": dec, det = f"{p.get('status')} ({p.get('action')})", f"contrôles échoués {p.get('n_failed')}/{p.get('n_checks')} ; " + " | ".join(map(str, p.get("reasons") or []))
            elif t["tx_type"] == "ORDER_SUBMITTED": dec, det = "SOUMIS", f"ordres={p.get('orders')}"
            else: dec, det = p.get("status"), f"raison={p.get('reason')} ; exécutions={len(p.get('fills') or [])} ; frais={p.get('total_fees')}"
            rows.append({"Bloc": b["index"], "Date": str(t["event_date"]), "Cycle": str(t["cycle_id"]), "Expérience": p.get("experiment_id", "—"), "Agent": AGENT_OF[t["tx_type"]],
                         "Événement": EVENT_FR[t["tx_type"]], "Type": t["tx_type"], "Décision": dec, "Détail / justification": det, "Provenance": a["provenance"], "Signataire": t["signer_id"],
                         "Référence": p.get("prediction_ref") or str(p.get("payload_hash", ""))[:16], "Hash de transaction": t.get("tx_hash"), "Pos.": pos})
    return pd.DataFrame(rows)


def duplicate_events(chain: dict) -> dict:
    """Doublons d'événements d'agent : même (expérience, cycle, type) enregistré plusieurs fois."""
    c = Counter((t["payload"].get("experiment_id"), str(t["cycle_id"]), t["tx_type"]) for b in chain["blocks"] for t in b["transactions"] if t["tx_type"] in AGENT_OF)
    d = {k: v for k, v in c.items() if v > 1}
    return {"events": sum(c.values()), "duplicates": len(d), "examples": list(d)[:5]}


def _decisions_without_execution(chain: dict) -> list[dict]:
    dec, exe = {}, set()
    for b in chain["blocks"]:
        for t in b["transactions"]:
            k = (t["payload"].get("experiment_id"), str(t["cycle_id"]))
            if t["tx_type"] == "STRATEGY_DECISION": dec[k] = (t["event_date"], str(t["payload"].get("action", "")).upper())
            elif t["tx_type"] == "ORDER_EXECUTED": exe.add(k)
    return [{"experiment": e, "cycle": c, "date": d, "action": a} for (e, c), (d, a) in sorted(dec.items(), key=lambda x: (x[1][0], str(x[0]))) if (e, c) not in exe]


def pending_cycles(chain: dict) -> list[dict]:
    """Ordres RÉELS en attente : décision BUY/SELL sans résultat d'exécution (Open de la séance suivante pas encore connu). Les cycles HOLD n'ont aucun ordre : voir hold_cycles."""
    return [x for x in _decisions_without_execution(chain) if x["action"] != "HOLD"]


def hold_cycles(chain: dict) -> list[dict]:
    """Cycles HOLD : décision enregistrée, aucun ordre, donc aucune exécution attendue (ce n'est pas une attente)."""
    return [x for x in _decisions_without_execution(chain) if x["action"] == "HOLD"]


def overview(chain: dict) -> dict:
    bl = chain["blocks"]; txs = [t for b in bl for t in b["transactions"]]
    dates = [str(t["event_date"]) for t in txs if len(str(t["event_date"])) == 10 and str(t["event_date"])[:2] == "20"]
    prov = Counter(a["provenance"] for a in chain["annotations"])
    head_ts = datetime.fromtimestamp(float(bl[-1]["timestamp"]), tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    return {"blocks": len(bl), "transactions": len(txs), "head_index": bl[-1]["index"], "head_hash": bl[-1]["hash"], "head_timestamp_utc": head_ts, "last_event_date": max(dates) if dates else None,
            "first_event_date": min(dates) if dates else None, "provenance": dict(prov), "segments": chain["segments"]}


def portfolio_latest(chain: dict) -> list[dict]:
    """Dernier état de portefeuille enregistré on-chain (PORTFOLIO_UPDATE) par expérience du segment live ; vide si aucun."""
    last: dict[str, dict] = {}
    for b in chain["blocks"][chain.get("registry_split") or len(chain["blocks"]):]:
        for t in b["transactions"]:
            if t["tx_type"] == "PORTFOLIO_UPDATE":
                p = t["payload"]; last[p.get("experiment_id", "—")] = {"experiment": p.get("experiment_id", "—"), "cash": p.get("cash"), "shares": p.get("shares"),
                                                                       "value": p.get("portfolio_value"), "cycle": str(t["cycle_id"]), "block": b["index"], "provenance": chain["annotations"][b["index"]]["provenance"]}
    return list(last.values())
