# Dashboard DeepTradeSim

Lancement (depuis la racine) : `streamlit run dashboard/app.py` — variable optionnelle `DTS_PROJECT_ROOT`. Lecture seule, simulation uniquement.

Pages : Overview, Market Data, Deep Learning, Multi-Agent System, Backtesting & Risk, Blockchain Explorer, Research & Audit.

Structure : `theme.py` (design), `components.py`, `charts.py`, `analytics.py`, `services.py`, `views/` (pages), `*_model.py` (logique métier inchangée).

Tests : `python -m pytest tests/dashboard -q` et `python -m pytest tests/e2e -q`.
Détails : `REDESIGN_REPORT.md`, `DESIGN_COMPARISON_REPORT.md`.
