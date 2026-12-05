"""Schémas professionnels (matplotlib) — chaque figure est générée À PARTIR des objets réels (chaîne, arbre de Merkle, réseau, résultats de falsification)."""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, FancyBboxPatch

C = {"bg": "#ffffff", "ink": "#1f2937", "blue": "#dbeafe", "green": "#dcfce7", "amber": "#fef3c7", "red": "#fee2e2", "grey": "#f3f4f6", "violet": "#ede9fe", "edge": "#475569", "bad": "#dc2626", "ok": "#16a34a"}


def _ax(w=11, h=5.5, title=""):
    f, a = plt.subplots(figsize=(w, h)); a.set_xlim(0, 100); a.set_ylim(0, 100); a.axis("off")
    if title: a.set_title(title, fontsize=13, fontweight="bold", color=C["ink"], loc="left")
    return f, a


def box(a, x, y, w, h, text, fc="blue", fs=8.5, ec=None, bold=False, lw=1.2):
    a.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.25,rounding_size=1.2", fc=C.get(fc, fc), ec=ec or C["edge"], lw=lw))
    a.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fs, color=C["ink"], fontweight="bold" if bold else "normal", linespacing=1.25)


def arrow(a, p, q, text="", color=None, style="-|>", ls="-", fs=7.5, off=(0, 1.6)):
    a.add_patch(FancyArrowPatch(p, q, arrowstyle=style, mutation_scale=11, color=color or C["edge"], lw=1.3, ls=ls, shrinkA=1, shrinkB=1))
    if text: a.text((p[0] + q[0]) / 2 + off[0], (p[1] + q[1]) / 2 + off[1], text, ha="center", fontsize=fs, color=color or C["ink"])


def save(f, path):
    f.savefig(path, dpi=150, bbox_inches="tight", facecolor="white"); plt.close(f)


def fig_architecture(path):
    f, a = _ax(11.5, 6.2, "Architecture Blockchain DeepTradeSim (Étape 07)")
    for i, (t, fc) in enumerate([("PredictionAgent", "blue"), ("StrategyAgent", "blue"), ("RiskManagementAgent", "blue"), ("ExecutionAgent", "blue"), ("PortfolioSimulator", "blue")]):
        box(a, 2 + i * 19, 84, 16, 9, t, fc)
        if i: arrow(a, (2 + i * 19 - 3, 88.5), (2 + i * 19, 88.5))
    box(a, 2, 70, 96, 8, "AgentCoordinator  →  ledger.append(date, cycle, type, payload)   [interface AuditLedger inchangée]", "grey", 9)
    arrow(a, (50, 84), (50, 78.8))
    box(a, 2, 52, 44, 13, "AuditLedger Stage 5 (hash chain SHA-256)\nconservé tel quel : ledger.jsonl — compatibilité historique", "amber", 8.5)
    box(a, 54, 52, 44, 13, "Blockchain Audit Layer (DualLedger)\nrésumé compact + payload_hash · signature Ed25519 par rôle\nfile d'attente locale si échec (le moteur ne bloque jamais)", "green", 8.2)
    arrow(a, (30, 70), (24, 65.5)); arrow(a, (70, 70), (76, 65.5))
    box(a, 54, 33, 44, 12, "Blockchain locale (mono-autorité, quorum 0)\nBlocs · Merkle · signatures · persistance chain.json", "green", 8.5)
    arrow(a, (76, 52), (76, 45.5)); arrow(a, (46, 58), (54, 58), "migration\nverify_migration", ls="--", off=(0, 2.2))
    box(a, 54, 13, 44, 14, "Réseau permissionné (PoA + quorum 2/3)\nNode1 · Node2 · Node3 — SIMULATION in-process\n+ prototype multi-processus localhost", "violet", 8.5)
    arrow(a, (76, 33), (76, 27.5), "option", ls="--")
    box(a, 2, 30, 44, 15, "Fichiers du projet (données volumineuses)\nrapports, CSV, config, checkpoints\n→ seules les EMPREINTES SHA-256 vont on-chain", "grey", 8.5)
    arrow(a, (46, 38), (54, 38), "hash", off=(0, 1.8))
    box(a, 2, 8, 44, 14, "AuditRegistry.sol (optionnel)\ncompilé solc 0.8.26 · testé sur EVM en mémoire\nPAS de déploiement testnet/public", "red", 8.3)
    arrow(a, (54, 17), (46, 15), "ancrage de hash", ls="--", off=(0, -2.5))
    save(f, path)


