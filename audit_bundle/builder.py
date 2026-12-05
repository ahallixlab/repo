"""Constructeur de l'Audit Bundle DeepTradeSim (GATE 6).

Assemble, à partir des SEULS fichiers réellement présents dans le projet, une archive de vérification indépendante :
chain.json · public_keys.json · genesis_hash.txt · reference_hashes.json · audit_proofs.json · verification_report.json ·
verify_ledger.py · README_VERIFICATION.md · MANIFEST.json · sources/ (fichiers enregistrés dans la chaîne) · docs/.

Garanties : lecture seule du projet ; aucune clé privée, aucun mot de passe, aucun secret (contrôle bloquant avant toute sortie) ;
aucune donnée fabriquée (un élément absent est simplement omis et listé dans `omitted`).
Usage :  python -m audit_bundle.builder [--root .] [--out audit_bundle_export] [--full]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from . import verify_ledger as V

BUNDLE_NAME = "DeepTradeSim_AuditBundle"
PUBLIC_KEYS_FORMAT = "deeptradesim-public-keys/1"
CHAIN = "outputs/blockchain/chain.json"
REGISTRY = "outputs/blockchain/registry.json"
PROOFS = "outputs/blockchain/audit_proofs.json"
RESULTS = "outputs/blockchain/results.json"
DOCS = {"reports/07_blockchain_report.md": "docs/07_blockchain_report.md", RESULTS: "docs/stage7_results.json"}
SMALL_LIMIT = 2_500_000   # octets : au-delà, un fichier source n'est inclus qu'en mode --full

FORBIDDEN_NAMES = re.compile(r"(\.key$|\.pem$|\.p12$|\.pfx$|(^|/)\.env|id_rsa|id_ed25519|(^|/)keys(/|$)|secret|password|passwd)", re.I)
FORBIDDEN_JSON_KEYS = re.compile(r"^(private[_-]?key|priv[_-]?key|secret([_-]?key)?|password|passwd|api[_-]?key|apikey|access[_-]?token|auth[_-]?token|mnemonic|signing[_-]?key|ed25519[_-]?seed|seed[_-]?b64)$", re.I)
FORBIDDEN_TEXT = re.compile(r"(BEGIN (?:[A-Z]+ )?PRIVATE KEY|DTS_KEY_[A-Z0-9_]+\s*=)")


class BundleError(Exception):
    """Entrée absente/corrompue ou secret détecté : aucun bundle n'est produit."""


