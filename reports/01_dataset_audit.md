# 01 — Audit du dataset CSCO

Convention : **[FAIT]** = vérifié par une commande exécutée ; **[HYPOTHÈSE]** = interprétation plausible non prouvée ; **[RECOMMANDATION]** = choix proposé.
Tous les chiffres ci-dessous proviennent de l'exécution réelle de `notebooks/01_dataset_audit.ipynb` et d'un script pandas équivalent.

## 1. Fichier
| Élément | Valeur |
|---|---|
| Chemin | `data/raw/CSCO_dataset.csv` (copie en lecture seule de l'original fourni ; original non modifié) |
| Taille | 721 581 octets |
| SHA-256 | `d379e8a1b5c163a7a48b6e40748fabd8580f68373fbda2b28f5bf114027bcc17` |
| Format | CSV, séparateur `,`, valeurs entre guillemets, UTF-8 sans BOM, 0 octet non-ASCII, fins de ligne LF |
| Lignes de données / colonnes | **6 536 / 7** (6 537 lignes avec l'en-tête) |
| Colonnes (ordre réel) | `Date, Adj Close, Close, High, Low, Open, Volume` |
| Lignes avec un nombre de champs invalide | 0 |
| Types | `Date` texte `YYYY-MM-DD` ; prix `float64` ; `Volume` `int64` |
| **Source** | **source non confirmée** (aucune métadonnée de provenance dans le fichier) |

Note : l'ordre des colonnes n'est pas l'ordre OHLC habituel (`Adj Close, Close, High, Low, Open`). Le code futur devra sélectionner les colonnes **par nom**, jamais par position.

## 2. Période et fréquence
- **[FAIT]** Première date : **2000-10-02** ; dernière : **2026-09-29**.
- **[FAIT]** Dates triées croissantes, 0 doublon, 0 date non parsable, 0 ligne un week-end.
- **[FAIT]** Écarts entre séances : 1 jour (5 114), 2 j (65), 3 j (1 180), 4 j (173), 5 j (2), 7 j (1).
- **[FAIT]** 6 782 jours ouvrés entre début et fin ; 6 536 présents ; 246 absents :
  - 236 coïncident avec un jour férié fédéral US ou le Vendredi saint ;
  - 10 autres : 2001-09-11 à 2001-09-14, 2004-06-11, 2007-01-02, 2012-10-29, 2012-10-30, 2018-12-05, 2025-01-09.
- **[HYPOTHÈSE]** Ces 10 dates correspondent à des fermetures exceptionnelles de la bourse américaine (attentats de 2001, funérailles nationales, ouragan Sandy). Non vérifié avec un calendrier NYSE officiel.
- Les week-ends et jours fériés ne sont pas traités comme des données manquantes. L'unité de temps est la **séance**.
- Séances par an : 248 à 253 pour les années complètes ; 63 en 2000 (début en octobre) ; 186 en 2026 (jusqu'au 29 septembre).

## 3. Valeurs manquantes, invalides, doublons
| Contrôle | Résultat |
|---|---|
| Valeurs manquantes (toutes colonnes) | 0 |
| Valeurs non numériques / infinies | 0 / 0 |
| Prix ≤ 0 | 0 |
| Volume ≤ 0 | 0 |
| Lignes entièrement dupliquées | 0 |
| `High < max(Open, Close)` | 0 |
| `Low > min(Open, Close)` | 0 |
| `High < Low` | 0 |

## 4. Adj Close
- **[FAIT]** Présent et utilisable. Ratio `Adj Close / Close` : 0,6412 au début, 1,0000 à la fin, **62 changements** entre 2011-03-29 et 2026-07-06 ; il vaut 1 depuis 2026-07-06 (61 lignes).
- **[HYPOTHÈSE]** Paliers à peu près trimestriels = dividendes. Avant mars 2011 le ratio est constant : pas d'ajustement visible.
- **[FAIT]** Les rendements log calculés sur `Close` et sur `Adj Close` sont quasi identiques (écart-type 0,022147 vs 0,022138).

## 5. Statistiques descriptives (prix en USD)
| | Close | Adj Close | Open | High | Low |
|---|---|---|---|---|---|
| Min | 8,60 | 5,51 | 8,45 | 9,21 | 8,12 |
| Médiane | 26,55 | 17,58 | 26,54 | 26,85 | 26,25 |
| Moyenne | 33,65 | 26,87 | 33,65 | 34,03 | 33,28 |
| Max | 130,00 | 129,52 | 128,66 | 130,37 | 124,92 |

Volume : médiane 33,8 M ; moyenne 40,7 M ; maximum 560 M (2011-02-10) ; minimum 922 900 (2008-09-19).
Volume moyen par période de 5 ans : 66,9 M (2000-04), 54,8 M (2005-09), 48,4 M (2010-14), 23,5 M (2015-19), 20,7 M (2020-24), 21,7 M (2025-26) → **tendance baissière du volume** : le volume brut n'est pas stationnaire.

Rendements log journaliers (Adj Close, décimal) : moyenne 0,000168 ; écart-type 0,02214 (≈ 35 % annualisé) ; skewness −0,03 ; **kurtosis en excès 11,26** ; 127 observations au-delà de 3 écarts-types ; 34 au-delà de 5.

## 6. Anomalies et points d'attention
1. **Volumes suspects (4 séances sous 0,1 × la médiane des 21 séances précédentes)** :
   - **2008-09-19** : Open 24,29 / High 24,30 / Low 24,29 / Close 24,29 et volume 922 900 → ligne très probablement **incomplète ou corrompue** (**[HYPOTHÈSE]**). Les séances voisines ont 52 à 83 M.
   - 2001-03-21 (3,5 M), 2001-01-10 (3,3 M), 2001-03-16 (10,1 M, limite) : OHLC avec une amplitude normale mais volume très bas, **[HYPOTHÈSE]** volume partiel.
   - **[RECOMMANDATION]** Les signaler, ne pas les supprimer ni les interpoler ; décider à l'étape 2 si le volume est utilisé comme feature et comment traiter ces cas.
2. **Rendements extrêmes** : 43 séances à |rendement log| > 10 %, 2 à > 20 % (2002-05-08 : +21,8 % ; 2001-01-03 : +21,5 %). Ils coïncident avec des volumes élevés, **[HYPOTHÈSE]** événements réels (résultats, décisions macro). Aucune preuve d'erreur de saisie → **conservés**.
3. **Gaps overnight** (Open vs Close précédent) : 14 séances > 10 % en valeur absolue, maximum 18 % → important pour une simulation avec entrée à l'ouverture.
4. **Queues épaisses et volatilité par régimes** : justifient une loss robuste et une validation multi-régimes (à décider à l'étape suivante).
5. **Données 2026** : au-delà de ce qui peut être comparé à une source externe depuis cette session ; fiabilité non vérifiée.

## 7. Cadrage ML recommandé
| Cible | Verdict |
|---|---|
| `Close[t+1]` / `Adj Close[t+1]` (niveau) | À éviter : autocorrélation lag-1 ≈ 0,999, non stationnaire ; un modèle « copie d'hier » paraîtrait excellent sans valeur prédictive. |
| Rendement journalier passé | Ce n'est pas une cible mais une *feature* possible. |
| Rendement log `Adj Close[t] → [t+1]` | Stationnaire (autocorr lag-1 ≈ −0,06) mais suppose une exécution à la clôture de t, alors que le signal n'existe qu'après cette clôture. |
| **Rendement log Open→Open futur** | **Recommandé** : `y[t] = log(AdjOpen[t+2] / AdjOpen[t+1])`, `AdjOpen = Open × Adj Close / Close`. |

**Chronologie anti-fuite** : features avec données ≤ t (clôture incluse) → prédiction disponible le soir de t → entrée simulée à l'ouverture de t+1 → sortie à l'ouverture de t+2. Les 2 dernières lignes n'ont pas de cible.

**Limite** : `Adj Close` est rétroactif ; les rendements ne diffèrent des rendements non ajustés qu'aux dates ex-dividende, mais les niveaux ajustés contiennent de l'information future.

**Découpage chronologique** (principes, dates non figées) : ordre strict, pas de `shuffle` ; appartenance à une partition selon la **date de la cible (t+2)** ; embargo de quelques séances entre blocs ; scaler ajusté sur Train uniquement ; Test utilisé une seule fois. À titre d'ordre de grandeur uniquement : 70/15/15 donnerait Train jusqu'à 2018-12-07, Val jusqu'à 2022-10-28, Test jusqu'à 2026-09-29. Les frontières définitives seront choisies à l'étape 2 en vérifiant que Val et Test contiennent des régimes variés.

## 8. Problèmes non résolus
- Source du fichier non confirmée.
- Traitement des 4 séances à volume suspect à décider.
- Exactitude des lignes 2026 non vérifiée.
- Calendrier NYSE officiel non utilisé pour les jours absents.