def fig_block_structure(path, block):
    f, a = _ax(10.5, 6, "Structure d'un bloc (valeurs réelles du bloc d'exemple)")
    h = block
    box(a, 3, 53, 94, 41, "", "blue"); a.text(5, 90, "EN-TÊTE (haché en SHA-256, JSON canonique)", fontsize=9.5, fontweight="bold", va="center")
    rows = [("index", str(h.index)), ("timestamp", f"{h.timestamp:.3f}"), ("previous_hash", h.previous_hash[:28] + "…"), ("merkle_root", h.merkle_root[:28] + "…"),
            ("metadata", f"proposer={h.proposer}, tx_count={len(h.transactions)}, round={h.metadata.get('round')}")]
    for i, (k, v) in enumerate(rows): a.text(6, 81 - i * 6.5, f"{k:<14}", fontsize=8.5, family="monospace", fontweight="bold"); a.text(24, 81 - i * 6.5, v, fontsize=8.5, family="monospace")
    box(a, 3, 36, 46, 13, f"hash = SHA-256(en-tête)\n{h.hash[:32]}…", "green", 8.5)
    box(a, 52, 36, 45, 13, f"signature proposeur (Ed25519)\n{h.signature[:32]}…", "violet", 8.5)
    box(a, 3, 5, 94, 25, "", "grey"); a.text(5, 27, "TRANSACTIONS (hors en-tête, ancrées par la racine de Merkle)", fontsize=9.5, fontweight="bold")
    for i, t in enumerate(h.transactions[:4]):
        a.text(6, 21 - i * 4.6, f"#{i}  {t.tx_type:<18} signer={t.signer_id:<16} sig={t.signature[:14]}…", fontsize=8, family="monospace")
    a.text(6, 3, "commit_votes (certificat de quorum des validateurs) : hors hash, chaque vote signe le hash du bloc", fontsize=7.8, style="italic")
    save(f, path)


def fig_chain(path, chain, k=5):
    f, a = _ax(12, 3.8, f"Chaîne de blocs (blocs 0 à {k - 1} de la chaîne réelle)")
    for i, b in enumerate(chain.blocks[:k]):
        x = 2 + i * 19.5
        box(a, x, 20, 16.5, 60, f"Bloc {b.index}\n\nprev:\n{b.previous_hash[:8]}…\nmerkle:\n{b.merkle_root[:8]}…\ntx: {len(b.transactions)}\n\nhash:\n{b.hash[:8]}…", "green" if i else "amber", 7.8)
        if i: arrow(a, (x - 3.1, 50), (x, 50), color=C["ok"])
    a.text(50, 8, "chaque previous_hash = hash du bloc précédent  →  modifier un ancien bloc casse tous les liens suivants", ha="center", fontsize=8.5, style="italic")
    save(f, path)


