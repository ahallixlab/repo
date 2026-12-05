# Mise à jour quotidienne de la blockchain — guide d'exécution

Une seule commande, à lancer depuis `PROJET_COMPLET` :

```bash
python scripts/run_daily_update.py --fetch            # télécharge les dernières barres CSCO (yfinance) puis met à jour
python scripts/run_daily_update.py --csv nouvelles.csv   # ou : fournir un CSV (format projet ou export Yahoo)
python scripts/run_daily_update.py --dry-run --csv nouvelles.csv   # montre le plan, n'écrit RIEN
```

Chaîne exécutée : données CSCO → PredictionAgent → StrategyAgent → RiskManagementAgent → ExecutionAgent → ajout de blocs → vérification → rapport.
Le dashboard n'est pas « poussé » : il relit `chain.json` + `live_segment.jsonl` + `anchors.log` (cache indexé sur leur SHA-256), donc **rafraîchir la page suffit** (bouton « Revérifier maintenant » pour relancer la vérification).

## Prérequis
* **Clés privées v2** du segment live : dossier `keys/` (fichiers `<id>.key`) ou variables `DTS_KEY_<ID>`. Elles ne sont **pas** dans l'archive livrée ; sans elles la commande s'arrête (code 4) avant toute écriture. Aucune clé n'est jamais générée automatiquement (ce serait une nouvelle identité).
* `--fetch` demande `pip install yfinance` (optionnel). Sans accès réseau, utiliser `--csv`. Le CSV incrémental doit contenir la **dernière date déjà connue** (ligne d'ancrage) : cela garantit qu'aucune séance n'est sautée ; les lignes communes ne doivent pas contredire l'historique (OHLCV, tolérance 1e-6 relative).

## Ce que fait / ne fait pas la commande
1. **Porte d'intégrité** en lecture seule (hashes, signatures, Merkle, ancres, registres v1/v2, `events.jsonl`) : FAIL ⇒ arrêt, rien n'est écrit.
2. **Séance attendue ?** Lundi–vendredi après 16:15 ET ; un week-end sans nouvelle séance, la commande s'arrête **sans accès réseau** (`NO_SESSION_EXPECTED`). Les jours fériés ne sont pas listés en dur : le fournisseur ne publie pas de barre, donc `NO_NEW_DATA`.
3. **Validation des données** : colonnes, NaN, doublons, OHLC cohérent, prix/volumes > 0, absence de contradiction avec l'historique, barre **future ou incomplète refusée** (date postérieure à la dernière séance close).
4. **Rien de nouveau ⇒ aucun bloc, aucune ancre, aucun fichier de chaîne modifié.** Une même date n'est jamais retraitée (l'état est relu depuis la chaîne ; contrôle anti-doublon à la fin).
5. Exécution du pipeline existant (`src/daily_pipeline.py`), blocs signés ajoutés **en fin** de `live_segment.jsonl` (append-only, verrou, `fsync`), ancre ajoutée.
6. **Vérifications après écriture** : blocs 0…N−1 identiques (hashes), indices continus, `previous_hash` du 1er nouveau bloc = ancienne tête, frontière v1/v2 inchangée (bloc 983), vérification stricte du pipeline, vérification unifiée du dashboard, 0 doublon. Au moindre FAIL : **retour arrière exact** des seuls octets ajoutés par cette exécution (archivés dans `outputs/daily_live/rejected_runs/`), puis code 2.
7. Un **journal** (`outputs/daily_live/.update_journal.json`) est écrit avant les écritures ; si l'exécution est tuée (coupure, arrêt brutal), le démarrage suivant restaure l'état d'avant avant de continuer.

Jamais : réécriture ou réinitialisation de la chaîne, modification de `chain.json`, des backtests, checkpoints, prédictions ou transactions historiques.
Limites (affichées aussi dans le dashboard) : détecter n'est pas empêcher (les fichiers restent modifiables) ; sans ancre épinglée **hors du projet** (`python -m src.run_daily --export-pin <fichier>` puis variable `DTS_EXTERNAL_ANCHOR`), un détenteur des clés qui réécrit aussi `anchors.log` n'est pas détecté ; la rotation de clés au bloc 983 n'est attestée que par l'ancre.

## Codes de sortie
| Code | Statut | Signification |
|---|---|---|
| 0 | `UPDATED` / `NO_NEW_DATA` / `NO_SESSION_EXPECTED` / `DRY_RUN` | normal (rien à faire n'est pas une erreur) |
| 2 | `INTEGRITY_FAIL` | intégrité compromise ou vérification post-écriture échouée ; rien de conservé |
| 3 | `DATA_INVALID` | données entrantes invalides/incomplètes ; rien d'écrit |
| 4 | `KEYS_MISSING` | clés privées v2 absentes ou différentes du registre ; rien d'écrit |
| 5 | `ERROR` | autre erreur ; retour arrière effectué |

Chaque exécution (hors `--dry-run`) ajoute une ligne à `outputs/daily_live/update_log.jsonl` et écrit `outputs/daily_live/last_update_report.json` (avant/après, nouveaux blocs, décisions, vérifications). `--json` affiche ce rapport en JSON.

## Planificateur de tâches Windows (optionnel — non activé par défaut)
`scripts/run_daily_update.bat` lance la commande avec `--fetch` et écrit `outputs\daily_live\scheduler.log`. Horaire proposé : **lundi–vendredi, 23:30 heure locale** (la clôture NYSE 16:00 ET = 20:00/21:00 UTC ; 23:30 laisse ≥ 1 h de marge pour les heures locales UTC+0/UTC+1). Pas de déclencheur samedi/dimanche ; les jours fériés se résolvent d'eux-mêmes (pas de barre ⇒ `NO_NEW_DATA`).

Dans une invite de commandes :
```bat
:: Créer (chemin à adapter), puis la laisser DÉSACTIVÉE tant que vous n'avez pas testé à la main
schtasks /Create /TN "DeepTradeSim\MiseAJourQuotidienne" /TR "\"C:\DeepTradeSim\PROJET_COMPLET\scripts\run_daily_update.bat\"" /SC WEEKLY /D MON,TUE,WED,THU,FRI /ST 23:30 /F
schtasks /Change /TN "DeepTradeSim\MiseAJourQuotidienne" /DISABLE
:: Tester une fois à la main, puis ACTIVER
schtasks /Run    /TN "DeepTradeSim\MiseAJourQuotidienne"
schtasks /Change /TN "DeepTradeSim\MiseAJourQuotidienne" /ENABLE
:: DÉSACTIVER / SUPPRIMER
schtasks /Change /TN "DeepTradeSim\MiseAJourQuotidienne" /DISABLE
schtasks /Delete /TN "DeepTradeSim\MiseAJourQuotidienne" /F
:: SURVEILLER : « Dernier résultat » doit valoir 0 ; 2/3/4/5 = voir tableau ci-dessus
schtasks /Query /TN "DeepTradeSim\MiseAJourQuotidienne" /V /FO LIST
type outputs\daily_live\scheduler.log
```
Par défaut la tâche ne s'exécute que session ouverte et PC allumé ; dans l'interface « Planificateur de tâches » > Propriétés > Paramètres, cocher « Exécuter la tâche dès que possible si une exécution planifiée a été manquée » pour rattraper un PC éteint (une séance manquée est de toute façon traitée au lancement suivant : l'état vient de la chaîne). Les clés doivent être lisibles par le compte qui exécute la tâche. *Cette configuration Windows n'a pas pu être testée depuis l'environnement Linux de développement ; testez-la avec `schtasks /Run`.*
