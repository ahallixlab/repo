# 09 — Audit d'immuabilité, trading quotidien et validation (DeepTradeSim) — 2026-11-27

> Simulation à argent virtuel. Aucun résultat ci-dessous n'est un gain réel. **Verdict final : stratégie NON VALIDÉE (voir §8).** Intégrité blockchain : corrigée et testée, avec des limites documentées (§3).

## 1. Périmètre et règles respectées
* Aucun bloc, aucune transaction, aucun résultat de backtest historique n'a été modifié : **0 fichier de résultat/historique modifié** (comparaison SHA-256 avec l'archive d'origine, §9). 167 fichiers sont scellés par l'ancre baseline.
* Le modèle (GRU, 3 graines), le scaler, θ (D5 = 0,30 %), les frais (0,1 %) et le slippage (0,05 %) sont **figés** ; aucun paramètre n'a été ajusté sur le Test.
* Les données du 2026-09-28 au 2026-11-25 sont traitées dans le **segment live** (blocs 984+), séparées de l'historique (blocs 0–982).

## 2. Vulnérabilités constatées (avant correction) et correctifs
| # | Constat (testé par exécution sauf mention) | Correction | Fichier |
|---|---|---|---|
| V1 | Aucune ancre indépendante exploitée : registre/genesis stockés à côté de `chain.json` ; réécriture totale avec clés de l'attaquant non détectée | **C1** `anchors.log` chaîné par hash + épinglage externe (`DTS_EXTERNAL_ANCHOR`) | `src/blockchain/integrity.py` |
| V2 | Troncature de la queue non détectée | **C1** contrôle du préfixe de chaîne contre *toutes* les ancres | idem |
| V3 | `load_chain` charge un fichier falsifié sans erreur | **C2** vérification à la lecture par défaut (`verify=True`) | `persistence.py` |
| V4 | `Blockchain.verify()` ne contrôle pas l'autorité du proposeur (lecture du code) | **C3** autorités contrôlées | `blockchain.py` |
| V5 | Doublons inter-blocs, nonce, `event_date`/`timestamp` non contrôlés (lecture du code) | **C3** `strict_extra_issues` (FAIL dans le segment live) | `integrity.py` |
| V6 | `save_chain` réécrit tout le fichier ; pas de verrou | **C4** segment JSONL append-only, verrou, `fsync`, tête disque = tête mémoire | `integrity.py` |
| V7 | Ledgers legacy (3 908 blocs) : modification + recalcul non détectés | **C5** têtes + SHA-256 des fichiers ancrés | `integrity.py` |
| V8 | L'historique est un **rejeu** (horodatages de bloc sur ~2,5 s) | **C6** `run_kind` obligatoire dans chaque bloc live | `integrity.py`, `daily_pipeline.py` |
| V9 | `load_or_generate` crée une nouvelle identité en silence | **C7** génération interdite si chaîne existante ; rotation explicite | `signatures.py`, `system.py` |
| V10 | `blocks` mutable (Python) | **C8** `blocks_snapshot()` (copie profonde) — hygiène, pas sécurité | `blockchain.py` |
| V11 | Tests blockchain absents de l'archive ; « 184 passed » non reproductible | **C9** 28 nouveaux tests + porte d'intégrité à chaque run | `tests/test_blockchain_integrity.py` |

## 3. Immutabilité logique vs résistance au fichier — limites assumées
* **Logique (application)** : l'API n'a ni update ni delete ; un ancien bloc est rejeté ; toute modification est **détectée** à la vérification. Python ne peut pas l'*interdire* (objets mutables).
* **Fichier sur disque** : détectée pour tout acteur **sans** les clés et **sans** accès à l'ancre externe. Testé : modification de transaction, suppression, réordonnancement, troncature, modification + recalcul sans clés.
* **Pire cas testé** (détenteur des clés v2 qui recalcule et re-signe tout *et* reconstruit `anchors.log`) : **non détecté en interne** (`IN_PROJECT_ONLY`), **détecté dès qu'un épinglage externe existe** (`test_insider_rewrite_…`). Une ancre dans le projet n'est donc **pas** indépendante : il faut copier le hash de la dernière ancre **hors du projet** (autre dépôt/machine/e-mail) à chaque run.
* **Rotation de clés** : les clés privées d'origine (`keys/`) et la chaîne de continuation de 174 blocs sont **introuvables** (ni dans le ZIP, ni dans les fichiers fournis). Rien n'a été reconstruit à leur place. Le segment live utilise un registre v2 déclaré par une transaction `KEY_ROTATION`, **non authentifiée** par les anciennes clés (impossible) : elle n'est attestée que par l'ancre externe.
* **Reproductibilité** : rejouer le notebook 05 redonne les mêmes décisions mais des flottants différant de ~1e-10 : les hashes des ledgers legacy changent. L'historique doit donc être **conservé et ancré, jamais recalculé**.