def _walk_keys(o, path=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield f"{path}/{k}", str(k)
            yield from _walk_keys(v, f"{path}/{k}")
    elif isinstance(o, list):
        for i, v in enumerate(o[:5000]):
            yield from _walk_keys(v, f"{path}[{i}]")


def assert_no_secrets(files: dict[str, bytes]) -> None:
    """Contrôle bloquant : noms de fichiers, noms de champs JSON et en-têtes de clés PEM / variables DTS_KEY_*."""
    bad = []
    for name, data in files.items():
        if FORBIDDEN_NAMES.search(name):
            bad.append(f"nom de fichier interdit : {name}")
        if name.endswith(".json"):
            try:
                for p, k in _walk_keys(json.loads(data)):
                    if FORBIDDEN_JSON_KEYS.match(k):
                        bad.append(f"champ interdit {p} dans {name}")
            except (ValueError, UnicodeDecodeError):
                bad.append(f"JSON illisible : {name}")
        if name.endswith((".json", ".md", ".py", ".txt", ".jsonl", ".csv", ".yaml")) and FORBIDDEN_TEXT.search(data.decode("utf-8", "ignore")):
            bad.append(f"motif de secret dans {name}")
    if bad:
        raise BundleError("Secret potentiel détecté — export refusé : " + " ; ".join(bad[:5]))


def _read(root: Path, rel: str) -> bytes | None:
    p = (root / rel).resolve()
    try:
        p.relative_to(root.resolve())
    except ValueError:
        return None
    return p.read_bytes() if p.is_file() and p.stat().st_size > 0 else None


def _readme(info: dict) -> str:
    return f"""# DeepTradeSim — Audit Bundle (vérification indépendante du ledger)

Archive générée le {info['generated']} à partir des fichiers réels du projet (aucune valeur fabriquée).

## Ce que contient cette archive
| Fichier | Rôle |
|---|---|
| `chain.json` | Registre complet : {info['blocks']} blocs, {info['transactions']} transactions signées (Ed25519), format `deeptradesim-chain/1`. |
| `public_keys.json` | Registre des clés **publiques** des {info['signers']} signataires (agents, autorité, migration, moteur de backtest). |
| `genesis_hash.txt` | Hash de référence du bloc Genesis : `{info['genesis']}` |
| `reference_hashes.json` | Hauteur et hash de tête de référence (source : {info['head_source']}), SHA-256 de `chain.json` et de `public_keys.json`. |
| `audit_proofs.json` | {info['n_proofs']} preuves d'inclusion de Merkle (transaction → racine → en-tête de bloc → signature du bloc). |
| `verification_report.json` | Rapport produit à la génération par `verify_ledger.py` sur CES fichiers (résultat : **{info['result']}**). |
| `verify_ledger.py` | Script **autonome** (bibliothèque standard Python 3.9+, sans Streamlit, sans le code du projet). |
| `sources/` | {info['n_sources']} fichier(s) source dont l'empreinte SHA-256 est enregistrée dans la chaîne (transactions `REPORT_HASH`){info['sources_note']}. |
| `live_replay/chain_live_replay.json` | Seconde chaîne (rejeu en direct de la stratégie) dont les transactions sont signées par les agents eux-mêmes ; vérifiée avec les mêmes clés. |
| `docs/` | Rapport Étape 7 et résultats de l'Étape 7 (lecture). |
| `MANIFEST.json` | SHA-256 et taille de chaque fichier de l'archive. |

**Aucune clé privée, aucun mot de passe ni secret n'est inclus** (contrôle bloquant à la génération). La vérification n'en a pas besoin.

## Vérifier (3 commandes)
```bash
unzip {BUNDLE_NAME}.zip && cd {BUNDLE_NAME}
python verify_ledger.py                 # vérification complète ; code de sortie 0 = PASS, 1 = FAIL
python verify_ledger.py --json mon_rapport.json   # + rapport JSON
```
Moteur de signatures : si le paquet `cryptography` est installé il est utilisé (≈ 2 s) ; sinon le vérificateur Ed25519 en Python pur est utilisé
automatiquement (≈ 25 s à 1 min). `--pure-python` force ce dernier (aucune dépendance du tout).

## Contrôles effectués
1. Intégrité des fichiers de l'archive (`MANIFEST.json`).
2. Registre de clés de la chaîne == `public_keys.json` ; les signatures sont vérifiées avec les clés **épinglées**.
3. Genesis : hash recalculé == `genesis_hash.txt`.
4. Chaque bloc : index, `previous_hash`, hash d'en-tête, racine de Merkle, `tx_count`, hash et signature Ed25519 de chaque transaction,
   signature du proposeur, autorité du proposeur, politique « signataire autorisé par type », doublons, quorum si exigé.
5. Ancrage de la tête (hauteur + hash) sur `reference_hashes.json`.
6. Preuves de Merkle (`audit_proofs.json`).
7. Chaîne héritée de l'Étape 5 (`sources/outputs/multi_agent/base_auto/ledger.jsonl`) ↔ transactions migrées.
8. Empreintes SHA-256 des fichiers de `sources/` ↔ transactions `REPORT_HASH` de la chaîne.

Chaque contrôle est rapporté `PASS`, `FAIL` ou `SKIP` (non réalisable car un fichier optionnel manque) ; un `SKIP` n'est jamais un succès caché.

## Tester la détection de falsification
Modifiez un octet d'une valeur dans `chain.json` (par exemple un `predicted_return` ou un prix d'exécution), relancez `python verify_ledger.py` :
le résultat devient `FAIL`, avec le bloc fautif et le code d'anomalie (`BAD_MERKLE_ROOT`, `BAD_TX_SIGNATURE`, `BAD_HASH`, `BAD_PREV_HASH`…).
(`MANIFEST.json` signale aussi le fichier modifié.)

## Limites — à lire avant de conclure
* La chaîne est **permissionnée** et **vérifiée localement** : mode mono-autorité (`authority1`), **quorum 0** — elle garantit l'**intégrité** et
  l'**authenticité** des enregistrements, **pas un consensus distribué**. Ce n'est ni un réseau public, ni un testnet/mainnet, et elle n'est
  accessible à aucune vérification **à distance** : la vérification se fait sur cette archive, en local.
* Les clés publiques et le hash Genesis de cette archive ne forment une racine de confiance **indépendante** que si vous les comparez à une copie
  reçue par un autre canal. Empreintes à comparer :
  * SHA-256 de `public_keys.json` : `{info['keys_sha']}`
  * hash Genesis : `{info['genesis']}`
  * hash de tête : `{info['head']}` (hauteur {info['blocks']})
* Un bloc ne prouve que **ce qui a été enregistré** (décisions, ordres, empreintes de fichiers) ; il ne prouve pas la qualité scientifique des résultats
  (jeu de Test déjà consulté, un seul actif, un seul trade clôturé : voir le dashboard et `docs/`).
* Les payloads sont compacts : la chaîne contient des `payload_hash` ; les fichiers volumineux ne sont pas on-chain. Les fichiers de `sources/` permettent de
  recalculer les empreintes enregistrées.
"""


def build_bundle(root: Path, full: bool = False) -> tuple[dict[str, bytes], dict]:
    """Retourne ({chemin dans l'archive: contenu}, informations). Lève BundleError si une entrée indispensable manque ou est corrompue."""
    root = Path(root)
    chain_b = _read(root, CHAIN)
    if chain_b is None:
        raise BundleError(f"{CHAIN} introuvable ou vide : impossible de construire le bundle (rien n'est fabriqué).")
    try:
        chain = json.loads(chain_b)
        blocks = chain["blocks"]
        registry = chain["registry"]
        assert blocks and isinstance(registry, dict)
    except (ValueError, KeyError, AssertionError, UnicodeDecodeError):
        raise BundleError(f"{CHAIN} corrompu ou de structure inattendue.") from None
    omitted: list[str] = []
    files: dict[str, bytes] = {"chain.json": chain_b}
    reg_b = _read(root, REGISTRY)
    reg_file = json.loads(reg_b) if reg_b else {}
    if reg_file and reg_file.get("registry") != registry:
        raise BundleError("registry.json ≠ registre embarqué dans chain.json : incohérence, export refusé.")
    keys = {"format": PUBLIC_KEYS_FORMAT, "network_id": chain.get("network_id"), "authorities": chain.get("authorities"), "registry": registry,
            "note": "Clés PUBLIQUES Ed25519 (hex) uniquement."}
    files["public_keys.json"] = json.dumps(keys, indent=2, ensure_ascii=False).encode()
    genesis = V.hash_obj(V.header_of(blocks[0]))
    if reg_file.get("genesis_hash") and reg_file["genesis_hash"] != genesis:
        raise BundleError("Hash Genesis recalculé ≠ genesis_hash de registry.json : export refusé.")
    files["genesis_hash.txt"] = (genesis + "\n").encode()
    proofs_b, res_b = _read(root, PROOFS), _read(root, RESULTS)
    proofs = json.loads(proofs_b) if proofs_b else None
    if proofs_b:
        files["audit_proofs.json"] = proofs_b
    else:
        omitted.append(PROOFS)
    head, head_source = blocks[-1]["hash"], "tête de chain.json (aucune référence indépendante disponible)"
    try:
        anchored = json.loads(res_b)["onchain"]["anchored_head"] if res_b else None
    except (ValueError, KeyError, TypeError):
        anchored = None
    if anchored:
        head, head_source = anchored, "ancrage de l'Étape 7 (results.json › onchain.anchored_head)"
    elif proofs and proofs.get("head_hash"):
        head, head_source = proofs["head_hash"], "audit_proofs.json (head_hash)"
    ref = {"format": "deeptradesim-reference-hashes/1", "genesis_hash": genesis, "head_hash": head, "height": proofs.get("chain_height") if proofs else len(blocks),
           "head_hash_source": head_source, "chain_json_sha256": hashlib.sha256(chain_b).hexdigest(), "public_keys_sha256": hashlib.sha256(files["public_keys.json"]).hexdigest()}
    files["reference_hashes.json"] = json.dumps(ref, indent=2, ensure_ascii=False).encode()
    # fichiers sources enregistrés dans la chaîne (REPORT_HASH)
    regs = [t["payload"] for b in blocks for t in b["transactions"] if t.get("tx_type") == "REPORT_HASH"]
    skipped_big = 0
    for p in regs:
        rel = p.get("path", "")
        data = _read(root, rel) if rel and not rel.startswith(("/", "..")) else None
        if data is None:
            omitted.append(rel); continue
        if len(data) > SMALL_LIMIT and not full:
            skipped_big += 1; omitted.append(f"{rel} (> {SMALL_LIMIT // 1000} ko ; --full pour l'inclure)"); continue
        files[f"sources/{rel}"] = data
    live = _read(root, "outputs/blockchain/chain_live_replay.json")
    if live is not None:
        files["live_replay/chain_live_replay.json"] = live
    else:
        omitted.append("outputs/blockchain/chain_live_replay.json")
    for src, dst in DOCS.items():
        d = _read(root, src)
        if d is not None:
            files[dst] = d
        else:
            omitted.append(src)
    files["verify_ledger.py"] = (Path(V.__file__)).read_bytes()
    assert_no_secrets(files)
    # rapport de vérification : produit en exécutant réellement le script sur les fichiers de l'archive
    with tempfile.TemporaryDirectory() as td:
        stage = Path(td)
        for n, d in files.items():
            (stage / n).parent.mkdir(parents=True, exist_ok=True)
            (stage / n).write_bytes(d)
        report = V.verify_all(json.loads(files["chain.json"]), json.loads(files["public_keys.json"]), genesis, proofs, ref,
                              stage / "sources/outputs/multi_agent/base_auto/ledger.jsonl", stage / "sources")
    # chaînes supplémentaires (rejeu en direct) : mêmes clés épinglées
    if "live_replay/chain_live_replay.json" in files:
        chk = V.verify_extra_chain(json.loads(files["live_replay/chain_live_replay.json"]), json.loads(files["public_keys.json"]), genesis, "chain_live_replay")
        report["issues"] += [{**i, "chain": "chain_live_replay"} for i in chk.pop("issues", [])]
        report["checks"].append(chk)
        if chk["status"] == "FAIL":
            report["result"] = "FAIL"
    files["verification_report.json"] = json.dumps(report, indent=2, ensure_ascii=False).encode()
    info = {"generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"), "blocks": len(blocks), "transactions": report["stats"]["transactions"],
            "signers": len(registry), "genesis": genesis, "head": blocks[-1]["hash"], "head_source": head_source, "n_proofs": len(proofs["proofs"]) if proofs else 0,
            "result": report["result"], "n_sources": sum(1 for n in files if n.startswith("sources/")), "keys_sha": ref["public_keys_sha256"],
            "sources_note": f" ; {skipped_big} fichier(s) volumineux non inclus (`--full`)" if skipped_big else "", "omitted": omitted, "report": report}
    files["README_VERIFICATION.md"] = _readme(info).encode()
    man = {"format": "deeptradesim-audit-bundle-manifest/1", "generated_utc": info["generated"],
           "files": {n: {"sha256": hashlib.sha256(d).hexdigest(), "size": len(d)} for n, d in sorted(files.items())}}
    files["MANIFEST.json"] = json.dumps(man, indent=2, ensure_ascii=False).encode()
    assert_no_secrets({"MANIFEST.json": files["MANIFEST.json"], "README_VERIFICATION.md": files["README_VERIFICATION.md"]})
    return files, info


