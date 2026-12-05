# 01 — Carte prévisionnelle : chapitres du cours ↔ étapes du projet

Cette carte est **prévisionnelle**. À l'étape 1 (audit d'un CSV), aucune de ces notions n'est appliquée : elles interviennent quand on construit et entraîne des réseaux de neurones.

Étapes (voir `01_project_scope.md`) : 2 Preprocessing · 3 Baselines · 4 Conception LSTM/GRU · 5 Entraînement/évaluation · 6 Agents · 7 Backtesting · 8 Hash chain · 9 Dashboard.

| Chapitre | Étape(s) | Utilité dans DeepTradeSim | À ne pas faire automatiquement |
|---|---|---|---|
| Backpropagation Algorithm | 4–5 | Comprendre et expliquer comment les poids du LSTM/GRU sont mis à jour (backpropagation through time sur les fenêtres temporelles). | Ne pas réimplémenter à la main : `loss.backward()` de PyTorch suffit, l'expliquer. |
| Optimization Algorithms | 5 | Choisir l'optimiseur d'entraînement ; comparer un petit nombre justifié (ex. Adam vs SGD avec momentum). | Ne pas tester dix optimiseurs sans raison. |
| Capacity of a Neural Network | 4–5 | Dimensionner couches et unités cachées au vu du faible volume de données (~6 500 séances) ; lier capacité, sous-apprentissage et surapprentissage. | Ne pas partir d'un gros réseau « par défaut ». |
| Gradient precision and Batch Size | 5 | Choisir la taille de batch : stabilité du gradient, mémoire, bruit. | Ne pas la fixer sans la justifier ni la tester. |
| What to Optimize with Loss Functions | 5 | Loss de régression sur le rendement futur (MSE ou Huber, compte tenu des queues épaisses constatées à l'étape 1) ; distinguer loss d'entraînement et métriques d'évaluation (MAE, RMSE, et métriques de décision au backtesting). | Ne pas confondre loss et performance de trading. |
| Learning Rate | 5 | Hyperparamètre central ; éventuel scheduler à justifier par les courbes d'entraînement. | Pas de scheduler « décoratif ». |
| Data Scaling | 2 (règle), 5 | Standardiser les features ; **scaler ajusté sur Train uniquement**, puis appliqué à Val/Test. | Jamais d'ajustement sur Val ou Test ; ne pas mettre à l'échelle la cible sans le documenter. |
| Vanishing / Exploding Gradients & Gradient Clipping | 4–5 | Pertinent pour les réseaux récurrents sur séquences ; surveiller la norme du gradient ; `clip_grad_norm_` seulement si instabilité observée. | Ne pas clipper par principe. |
| Batch Normalization | 4 | Évaluer si elle convient à l'architecture choisie ; pour des RNN, la Layer Normalization est souvent plus adaptée si une normalisation interne est nécessaire. | Ne pas l'ajouter automatiquement à un LSTM/GRU. |
| Overfitting | 3, 5, 7 | Comparer loss Train vs Val ; early stopping, dropout, weight decay selon les preuves ; comparer toujours aux baselines de l'étape 3. | Ne pas régler quoi que ce soit sur le Test. |

## Ce que l'étape 1 a déjà préparé
- **Data scaling / overfitting** : le principe « Train uniquement » et le découpage chronologique sont posés.
- **Loss** : l'audit montre des queues épaisses (kurtosis en excès ≈ 11) → argument factuel pour envisager Huber (à décider à l'étape 5).
- **Capacité** : ~6 536 lignes seulement → argument pour un réseau modeste.
