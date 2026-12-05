# Comparatif ancien / nouveau design

| Axe | Ancien | Nouveau |
|---|---|---|
| Navigation | Sections par défaut Streamlit | 7 pages, sidebar sobre, icônes Material, liens `?page=` |
| Style | Look Streamlit standard | Thème institutionnel sombre, chiffres tabulaires, sans émojis |
| Avertissements | Gros blocs répétés | Bandeau de statuts + détails dépliables, jamais masqués |
| Graphiques | Chemins/commentaires sous chaque figure | Plotly cohérent, une question par graphique, chemins dans Research & Audit |
| Backtest | Courbes limitées | Filtres expériences/périodes, Base 100, log, drawdown, exposition, stress & sensibilité |
| Blockchain | Vues simples | 8 onglets : explorateur de blocs/tx, signatures, arbre de Merkle visuel, vérification réelle, tests d'intégrité, exports |
| Multi-agents | Tableaux | Pipeline, Sankey décision → risque → exécution, historique |

## Corrections
Courbe Buy & Hold reconstruite et réconciliée ; Sankey lisible (HOLD exclu, compté à part) ; années partielles affichées ; libellés tronqués corrigés ; axe de sensibilité des coûts précisé ; aucune donnée inventée.

## Fonctionnel préservé
Modèles, données sources, paramètres de backtest, logique des agents, crypto, exports et Audit Bundle inchangés ; dashboard en lecture seule.
