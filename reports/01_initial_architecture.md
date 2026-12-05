# 01 — Architecture initiale du projet

## Arborescence (créée à l'étape 1)
```
DeepTradeSim/
├── environment.yml              # environnement Conda minimal (étape 1)
├── data/
│   ├── raw/
│   │   └── CSCO_dataset.csv     # CSV original, lecture seule, ne jamais modifier
│   └── processed/               # données transformées (étape 2), vide pour l'instant
├── notebooks/
│   └── 01_dataset_audit.ipynb   # audit pédagogique exécutable de haut en bas
├── reports/
│   ├── 01_project_scope.md
│   ├── 01_dataset_audit.md
│   ├── 01_course_concepts_roadmap.md
│   ├── 01_initial_architecture.md
│   ├── 01_stage1_completion.md
│   └── figures/                 # graphiques générés par le notebook
├── src/                         # code Python réutilisable (à partir de l'étape 2)
├── models/                      # modèles et checkpoints (étape 5)
├── tests/                       # tests automatiques (à partir de l'étape 2)
└── config/                      # paramètres (dates de découpage, hyperparamètres…)
```

## Rôle de chaque dossier
| Dossier | Rôle | Règle |
|---|---|---|
| `data/raw/` | Données sources | Jamais modifiées ; vérifier le SHA-256 si doute. |
| `data/processed/` | Sorties du preprocessing | Toujours régénérables depuis `raw/` par du code versionné. |
| `notebooks/` | Exploration et explication | Chemins relatifs uniquement ; la logique réutilisable migre vers `src/`. |
| `src/` | Fonctions et classes réutilisables | Une responsabilité par module. |
| `reports/` | Rapports de chaque étape | Préfixe numéroté par étape. |
| `models/` | Poids entraînés | Chaque fichier lié à une config et à une date. |
| `tests/` | Vérifications (ex. absence de fuite, alignement de la cible) | À écrire avec le code qu'elles testent. |
| `config/` | Paramètres explicites | Pas de valeur « magique » dans le code. |

## Modules prévisibles dans `src/` (non créés, indicatif)
`data_loading`, `features`, `targets`, `splits`, `scaling`, `models` (LSTM/GRU), `training`, `agents`, `backtest`, `ledger`, `dashboard`.

## Principes
- Reproductibilité : graines aléatoires fixées, versions consignées, config externe.
- Aucune transformation silencieuse : toute modification des données est documentée.
- Chemins relatifs uniquement.