def fig_merkle(path, tx_labels, hashes_by_level):
    n = len(tx_labels); f, a = _ax(10.5, 5.5, f"Arbre de Merkle d'un bloc réel ({n} transactions) — feuilles 0x00 / nœuds 0x01")
    lv = hashes_by_level; H = len(lv); pos = []
    for L, row in enumerate(lv):
        m = len(row); xs = [(i + 0.5) * 100 / (len(lv[0]) if L == 0 else len(lv[0]) / (2 ** L)) for i in range(m)] if L == 0 else None
        pos.append(xs)
    xs0 = [100 * (i + .5) / len(lv[0]) for i in range(len(lv[0]))]; pos = [xs0]
    for L in range(1, H):
        prev = pos[-1]; cur = [(prev[2 * i] + prev[2 * i + 1]) / 2 if 2 * i + 1 < len(prev) else prev[2 * i] for i in range(len(lv[L]))]; pos.append(cur)
    for L in range(H):
        y = 8 + L * (80 / max(H - 1, 1)) if H > 1 else 40
        for i, h in enumerate(lv[L]):
            lab = (f"{tx_labels[i]}\n" if L == 0 else "") + h[:6] + "…"
            box(a, pos[L][i] - 5.5, y - 5, 11, 10, lab, "amber" if L == H - 1 else ("blue" if L == 0 else "grey"), 6.5, bold=(L == H - 1))
            if L:
                for c in (2 * i, 2 * i + 1):
                    if c < len(lv[L - 1]): arrow(a, (pos[L - 1][c], 8 + (L - 1) * (80 / max(H - 1, 1)) + 5), (pos[L][i], y - 5), style="-")
    a.text(50, 0, "racine = merkle_root de l'en-tête ; nœud impair promu (pas de duplication) ; preuve d'inclusion O(log n)", ha="center", fontsize=8, style="italic")
    save(f, path)


def fig_tx_flow(path):
    f, a = _ax(11.5, 4.8, "Flux d'une transaction")
    steps = [("Événement agent\n(Prediction, Decision,\nRisk, Execution…)", "blue"), ("Résumé compact +\npayload_hash\n(SHA-256)", "grey"), ("Signature Ed25519\n(clé du rôle ;\npolitique de signataires)", "violet"),
             ("Mempool\n(file d'attente\nlocale, persistable)", "amber"), ("Bloc : Merkle +\nhash + signature\nde l'autorité", "green"), ("[réseau] vote quorum\n→ commit sur\nchaque nœud", "violet"), ("chain.json\n+ preuve\nd'audit", "green")]
    for i, (t, fc) in enumerate(steps):
        box(a, 1 + i * 14, 35, 12.2, 32, t, fc, 7.3)
        if i: arrow(a, (1 + i * 14 - 1.8, 51), (1 + i * 14, 51))
    a.text(50, 20, "Données détaillées : restent dans les fichiers du projet (ledger.jsonl, CSV, rapports) — seule l'empreinte est ancrée", ha="center", fontsize=8.5, style="italic")
    a.text(50, 10, "Échec d'enregistrement/scellement → capturé, transaction conservée en file d'attente, le moteur de trading continue", ha="center", fontsize=8.5, color=C["bad"])
    save(f, path)


def fig_network(path, heads):
    f, a = _ax(9.5, 6, "Réseau permissionné — SIMULATION multi-nœuds (1 processus) + prototype multi-processus localhost")
    pts = {"node1": (50, 80), "node2": (18, 28), "node3": (82, 28)}
    for i, (nid, (x, y)) in enumerate(pts.items()):
        h = heads.get(nid, (0, "", True))
        box(a, x - 14, y - 11, 28, 22, f"{nid}\nclé Ed25519 propre\ncopie de la chaîne\nhauteur {h[0]} · head {h[1][:8]}…\n{'EN LIGNE' if h[2] else 'HORS LIGNE'}", "green" if h[2] else "red", 8)
    for p, q in [((40, 68), (24, 40)), ((60, 68), (76, 40)), ((33, 28), (67, 28))]:
        arrow(a, p, q, style="<|-|>", color=C["edge"])
    a.text(50, 55, "diffusion tx · proposition de bloc · votes\ncommit (bloc + certificat de quorum)\nsync / détection de divergence", ha="center", fontsize=8.5, style="italic")
    a.text(50, 4, "PoA tourniquet · quorum 2/3 · tolère 1 panne (crash) · PAS de garantie byzantine à n=3", ha="center", fontsize=8.5, color=C["bad"])
    save(f, path)


