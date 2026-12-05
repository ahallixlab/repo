# Installer DeepTradeSim sur votre PC

**Windows** : dézippez le dossier, double-cliquez `Installer_Windows.bat` (Python 3.10+ requis, « Add Python to PATH » coché). Un raccourci **DeepTradeSim** est créé sur le Bureau ; il lance le dashboard et ouvre le navigateur (http://localhost:8501).

**Linux / macOS** : `./install.sh` puis `./deeptradesim.sh`.

**Vrai setup.exe (optionnel)** : sur Windows avec Inno Setup 6 : `iscc installer\DeepTradeSim.iss` → `DeepTradeSim_Setup.exe`.

Le dashboard est en lecture seule et fonctionne hors ligne. Les modèles PyTorch ne sont pas nécessaires pour l'afficher.

**Mise à jour quotidienne (optionnelle)** : le dashboard seul n'en a pas besoin. Pour ajouter les nouvelles séances à la chaîne : `python scripts/run_daily_update.py --fetch --keys-dir <DOSSIER_CLES>`. Prérequis : les clés privées v2 (dossier **hors du projet**), `pip install yfinance` (ou `--csv` avec un export Yahoo) et PyTorch. Sans les clés, la commande s'arrête avant toute écriture. Guide : `scripts/GUIDE_MISE_A_JOUR_QUOTIDIENNE.md`.