def zip_bytes(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(f"{BUNDLE_NAME}/{n}", date_time=(2026, 1, 1, 0, 0, 0)), d, zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def write_bundle(root: Path, out_dir: Path, full: bool = False) -> dict:
    """Écrit le dossier ET le zip dans `out_dir` (jamais dans outputs/ ni dans le projet lu)."""
    files, info = build_bundle(root, full)
    out_dir = Path(out_dir)
    base = out_dir / BUNDLE_NAME
    for n, d in files.items():
        (base / n).parent.mkdir(parents=True, exist_ok=True)
        (base / n).write_bytes(d)
    (out_dir / f"{BUNDLE_NAME}.zip").write_bytes(zip_bytes(files))
    info["folder"], info["zip"] = str(base), str(out_dir / f"{BUNDLE_NAME}.zip")
    return info


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Construit l'Audit Bundle DeepTradeSim.")
    ap.add_argument("--root", default=".")
    ap.add_argument("--out", default="audit_bundle_export")
    ap.add_argument("--full", action="store_true", help="inclut aussi les fichiers sources volumineux (autres ledgers de l'Étape 5)")
    a = ap.parse_args(argv)
    try:
        info = write_bundle(Path(a.root), Path(a.out), a.full)
    except BundleError as e:
        print(f"ERREUR : {e}")
        return 2
    print(f"Bundle écrit : {info['folder']} et {info['zip']}\nVérification à la génération : {info['result']} · omis : {info['omitted'] or 'rien'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