def fig_consensus(path):
    f, a = _ax(11.5, 5.8, "Workflow de consensus (PoA tourniquet + quorum de signatures)")
    cols = {"Client / agents": 8, "Proposeur\n(autorité du tour)": 38, "Validateur A": 66, "Validateur B": 90}
    for n, x in cols.items():
        box(a, x - 8, 88, 16, 8, n, "blue", 8); a.plot([x, x], [6, 88], color=C["edge"], lw=1, ls=":")
    msgs = [(8, 38, 80, "1. tx signée (broadcast)"), (38, 38, 72, "2. build bloc (Merkle, hash, sig)"), (38, 66, 64, "3. PROPOSE"), (38, 90, 58, "3. PROPOSE"),
            (66, 38, 50, "4. VOTE = Ed25519(hash)"), (90, 38, 44, "4. VOTE = Ed25519(hash)"), (38, 38, 36, "5. votes ≥ quorum ?  (2 sur 3)"), (38, 66, 28, "6. COMMIT(bloc + votes)"), (38, 90, 22, "6. COMMIT(bloc + votes)"),
            (66, 66, 14, "7. vérif. quorum → append"), (90, 90, 8, "7. vérif. quorum → append")]
    for x1, x2, y, t in msgs:
        if x1 == x2: a.text(x1 + 1.5 if x1 < 80 else x1 - 1.5, y, t, fontsize=7.8, color=C["ok"], fontweight="bold", ha="left" if x1 < 80 else "right")
        else: arrow(a, (x1, y), (x2, y), t, off=(0, 1.8))
    a.text(50, 1, "Proposeur en panne → l'autorité suivante propose au round+1. Pas de quorum → aucun bloc (sûreté avant vivacité).", ha="center", fontsize=8, style="italic")
    save(f, path)


def fig_integration(path, counts):
    f, a = _ax(11.5, 5.8, "Intégration Agents → Blockchain (transactions réellement enregistrées)")
    rows = [("PredictionAgent", "PREDICTION", "prediction_agent"), ("StrategyAgent", "STRATEGY_DECISION", "strategy_agent"), ("RiskManagementAgent", "RISK_EVALUATION", "risk_agent"),
            ("ExecutionAgent", "ORDER_SUBMITTED / ORDER_EXECUTED", "execution_agent"), ("PortfolioSimulator", "PORTFOLIO_UPDATE", "portfolio"), ("Backtesting", "EXPERIMENT_* / REPORT_HASH", "backtest_engine")]
    for i, (ag, tx, key) in enumerate(rows):
        y = 84 - i * 14.5; box(a, 2, y, 24, 10, ag, "blue", 8.5); box(a, 36, y, 34, 10, tx, "green", 8.5); box(a, 80, y, 18, 10, f"clé : {key}", "violet", 7.2)
        arrow(a, (26.5, y + 5), (36, y + 5), "signe", off=(0, 1.6))
        n = sum(counts.get(t.strip(), 0) for t in tx.replace("_*", "").split("/")) if "*" not in tx else counts.get("EXPERIMENT_STARTED", 0) + counts.get("EXPERIMENT_FINISHED", 0) + counts.get("REPORT_HASH", 0)
        arrow(a, (70.5, y + 5), (80, y + 5)); a.text(53, y - 2.2, f"{n:,} tx dans la chaîne réelle".replace(",", " "), ha="center", fontsize=7.5, style="italic")
    save(f, path)


def fig_tamper(path, results):
    f, ax = plt.subplots(figsize=(10.5, 5)); names = [r["scenario"] for r in results]; ok = [r["detected"] for r in results]
    ax.barh(range(len(names)), [1] * len(names), color=[C["ok"] if o else C["bad"] for o in ok]); ax.set_yticks(range(len(names))); ax.set_yticklabels(names, fontsize=8.5); ax.invert_yaxis()
    for i, r in enumerate(results): ax.text(0.5, i, ("DÉTECTÉ  " if r["detected"] else "NON DÉTECTÉ  ") + r["codes"], ha="center", va="center", color="white", fontsize=8, fontweight="bold")
    ax.set_xticks([]); ax.set_title("Détection de falsification — attaques sur une copie de la chaîne réelle", loc="left", fontweight="bold"); [s.set_visible(False) for s in ax.spines.values()]
    save(f, path)
