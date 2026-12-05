# Étape 07 — Rapport Blockchain & audit décentralisé (généré depuis `outputs/blockchain/results.json`)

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
* Ledger Stage 5 `base_auto` : 3907 événements migrés, chaîne legacy valide = True, correspondance complète = **True**.
* Blockchain principale : **983 blocs**, **4913 transactions**, vérification complète = **True**.
* Rejeu live du backtest Stage 6 avec `DualLedger` : valeur finale 164447.906971 vs Stage 5 164447.906971 → identique = **True** ; ledger legacy OK = True, blockchain OK = True, erreurs d'audit = 0.
  (Prévisions rejouées depuis `decisions.csv`, car PyTorch/checkpoints ne sont pas exécutables dans l'environnement de génération ; le ledger Stage 5 migré, lui, provient du vrai modèle GRU.)
* Le ledger Stage 5 contient 3908 lignes contre 3907 pour le rejeu : une ligne `EXPERIMENT_STOPPED` supplémentaire écrite par le runner Stage 5 (hors moteur Stage 6). Aucun autre écart.

## 3. Falsifications (copies de la chaîne réelle)
| Attaque | Résultat | Codes |
|---|---|---|
| Modifier l'en-tête d'un bloc (métadonnée) | ✅ détecté | BAD_HASH |
| Modifier le payload d'une transaction | ✅ détecté | BAD_MERKLE_ROOT, BAD_TX_SIGNATURE |
| Modifier le prix d'exécution d'un fill | ✅ détecté | BAD_MERKLE_ROOT, BAD_TX_SIGNATURE |
| Modifier + recalculer Merkle et hash du bloc | ✅ détecté | BAD_BLOCK_SIGNATURE, BAD_PREV_HASH, BAD_TX_SIGNATURE |
| Remplacer une signature de transaction | ✅ détecté | BAD_TX_SIGNATURE |
| Falsifier previous_hash | ✅ détecté | BAD_HASH, BAD_PREV_HASH |
| Falsifier merkle_root | ✅ détecté | BAD_HASH, BAD_MERKLE_ROOT |
| Supprimer un bloc | ✅ détecté | BAD_INDEX, BAD_PREV_HASH |
| Réordonner deux blocs | ✅ détecté | BAD_INDEX, BAD_PREV_HASH |
| Changer le signataire d'une tx (politique) | ✅ détecté | BAD_MERKLE_ROOT, BAD_TX_SIGNATURE, UNAUTHORIZED_SIGNER |
| Réécriture + substitution de la clé publique | ✅ détecté | registre épinglé : clé substituée |

**Limite démontrée de la hash chain seule** : une modification naïve est détectée (True), mais un attaquant qui **recalcule tous les hash** après modification n'est **pas** détecté par l'AuditLedger (détecté = False). Sur la blockchain, la même réécriture échoue car elle exige les clés Ed25519 des rôles et de l'autorité (voir ligne « Modifier + recalculer Merkle et hash »).
Seul l'**ancrage externe** (tête de chaîne publiée/épinglée ailleurs, ici dans le contrat AuditRegistry ou dans le registre épinglé) protège contre un attaquant qui détient **toutes** les clés privées.

## 4. Performance (machine de génération, Python 3.13.18)
| Mesure | AuditLedger (legacy) | Blockchain |
|---|---|---|
| Événements / transactions | 3907 | 4913 (dont tx dérivées : ordre, portefeuille) |
| Construction (hors signature / signature incluse) | 204 ms | 2357 ms |
| Vérification complète | 40 ms | 901 ms (inclut 4913 signatures) |
| Taille fichier | 2.33 MB | 4.19 MB (×1.80) |
| Signature Ed25519 | — | 35 µs / signature |
| Vérification de signature (par tx) | — | 136 µs |
| Création d'un bloc (hash + Merkle + signature) | — | 0.11 ms |
| Taille de bloc moy. / max | — | 4269 / 6957 octets ; 5.0 tx/bloc (max 11) |
| Recherche par type | — | 0.74 ms (parcours linéaire) |

## 5. Réseau
* **Simulation multi-nœuds (1 processus)** : 3 nœuds, quorum 2, 980 blocs finalisés, cohérence = True, chaînes valides = True, divergences = 0. Tour de consensus moyen 7.6 ms (p95 12.1 ms). Panne de node3 : 151 blocs manqués, 151 rattrapés en 214 ms.
* **Multi-processus localhost** : MULTI-PROCESSUS localhost (3 processus Python, HTTP/JSON, 127.0.0.1) ; cohérent = True, tous valides = True, hauteurs finales {'node1': 4, 'node2': 4, 'node3': 4} (incluant kill + redémarrage de node3).

## 6. Smart contract
* EVM en mémoire (eth-tester + py-evm), bytecode compilé par solc 0.8.26 — PAS un testnet/mainnet public ; aucune transaction réelle
* Hash enregistrés/vérifiés : {'performance_metrics': True, 'equity_curve': True, 'backtesting_report': True, 'strategy_config': True} ; hash inconnu reconnu comme existant : False ; tête de chaîne ancrée : hauteur 983.
* **Déploiement testnet : non effectué** (aucun accès réseau/compte de test dans l'environnement).

## 7. Tests
* Suite Étape 07 : `67 passed in 9.79s`
* Suite exécutable complète (Étapes 1-7, hors 3 modules nécessitant PyTorch non installé ici) : `........................................................................ [ 78%]
........................................                                 [100%]
184 passed, 2 skipped in 14.35s`
* Les modules `test_models_training.py`, `test_sequences.py`, `test_stage4.py` n'ont **pas pu être collectés** (ModuleNotFoundError: torch) : non exécutés ici, code inchangé.

## 8. Preuves d'audit
`outputs/blockchain/audit_proofs.json` : 23 preuves d'inclusion (tx ↔ racine de Merkle ↔ en-tête ↔ signatures) ; vérification indépendante de la chaîne = **True**.