## 4. Audit des 8 transactions et entonnoir 976 décisions → 8 ordres
Les 8 fills ont été **recalculés indépendamment** depuis l'Open brut (prix = Open×(1±0,0005), frais = 0,1 % du notionnel, slippage, cash, actions) : **8/8 exacts**, dates d'exécution = séance suivante, identiques à `trades.csv` et aux 8 `ORDER_SUBMITTED` de la chaîne.

| Étape | Nombre | Cause |
|---|---|---|
| Décisions | 976 | 1 par séance, 2022-11-03 → 2026-09-25 |
| HOLD | 936 (95,9 %) | prévision r̂ ≤ θ = 0,30 % : seulement 4,0 % des prévisions dépassent θ (max 0,51 %) |
| Signaux non-HOLD | 40 (39 BUY, 1 SELL) | r̂ < −θ une seule fois (0,10 %) |
| BUY rejetés par le risque | 32 | `PLAFOND_EXPOSITION_MAX` : exposition > 50 % depuis 2024-08-09 (position acquise à ~46 $, cours ×2) ; tous après 2025-02-13 |
| BUY réduit (MODIFIED) | 1 | 217 → 32 au contrôle, 29 au prix réel |
| Ordres exécutés | 8 = 7 BUY + 1 SELL | 6 BUY approuvés + 1 réduit + 1 SELL |

Le système est donc presque toujours **HOLD** et **bloqué à ~70 % d'exposition** : il n'a vendu qu'une fois (cycle 2023-11-16).

## 5. Données Cisco
CSV fourni : 6 766 lignes, 2000-01-03 → 2026-11-25 ; pas de doublon, de valeur manquante, de High<Low, de volume ≤ 0 ; Open/High/Low/Close/Volume identiques au CSV du projet (écart max 5×10⁻⁸). 41 séances nouvelles (2026-09-30 → 2026-11-25) ajoutées **append-only** dans `data/live/CSCO_live_extension.csv` ; `data/raw/CSCO_dataset.csv` n'est pas modifié. `Adj Close` n'est jamais utilisé (il se recalcule à chaque dividende). Le 2026-11-26 (Thanksgiving) est fermé.
**Écart à la demande** : l'historique blockchain commence le 2022-11-03, pas le 2022-01-01. Les séances 2022-01-01 → 2022-11-02 appartiennent à la **validation** (utilisée pour choisir les modèles) ; les enregistrer comme décisions quotidiennes serait un rétro-remplissage *in-sample*. Elles n'ont pas été ajoutées ; possible sur demande, marquées `IN_SAMPLE_REPLAY`.

