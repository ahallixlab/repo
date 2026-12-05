#!/usr/bin/env python
"""Vérification complète de la blockchain DeepTradeSim, en UNE commande, sans PyTorch ni dashboard, lecture seule.

    python scripts/verify_chain.py                       # contrôle strict (hash, Merkle, signatures, ancres) ; cherche le pin via DTS_EXTERNAL_ANCHOR
    python scripts/verify_chain.py --pin DTS_external_pin.json   # + clé de sécurité épinglée hors projet  => indépendance EXTERNAL
    python scripts/verify_chain.py --head 009af0fa...    # compare la tête RECALCULÉE à l'empreinte annoncée en classe

Code de sortie : 0 = chaîne intègre (aucun FAIL) ; 2 = au moins un FAIL ; 3 = empreinte annoncée différente de la tête."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.blockchain import integrity as I          # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pin", help="fichier d'épinglage conservé HORS du projet (DTS_external_pin.json)")
    ap.add_argument("--head", help="empreinte de tête annoncée (64 hex) à comparer à la tête recalculée")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rep = I.verify_ledger_strict(ROOT, a.pin)
    blocks, hdr, hist = I.combined_blocks(ROOT)
    head = blocks[-1]
    out = rep.to_dict(); out.update(height=len(blocks), head_index=head.index, head_hash=head.hash)
    if a.json:
        print(json.dumps(out, indent=1, ensure_ascii=False))
    else:
        print(rep.text()); print(f"\nBlocs : {len(blocks)} | tête #{head.index} | {head.hash}")
        print("Résultat :", "INTÈGRE (0 FAIL)" if rep.ok else f"ALTÉRÉ ({out['n_fail']} FAIL)", f"| {out['n_warn']} avertissement(s) documenté(s)")
    if not rep.ok: return 2
    if a.head:
        same = a.head.strip().lower() == head.hash
        print("Empreinte annoncée :", "IDENTIQUE à la tête recalculée" if same else "DIFFÉRENTE de la tête recalculée (chaîne non conforme à celle annoncée)")
        return 0 if same else 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
