"""Génère reports/07_blockchain_report.md à partir de outputs/blockchain/results.json (aucun chiffre saisi à la main)."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main():
    R = json.loads((ROOT / "outputs/blockchain/results.json").read_text()); B = R["benchmarks"]; bl, lg = B["blockchain"], B["legacy"]; N = R["network_simulation"]; P = R.get("network_processes", {})
    tests = (ROOT / "outputs/blockchain/reports/pytest_blockchain.txt").read_text().strip().splitlines()[-1]; allt = (ROOT / "outputs/blockchain/reports/pytest_all_runnable.txt").read_text().strip()
    lr, mc, oc, rw = R["live_replay"], R["migration_check"], R["onchain"], R["legacy_rewrite_attack"]
    tam = "\n".join(f"| {t['scenario']} | {'✅ détecté' if t['detected'] else '❌ NON détecté'} | {t['codes']} |" for t in R["tamper"])
    md = f"""# Étape 07 — Rapport Blockchain & audit décentralisé (généré depuis `outputs/blockchain/results.json`)

## 1. Ce qui a été réellement construit (et ce qui ne l'a pas été)
| Notion | Statut dans ce livrable |
|---|---|
| Hash chain SHA-256 (AuditLedger Stage 5) | **Conservée** telle quelle ; ce n'est **pas** une blockchain |
| Blockchain permissionnée (blocs, Merkle, Ed25519, persistance, vérification) | **Implémentée et testée** (`src/blockchain/`) |
| Consensus PoA tourniquet + quorum de signatures (2/3) | **Implémenté** ; validé en **simulation in-process** et en **3 processus localhost** |
| Réseau distribué indépendant multi-machines | **NON réalisé** (pas de TLS, découverte de pairs, ni test multi-machines) |
| Tolérance byzantine (BFT complet) | **NON garantie** à n=3 (un quorum 2/3 tolère 1 *panne*, pas 1 nœud malveillant) ; pas de view-change complet |
| Smart contract Solidity | **Écrit, compilé (solc 0.8.26), testé sur EVM en mémoire** ; **aucun déploiement testnet/mainnet** |