## 6. Pipeline quotidien (`src/daily_pipeline.py`, `src/run_daily.py`, notebook `05_…/09_daily_trading.ipynb`)
Porte d'intégrité (arrêt au moindre FAIL) → données → features sur `prix[date ≤ t]` uniquement (testé : un futur saboté ne change rien) → modèle gelé (reproduit les prévisions historiques à 4×10⁻¹¹) → décision → risque → exécution simulée → blocs → ancre. Un ordre dont l'Open n'existe pas encore reste **EN ATTENTE** et est exécuté au run suivant. Cohérence prévision → décision → ordre → portefeuille → chaîne vérifiée (0 incohérence ; `events.jsonl` rapproché des `payload_hash` on-chain). La porte a été ajoutée en tête des notebooks 05, 06, 07 (non ré-exécutés dans le dossier de production).
Classement : 84 cycles `REPLAY_FORWARD` (les données existaient déjà), 2 cycles `LIVE_DAILY` (décision du 2026-11-25 enregistrée avant l'Open du 2026-11-27, **HOLD** : r̂ = 0,235 % < θ). **Aucun trade réel-live n'existe encore.**

## 7. Résultats réels (frais et slippage inclus)
| Période | Stratégie | Buy & Hold (sans frais) |
|---|---|---|
| Backtest historique 2022-11-04 → 2026-09-28 (déjà consulté) | **+64,4 %**, Sharpe 0,96, MDD −13,2 %, 8 ordres, frais+slippage 106,8 $ | +139,0 %, Sharpe 0,98, MDD −22,6 % |
| Même stratégie prolongée jusqu'au 2026-11-25 | **+47,9 %** | **+104,9 %** |
| Fenêtre vierge 2026-09-28 → 2026-11-25, suite de la stratégie | **−10,1 %**, MDD −16,5 %, 0 ordre | −14,4 %, MDD −22,8 % |
| Fenêtre vierge, départ 100 000 $ | **−7,7 %**, MDD −8,1 %, 8 achats, 0 vente, frais 52,90 $, slippage 26,44 $ | −14,4 % |
Le portefeuille « départ à froid » reproduit exactement (cash 47 043,72 $, 496 actions) la session précédente. Sharpe sur 42 séances : sans valeur statistique.

## 8. Diagnostic et verdict
**Verdict : NON VALIDÉ.** Le rendement net historique est positif en valeur absolue, mais (i) il est inférieur de ~57 points au Buy & Hold, (ii) la fenêtre vierge est négative, (iii) rien ne démontre un pouvoir prédictif.
Causes (chiffres de `forecast_quality.json`, `robustness/`, `alpha_beta.csv`) :
1. **Le modèle prédit surtout la dérive** : 88 % de prévisions positives, moyenne +0,10 %/jour ; R² hors-échantillon vs baseline zéro = 0,30 % (gain MSE non significatif) ; IC de Pearson 0,032 (p = 0,31) ; précision directionnelle 53,8 % contre 53,3 % pour « toujours hausse » (p = 0,82).
2. **Les signaux d'achat ne battent pas le hasard** : 39 signaux, 48,7 % de hausse suivie, rendement moyen comparé au reste p = 0,65 ; fenêtre vierge : 11 signaux, 4 réussis, corrélation prévu/réalisé 0,011.
3. **Rendement = exposition au marché** : bêta 0,49, alpha 1,2 %/an (t = 0,36), exposition moyenne 38,5 %, et la règle simple « Rules-only » fait pareil (+68,6 %). Moins d'exposition = moins de perte en marché baissier, pas de compétence.
4. **Intervalle de confiance du Sharpe** [−0,04 ; 1,95] ; environ 4,2 ans d'observations seraient nécessaires pour la significativité.
5. **Seuil et risque mal adaptés** : θ (coût d'aller-retour, 0,30 %) dépasse l'écart-type des prévisions (0,10 %) → 96 % de HOLD ; plafond d'exposition fixe + cours doublé → 32 achats rejetés, position bloquée.
6. **Le jeu de test 2022-11 → 2026-09 est consulté** : il ne valide rien ; seules ~8 semaines sont vierges.
Améliorations **proposées, non appliquées** (justifiées par 1–6) : cible débarrassée de la dérive (excès de rendement) ; horizon plus long (5–20 j) pour que le signal dépasse les coûts ; seuil et taille indexés sur la dispersion des prévisions ; règle de rééquilibrage/réduction quand l'exposition dépasse le plafond ; variables exogènes (indice, secteur, taux, calendrier de résultats).
**Nouvelle expérimentation proposée (données distinctes)** : protocole **pré-enregistré** (hypothèses, métriques, critères d'arrêt, hash ancré sur la chaîne *avant* de regarder les données) ; panel de ~20–30 grandes capitalisations jamais utilisées, entraînement ≤ 2018, validation 2019-2021, **un seul** passage sur un test scellé ; critère de succès : IC significatif et rendement net > Buy & Hold ajusté du bêta (correction des comparaisons multiples) ; puis ≥ 6 mois de `LIVE_DAILY` avant tout verdict. Rien de cela n'a été exécuté.

## 9. Tests et exécutions réellement effectués
* `pytest tests` : **36 réussis** avec les clés du segment live (8 existants + 28 nouveaux) ; 32 réussis + 4 ignorés sans les clés. Couvre : SHA-256 indépendant, `previous_hash`, modification, suppression, réordonnancement, troncature, recalcul + ancre externe, API, persistance, clés, écritures concurrentes, doublons/nonce/antidatage, porte d'intégrité (modèle, backtest, `events.jsonl` modifiés), absence de look-ahead, modèle gelé.
* Notebooks ré-exécutés **dans une copie jetable** : 01, 02, 05, 06, 07, 08, 09 — sans erreur ; décisions, ordres, equity et métriques du backtest **identiques** à l'original. **03 (entraînement) et 04 (optimisation) non ré-exécutés** : ils réécriraient les checkpoints gelés.
* Fichiers modifiés (8) : `src/blockchain/{blockchain,persistence,signatures,system,transaction}.py` et 3 notebooks (cellules de garde ajoutées en tête, sorties conservées). Ajoutés (10) : `src/blockchain/integrity.py`, `src/daily_pipeline.py`, `src/live_data.py`, `src/run_daily.py`, `tests/test_blockchain_integrity.py`, `05_…/09_daily_trading.ipynb`, `data/live/CSCO_live_extension.csv`, `outputs/blockchain/anchors/anchors.log`, `outputs/blockchain/live/live_segment.jsonl`, `outputs/daily_live/events.jsonl` (+ ce rapport). Supprimés : uniquement des caches `__pycache__` obsolètes.
* **Tentatives invalidées avant livraison** : deux cérémonies d'initialisation du segment live ont été refaites (date de la transaction de rotation, puis ordre de traitement des expériences) après détection par les contrôles stricts. Elles concernaient uniquement le segment créé dans cette session, jamais l'historique ; leurs fichiers sont archivés, non supprimés.

## 10. Exploitation quotidienne
1. Garder `keys/` (clés v2, **hors dépôt**) et copier chaque jour le hash de la dernière ancre **hors du projet** (`python -m src.run_daily --verify --export-pin CHEMIN_HORS_PROJET/DTS_external_pin.json`, puis `DTS_EXTERNAL_ANCHOR`).
2. Chaque jour : exporter le CSV Yahoo complet, `DTS_NEW_CSV=… python -m src.run_daily --csv …` ou exécuter `09_daily_trading.ipynb`.
3. Ne ré-exécuter aucun notebook historique dans le dossier de production.
