# Rapport de refonte du dashboard DeepTradeSim

## 1. Audit initial
Ancien dashboard : sections nombreuses au rendu Streamlit par défaut, chemins de fichiers et commentaires répétés sous les graphiques, avertissements en blocs rouges/jaunes très volumineux, pas de système de design, courbe Buy & Hold absente. Sauvegarde de l'ancienne version : `dashboard_OLD_backup` (hors projet).

## 2. Architecture
- `theme.py` : tokens de couleur (#080F1D, #0D1729, #111E32, #22324A, #E8EEF7, #8495AC, #438BFF, #20B486, #E45C69, #E6A34A), CSS, gabarit Plotly.
- `components.py` : en-têtes, KPI, pastilles de statut, bandeau d'intégrité scientifique, tableaux, diagramme de pipeline.
- `charts.py`, `analytics.py`, `services.py` : figures Plotly, calculs en lecture seule, chargeurs blockchain en cache.
- `views/` : 7 pages (Overview, Market Data, Deep Learning, Multi-Agent System, Backtesting & Risk, Blockchain Explorer, Research & Audit).
- Modules métier inchangés : `*_model.py`, `data_access.py`, `formatting.py`, `audit_bundle/`, `src/`.

## 3. Fichiers
Créés : `theme.py`, `components.py`, `charts.py`, `analytics.py`, `services.py`, `views/_shared.py`, `tests/dashboard/dts_ui.py`.
Réécrits : `app.py`, `config.py`, `views/*.py`, `.streamlit/config.toml`, `dashboard/README.md`, tests UI (`test_app_smoke.py`, `test_gate34.py`, `test_gate56.py`, `tests/e2e/test_e2e_streamlit.py`).

## 4. Intégrité scientifique conservée
Bandeau de statuts sur chaque page de performance, détails dépliables : jeu de Test déjà consulté ; aucune supériorité prédictive démontrée ; inférieur au Buy & Hold ; vérification blockchain locale (non publique) ; simulation uniquement. Les chemins de fichiers sont regroupés dans Research & Audit > Source Integrity.

## 5. Tests réellement exécutés (2026-11-20)
- `python -m pytest tests/dashboard -q` : 114 passed
- `python -m pytest tests/e2e -q` (Streamlit + Chromium, 7 pages, 31 captures) : 5 passed
- `python -m pytest tests/test_audit_bundle.py -q` : 37 passed
- Référence avant refonte : 147 tests dashboard passés ; suite refondue : 114 (tests liés aux anciennes sections remplacés).
- Non exécutés : tests dépendant de PyTorch (non installé dans l'environnement) — `test_models_training.py`, `test_prediction_agent.py`, etc. n'ont pas été relancés.

## 6. Limites restantes
- Mélange anglais (noms de pages) / français (contenus).
- Courbe Buy & Hold reconstruite (réconciliée avec `performance_metrics.csv`, écart ~3e-11), pas lue d'un fichier source.
- Police Inter locale (Google Fonts bloqué dans l'environnement).
- Captures : `docs_screenshots/redesign/` (31 fichiers).
