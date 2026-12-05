# Publier le dashboard Streamlit en ligne (Streamlit Community Cloud)

Ce dossier est prêt à être envoyé tel quel sur GitHub : racine du dépôt = ce dossier, fichier principal = `dashboard/app.py`, dépendances = `requirements.txt`.
**Aucune clé privée n'est incluse** (vérifié) et `.gitignore` bloque `keys/` et `*.key`.

## 1. GitHub
- Créer un dépôt (de préférence **Private**) nommé `deeptradesim`, SANS README ni .gitignore.
- Plus de 100 fichiers : ne pas utiliser le glisser-déposer du site. Utiliser Git ou GitHub Desktop.
```
cd <ce dossier>
git init
git add .
git status          (vérifier qu'aucun fichier .key n'apparaît)
git commit -m "DeepTradeSim dashboard"
git branch -M main
git remote add origin https://github.com/VOTRE_NOM/deeptradesim.git
git push -u origin main
```
## 2. Streamlit Community Cloud
- share.streamlit.io -> se connecter avec GitHub -> Create app -> "Deploy a public app from GitHub".
- Repository : VOTRE_NOM/deeptradesim | Branch : main | Main file path : dashboard/app.py
- Advanced settings -> Python 3.12 -> Deploy.
- Share : inviter l'e-mail du professeur (dépôt privé) ou envoyer le lien.

## 3. Après chaque mise à jour quotidienne (sur votre PC)
```
git add outputs data
git commit -m "maj YYYY-MM-DD"
git push
```
L'application se redéploie toute seule. La mise à jour elle-même (clés, yfinance) reste LOCALE : ne jamais l'exécuter en ligne.
