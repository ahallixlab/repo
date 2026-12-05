"""Point d'entrée quotidien : python -m src.run_daily [--csv NOUVEAU.csv] [--keys-dir DIR] [--external-pin FICHIER] [--verify | --init-live | --report]
La porte d'intégrité est TOUJOURS exécutée en premier (sauf --init-live, qui crée la baseline)."""
import argparse, json, sys
from pathlib import Path

from .daily_pipeline import IntegrityGateError, build_report, init_live, integrity_gate, run_daily

ROOT = Path(__file__).resolve().parents[1]


def main(argv=None):
    ap = argparse.ArgumentParser(); ap.add_argument("--csv"); ap.add_argument("--keys-dir", default=str(ROOT / "keys")); ap.add_argument("--external-pin")
    ap.add_argument("--verify", action="store_true"); ap.add_argument("--init-live", action="store_true"); ap.add_argument("--report", action="store_true")
    ap.add_argument("--export-pin", help="écrit l'épinglage externe (à copier HORS du projet)"); a = ap.parse_args(argv)
    try:
        if a.init_live: print(json.dumps(init_live(ROOT, a.keys_dir), indent=1))
        elif a.verify: integrity_gate(ROOT, a.external_pin)
        elif a.report: print(json.dumps(build_report(ROOT), indent=1, default=str))
        else: print(json.dumps(run_daily(ROOT, a.keys_dir, a.csv, a.external_pin), indent=1, default=str))
        if a.export_pin:
            from .blockchain.integrity import export_external_pin; print(export_external_pin(ROOT, a.export_pin))
    except IntegrityGateError as e: print(e, file=sys.stderr); sys.exit(2)


if __name__ == "__main__": main()
