"""Page 7 — Research & Audit : démonstration académique. Détails techniques en onglets et panneaux dépliables ; chemins de sources accessibles ici."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import streamlit as st

from audit_bundle import builder as BB

from .. import agents_model as AM
from .. import analytics as A
from .. import backtest_model as BM
from .. import blockchain_model as M
from .. import components as K
from .. import config as C
from .. import dl_model as DM
from .. import overview_model as OM
from .. import risk_model as RM
from .. import services as S
from ..data_access import SourceLog, _resolve, file_sha256, load_csv
from ..formatting import ND, fmt_cell, fmt_int, fmt_pct, fmt_ratio
from . import _shared as SH
from . import blockchain as BV
from .deep_learning import _vpill

STAGES = [("Étape 1 — Cadrage et audit des données", "Périmètre (CSCO, simulation), audit du jeu de données, anomalies documentées.", ["reports/01_dataset_audit.md", "reports/01_project_scope.md"]),
          ("Étape 2 — Preprocessing", "Cible log(Open[t+2]/Open[t+1]), 19 caractéristiques, scaler, découpage Train/Val/Test.", None),
          ("Étape 3 — LSTM/GRU", "Entraînement de LSTM et GRU, comparés aux baselines (zero-return, moyenne d'entraînement).", None),
          ("Étape 4 — Optimisation", "Recherche d'hyperparamètres, 3 graines, test final comparé au baseline.", None),
          ("Étape 5 — Multi-agents", "Quatre agents (prévision, stratégie, risque, exécution), portefeuille simulé, journal d'audit.", None),
          ("Étape 6 — Backtesting", "Rejeu sur la période Test avec coûts, benchmarks, risque, sensibilités.", None),
          ("Étape 7 — Blockchain", "Registre permissionné signé (Ed25519), migration du journal, preuves de Merkle.", None)]
LINEAGE = {
    "Overview": [C.PERF, C.EQUITY, C.RAW_CSV, C.DECISIONS, C.RISK_PROFILE, C.BC_RESULTS, C.STAGE5_CHECK, C.BENCH, C.MA_COMPARISON],
    "Market Data": [C.RAW_CSV, C.PREPROC_META, C.FEATURES_JSON, C.FEATURES_UNSCALED, C.SPLITS, C.AUDIT_REPORT],
    "Deep Learning": [C.TRAIN_METRICS, C.TRAIN_SELECTION, C.TRAIN_PRED, C.OPT_SUMMARY, C.OPT_BY_SEED, C.LSTM_HISTORY, C.GRU_HISTORY, C.FORECAST_QUALITY] + list(C.MODEL_CONFIGS.values()),
    "Multi-Agent System": [C.DECISIONS, C.AGENT_ACTIVITY, C.MA_COMPARISON, C.LEDGER],
    "Backtesting & Risk": [C.PERF, C.EQUITY, C.TRADES, C.YEARLY, C.BENCH_EXT, C.RISK_PERIODS, C.STRESS, C.SENS_EXPO, C.SENS_PARAMS, C.SENS_COSTS, C.BOOTSTRAP, C.DD_EPISODES, C.PLACEBO, C.TRADING_YAML, "outputs/backtesting/risk_profile.csv"],
    "Blockchain Explorer": [C.CHAIN_MAIN, C.CHAIN_LIVE, C.BC_REGISTRY, C.BC_PROOFS, C.BC_RESULTS],
}
DL_DATA = [("reports", "*.md", "text/markdown"), ("project_docs/dashboard", "*.md", "text/markdown")]
DL_FILES = [C.PERF, C.BENCH, C.EQUITY, C.TRADES, C.DECISIONS, C.RISK_PROFILE, C.YEARLY, C.STRESS, C.TRAIN_METRICS, C.OPT_SUMMARY, C.MA_COMPARISON, C.BC_RESULTS, C.BC_REGISTRY, C.BC_PROOFS]
ROOT_DOCS = ["FINAL_DASHBOARD_REPORT.md", "REDESIGN_REPORT.md", "DESIGN_COMPARISON_REPORT.md", "GATE3_GATE4_REPORT.md", "README.md"]


# ---------------------------------------------------------------- onglets
def _tab_arch(root: Path) -> None:
    K.section("Project Architecture")
    K.flow([{"n": "DONNÉES", "title": "CSCO OHLCV", "role": "Étapes 1-2 : audit, features causales, split chronologique", "src": True},
            {"n": "MODÈLES", "title": "LSTM / GRU", "role": "Étapes 3-4 : entraînement, optimisation, baselines"},
            {"n": "AGENTS", "title": "4 agents", "role": "Étape 5 : prévision → stratégie → risque → exécution"},
            {"n": "BACKTEST", "title": "Portefeuille", "role": "Étape 6 : rejeu Test, coûts, benchmarks, risque"},
            {"n": "REGISTRE", "title": "Ledger signé", "role": "Étape 7 : Ed25519, Merkle, vérification indépendante", "src": True}])
    present = {s: (p, n, m) for s, p, n, m in OM.stage_artifact_status(root)}
    rows = []
    for name, desc, extra in STAGES:
        p, n, m = present.get(name, (None, None, []))
        if extra:
            p, n = sum(1 for f in extra if (root / f).is_file()), len(extra)
        ok = bool(n) and p == n
        rows.append({"Étape": name, "Rôle": desc, "Artefacts": f"{p}/{n}" if n else ND, "Statut": K.pill("complet" if ok else "incomplet", "ok" if ok else "warn"), "Manquants": ", ".join(m) if m else "—"})
    K.html_table(rows)
    K.section("Ce que le projet démontre — et ne démontre pas")
    a, b = st.columns(2)
    with a:
        K.note("<b>Démontré.</b> Une chaîne de traitement complète et reproductible (données → modèles → agents → backtest → registre signé) dont les chiffres se recoupent entre étapes ; un registre dont l'intégrité et l'authenticité se vérifient par calcul (SHA-256, Merkle, Ed25519).", "ok")
    with b:
        K.note("<b>Non démontré.</b> Aucune supériorité d'un modèle LSTM/GRU sur le baseline, aucune performance future, aucun consensus distribué, aucun trading réel.", "warn")


def _tab_method(root: Path) -> None:
    log = SourceLog(); p = A.trading_params(root)
    with st.expander("Methodology", expanded=True):
        K.html_table([{"Élément": "Cible", "Choix": "log(Open[t+2] / Open[t+1]) — décision à la clôture de t, entrée à l'Open de t+1"},
                      {"Élément": "Variables", "Choix": "19 features causales (≤ t) ; scaler ajusté sur Train uniquement"},
                      {"Élément": "Modèles", "Choix": "LSTM et GRU, fenêtre de 30 séances, perte MSE ; comparés à Zero-return et à la moyenne d'entraînement"},
                      {"Élément": "Sélection", "Choix": "Validation uniquement (early stopping, hyperparamètres) ; 3 graines à l'Étape 4"},
                      {"Élément": "Règle de supériorité", "Choix": f"MSE Test inférieur d'au moins {C.BETTER_REL_MARGIN:.0%} au baseline ET d'au moins 2 σ inter-graines"},
                      {"Élément": "Agents", "Choix": "Prediction → Strategy (seuil θ dérivé des coûts) → Risk Management → Execution ; exécution à l'Open de t+1"},
                      {"Élément": "Journal d'audit", "Choix": "Événements signés Ed25519, regroupés en blocs, racine de Merkle par bloc"}])
    with st.expander("Experimental Protocol", expanded=True):
        if p:
            K.html_table([{"Paramètre": "Capital initial", "Valeur": fmt_cell(p.get("capital"), "usd", 0), "Source": C.TRADING_YAML}, {"Paramètre": "Frais", "Valeur": fmt_pct(p.get("fee_rate"), 2), "Source": C.TRADING_YAML},
                          {"Paramètre": "Slippage", "Valeur": fmt_pct(p.get("slippage_rate"), 3), "Source": C.TRADING_YAML}, {"Paramètre": "Plafond d'exposition (à l'ordre)", "Valeur": fmt_pct(p.get("max_exposure_fraction"), 0), "Source": C.TRADING_YAML},
                          {"Paramètre": "Taille d'un BUY", "Valeur": fmt_pct(p.get("order_fraction"), 0) + " de la valeur", "Source": C.TRADING_YAML}, {"Paramètre": "Montants d'ordre min / max", "Valeur": f"{fmt_cell(p.get('min_order_value'), 'usd', 0)} / {fmt_cell(p.get('max_order_value'), 'usd', 0)}", "Source": C.TRADING_YAML},
                          {"Paramètre": "Mode / période", "Valeur": f"{p.get('mode', ND)} / {p.get('period', ND)}", "Source": C.TRADING_YAML}, {"Paramètre": "Graines du modèle", "Valeur": ", ".join(map(str, (p.get('model') or {}).get('seeds', []))) or ND, "Source": C.TRADING_YAML}])
        else:
            K.unavailable("Paramètres de simulation")
        sp = log.add(load_csv(root, C.SPLITS, ["split", "n", "first_decision", "last_decision", "usage"]))
        if sp.ok:
            K.show_table([{"Partition": r.split, "Séances": fmt_int(r.n), "Début": r.first_decision, "Fin": r.last_decision, "Usage": r.usage} for r in sp.data.itertuples()])
    K.data_problems(log)


def _tab_results(root: Path) -> None:
    log = SourceLog()
    K.integrity_strip(["test", "no_edge", "below_bh"])
    K.section("Deep Learning — Test, face au baseline Zero-return")
    tc = DM.test_comparison(root, log)
    if tc is None:
        K.unavailable("Comparaison des modèles")
    else:
        K.html_table([{"Modèle": r.model, "MSE": fmt_cell(r.mse, "sci"), "RMSE": fmt_cell(r.rmse, "sci"), "MAE": fmt_cell(r.mae, "sci"), "R²": fmt_cell(r.r2, "ratio", 4),
                       "Écart MSE": fmt_pct(r.delta_mse_vs_baseline_pct, 2) if r.model != C.BASELINE else "—", "Graines": fmt_int(r.n_seeds), "Verdict": _vpill(r.verdict)} for r in tc.itertuples()], {"MSE", "RMSE", "MAE", "R²", "Écart MSE", "Graines"})
    K.section("Backtesting — période Test")
    pm, eq = BM.main_table(root, log), BM.equity(root, log)
    if pm is None:
        K.unavailable("Métriques de backtest")
    else:
        K.html_table([{"Stratégie": r.strategy, "Valeur finale": fmt_cell(r.final_value, "usd"), "Rendement": fmt_cell(r.total_return, "pct"), "CAGR": fmt_cell(r.cagr, "pct"), "Drawdown max": fmt_cell(r.max_drawdown, "pct"),
                       "Sharpe": fmt_cell(r.sharpe_ratio, "ratio", 3), "Trades clôturés": fmt_int(r.n_trades)} for r in pm.itertuples()], {"Valeur finale", "Rendement", "CAGR", "Drawdown max", "Sharpe", "Trades clôturés"})
        row = pm[pm["strategy"] == "DeepTradeSim"]
        chk = BM.recompute_checks(eq, row.iloc[0].to_dict() if len(row) else None)
        if chk:
            ok = all(c["ok"] for c in chk)
            st.markdown('<div class="dts-strip"><span class="lab">Recalcul indépendant depuis la courbe d\'équité</span>' + K.pill("indicateurs concordants" if ok else "écart détecté", "ok" if ok else "bad") + "</div>", unsafe_allow_html=True)
            if not ok:
                st.error("ÉCART entre indicateurs rapportés et courbe d'équité.")
    K.section("Gestion du risque")
    lim = RM.limit_fraction(root, log); es = RM.exposure_stats(eq, lim)
    K.kpis([("Plafond à l'ordre", fmt_pct(lim, 0), None, None, True), ("Exposition max observée", fmt_pct(es.get("max")), None, None, True), ("Exposition moyenne", fmt_pct(es.get("avg")), None, None, True), ("Séances au-dessus du plafond", fmt_int(es.get("n_over")), None, None, True)], cols=4)
    with st.expander("Cohérence entre les Étapes 5, 6 et 7 (réconciliation)", expanded=True):
        chks = OM.reconciliation(root, log)
        n_ok = sum(c.status == "OK" for c in chks); n_bad = sum(c.status == "ECART" for c in chks)
        st.markdown('<div class="dts-strip">' + K.pill(f"{n_ok}/{len(chks)} contrôles concordants", "ok" if n_bad == 0 and n_ok == len(chks) else "bad" if n_bad else "warn") + "</div>", unsafe_allow_html=True)
        if n_bad:
            st.error(f"ÉCART : {n_bad} contrôle(s) de réconciliation en écart.")
        K.show_table([{"Contrôle": c.name, "Source A": c.left_src, "Valeur A": c.left, "Source B": c.right_src, "Valeur B": c.right, "Écart absolu": c.abs_diff, "Statut": {"OK": "cohérent", "ECART": "ÉCART", "INDISPONIBLE": "indisponible"}[c.status]} for c in chks])
    K.data_problems(log)


def _tab_limits(root: Path) -> None:
    log = SourceLog()
    ab = log.add(load_csv(root, C.ALPHA_BETA, ["strategy", "alpha_t"]))
    at = None
    if ab.ok:
        r = ab.data[ab.data["strategy"] == "DeepTradeSim"]
        at = float(r["alpha_t"].iloc[0]) if len(r) else None
    rows = [("Données", "Jeu de Test déjà consulté (Étapes 3 à 6)", "Aucune évaluation hors échantillon indépendante ; aucune période vierge n'existe.", "warn"),
            ("Données", "Un seul actif (CSCO), long-only, une seule période", "Résultats non généralisables à d'autres actifs ou régimes de marché.", "warn"),
            ("Modèles", "Aucun modèle ne bat le baseline Zero-return", "R² ≈ 0 : la cible Open→Open à 2 jours est quasi imprévisible ; l'optimisation ramène les modèles au niveau du baseline.", "warn"),
            ("Backtest", "Un seul trade clôturé (configuration historique)", "Taux de réussite et statistiques par trade non significatifs.", "warn"),
            ("Backtest", f"Alpha non significatif (t = {fmt_ratio(at, 2)})" if at is not None else "Alpha non significatif", "Le rendement provient surtout de l'exposition à un marché haussier, pas d'un pouvoir prédictif démontré.", "warn"),
            ("Backtest", "Inférieur au Buy & Hold", "Drawdown plus faible expliqué par une exposition moyenne plus faible (≈ 38 %).", "neutral"),
            ("Backtest", "Coûts proportionnels constants, dividendes non simulés", "Frais et slippage fixes ; pas de modèle d'impact de marché.", "neutral"),
            ("Backtest", "Sensibilités descriptives", "Jamais utilisées pour choisir un paramètre.", "neutral"),
            ("Risque", "Plafond d'exposition vérifié à l'ordre, non en continu", "L'exposition réelle peut dériver au-dessus de 50 % quand le cours monte ; comportement historique conservé.", "neutral"),
            ("Blockchain", "Réseau permissionné, autorité unique (quorum 0), vérification locale", "Intégrité et authenticité seulement ; ni réseau distribué, ni testnet, ni mainnet, aucun accès distant.", "blue"),
            ("Blockchain", "Réécriture complète de la chaîne", "Détectée par les signatures Ed25519 et l'ancrage de la tête, pas par le seul chaînage de hashs.", "blue")]
    K.html_table([{"Domaine": a, "Limitation": b, "Portée": c, "Niveau": K.pill({"warn": "Important", "neutral": "Contexte", "blue": "Périmètre"}[t], t, dot=False)} for a, b, c, t in rows])
    K.data_problems(log)


def _tab_chain(root: Path) -> None:
    K.integrity_strip(["local_chain"])
    for key in ("main", "live"):
        with st.expander(M.CHAINS[key][0], expanded=key == "main"):
            b = S.get_chain(root, key)
            if b is None:
                K.unavailable("Chaîne")
                M.load_chain(root, key, log := SourceLog()); K.data_problems(log)
                continue
            v = S.get_verification(root, key, b[0])
            if v:
                BV.render_verification(v)
    refs = M.references(root, SourceLog()).get("results")
    with st.expander("Résultats enregistrés à l'Étape 7 (non recalculés ici)"):
        if not refs:
            K.unavailable("results.json")
        else:
            onc, net = refs.get("onchain"), refs.get("network_simulation")
            if isinstance(onc, dict):
                K.note(f"<b>Ancrage on-chain</b> : {onc.get('backend', 'n/d')} — {onc.get('registered_hashes', 'n/d')} empreintes ; non déployé sur un testnet/mainnet.", "blue")
            if isinstance(net, dict):
                K.note(f"<b>Réseau</b> : {net.get('mode', 'n/d')} — simulation, pas un réseau distribué réel.", "blue")
            tam = refs.get("tamper")
            if isinstance(tam, list) and tam:
                K.html_table([{"Scénario de falsification": t.get("scenario"), "Détecté": K.pill("OUI", "ok") if t.get("detected") else K.pill("NON", "bad"), "Premier bloc fautif": t.get("first_bad_block")} for t in tam if isinstance(t, dict)])


def _registered(root: Path) -> dict[str, dict]:
    ch, _ = M.load_chain(root, "main", SourceLog())
    if ch is None:
        return {}
    return {t["payload"]["path"]: t["payload"] for b in ch["blocks"] for t in b["transactions"] if t["tx_type"] == "REPORT_HASH" and "path" in t["payload"]}


def _tab_sources(root: Path) -> None:
    reg = _registered(root)
    pages: dict[str, list[str]] = {}
    for pg, files in LINEAGE.items():
        for f in files:
            pages.setdefault(f, []).append(pg)
    extra = [C.BC_REPORT]
    rows, n_ok, n_bad = [], 0, 0
    for rel in sorted(set(reg) | set(pages) | set(extra)):
        p = _resolve(root, rel)
        pgs = ", ".join(pages.get(rel, [])) or "—"
        if p is None or not p.is_file() or p.stat().st_size == 0:
            rows.append({"Fichier": rel, "Lu par": pgs, "État": "absent", "Taille (o)": ND, "SHA-256 actuel": "—", "Dans la chaîne": "oui" if rel in reg else "non", "Concordance": "ÉCART (absent)" if rel in reg else "—"})
            n_bad += rel in reg
            continue
        h = file_sha256(p)
        if rel in reg:
            good = reg[rel].get("sha256") == h
            n_ok, n_bad = n_ok + good, n_bad + (not good)
            conc = "conforme" if good else "ÉCART"
        else:
            conc = "non enregistré"
        rows.append({"Fichier": rel, "Lu par": pgs, "État": "OK", "Taille (o)": fmt_int(p.stat().st_size), "SHA-256 actuel": h, "Dans la chaîne": "oui" if rel in reg else "non", "Concordance": conc})
    if not reg:
        st.warning("Aucune empreinte enregistrée lisible (chaîne indisponible) : aucune concordance ne peut être affirmée.")
    else:
        K.status_banner(not n_bad, f"{n_ok}/{len(reg)} fichiers enregistrés dans la chaîne ont une empreinte SHA-256 identique à celle du fichier actuel" + ("." if not n_bad else f" — {n_bad} écart(s)/absence(s)."), "SOURCES CONFORMES" if not n_bad else "ÉCART DÉTECTÉ")
        if n_bad:
            st.error(f"ÉCART : {n_bad} fichier(s) source ne correspondent plus à l'empreinte enregistrée dans la chaîne.")
    f = st.text_input("Filtrer (chemin ou page)", "", key="src_filter")
    d = pd.DataFrame(rows)
    if f:
        d = d[d["Fichier"].str.contains(f, case=False) | d["Lu par"].str.contains(f, case=False)]
    K.df(d, hide_index=True, height=420)
    st.caption("« non enregistré » : la chaîne ne contient pas d'empreinte pour ce fichier, aucune conclusion n'en est tirée. Les empreintes sont recalculées à chaque affichage.")


@st.cache_data(show_spinner="Construction et vérification de l'Audit Bundle…", max_entries=3)
def _bundle(root_s: str, sig: str, full: bool):
    try:
        files, info = BB.build_bundle(Path(root_s), full)
    except BB.BundleError as e:
        return {"error": str(e)}
    return {"zip": BB.zip_bytes(files), "files": {n: (len(d), BB.hashlib.sha256(d).hexdigest()) for n, d in sorted(files.items())}, "report": info["report"], "omitted": info["omitted"],
            "genesis": info["genesis"], "head": info["head"], "keys_sha": info["keys_sha"]}


def _tab_bundle(root: Path) -> None:
    K.note("Archive autonome permettant de vérifier le registre <b>sans le dashboard</b> : <code>chain.json</code>, clés <b>publiques</b>, hash Genesis, preuves, <code>verify_ledger.py</code> (bibliothèque standard) et README. "
           "Aucune clé privée, aucun secret (contrôle bloquant à la génération).", "blue")
    full = st.checkbox("Inclure aussi les gros ledgers de l'Étape 5 (autres expériences)", value=False, key="bundle_full")
    if st.button("Générer l'Audit Bundle", type="primary", key="bundle_go"):
        st.session_state["bundle_on"] = True
    if not st.session_state.get("bundle_on"):
        st.caption("La génération lit les fichiers du projet (lecture seule) et construit l'archive en mémoire (≈ 5 s).")
        return
    sig = "|".join(S.sha(root, r) for r in (C.CHAIN_MAIN, C.CHAIN_LIVE, C.BC_REGISTRY, C.BC_PROOFS, C.BC_RESULTS))
    b = _bundle(str(root), sig, bool(full))
    if "error" in b:
        st.error(f"Bundle non généré : {b['error']}")
        return
    rep = b["report"]
    K.status_banner(rep["result"] == "PASS", f"Vérification exécutée à la génération sur le contenu de l'archive : <b>{rep['result']}</b>", "AUDIT BUNDLE VALIDE" if rep["result"] == "PASS" else "ÉCHEC")
    st.download_button("Télécharger DeepTradeSim_AuditBundle.zip", b["zip"], file_name="DeepTradeSim_AuditBundle.zip", mime="application/zip", type="primary", key="bundle_dl")
    K.df(pd.DataFrame([{"Fichier": n, "Taille (o)": fmt_int(s), "SHA-256": h} for n, (s, h) in b["files"].items()]), hide_index=True)
    if b["omitted"]:
        st.warning("Éléments non inclus (absents ou volumineux) : " + " ; ".join(b["omitted"]))
    K.kv([("Hash Genesis", K.hash_chip(b["genesis"])), ("Hash de tête", K.hash_chip(b["head"])), ("SHA-256 de public_keys.json", K.hash_chip(b["keys_sha"]))])
    st.caption("Empreintes à comparer par un autre canal que l'archive.")
    st.code("unzip DeepTradeSim_AuditBundle.zip && cd DeepTradeSim_AuditBundle\npython verify_ledger.py                      # code de sortie 0 = PASS, 1 = FAIL\npython verify_ledger.py --pure-python        # sans aucune dépendance (≈ 25 s)", language="bash")
    disk = root / "audit_bundle_export" / f"{BB.BUNDLE_NAME}.zip"
    if disk.is_file():
        st.caption(f"Une copie pré-générée existe dans le projet : `audit_bundle_export/{disk.name}` (SHA-256 {file_sha256(disk)[:16]}…).")


def _tab_reports(root: Path) -> None:
    items: list[tuple[str, str, str]] = []
    for d, pat, mime in DL_DATA:
        for f in sorted((root / d).glob(pat)) if (root / d).is_dir() else []:
            items.append((f"{d}/{f.name}", f.name, mime))
    for rel in ROOT_DOCS:
        if (root / rel).is_file():
            items.append((rel, rel, "text/markdown"))
    items += [(rel, Path(rel).name, "text/csv" if rel.endswith(".csv") else "application/json") for rel in DL_FILES]
    shown, cols = 0, st.columns(2)
    for rel, name, mime in items:
        p = _resolve(root, rel)
        if p is None or not p.is_file() or p.stat().st_size == 0 or p.stat().st_size > 25_000_000 or BB.FORBIDDEN_NAMES.search(rel):
            continue
        cols[shown % 2].download_button(f"{rel} ({fmt_int(p.stat().st_size)} o)", p.read_bytes(), file_name=name, mime=mime, key=f"dl_{rel}")
        shown += 1
    if not shown:
        K.unavailable("Fichiers téléchargeables")
    st.caption("Fichiers réellement présents, en lecture seule ; les fichiers de clés sont exclus.")


def render(root: Path) -> None:
    K.page_header("07 · Research & Audit", "Démonstration académique", "Architecture, méthode, résultats, limites et preuves — consultation locale, aucun accès distant configuré.",
                  [K.pill("Consultation locale", "neutral", dot=False), K.pill("Aucune clé privée", "ok", dot=False)])
    K.integrity_strip(["test", "no_edge", "below_bh", "local_chain"])
    t = st.tabs(["Architecture", "Methodology & Protocol", "Scientific Results", "Limitations", "Blockchain Verification", "Source Integrity", "Audit Bundle", "Reports"])
    with t[0]: _tab_arch(root)
    with t[1]: _tab_method(root)
    with t[2]: _tab_results(root)
    with t[3]: _tab_limits(root)
    with t[4]: _tab_chain(root)
    with t[5]: _tab_sources(root)
    with t[6]: _tab_bundle(root)
    with t[7]: _tab_reports(root)
