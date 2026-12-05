# 01 — Cadrage du projet DeepTradeSim

## 1. Objectif
Construire, progressivement et de façon reproductible, un **environnement de simulation de trading virtuel** sur l'action Cisco Systems (ticker **CSCO**), avec prédiction par Deep Learning (LSTM/GRU), agents autonomes, backtesting, journal d'audit par hash chain et dashboard.

**Projet exclusivement pédagogique : aucun ordre réel, aucune connexion à un courtier, aucun argent réel.** Toute performance affichée sera une performance *simulée*, jamais présentée comme un résultat réel.

## 2. Périmètre de l'étape 1 (celle-ci)
Inclus :
- audit du fichier `CSCO_dataset.csv` (structure, qualité, cohérence financière) ;
- analyse exploratoire descriptive ;
- cadrage ML : cible, moment de décision / d'exécution, principe de découpage chronologique ;
- structure de projet minimale, `environment.yml`, carte prévisionnelle des chapitres du cours.

Exclus (étapes futures) : preprocessing sauvegardé, features, scalers, LSTM/GRU, agents, backtesting, blockchain, dashboard.

## 3. Hypothèses de travail
| # | Hypothèse | Statut |
|---|---|---|
| H1 | L'actif est bien l'action CSCO (et non du trafic réseau Cisco). | Cohérent avec les colonnes OHLCV et l'ordre de grandeur des prix ; **source non confirmée**. |
| H2 | Les prix sont des cours journaliers de bourse américaine. | Plausible (jours ouvrés, fermetures exceptionnelles cohérentes) ; non prouvé par le fichier. |
| H3 | `Adj Close` est ajusté des dividendes. | Cohérent avec des paliers trimestriels du ratio `Adj Close/Close` depuis 2011 ; non prouvé. |
| H4 | Un rendement log Open→Open sur une séance est une cible adaptée à une simulation exécutable. | **Recommandation**, à valider avec l'encadrant. |

## 4. Limites connues
- **Source non confirmée** : aucune métadonnée de provenance dans le fichier ; les noms de colonnes ne la prouvent pas.
- **Un seul actif, une seule trajectoire historique** : peu de régimes de marché, risque de surapprentissage au passé.
- **Biais de survie / de sélection** : CSCO est une entreprise qui a survécu et prospéré ; les résultats ne se généraliseront pas automatiquement à d'autres actions.
- **Pas de coûts réalistes inclus par défaut** (commissions, spread, slippage) : à modéliser explicitement à l'étape backtesting.
- **Anomalies de volume** sur quelques séances (voir `01_dataset_audit.md`).
- **Adj Close rétroactif** : les niveaux ajustés contiennent de l'information sur des dividendes postérieurs.
- Les lignes les plus récentes (2026) n'ont pas pu être comparées à une source externe.

## 5. Étapes futures proposées (non exécutées)
| Étape | Contenu |
|---|---|
| 2 | Preprocessing reproductible : features, cible, découpage Train/Val/Test sur la date de la cible, scaler ajusté sur Train. |
| 3 | Baselines statistiques simples (référence de comparaison). |
| 4 | Conception LSTM/GRU (PyTorch) : fenêtres, capacité du réseau. |
| 5 | Entraînement, validation, évaluation sur Test (une seule fois). |
| 6 | Système multi-agents (prédiction, stratégie, risque, exécution simulée). |
| 7 | Backtesting et portefeuille avec coûts. |
| 8 | Journal d'audit hash chain. |
| 9 | Dashboard de visualisation. |

Chaque étape se termine par : création des fichiers, vérification de leur existence, rapport de sauvegarde.