## 2. Données réelles utilisées
* Ledger Stage 5 `base_auto` : {mc['events_matched']} événements migrés, chaîne legacy valide = {mc['legacy_chain_valid']}, correspondance complète = **{mc['complete']}**.
* Blockchain principale : **{R['verification']['n_blocks']} blocs**, **{bl['transactions']} transactions**, vérification complète = **{R['verification']['ok']}**.
* Rejeu live du backtest Stage 6 avec `DualLedger` : valeur finale {lr['final_value']:.6f} vs Stage 5 {lr['stage5_final_value']:.6f} → identique = **{lr['identical_to_stage5']}** ; ledger legacy OK = {lr['legacy_ledger_ok']}, blockchain OK = {lr['blockchain_ok']}, erreurs d'audit = {len(lr['errors'])}.
  (Prévisions rejouées depuis `decisions.csv`, car PyTorch/checkpoints ne sont pas exécutables dans l'environnement de génération ; le ledger Stage 5 migré, lui, provient du vrai modèle GRU.)
* Le ledger Stage 5 contient {lr['legacy_events_stage5_file']} lignes contre {lr['legacy_events_live']} pour le rejeu : une ligne `EXPERIMENT_STOPPED` supplémentaire écrite par le runner Stage 5 (hors moteur Stage 6). Aucun autre écart.

## 3. Falsifications (copies de la chaîne réelle)
| Attaque | Résultat | Codes |
|---|---|---|
{tam}

**Limite démontrée de la hash chain seule** : une modification naïve est détectée ({rw['naive_edit_detected_by_hash_chain']}), mais un attaquant qui **recalcule tous les hash** après modification n'est **pas** détecté par l'AuditLedger (détecté = {rw['full_rehash_detected_by_hash_chain']}). Sur la blockchain, la même réécriture échoue car elle exige les clés Ed25519 des rôles et de l'autorité (voir ligne « Modifier + recalculer Merkle et hash »).
Seul l'**ancrage externe** (tête de chaîne publiée/épinglée ailleurs, ici dans le contrat AuditRegistry ou dans le registre épinglé) protège contre un attaquant qui détient **toutes** les clés privées.

## 4. Performance (machine de génération, Python {R['python']})
| Mesure | AuditLedger (legacy) | Blockchain |
|---|---|---|
| Événements / transactions | {lg['events']} | {bl['transactions']} (dont tx dérivées : ordre, portefeuille) |
| Construction (hors signature / signature incluse) | {lg['build_s']*1e3:.0f} ms | {bl['build_incl_sign_s']*1e3:.0f} ms |
| Vérification complète | {lg['verify_s']*1e3:.0f} ms | {bl['full_verify_s']*1e3:.0f} ms (inclut {bl['transactions']} signatures) |
| Taille fichier | {lg['file_bytes']/1e6:.2f} MB | {bl['file_bytes']/1e6:.2f} MB (×{B['storage_overhead_x']:.2f}) |
| Signature Ed25519 | — | {bl['sign_us']:.0f} µs / signature |
| Vérification de signature (par tx) | — | {bl['sig_verify_us_per_tx']:.0f} µs |
| Création d'un bloc (hash + Merkle + signature) | — | {bl['block_create_ms_mean']:.2f} ms |
| Taille de bloc moy. / max | — | {bl['avg_block_bytes']:.0f} / {bl['max_block_bytes']} octets ; {bl['avg_tx_per_block']:.1f} tx/bloc (max {bl['max_tx_per_block']}) |
| Recherche par type | — | {bl['search_s']*1e3:.2f} ms (parcours linéaire) |

## 5. Réseau
* **Simulation multi-nœuds (1 processus)** : {N['nodes']} nœuds, quorum {N['quorum']}, {N['blocks_finalized']} blocs finalisés, cohérence = {N['consistent']}, chaînes valides = {N['all_chains_valid']}, divergences = {len(N['divergences'])}. Tour de consensus moyen {N['round_ms_mean']:.1f} ms (p95 {N['round_ms_p95']:.1f} ms). Panne de node3 : {N['node3_blocks_missed']} blocs manqués, {N['node3_blocks_synced']} rattrapés en {N['node3_sync_seconds']*1e3:.0f} ms.
* **Multi-processus localhost** : {P.get('mode','non exécuté')} ; cohérent = {P.get('consistent')}, tous valides = {P.get('all_valid')}, hauteurs finales {P.get('final_height')} (incluant kill + redémarrage de node3).

## 6. Smart contract
{('* ' + oc['backend']) if oc.get('available') else '* Non disponible : ' + str(oc.get('reason'))}
* Hash enregistrés/vérifiés : {oc.get('verified')} ; hash inconnu reconnu comme existant : {oc.get('unknown_hash_exists')} ; tête de chaîne ancrée : hauteur {oc.get('anchored_height')}.
* **Déploiement testnet : non effectué** (aucun accès réseau/compte de test dans l'environnement).

## 7. Tests
* Suite Étape 07 : `{tests}`
* Suite exécutable complète (Étapes 1-7, hors 3 modules nécessitant PyTorch non installé ici) : `{allt}`
* Les modules `test_models_training.py`, `test_sequences.py`, `test_stage4.py` n'ont **pas pu être collectés** (ModuleNotFoundError: torch) : non exécutés ici, code inchangé.

## 8. Preuves d'audit
`outputs/blockchain/audit_proofs.json` : {R['audit_proofs']['n']} preuves d'inclusion (tx ↔ racine de Merkle ↔ en-tête ↔ signatures) ; vérification indépendante de la chaîne = **{R['audit_proofs']['all_valid_independent']}**.
"""
    (ROOT / "reports/07_blockchain_report.md").write_text(md); (ROOT / "outputs/blockchain/reports/stage7_summary.md").write_text(md); print("rapport écrit")


if __name__ == "__main__":
    main()
