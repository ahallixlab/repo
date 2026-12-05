# 10 — Blockchain logique unifiée et dashboard (2026-11-29)

## 1. État constaté au départ
La couche unifiée n'existait pas dans le projet (`dashboard/unified_chain.py` absent) : elle a été créée ici. Le dashboard explorait deux chaînes au choix, « principale » (`chain.json`) et « rejeu en direct » (`chain_live_replay.json`, ancien rejeu de l'étape 7), sans jamais afficher les blocs 983–1071 de `live_segment.jsonl`. Le pipeline (`src/daily_pipeline.py`, `src/blockchain/integrity.py`) n'a **pas** été modifié.

## 2. Ce qui a été fait
| Élément | Fichier | Contenu |
|---|---|---|
| Couche de lecture unifiée (lecture seule) | `dashboard/unified_chain.py` (nouveau) | Block 0 → 1071 : ordre et hashes d'origine conservés ; registre v1 pour 0–982, v2 pour 983+ ; provenance par bloc ; vérification bloc par bloc (index, `previous_hash`, SHA-256, Merkle, signatures, politique, nonce, horodatage, `event_date`, doublons), jonction des segments, ancres (chaînage, préfixe, SHA-256 de `chain.json`, ancre externe) |
| Branchement | `dashboard/blockchain_model.py`, `services.py`, `config.py` | clé `unified` (défaut), registre par bloc pour les preuves de transaction, falsification simulée sur la chaîne unifiée, exports avec les deux registres |
| Explorateur | `dashboard/views/blockchain.py` | une seule chaîne par défaut ; bandeau segments/rotation/limites ; provenance par bloc ; filtres agent, décision/statut, provenance, date, type, hash ; téléchargement des 3 fichiers |
| Overview | `dashboard/views/overview.py` | blocs, transactions, dernier bloc, dernière date, état de vérification, provenance, portefeuille du segment live |
| Multi-Agent | `dashboard/views/agents.py` | « Decision Ledger » : décisions des 4 agents lues dans la chaîne (HOLD et rejets inclus) |
| Navigation | `dashboard/app.py`, `config.py` | 5 sections principales ; Market Data et Research & Audit conservés comme annexes |
| Tests | `tests/test_unified_chain.py` (nouveau) | 25 tests |

## 3. Résultats réels
* Lecture unifiée : **1 072 blocs, 5 350 transactions**, indices 0–1071 continus ; 983 blocs registre v1, 89 blocs registre v2 ; provenance : 983 `REPLAY_HISTORIQUE`, 85 `REPLAY_FORWARD`, 4 `LIVE_DAILY`.
* Vérification complète : **PASS**, 6 421 signatures Ed25519 valides avec le registre propre à chaque segment ; contre-test : aucun bloc live ne se vérifie avec v1. Recoupement avec la porte d'intégrité du pipeline (`verify_ledger_strict`) : accord. Vos 3 fichiers uploadés sont **identiques** (SHA-256) à la chaîne courante.
* Décisions des agents : 4 262 événements (prédiction, stratégie, risque, exécution), **0 doublon** ; 1 062 décisions de stratégie dont HOLD, BUY et SELL ; 44 rejets de risque avec leur justification (ex. `PLAFOND_EXPOSITION_MAX`).
* Écart live « 86 décisions / 84 exécutions » : expliqué, **2 ordres du 2026-11-25 en attente** de l'Open du 2026-11-27 ; rien n'a été reconstruit.
* Tests : **61 réussis** (`pytest tests`) = 8 existants + 28 d'intégrité + 25 unifiés/dashboard. Ils couvrent modification, suppression, réordonnancement, troncature, mauvais registre, ancre externe, non-écriture, traçabilité des décisions, absence de doublons, rendu des 5 sections et des 2 annexes (Streamlit `AppTest`).
* SHA-256 avant/après : 408 fichiers de référence ; **401 inchangés**, 7 modifiés (tous dans `dashboard/`), 2 ajoutés, 0 supprimé. Les **159 fichiers protégés** (résultats de backtest, blockchain, modèles, données, config) sont **tous inchangés**. Sauvegarde du dashboard avant intervention conservée.

## 4. Limites (affichées dans le dashboard)
1. La rotation de clés au bloc 983 **n'est pas authentifiée par les anciennes clés** (perdues) : attestée par l'ancre seulement. Ce n'est pas une authentification complète.
2. Sans copie de l'ancre **hors du projet** (`DTS_EXTERNAL_ANCHOR`), un détenteur des clés v2 qui réécrit aussi `anchors.log` n'est pas détecté. Le contrôle est affiché « non épinglé ».
3. Détection ≠ impossibilité physique : les fichiers restent modifiables.
4. Blocs 0–982 : événements signés par l'outil `migration` (attestation d'enregistrement), pas par les agents ; horodatages de bloc non représentatifs. La chaîne ne porte pas de justification textuelle des décisions de stratégie (seulement l'action, la quantité proposée et le prix de référence) ; les motifs de rejet du risque y figurent.
5. Le rendu du dashboard a été testé sans navigateur (`AppTest`) : aucune exception, textes clés présents ; aucun contrôle visuel de la mise en page n'a été fait.
6. Les identifiants d'événement sont les `tx_hash` ; les références entre événements passent par `prediction_ref`/`payload_hash` et le couple (expérience, cycle).

## 5. Exploitation
`streamlit run dashboard/app.py` (depuis `PROJET_COMPLET`). Après chaque run quotidien (`python -m src.run_daily …`) le dashboard relit les fichiers (cache indexé sur leur SHA-256) et affiche les nouveaux blocs ; le bouton « Revérifier maintenant » relance la vérification.
