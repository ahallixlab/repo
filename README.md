# DeepTradeSim — CSCO (trading strictement simulé)

Étape 02 : preprocessing (`src/`, `config/preprocessing.yaml`, `notebooks/02_preprocessing.ipynb`).

```bash
conda env update -f environment.yml --prune   # ou : conda env create -f environment.yml
conda activate deeptradesim
python -m src.preprocessing                   # régénère data/processed/*
python -m pytest -q                           # tests
jupyter notebook notebooks/02_preprocessing.ipynb
```

Cible par défaut : `log(Open[t+2]/Open[t+1])` (brute). Split 70/15/15 chronologique sur `target_date`. Scaler : RobustScaler, fit sur Train uniquement.

## Correction étape 02 — embargo (frontières temporelles)
Observations : Train 4 560 | Validation 976 | Test 976 | Embargo 2 (1 début de Validation, 1 début de Test), total 6 514.

| Partition | decision_date | target_date |
|---|---|---|
| Train | 2000-10-30 → 2018-12-14 | 2000-11-01 → 2018-12-18 |
| Embargo (Val) | 2018-12-17 | 2018-12-19 |
| Validation | 2018-12-18 → 2022-11-01 | 2018-12-20 → 2022-11-03 |
| Embargo (Test) | 2022-11-02 | 2022-11-04 |
| Test | 2022-11-03 → 2026-09-25 | 2022-11-07 → 2026-09-29 |

Assertions : `max(train.target_date) <= min(validation.decision_date)` (2018-12-18 <= 2018-12-18) et
`max(validation.target_date) <= min(test.decision_date)` (2022-11-03 <= 2022-11-03). Embargo minimal calculé sur les dates réelles : 1 séance.
Tests étape 02 après correction : 38 réussis, 0 échoué. Scaler (RobustScaler) réajusté sur le Train corrigé.

## Étape 03 — LSTM / GRU (PyTorch)
Code : `src/models/` (`sequences.py`, `lstm.py`, `gru.py`, `base.py`, `training.py`, `evaluation.py`) · config : `config/training.yaml` · notebook : `notebooks/03_lstm_gru_training.ipynb`.
Sorties : `models/{lstm,gru}/best_model.pt` (+ `config.json`) ; `outputs/training/` (historiques, prédictions, `metrics.csv`, graphiques, `selection.json`, `environment.json`).

```bash
conda env update -f environment.yml --prune   # installe pytorch-cpu (conda-forge) ; ou : pip install torch
conda activate deeptradesim
python -m pytest -q                           # étapes 02 + 03 (jeux synthétiques, quelques secondes)
jupyter notebook notebooks/03_lstm_gru_training.ipynb   # entraîne LSTM et GRU (CPU, ~1 min)
```
Fenêtre : 30 séances × 19 features. Target : `log(Open[t+2]/Open[t+1])` non scalée. Les lignes embargo servent d'historique d'entrée mais ne sont jamais des exemples. CUDA est détecté automatiquement (`device: auto`) avec repli CPU. Le Test n'est évalué qu'une fois, après sélection des checkpoints sur Validation (`outputs/training/selection.json`).

