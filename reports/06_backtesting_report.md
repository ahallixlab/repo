# Étape 06 — Rapport de Backtesting & évaluation de performance (DeepTradeSim)

*Simulation à argent virtuel. Aucun ordre réel. Tous les chiffres ci-dessous sont lus dans `outputs/backtesting/*.csv` produits par `python -m src.run_stage6`.*

## 1. Résumé exécutif (lecture honnête)
- **Résultat brut** : DeepTradeSim (système multi-agents de l'étape 05, GRU ×3 graines, règles de `config/trading.yaml`) termine à **164,448 $** (**64.45 %**, CAGR 13.70 %, Sharpe 0.96, drawdown max -13.21 %) sur 976 séances de Test.
- **Face au Buy & Hold** : 138.96 % (CAGR 25.22 %, Sharpe 0.98, drawdown max -22.60 %). DeepTradeSim est **inférieur** en rendement ; son Sharpe est inférieur de 0.024, écart **non distinguable du bruit** (IC bootstrap 95 % de la différence de Sharpe DeepTradeSim − Buy & Hold : [-0.43 ; 0.38], contient 0, voir §8).
- **Origine du rendement** : exposition moyenne 38.51 % au marché haussier de CSCO, pas un pouvoir de prédiction démontré. Un contrôle **sans modèle** (« règles seules ») fait 68.65 % ; une exposition passive à 50 % fait 69.45 %. DeepTradeSim est en dessous du contrôle sans modèle en rendement.
- **Qualité des prévisions** : IC de Pearson 0.032, IC de Spearman 0.011, R² hors échantillon vs prévision nulle 0.30 %. Prévisions positives 88.32 % du temps (biais). Pouvoir prédictif **quasi nul**.
- **Test placebo** (prévisions décalées circulairement, 300 rejeux) : DeepTradeSim se classe au **93e percentile** (p unilatéral = 0.070). Indice faible, **non concluant** ; non corrigé des comparaisons multiples et sur un Test déjà consulté.
- **Conclusion** : on **ne conclut pas** que DeepTradeSim prend des décisions de trading pertinentes. Le système est prudent et réduit le drawdown, mais en grande partie parce qu'il est moins investi.

## 2. Protocole, données, validité temporelle
Données : CSCO, 2000-10-30 → 2026-09-25. Décision après la clôture de *t* (features ≤ *t*) ; exécution à l'Open de *t+1* (séance suivante du CSV brut, vérifié par test) ; valorisation à l'Open d'exécution.

| split | n | first_decision | last_decision | usage |
|---|---|---|---|---|
| train | 4560 | 2000-10-30 | 2018-12-14 | Ajustement des poids (étapes 3-4) |
| validation | 976 | 2018-12-18 | 2022-11-01 | Early stopping + sélection des hyperparamètres (étapes 3-4) |
| test | 976 | 2022-11-03 | 2026-09-25 | Évalué aux étapes 3-4, rejoué à l'étape 5 : DÉJÀ CONSULTÉ |
| embargo | 2 | 2018-12-17 | 2022-11-02 | Exclu (séparation temporelle) |

- **Le Test n'est PAS vierge** : il a été évalué aux étapes 3-4 puis rejoué à l'étape 5 (rapport Stage 5 §6, §11). Aucune règle ni aucun paramètre de cette étape n'a été optimisé sur le Test ; la sensibilité (§7) décrit la robustesse et ne sert jamais à choisir un paramètre.
- **Aucune période réellement inutilisée n'existe** : le Test est la FIN de l'historique (dernière décision 2026-09-25). La Validation a servi à l'early stopping et à la sélection d'hyperparamètres ; le Train a ajusté les poids. Aucune donnée n'a été inventée.
- *Diagnostic Validation* (contaminé par la sélection de modèle, **non utilisé pour conclure**) : DeepTradeSim 1.77 % (Sharpe 0.10, MDD -24.98 %) vs Buy & Hold 3.44 % (Sharpe 0.17, MDD -42.83 %).
- Absence de look-ahead testée : accès au marché limités à la date du cycle ; falsifier les features futures ne change aucune décision passée (tests §12).

## 3. Hypothèses de simulation (héritées de `config/trading.yaml`, hash SHA-256 `084155dfac172129…`, fichier **non modifié**)
Capital 100 000 $ ; frais 0,1 % du notionnel ; slippage 0,05 % (achat P(1+s), vente P(1−s)) ; long-only ; exposition max 50 % **appliquée à l'ordre** (la dérive des prix peut la dépasser : max observé 73.89 %) ; ordre max 20 000 $ ; BUY = 10 % du portefeuille ; seuil θ dérivé des coûts (D5) = 0,3000 %. Nouvelles hypothèses de l'étape 06 (`config/backtesting.yaml`) : 252 séances/an ; taux sans risque annuel **0%** (aucune série de taux dans le projet ; sensibilité à 2 % et 4 %) ; Cash sans intérêt ; Buy & Hold et exposition passive sans plafond d'ordre ; **aucune liquidation finale facturée** (stratégie et benchmarks valorisés au dernier Open) ; **dividendes non simulés** (prix bruts).

## 4. Formules
- Rendements : r₀ = V₁/V_init − 1 (coût d'entrée inclus) ; r_k = V_{k+1}/V_k − 1 ; Π(1+r) − 1 = rendement total. CAGR = (V_T/V₀)^(252/N) − 1.
- Volatilité = σ(r, ddof=1)·√252. Sharpe = moy(r − r_f,j) / σ(r − r_f,j) · √252, r_f,j = (1+r_f)^(1/252) − 1. Sortino = moy(r − MAR) / √moy(min(r − MAR, 0)²) · √252.
- Drawdown_t = V_t / max_{s≤t} V_s − 1 (le capital initial compte dans le pic). Calmar = CAGR / |MDD|.
- Trade = lot d'achat apparié FIFO à une vente ; P&L net = (P_vente − P_achat)·q − frais au prorata. Profit Factor = gains bruts / |pertes brutes|.
- Conventions : ratio indéfini → NaN (« n/a ») ; gains sans perte → ∞ ; aucune transaction → NaN.

## 5. Résultats et benchmarks
| Metric | DeepTradeSim | Buy & Hold | Cash |
|---|---|---|---|
| Total Return | 0.6445 | 1.3896 | 0.0000 |
| CAGR | 0.1370 | 0.2522 | 0.0000 |
| Volatility | 0.1449 | 0.2644 | 0.0000 |
| Sharpe Ratio | 0.9580 | 0.9816 | n/a |
| Sortino Ratio | 1.5554 | 1.5076 | n/a |
| Maximum Drawdown | -0.1321 | -0.2260 | 0.0000 |
| Number of Trades | 8 | 1.0000 | 0.0000 |

*Number of Trades = ordres exécutés (achats + ventes). Cash : Sharpe/Sortino indéfinis (volatilité nulle).*

Extension (contrôles et variantes ; démos Stage 5 = mécanique, non optimisées, **pas des stratégies**) :

| Metric | DeepTradeSim | Buy & Hold | Cash | Passive 50% | Rules-only | deeptradesim_lstm | deeptradesim_human_auto_approve | demo_theta0_auto | demo_tight_limits |
|---|---|---|---|---|---|---|---|---|---|
| Total Return | 0.6445 | 1.3896 | 0.0000 | 0.6945 | 0.6865 | 0.4379 | 0.6445 | 0.3107 | 0.1194 |
| CAGR | 0.1370 | 0.2522 | 0.0000 | 0.1459 | 0.1445 | 0.0983 | 0.1370 | 0.0724 | 0.0296 |
| Volatility | 0.1449 | 0.2644 | 0.0000 | 0.1622 | 0.1618 | 0.1321 | 0.1449 | 0.1019 | 0.0419 |
| Sharpe Ratio | 0.9580 | 0.9816 | n/a | 0.9200 | 0.9141 | 0.7757 | 0.9580 | 0.7366 | 0.7157 |
| Sortino Ratio | 1.5554 | 1.5076 | n/a | 1.4248 | 1.4153 | 1.1876 | 1.5554 | 1.0746 | 1.0445 |
| Maximum Drawdown | -0.1321 | -0.2260 | 0.0000 | -0.1328 | -0.1326 | -0.1134 | -0.1321 | -0.1083 | -0.0443 |
| Number of Trades | 8 | 1.0000 | 0.0000 | 1.0000 | 6 | 30 | 8 | 637 | 704 |
| Closed trades (FIFO) | 1.0000 | 0.0000 | 0.0000 | 0.0000 | 0.0000 | 22 | 1.0000 | 550 | 600 |
| Final value ($) | 164447.9070 | 238961.0823 | 100000 | 169449.5645 | 168648.2012 | 143793.0289 | 164447.9070 | 131071.5846 | 111941.6949 |
| Avg exposure | 0.3851 | 0.9997 | 0.0000 | 0.5764 | 0.5741 | 0.4157 | 0.3851 | 0.3688 | 0.1528 |
| Total costs ($) | 106.7792 | 149.7702 | 0.0000 | 74.8517 | 74.9352 | 581.5793 | 106.7792 | 10609.3810 | 4185.0899 |
| Calmar | 1.0371 | 1.1161 | n/a | 1.0987 | 1.0895 | 0.8669 | 1.0371 | 0.6680 | 0.6669 |
| Win rate (closed) | 1.0000 | n/a | n/a | n/a | n/a | 0.8636 | 1.0000 | 0.6509 | 0.6617 |

- **Trades clôturés** : DeepTradeSim n'a qu'**1 trade clôturé** (FIFO) et 6 lots encore ouverts (+64,295 $ latents) : win rate = 100.00 % sur **un seul** trade, statistiquement sans valeur. Variante incluant les lots ouverts valorisés au marché : 7 trades, win rate 100.00 %.
- **Alpha/bêta vs Buy & Hold** (MCO quotidien) : bêta 0.49, alpha annualisé 1.19 % (t = 0.36, R² = 0.80) → alpha **non significatif**.
- Cohérence avec l'étape 05 : 6/6 indicateurs identiques (valeur finale, drawdown, ordres, frais, exposition).

## 6. Analyse des agents
- **Prédiction** : 976 prévisions valides, 0 invalides. Moyenne 0.00104, écart-type 0.00103, intervalle [-0.0037 ; 0.0051] contre un écart-type réalisé 0.0165. Précision directionnelle 53.76 % (base : 53.07 % de hausses). MSE modèle 2.730e-04 vs prévision nulle 2.739e-04.
- **Stratégie** : décisions {'HOLD': 936, 'BUY': 39, 'SELL': 1} ; rendement réalisé moyen après signal BUY = 0.0028 (n = 39) contre 0.0008 sans signal (Welch p = 0.65) : pas de différence détectable.
- **Risque** : verdicts {'APPROVED': 943, 'REJECTED': 32, 'MODIFIED': 1} ; raisons {'HOLD : aucun ordre': 936, 'PLAFOND_EXPOSITION_MAX': 33, 'MONTANT_SOUS_MINIMUM': 32, 'tous les contrôles réussis': 6, 'SELL 213 actions en 1 ordre(s)': 1, 'réduit de 217 à 32': 1}. Les 32 rejets viennent du plafond d'exposition (la position est déjà ≥ 50 %).
- **Exécution** : {'NOT_EXECUTED': 968, 'EXECUTED': 8}, 0 échec, 0 erreur de cycle ; ledger SHA-256 vérifié.

## 7. Risques, sensibilité, stress
- **Drawdown** : DeepTradeSim -13.21 % contre -22.60 % (B&H), mais exposition moyenne 38.51 % vs 99.97 % : réduction mécanique. Un drawdown de -13.21 % est **en cours** (pic 2026-06-05, non récupéré). Sous l'eau 84.63 % du temps.
- **Séquences perdantes** : 10 jours consécutifs (identique à B&H) ; 0 trade perdant. **Risque par ordre** : achats ≤ 10.01 % du portefeuille. **Fréquence** : 2.1 ordres/an ; coûts totaux 107 $ (0.11 % du capital) : les coûts ne sont pas le facteur limitant.
- **Périodes les plus risquées** (pires fenêtres réelles) :

| window_sessions | start | end | window_return | avg_exposure | volatility |
|---|---|---|---|---|---|
| 20 | 2025-03-11 | 2025-04-07 | -0.0927 | 0.5699 | 0.1685 |
| 20 | 2026-06-08 | 2026-07-07 | -0.0911 | 0.7230 | 0.2303 |
| 20 | 2026-08-13 | 2026-09-10 | -0.0833 | 0.7092 | 0.2128 |
| 60 | 2026-06-08 | 2026-09-01 | -0.1069 | 0.7183 | 0.2543 |
| 60 | 2025-01-27 | 2025-04-22 | -0.0636 | 0.5723 | 0.2047 |
| 60 | 2024-05-17 | 2024-08-13 | -0.0346 | 0.3158 | 0.0659 |
| 120 | 2024-02-14 | 2024-08-06 | -0.0256 | 0.1995 | 0.0490 |
| 120 | 2023-08-23 | 2024-02-13 | -0.0157 | 0.0577 | 0.0223 |
| 120 | 2024-10-16 | 2025-04-09 | -0.0134 | 0.5674 | 0.1388 |

- **Par année** (années partielles : 2022, 2026) :

| strategy | year | n_obs | partial_year | total_return | volatility | sharpe | max_drawdown | avg_exposure |
|---|---|---|---|---|---|---|---|---|
| DeepTradeSim | 2022 | 39 | True | 0.0000 | 0.0000 | n/a | 0.0000 | 0.0000 |
| DeepTradeSim | 2023 | 250 | False | 0.0020 | 0.0232 | 0.1002 | -0.0217 | 0.0906 |
| DeepTradeSim | 2024 | 252 | False | 0.1304 | 0.0756 | 1.6587 | -0.0368 | 0.3149 |
| DeepTradeSim | 2025 | 250 | False | 0.1731 | 0.1535 | 1.1247 | -0.1167 | 0.5926 |
| DeepTradeSim | 2026 | 185 | True | 0.2376 | 0.2656 | 1.2235 | -0.1321 | 0.6793 |
| Buy & Hold | 2022 | 39 | True | 0.0606 | 0.2179 | 1.8525 | -0.0612 | 0.9997 |
| Buy & Hold | 2023 | 250 | False | 0.0672 | 0.2238 | 0.4065 | -0.1800 | 0.9997 |
| Buy & Hold | 2024 | 252 | False | 0.1738 | 0.1904 | 0.9363 | -0.1463 | 0.9997 |
| Buy & Hold | 2025 | 250 | False | 0.3059 | 0.2618 | 1.1572 | -0.1969 | 0.9998 |
| Buy & Hold | 2026 | 185 | True | 0.3772 | 0.3876 | 1.3136 | -0.1788 | 0.9998 |
| Passive 50% | 2022 | 39 | True | 0.0303 | 0.1126 | 1.7688 | -0.0324 | 0.5153 |
| Passive 50% | 2023 | 250 | False | 0.0346 | 0.1190 | 0.3480 | -0.1016 | 0.5316 |
| Passive 50% | 2024 | 252 | False | 0.0922 | 0.1001 | 0.9309 | -0.0790 | 0.5313 |
| Passive 50% | 2025 | 250 | False | 0.1745 | 0.1547 | 1.1251 | -0.1176 | 0.5970 |
| Passive 50% | 2026 | 185 | True | 0.2392 | 0.2672 | 1.2246 | -0.1328 | 0.6832 |

DeepTradeSim est en dessous de Buy & Hold **chaque année**, surtout à cause de l'exposition plus faible.
- **Sensibilité aux paramètres** (un à la fois ; description, **pas une sélection**) :

| parameter | value | total_return | sharpe_ratio | max_drawdown | n_fills | avg_exposure |
|---|---|---|---|---|---|---|
| threshold | 0.0000 | 0.3107 | 0.7366 | -0.1083 | 637 | 0.3688 |
| threshold | 0.0010 | 0.5762 | 1.0481 | -0.1306 | 188 | 0.4518 |
| threshold | 0.0020 | 0.5356 | 0.8412 | -0.1244 | 39 | 0.4642 |
| threshold | 0.0030 | 0.6445 | 0.9580 | -0.1321 | 8 | 0.3851 |
| threshold | 0.0050 | 0.0933 | 0.6784 | -0.0453 | 2 | 0.0599 |
| threshold | 0.0100 | 0.0000 | n/a | 0.0000 | 0 | 0.0000 |
| order_fraction | 0.0500 | 0.5239 | 0.8928 | -0.1265 | 14 | 0.3147 |
| order_fraction | 0.1000 | 0.6445 | 0.9580 | -0.1321 | 8 | 0.3851 |
| order_fraction | 0.2000 | 0.6345 | 0.9275 | -0.1326 | 8 | 0.4260 |
| max_exposure | 0.2500 | 0.3227 | 0.8682 | -0.0875 | 7 | 0.2377 |
| max_exposure | 0.5000 | 0.6445 | 0.9580 | -0.1321 | 8 | 0.3851 |
| max_exposure | 0.7500 | 0.8627 | 0.9780 | -0.1572 | 13 | 0.4706 |
| max_exposure | 1.0000 | 1.0410 | 0.9621 | -0.1836 | 12 | 0.5458 |

Le résultat est **fragile au seuil** : θ = 0,5 % ne laisse que 2 ordres ; θ = 1 % aucun. Les prévisions ne dépassent jamais [-0.0037 ; 0.0051]. Augmenter l'exposition max augmente rendement **et** drawdown (bêta pur).
- **Stress** (prix historiques inchangés) :

| scenario | total_return | sharpe_ratio | max_drawdown | n_fills | threshold | excess_return_vs_bh |
|---|---|---|---|---|---|---|
| coûts ×1 | 0.6445 | 0.9580 | -0.1321 | 8 | 0.0030 | -0.7451 |
| coûts ×2 | 0.0000 | n/a | 0.0000 | 0 | 0.0060 | -1.3863 |
| coûts ×5 | 0.0000 | n/a | 0.0000 | 0 | 0.0150 | -1.3756 |
| coûts ×10 | 0.0000 | n/a | 0.0000 | 0 | 0.0300 | -1.3577 |
| exécution +0 séance(s) | 0.6445 | 0.9580 | -0.1321 | 8 | 0.0030 | -0.7451 |
| exécution +1 séance(s) | 0.6586 | 0.9729 | -0.1323 | 8 | 0.0030 | -0.7305 |

Dès que les coûts sont ×2, θ (règle D5) dépasse toutes les prévisions : le système cesse de trader (assimilable à Cash). Une latence d'une séance ne dégrade pas le résultat, signe supplémentaire que l'alignement fin signal/marché n'est pas la source du rendement.
- **Chocs instantanés hypothétiques** (exposition × choc, non rejoués) : voir `shocks.csv` (ex. −20 % sur l'actif à l'exposition max observée ≈ −14.78 % du portefeuille).
- **Sharpe selon r_f** : voir `rf_sens.csv` (2 % et 4 % réduisent le Sharpe de toutes les stratégies).

## 8. Tests statistiques
- **Bootstrap par blocs (20 séances)** : IC 95 % du Sharpe de DeepTradeSim [0.08 ; 1.76] — très large ; différence avec B&H indistinguable de zéro.
- **Placebo par décalage circulaire** (même loi et même autocorrélation, alignement détruit) : rendement observé au 93e percentile (p = 0.070) ; Sharpe au 93e (p = 0.070). **Placebo par permutation** : p = 0.129 (rendement), 0.099 (Sharpe). Aucune de ces valeurs n'est significative à 5 % de façon robuste ; le signal éventuel porte sur une **exposition plus faible** plutôt que sur un bon timing.

## 9. Limites
Un seul actif (CSCO), un seul historique, long-only ; Test déjà consulté, aucune période vierge ; très peu de transactions (8 ordres, 1 trade clôturé) ; prix bruts sans dividendes (le rendement total est sous-estimé pour toutes les stratégies investies, davantage pour les plus exposées comme Buy & Hold) ; coûts proportionnels constants, sans impact de marché ; r_f = 0 par défaut ; valorisation à l'Open ; sensibilités calculées sur le Test (descriptives) ; tests non corrigés des comparaisons multiples.

## 10. Conclusion
DeepTradeSim est un système **prudent et fonctionnel** (limites respectées, 0 ordre rejeté exécuté, traçabilité complète) mais **sans preuve de capacité de prédiction** : rendement inférieur au Buy & Hold et à un contrôle sans modèle, Sharpe équivalent, alpha non significatif, placebo non concluant. Le drawdown réduit provient de l'exposition réduite.

## 11. Reproduction
`python -m pytest tests` · `python -m src.run_stage6` (≈ 8 min, `--quick` pour un essai) · `jupyter nbconvert --to notebook --execute --inplace notebooks/06_backtesting.ipynb`.
