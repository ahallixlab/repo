#!/usr/bin/env python
"""Construit `verifier_blockchain_hors_ligne.html` : UNE page HTML autonome (aucun serveur, aucun réseau, aucune installation) qui embarque une copie
complète de la chaîne (chain.json + live_segment.jsonl + anchors.log + clé de sécurité épinglée) et la re-vérifie dans le navigateur
(SHA-256, Merkle, Ed25519, journal d'ancres). Lecture seule : ce script n'écrit QUE le fichier HTML de sortie.

    python scripts/offline/build_offline_verifier.py [--out CHEMIN.html] [--pin DTS_external_pin.json]

À relancer après chaque mise à jour quotidienne (scripts/run_daily_update.py le fait automatiquement avec --refresh-offline)."""
from __future__ import annotations

import argparse
import base64
import gzip
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HIST, LIVE, ANCH = "outputs/blockchain/chain.json", "outputs/blockchain/live/live_segment.jsonl", "outputs/blockchain/anchors/anchors.log"


def build(root: Path, out: Path, pin_path: Path | None = None) -> dict:
    chain = (root / HIST).read_bytes(); live = (root / LIVE).read_bytes(); anch = (root / ANCH).read_bytes()
    chain_s, live_s, anch_s = chain.decode("utf-8"), live.decode("utf-8"), anch.decode("utf-8")
    last = json.loads([l for l in anch_s.splitlines() if l.strip()][-1])
    if pin_path and pin_path.is_file():
        pin = json.loads(pin_path.read_text(encoding="utf-8")); src = f"pin externe {pin_path.name}"
    else:   # ancre la plus récente du journal : c'est exactement le contenu d'un fichier d'épinglage
        pl = last["payload"]; pin = {"anchor_seq": last["seq"], "anchor_hash": last["anchor_hash"], "head_hash": pl["head_hash"], "height": pl["height"], "utc": last["utc"]}
        src = "dernière ancre du journal"
    payload = {"chain": chain_s, "live": live_s, "anchors": anch_s, "pin": json.dumps(pin), "chain_bytes": len(chain),
               "built_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "note": f"clé de sécurité : {src}"}
    b64 = base64.b64encode(gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"), 9)).decode("ascii")
    tpl = (Path(__file__).parent / "verifier_template.html").read_text(encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True); out.write_text(tpl.replace("__PAYLOAD_B64__", b64), encoding="utf-8")
    return {"out": str(out), "bytes": out.stat().st_size, "height": pin["height"], "head_hash": pin["head_hash"], "pin_source": src}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--out", default=str(ROOT / "outputs/blockchain/verifier_blockchain_hors_ligne.html"))
    ap.add_argument("--pin", default=None)
    a = ap.parse_args()
    print(json.dumps(build(ROOT, Path(a.out), Path(a.pin) if a.pin else None), indent=1, ensure_ascii=False))