## Étape 04 — Optimisation (LSTM / GRU)
Code : `src/models/optimization.py`, `src/run_stage4_sweep.py` (campagne, reprenable), `src/run_stage4_final.py` (candidats finaux, diagnostic des gradients) · config : `config/optimization.yaml` · notebook : `notebooks/04_optimization.ipynb` · sorties : `outputs/optimization/`, `models/stage4/{lstm,gru}/` (les modèles de l'étape 03 dans `models/{lstm,gru}/` sont conservés).
```bash
python -m pytest -q                  # étapes 02 + 03 + 04
python -m src.run_stage4_sweep       # ~1 h sur 1 cœur CPU (84 entraînements) ; reprend s'il est interrompu
python -m src.run_stage4_final       # ~15 min
jupyter nbconvert --to notebook --execute --inplace notebooks/04_optimization.ipynb
```
Protocole : réglage sur la Validation uniquement (métrique commune = MSE Validation), 2 graines en campagne, 3 en finale ; le Test n'est lu qu'une fois, après `final_selection.json`. Résultat : l'optimisation ramène LSTM/GRU au niveau de la baseline Zero-return (par régularisation, prédiction quasi constante) sans la dépasser de façon significative.

## STEP 6 — BACKTESTING & PERFORMANCE EVALUATION
Évaluation quantitative du système multi-agents de l'étape 05 sur la période Test, avec les **vrais agents, checkpoints et `config/trading.yaml`** (inchangé). Simulation à argent virtuel. Rapport complet : `reports/06_backtesting_report.md` · notebook : `notebooks/06_backtesting.ipynb`.

### Architecture du moteur (`src/backtesting/`)
`BacktestEngine` (engine.py) enveloppe l'`AgentCoordinator` de l'étape 05 : PredictionAgent → StrategyAgent → RiskManagementAgent → [porte humaine] → ExecutionAgent → PortfolioSimulator, décision après la clôture de *t*, fill à l'Open de *t+1*. Il enregistre équité, décisions (une ligne/séance) et transactions. `metrics.py` (formules pures), `benchmarks.py` (Buy & Hold, Cash, exposition passive, « règles seules », placebo), `risk_analysis.py` (drawdowns, sensibilités, stress, bootstrap, alpha/bêta, qualité des prévisions), `reporting.py` (15 figures, rapport). Configuration d'évaluation : `config/backtesting.yaml` (annualisation 252, taux sans risque 0 % par défaut, grilles a priori).

### Métriques
Rendement (total, cumulé, CAGR, moyen, journaliers) ; risque (volatilité, drawdown max, Sharpe, Sortino, Calmar, VaR/CVaR 95 %) ; trading (nombre d'ordres, trades FIFO gagnants/perdants, win rate, profit factor, gain/perte moyens, durée de détention, frais, slippage, exposition). Cas indéfinis → NaN ; formules dans le rapport §4.

### Benchmarks (même période, mêmes coûts)
| Metric | DeepTradeSim | Buy & Hold | Cash |
|---|---|---|---|
| Total Return | 64.45 % | 138.96 % | 0 % |
| CAGR | 13.70 % | 25.22 % | 0 % |
| Volatility | 14.49 % | 26.44 % | 0 % |
| Sharpe Ratio | 0.958 | 0.982 | n/a |
| Sortino Ratio | 1.555 | 1.508 | n/a |
| Maximum Drawdown | −13.21 % | −22.60 % | 0 % |
| Number of Trades (ordres exécutés) | 8 | 1 | 0 |

Contrôles : exposition passive 50 % = +69.45 % ; « règles seules » (sans modèle) = +68.65 % ; variante LSTM = +43.79 %.

### Résultats expérimentaux et lecture honnête
Le moteur **reproduit exactement** l'étape 05 (164 447,91 $, 8 ordres, −13,21 %). Le rendement vient de l'**exposition moyenne (38,5 %) au marché haussier**, pas d'un pouvoir prédictif démontré : IC de Pearson 0,03, R² hors échantillon 0,3 %, alpha non significatif (t ≈ 0,36), placebo par décalage circulaire p ≈ 0,07 (non concluant). DeepTradeSim est **inférieur au Buy & Hold** en rendement, équivalent en Sharpe (écart dans le bruit du bootstrap), et ne bat pas un contrôle sans modèle.

### Risques identifiés
Drawdown de −13,2 % **en cours** (pic 2026-06-05, exposition ≈ 72 %, au-dessus de la limite de 50 % qui s'applique à l'ordre) ; sous l'eau ≈ 85 % du temps ; forte fragilité au seuil θ (θ = 0,5 % → 2 ordres, coûts ×2 → plus aucun ordre) ; 1 seul trade clôturé (statistiques par trade non significatives) ; pires fenêtres réelles −9,3 % (20 séances) et −10,7 % (60 séances).

### Limites
**Le Test a déjà été consulté** (étapes 3-4-5) : pas un échantillon vierge ; les données s'arrêtent à la fin du Test, donc **aucune période supplémentaire réellement inutilisée n'existe** (rien n'a été inventé). Un seul actif, long-only, dividendes non simulés, coûts proportionnels constants, pas de liquidation finale facturée, r_f = 0 par défaut, sensibilités descriptives (jamais utilisées pour choisir un paramètre).

### Instructions d'exécution
```bash
python -m pytest tests                 # 175 tests (127 étapes 02-05 + 48 étape 06)
python -m src.run_stage6               # ≈ 8 min : outputs/backtesting/*.csv + figures/ ; --quick pour un essai
python -c "from pathlib import Path; from src.backtesting.reporting import write_report; write_report(Path('.'))"   # régénère reports/06_backtesting_report.md
jupyter nbconvert --to notebook --execute --inplace notebooks/06_backtesting.ipynb    # RERUN_HEAVY=True pour tout recalculer
```
Sorties : `outputs/backtesting/{trades,equity_curve,performance_metrics,benchmark_comparison}.csv`, `decisions.csv`, sensibilités, stress, placebo, `figures/` (15 PNG). Nouveauté d'environnement : aucune dépendance projet ajoutée (scipy, matplotlib, PyTorch déjà requis).

## STEP 7 — BLOCKCHAIN INTEGRATION & DECENTRALIZED AUDIT
Rapport détaillé : `reports/07_blockchain_report.md` · notebook exécuté : `notebooks/07_blockchain.ipynb` · code : `src/blockchain/` · contrat : `contracts/AuditRegistry.sol` · sorties : `outputs/blockchain/` (`chain.json`, `audit_proofs.json`, `registry.json`, `results.json`, `figures/` 9 PNG, `reports/`).

### Vocabulaire — ce qui est (et n'est pas) livré
| Notion | Statut |
|---|---|
| Hash chain SHA-256 (`AuditLedger`, Stage 5) | Conservée, inchangée. **Ce n'est pas une blockchain** (aucune identité, aucune réplication) |
| Blockchain permissionnée | **Implémentée** : blocs, Merkle, Ed25519, persistance, vérification complète |
| Consensus | **PoA tourniquet + quorum de signatures (2/3)** ; validé en **simulation in-process** (3 nœuds) et avec **3 processus localhost** (HTTP/JSON) |
| Réseau distribué indépendant (multi-machines) | **NON réalisé** : pas de TLS, de découverte de pairs ni de test multi-machines |
| BFT | **NON garanti** : n=3/quorum 2 tolère 1 *panne*, pas 1 nœud malveillant ; pas de view-change ni de verrouillage de type Tendermint |
| Smart contract | Solidity écrit, compilé (solc 0.8.26), testé sur **EVM en mémoire** ; **aucun déploiement testnet/mainnet** |

### Architecture
`PredictionAgent → StrategyAgent → RiskManagementAgent → ExecutionAgent → PortfolioSimulator → DualLedger (AuditLedger legacy + BlockchainAuditLayer) → Blockchain → nœuds PoA`.
* `block.py`, `transaction.py` : bloc (index, timestamp, previous_hash, hash, transactions, merkle_root, metadata, signature de l'autorité, `commit_votes`) et transaction signée.
* `hashing.py` (SHA-256 sur JSON canonique), `merkle_tree.py` (racine + preuves d'inclusion), `signatures.py` (Ed25519, `KeyManager`), `validation.py` (codes d'erreur : BAD_INDEX, BAD_PREV_HASH, BAD_HASH, BAD_MERKLE_ROOT, BAD_TX_SIGNATURE, BAD_BLOCK_SIGNATURE, UNAUTHORIZED_SIGNER, …).
* `blockchain.py` (mempool, création de bloc, vérification, recherche), `persistence.py` (écriture atomique tmp + `os.replace` + fsync ; chargement avec registre de clés et genesis épinglés), `node.py` / `http_node.py` (nœuds, vote, commit, synchronisation, divergences), `audit_layer.py` (`DualLedger`, migration de l'ancien ledger, preuves, hash de rapports), `onchain.py` (interface EVM).
* Seuls des **résumés + empreintes SHA-256** (`payload_hash`) sont sur la chaîne ; les données détaillées restent dans les fichiers du projet.
* Tolérance aux pannes : le moteur de trading ne dépend jamais de la chaîne ; toute erreur est capturée et mise en file d'attente (`outputs/blockchain/pending_queue.jsonl`, `flush()` rejoue).
* Migration contrôlée : l'`AuditLedger` Stage 5 est vérifié, puis rejoué en transactions (signées par `migration` : la signature atteste la migration, pas l'authenticité d'origine) ; le fichier legacy n'est jamais modifié.

### Clés et secrets
Graine Ed25519 par rôle : variable d'environnement `DTS_KEY_<ID_MAJUSCULES>` (prioritaire) sinon `keys/<id>.key` (0600, `keys/` dans `.gitignore`). **Aucune clé privée n'est dans le code, la chaîne ni l'archive** ; seules les clés publiques sont dans `outputs/blockchain/registry.json`. Les clés sont générées automatiquement à la première exécution (`KeyManager`) ; pour rejouer la chaîne livrée à l'identique, il faut les clés d'origine (sinon régénérer : nouvelle chaîne, nouveau registre). Sauvegarde : hors dépôt, stockage chiffré.

### Résultats réels (cf. rapport)
* Chaîne principale : 983 blocs, vérification complète = True ; migration du ledger Stage 5 : 3907 événements, correspondance complète.
* Rejeu live du backtest Stage 6 avec `DualLedger` : valeur finale 164 447,91 $ **identique** à Stage 5/6.
* Falsification : 11/11 attaques détectées (modification de bloc/transaction/prix, recalcul de Merkle+hash, signature remplacée, previous_hash, suppression/réordonnancement, signataire non autorisé, substitution de clé publique). **Limite démontrée** : un attaquant qui recalcule tous les hash n'est pas vu par l'`AuditLedger` ; la blockchain l'est (signatures) sauf s'il détient *toutes* les clés ; seul un ancrage externe de la tête de chaîne protège alors.
* Performance (3907 événements legacy vs 4913 transactions) : construction 204 ms vs 2357 ms (signatures incluses) ; vérification 40 ms vs 901 ms ; taille 2.33 Mo vs 4.19 Mo (×1.80) ; création d'un bloc 0.11 ms ; Ed25519 35 µs/signature, 136 µs/vérification.
* Réseau simulé (1 processus) : 980 blocs finalisés, cohérence = True, tour de consensus moyen 7.6 ms ; panne de node3 : 151 blocs rattrapés en 214 ms.
* **Tests** : `outputs/blockchain/reports/pytest_blockchain.txt` (67 tests Étape 7) et `pytest_all_runnable.txt` (184 réussis, 2 ignorés, Étapes 1-7). Les 3 modules nécessitant PyTorch (`test_models_training`, `test_sequences`, `test_stage4`) n'ont **pas** pu être exécutés dans l'environnement de génération (PyTorch absent) ; code inchangé.
* Les prévisions du rejeu live proviennent de `decisions.csv` (pas d'inférence PyTorch dans l'environnement de génération) ; le ledger Stage 5 migré provient du vrai modèle GRU.

### Corrections apportées à l'existant (rétro-compatibles)
* `BacktestEngine` accepte un `ledger_factory` optionnel (défaut `None` = comportement Stage 6 inchangé) pour brancher le `DualLedger`.
* Consensus : l'anti-double-vote est désormais par (index, tour) ; après un échec de quorum, le tour suivant reprend au dernier tour voté (bug découvert à l'exécution du notebook).

### Limites
Simulation / processus locaux, pas de résilience réseau ni de sécurité de transport ; autorités et nœuds du notebook dans un même domaine de confiance ; PoA = confiance dans les autorités (pas de résistance Sybil) ; vérification O(n) ; coût de stockage ×1.8 ; recherche linéaire ; contrat non déployé sur un testnet.

### Commandes
```bash
pip install cryptography matplotlib pandas numpy pytest nbconvert ipykernel eth-tester py-evm web3          # contrat : bytecode précompilé (contracts/build), solc inutile à l’exécution
python -m pytest tests/test_bc_*.py -q                     # 67 tests Étape 7
python -m pytest tests -q                                  # suite complète (PyTorch requis pour 3 modules)
python -m src.run_stage7                                   # ~1 min : migration, rejeu live, falsifications, réseau, contrat, figures, preuves
python -c "from src.blockchain import report; report.main()"   # régénère reports/07_blockchain_report.md
jupyter nbconvert --to notebook --execute --inplace notebooks/07_blockchain.ipynb
```

## Étape 08 — Robustesse statistique (ajout)

Analyse **en lecture seule** des prévisions déjà produites : tests appariés (Diebold-Mariano, bootstrap par blocs) contre la baseline, test de la précision directionnelle contre « toujours haussier », analyse de puissance (combien de données pour détecter un gain donné) et inférence sur le Sharpe. N'altère aucun résultat des étapes 1 à 7.

```bash
python -m src.run_stage8            # écrit outputs/robustness/
python -m pytest tests/test_robustness.py
```
Rapport : `reports/08_robustness_report.md` · Notebook : `notebooks/08_robustness_analysis.ipynb` · Dashboard : page Deep Learning, onglet *Statistical Robustness*.

## Mise à jour quotidienne de la blockchain (ajout)
Une seule commande, depuis `PROJET_COMPLET` :
```bash
python scripts/run_daily_update.py --fetch --keys-dir <DOSSIER_CLES>        # télécharge les barres CSCO (yfinance) puis met à jour
python scripts/run_daily_update.py --csv nouvelles.csv --keys-dir <DOSSIER_CLES>   # ou CSV Yahoo / format projet
python scripts/run_daily_update.py --dry-run --csv nouvelles.csv --keys-dir <DOSSIER_CLES>   # plan seul, n'écrit rien
```
Flux : Market Data → Prediction → Strategy → Risk → Execution → Blockchain → Dashboard. Sans nouvelle séance : `NO_NEW_DATA`, aucun fichier modifié ; si une vérification échoue : retour arrière.

**Prérequis** : (1) les 10 clés privées v2, **hors du projet** (`--keys-dir` ou variables `DTS_KEY_<ID>`), jamais générées par l'outil ; (2) `pip install yfinance` pour `--fetch` (sinon `--csv`, qui doit contenir la dernière date déjà connue) ; (3) PyTorch (modèle gelé).
**Épinglage externe** : `python -m src.run_daily --keys-dir <DOSSIER_CLES> --export-pin <FICHIER_HORS_PROJET>` (ajoute une ancre à la chaîne), puis définir `DTS_EXTERNAL_ANCHOR=<fichier>` ; `--verify` doit alors afficher « indépendance de l'ancre — EXTERNAL ».
**Tests** : `DTS_TEST_KEYS=<DOSSIER_CLES> python -m pytest tests -q` (ajouter `DTS_TEST_PIN=<pin>` pour les tests d'ancre externe).
**Limites** : détecter une altération n'est pas l'empêcher ; la rotation de clés au bloc 983 n'est pas authentifiée par les anciennes clés ; sans pin hors projet l'ancre n'est pas indépendante ; provenances `REPLAY_HISTORIQUE`, `REPLAY_FORWARD`, `LIVE_DAILY` (seul `LIVE_DAILY` est enregistré avant l'Open d'exécution). Détails : `scripts/GUIDE_MISE_A_JOUR_QUOTIDIENNE.md`.
