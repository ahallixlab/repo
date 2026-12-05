# Étape 08 — Robustesse statistique et analyse de puissance

> **Nature de l'étape : AJOUT en lecture seule.** Elle relit des prévisions Test déjà produites (étapes 3 à 6), ne ré-entraîne aucun modèle et ne modifie aucun résultat, aucune configuration ni aucun fichier des étapes 1 à 7. Le Test ayant déjà été consulté, ces tests décrivent ce qui est **détectable** ; ils ne servent à sélectionner aucun modèle.

Reproduction : `python -m src.run_stage8` (sorties dans `outputs/robustness/`), notebook `notebooks/08_robustness_analysis.ipynb`, onglet **Statistical Robustness** de la page Deep Learning du dashboard, tests `tests/test_robustness.py`.

## 1. Question posée
Les écarts entre LSTM/GRU et la baseline « rendement nul » sont-ils statistiquement distinguables, et combien de données faudrait-il pour détecter une amélioration donnée ?

## 2. Méthode
- **Perte différentielle** `d_t = (y − 0)² − (y − ŷ)²` sur les 976 séances de Test (positif = le modèle fait mieux).
- **Test de Diebold-Mariano** (variance de Newey-West, retard 1, correction de Harvey-Leybourne-Newbold) et **IC 95 % par bootstrap circulaire par blocs** (2000 tirages, blocs de 20 séances, graine 20260801).
- **Baseline linéaire** : régression Ridge sur les 19 variables, régularisation choisie sur la **Validation** (α = 10⁵).
- **Précision directionnelle** : test binomial exact contre 50 % **et** contre la règle « toujours haussier ».
- **Puissance** : formule gaussienne pour un prédicteur calibré (`N ≈ z²(4 − 2r)/r`, r = gain relatif de MSE), vérifiée avec l'écart de pertes réel du GRU ; Sharpe : erreur standard de Lo (2002).

## 3. Résultats
| Modèle (vs baseline nulle) | Écart de MSE | IC 95 % | p (DM) | Verdict |
|---|---:|---|---:|---|
| GRU Étape 4 (système, 3 graines) | +0,30 % | [−0,64 ; +1,37] | 0,62 | Non distinguable |
| Ridge (19 variables) | +0,00 % | [−0,20 ; +0,20] | 0,99 | Non distinguable |
| Moyenne d'entraînement | −0,03 % | [−0,06 ; −0,00] | 0,07 | Non distinguable |
| GRU Étape 3 | −17,77 % | [−29,30 ; −9,38] | < 0,001 | Significativement moins bon |
| LSTM Étape 3 | −11,93 % | [−18,53 ; −6,26] | < 0,001 | Significativement moins bon |

- **Précision directionnelle du système : 53,76 %.** Significative contre 50 % (p = 0,021), mais **indiscernable** de « toujours haussier » (53,35 %, p = 0,82) : le modèle prédit « hausse » dans 88 % des cas et le marché monte 53 % du temps. Pearson 0,032 (p = 0,31), Spearman 0,011 (p = 0,73).
- **Sharpe 0,958** : IC 95 % [−0,04 ; 1,95] (Lo, i.i.d.) ; le bootstrap par blocs de l'étape 6 donne [0,08 ; 1,76]. Durée nécessaire pour rejeter SR = 0 : 4,2 ans, contre 3,9 ans observés.

### Puissance : combien de données ?
| Gain de MSE à détecter | Séances | Années | Équivalent en actions de 976 séances |
|---:|---:|---:|---:|
| 0,5 % | 6 263 | 24,9 | 6,4 |
| 1 % | 3 124 | 12,4 | 3,2 |
| 2 % | 1 554 | 6,2 | 1,6 |
| 5 % | 612 | 2,4 | 0,6 |

Le Test actuel (976 séances ≈ 3,9 ans) ne détecte que des améliorations d'environ **1,7 % (écart de pertes réel du GRU) à 3,2 % (prédicteur calibré)** du MSE.

## 3 bis. Référence à règles techniques et taux de réussite (ajout demandé par le cahier des charges)
Le cahier demande de comparer le système à « une stratégie simple fondée sur des règles techniques ». Le contrôle « règles seules » de l'étape 6 (achat à chaque séance) ne le remplit pas. Une règle **SMA 20 / SMA 50** (fixée a priori, jamais ajustée sur le Test) est donc exécutée par le **même moteur**, avec les mêmes frais, slippage, plafonds et dates d'exécution (`src/technical_baseline.py`).

| Stratégie | Capital final | Rendement | Sharpe | Drawdown max | Ordres | Coûts |
|---|---:|---:|---:|---:|---:|---:|
| DeepTradeSim (GRU) | 164 448 $ | +64,45 % | 0,958 | −13,21 % | 8 | 107 $ |
| Règle technique SMA 20/50 | 138 475 $ | +38,48 % | 0,818 | −9,11 % | 110 | 1 825 $ |
| Buy & Hold | 238 961 $ | +138,96 % | 0,982 | −22,60 % | 1 | 150 $ |

Taux de réussite (IC de Wilson à 95 %) : **win rate réalisé = 1/1** (un seul trade clôturé, +204 $, non significatif). Le « 7/7 » additionne ce trade et 6 lots encore ouverts, valorisés au dernier Open (≈ 106 $ contre 44,8–48,5 $ à l'achat) : c'est un gain **latent** dû à la hausse du marché, pas un taux de réussite réalisé ; son IC [65 % ; 100 %] est indicatif seulement (lots non indépendants, regroupés en 2 épisodes d'achat : avril et août 2024) ; signaux BUY suivis d'une hausse 19/39 = 48,7 % [34 % ; 64 %] ; règle SMA 69/97 = 71,1 % [61 % ; 79 %]. Les lots d'une même stratégie ne sont pas indépendants.

*Lecture :* DeepTradeSim fait mieux que la règle technique en rendement et en Sharpe (écart non significatif), au prix d'un drawdown plus élevé ; les deux restent très en dessous du Buy & Hold sur un marché haussier.

## 4. Interprétation
1. Aucun modèle profond ne se distingue de la baseline ; les modèles de l'étape 3 sont significativement moins bons (sur-ajustement), ce que l'optimisation de l'étape 4 corrige sans dépasser la baseline.
2. La précision directionnelle doit toujours être comparée à « toujours haussier », pas à 50 %.
3. Le Test actuel est **sous-dimensionné** pour détecter des gains réalistes (< 2-3 %). Plus de données (plusieurs actions indépendantes, historique plus long) améliorerait d'abord la **capacité à détecter** un avantage éventuel ; cela ne garantit pas qu'il existe.

## 5. Limites
- La formule gaussienne est une borne basse (queues épaisses : N plus grand) et suppose des séances indépendantes ; l'écart de pertes réel du GRU donne un ordre de grandeur plus favorable car ses prévisions sont proches de zéro.
- Seules les prévisions Test du système (GRU, 3 graines) et de l'étape 3 sont disponibles par séance ; les prévisions par graine de l'étape 4 n'ont pas été sauvegardées.
- Cette étape **n'ajoute aucune donnée** : aucune autre action n'est fournie dans le projet. Un jeu Test vierge, une validation walk-forward et un panier d'actions restent à réaliser avec de nouvelles données.
