"""Page 3 — Deep Learning : LSTM et GRU, toujours comparés au baseline Zero-return (aucun modèle n'est présenté artificiellement comme performant)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .. import components as K
from .. import config as C
from .. import dl_model as DM
from .. import theme as T
from ..data_access import SourceLog, load_csv, load_json
from ..formatting import ND, fmt_cell, fmt_int, fmt_pct, fmt_ratio

MODEL_LABEL = {"zero_return": "Baseline Zero-return", "train_mean": "Baseline moyenne d'entraînement", "lstm_etape3": "LSTM — Étape 3", "gru_etape3": "GRU — Étape 3",
               "lstm_etape4": "LSTM — Étape 4 (3 graines)", "gru_etape4": "GRU — Étape 4 (3 graines)"}
MODEL_COL = {"lstm": T.BLUE, "gru": "#7FB2FF", "zero_return": "#9FB0C8", "train_mean": "#6D7F9B"}
SPLIT_COL = {"train": T.BLUE, "validation": "#7C8FB0", "test": T.ORANGE}


def _vpill(v: str) -> str:
    if v.startswith("Meilleur"):
        return K.pill("Supérieur (≥1 % et ≥2σ)", "ok")
    if v.startswith("Moins bon"):
        return K.pill("Moins bon que le baseline", "bad")
    if v.startswith("Baseline"):
        return K.pill("Référence", "neutral", dot=False)
    if v.startswith("Équivalent"):
        return K.pill("Équivalent (dans le bruit)", "warn")
    return K.pill("Non démontré", "warn")


def _cfg_row(label: str, cfg: dict | None) -> dict | None:
    if not cfg:
        return None
    spec = cfg.get("spec") or {}
    m, t = cfg.get("model") or {}, cfg.get("training") or {}
    g = lambda *ks: next((src[k] for src in (spec, m, t, cfg) for k in ks if k in src and src[k] is not None), None)  # noqa: E731
    return {"Modèle": label, "Hidden": g("hidden_size"), "Couches": g("num_layers"), "Dropout": g("dropout"), "Dropout tête": g("head_dropout"), "Lookback": g("lookback", "lookback_window"),
            "Optimiseur": g("optimizer") or "adam", "LR": g("lr", "learning_rate"), "Weight decay": g("weight_decay"), "Batch": g("batch_size"), "Clip": g("clip", "gradient_clip_norm"), "Paramètres": g("n_parameters")}


def _fr(x, d: int = 2, sign: bool = False) -> str:
    """Nombre au format français (virgule décimale) ; n/d si non fini."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return ND
    if v != v:
        return ND
    return f"{v:+.{d}f}".replace(".", ",") if sign else f"{v:.{d}f}".replace(".", ",")


def _tab_robustness(root: Path, log: SourceLog) -> None:
    """Étape 8 (ajout) : écarts à la baseline testés statistiquement + analyse de puissance. Lecture seule de outputs/robustness/."""
    pt = log.add(load_csv(root, C.ROBUST_PAIRED)); pw = log.add(load_csv(root, C.ROBUST_POWER)); sm = log.add(load_json(root, C.ROBUST_SUMMARY))
    if not (pt.ok and pw.ok and sm.ok):
        K.unavailable("Résultats de l'Étape 8 (exécuter `python -m src.run_stage8`)")
        return
    t, p, s = pt.data, pw.data, sm.data
    g = t[t["model"] == "gru_system"].iloc[0]
    d, sh = s["directional_gru_system"], s["sharpe"]
    K.note("<b>Étape 8 — ajout en lecture seule.</b> Les prévisions déjà produites sont comparées à la baseline Zero-return par des tests appariés (Diebold-Mariano, bootstrap par blocs). "
           "Le Test a déjà été consulté : ces tests décrivent ce qui est <b>détectable</b>, ils ne servent à sélectionner aucun modèle.", "warn")
    K.kpis([("GRU système vs baseline", _fr(g.improvement_pct, 2, True) + " %", f"IC 95 % [{_fr(g.ci_low_pct)} ; {_fr(g.ci_high_pct)}] : contient 0", "warn"),
            ("Précision directionnelle", _fr(100 * d["accuracy"], 1) + " %", f"« toujours haussier » : {_fr(100 * d['always_up_accuracy'], 1)} % (p = {_fr(d['p_vs_always_up'], 2)})", "warn"),
            ("Amélioration détectable (Test actuel)", f"{_fr(s['mde_pct_test_976_empirical_gru'], 1)} à {_fr(s['mde_pct_test_976_gaussian'], 1)} %", f"{s['n_test']} séances ≈ {_fr(sh['years_observed'], 1)} ans", None),
            ("Durée pour détecter 1 % de MSE", f"≈ {_fr(p.loc[p['improvement_pct'] == 1.0, 'years_gaussian'].iloc[0], 0)} ans", "une seule action, puissance 80 %", None),
            ("Sharpe : durée nécessaire", f"{_fr(sh['years_needed_for_significance'], 1)} ans", f"observé : {_fr(sh['years_observed'], 1)} ans · IC [{_fr(sh['ci_low'])} ; {_fr(sh['ci_high'])}]", "warn")], cols=5)
    a, b = st.columns([1.35, 1])
    with a:
        with K.card("Amélioration relative du MSE Test vs baseline", "IC 95 % bootstrap par blocs ; > 0 = meilleur que le baseline"):
            tt = t.iloc[::-1]
            fig = go.Figure(go.Scatter(x=tt["improvement_pct"], y=tt["label"], mode="markers", marker=dict(size=11, color=T.BLUE),
                                       error_x=dict(type="data", symmetric=False, array=tt["ci_high_pct"] - tt["improvement_pct"], arrayminus=tt["improvement_pct"] - tt["ci_low_pct"], color="#7FB2FF"),
                                       hovertemplate="%{y}<br>%{x:.2f} %<extra></extra>"))
            fig.add_vline(x=0, line_dash="dash", line_color=T.ORANGE); fig.update_xaxes(title_text="Amélioration du MSE (%)"); K.plot(fig, 330)
    with b:
        with K.card("Durée de données nécessaire", "puissance 80 %, seuil 5 %, une action, prédicteur calibré (gaussien)"):
            fig = go.Figure(go.Bar(x=[f"{v:g} %" for v in p["improvement_pct"]], y=p["years_gaussian"], marker_color=T.BLUE, text=[_fr(v, 1) + " ans" for v in p["years_gaussian"]], textposition="outside"))
            fig.add_hline(y=sh["years_observed"], line_dash="dash", line_color=T.ORANGE, annotation_text="Test actuel", annotation_font_color=T.ORANGE, annotation_position="top left")
            fig.update_xaxes(title_text="Amélioration du MSE à détecter", type="category"); fig.update_yaxes(title_text="Années"); K.plot(fig, 330)
    with K.card("Tests appariés contre la baseline « rendement nul »", "p bilatéral ; Bonferroni sur 5 comparaisons"):
        K.show_table([{"Modèle": r.label, "Écart MSE (%)": _fr(r.improvement_pct, 2, True), "IC 95 %": f"[{_fr(r.ci_low_pct)} ; {_fr(r.ci_high_pct)}]", "p (DM)": _fr(r.p_two_sided, 4),
                       "p Bonferroni": _fr(r.p_two_sided_bonferroni, 4), "Verdict": r.verdict} for r in t.itertuples()])
    tech = log.add(load_csv(root, C.ROBUST_TECH)); hits = log.add(load_csv(root, C.ROBUST_HITS))
    if tech.ok and hits.ok:
        a2, b2 = st.columns(2)
        with a2:
            with K.card("Référence à règles techniques (SMA 20/50)", "mêmes données, coûts, plafonds et dates d'exécution ; règle fixée a priori"):
                K.show_table([{"Stratégie": r.strategy, "Capital final ($)": f"{r.final_value:,.0f}".replace(",", " "), "Rendement": _fr(100 * r.total_return, 1) + " %", "Sharpe": _fr(r.sharpe_ratio, 2),
                               "Drawdown max": _fr(100 * r.max_drawdown, 1) + " %", "Ordres": int(r.n_fills), "Coûts ($)": _fr(r.total_trading_costs, 0)} for r in tech.data.itertuples()])
        with b2:
            with K.card("Taux de réussite des opérations", "Wilson 95 % ; réalisé = lots clôturés ; « + ouverts » = gain latent au dernier Open, non réalisé ; lots non indépendants (IC indicatif)"):
                K.show_table([{"Mesure": r.mesure, "Gagnants / n": f"{int(r.gagnants)} / {int(r.n)}", "Taux": _fr(100 * r.taux, 1) + " %", "IC 95 %": f"[{_fr(100 * r.ic95_bas, 0)} ; {_fr(100 * r.ic95_haut, 0)}] %"} for r in hits.data.itertuples()])
    st.caption("Lecture : plus de données améliorerait surtout la capacité à DÉTECTER un avantage, sans garantir qu'il existe. "
               "Le taux de hausse réalisé (≈ 53 %) explique à lui seul la précision directionnelle du modèle, qui prédit « hausse » dans ~88 % des cas.")


def render(root: Path) -> None:
    log = SourceLog()
    tc = DM.test_comparison(root, log); m3 = DM.stage3_metrics(root, log); sel = DM.selection_flags(root, log)
    fq = log.add(load_json(root, C.FORECAST_QUALITY)); fqd = fq.data if fq.ok else {}
    K.page_header("03 · Deep Learning", "Modèles LSTM et GRU", "Prévision du rendement Open→Open à 2 jours, évaluée contre des baselines sans modèle.",
                  [K.pill("19 features · fenêtre 30", "neutral", dot=False), K.pill("3 graines (Étape 4)", "neutral", dot=False)])
    K.integrity_strip(["test", "no_edge"])

    superior = tc is not None and tc["verdict"].str.startswith("Meilleur").any()
    if tc is None:
        K.unavailable("Résumé des métriques de Test")
    else:
        base = tc[tc["model"] == C.BASELINE].iloc[0]
        deep = tc[tc["model"].isin(["lstm_etape4", "gru_etape4"])].sort_values("mse")
        best = deep.iloc[0] if len(deep) else None
        if superior:
            K.note("<b>Au moins un modèle satisfait la règle de supériorité</b> (écart ≥ 1 % et ≥ 2 σ inter-graines) : voir l'onglet Baseline Comparison.", "ok")
        else:
            K.note("<b>Aucun modèle ne démontre de supériorité sur le baseline Zero-return.</b> Les écarts de MSE Test sont dans le bruit (< 1 % ou < 2 σ inter-graines) ; ne pas interpréter ces résultats comme un pouvoir prédictif.", "warn")
        K.kpis([("MSE Test — baseline", fmt_cell(base.mse, "sci"), "Zero-return", None),
                ("MSE le plus bas (profond)", MODEL_LABEL.get(best.model, best.model).split(" — ")[0] if best is not None else ND, f"MSE {fmt_cell(best.mse, 'sci')}" if best is not None else None, None),
                ("Écart de MSE vs baseline", fmt_pct(best.delta_mse_vs_baseline_pct, 2) if best is not None else ND, "négatif = meilleur", None),
                ("R² Test", fmt_cell(best.r2, "ratio", 4) if best is not None else ND, "≈ 0 : pas d'explication de la variance", None),
                ("Précision directionnelle", fmt_pct(best.da) if best is not None else ND, "référence 50 %", None),
                ("IC de Spearman (backtest)", fmt_cell(fqd.get("spearman_ic"), "ratio", 3), "prévisions Test, système complet", None)], cols=6)

    tabs = st.tabs(["Model Architecture", "Training Results", "Model Comparison", "Predictions vs Actual", "Error Analysis", "Baseline Comparison", "Random Seed Analysis", "Statistical Robustness"])

    # ------------------------------------------------------------ architecture
    with tabs[0]:
        cfgs = DM.model_configs(root, log)
        rows = [r for r in (_cfg_row(k, v) for k, v in cfgs.items()) if r]
        K.section("Architecture", "identique pour LSTM et GRU (seule la cellule récurrente change)")
        if rows:
            r0 = rows[-1]
            K.flow([{"n": "ENTRÉE", "title": f"Fenêtre {fmt_int(r0['Lookback'])} × 19", "role": "30 séances de 19 features causales, normalisées (scaler ajusté sur Train)", "src": True},
                    {"n": "RÉCURRENT", "title": "LSTM ou GRU", "role": f"{r0['Couches']} couche(s), hidden {r0['Hidden']}, dropout {r0['Dropout']}"},
                    {"n": "TÊTE", "title": "Dense", "role": "Dernier état caché → 1 sortie ; dropout de tête selon l'Étape 4"},
                    {"n": "SORTIE", "title": "ŷ  (log-rendement)", "role": "log(Open[t+2] / Open[t+1]) ; perte MSE", "src": True}])
            K.df(pd.DataFrame([{k: ("—" if v is None else v) for k, v in r.items()} for r in rows]).astype(str), hide_index=True)
        else:
            K.unavailable("Configurations des modèles")
        if sel:
            st.caption(f"Sélection Étape 3 sur la Validation uniquement : modèle `{sel.get('selected_deep_model', ND)}` ; bat le baseline en Validation : {sel.get('beats_zero_on_validation', ND)} ; Test consulté avant sélection : {sel.get('test_consulted_before_selection', ND)}.")

    # ------------------------------------------------------------ training
    with tabs[1]:
        a, b = st.columns(2)
        with a:
            with K.card("Courbes d'apprentissage", "Loss MSE par époque (Étape 3)"):
                fig = go.Figure(); any_ = False
                for name, rel in (("LSTM", C.LSTM_HISTORY), ("GRU", C.GRU_HISTORY)):
                    h = log.add(load_csv(root, rel, ["epoch", "train_loss", "val_loss"]))
                    if h.ok:
                        any_ = True; col = MODEL_COL[name.lower()]
                        fig.add_trace(go.Scatter(x=h.data["epoch"], y=h.data["train_loss"], name=f"{name} — Train", mode="lines", line=dict(color=col, width=1.6, dash="dot")))
                        fig.add_trace(go.Scatter(x=h.data["epoch"], y=h.data["val_loss"], name=f"{name} — Validation", mode="lines", line=dict(color=col, width=2.2)))
                        be = (sel or {}).get("best_epoch", {}).get(name.lower())
                        if be is not None and be in set(h.data["epoch"]):
                            fig.add_trace(go.Scatter(x=[be], y=[float(h.data.loc[h.data["epoch"] == be, "val_loss"].iloc[0])], mode="markers", marker=dict(color=T.ORANGE, size=9, symbol="diamond"), name=f"{name} — meilleure époque", showlegend=False))
                if any_:
                    fig.update_xaxes(title_text="Époque"); fig.update_yaxes(title_text="MSE", tickformat=".1e"); K.plot(fig, 320)
                    st.caption("Losses en Étape 3 (poids sélectionnés sur la Validation). Losses calculées sur les données mises à l'échelle.")
                else:
                    K.unavailable("Historique d'entraînement")
        with b:
            with K.card("Résultats par partition", "Train, Validation et Test distingués"):
                if m3 is None:
                    K.unavailable("Métriques de l'Étape 3")
                else:
                    metric = st.segmented_control("Métrique", ["mse", "rmse", "mae", "r2"], default="rmse", key="dl_metric", format_func=str.upper) or "rmse"
                    fig = go.Figure()
                    for sp_ in ("train", "validation", "test"):
                        d = m3[m3["split"] == sp_]
                        fig.add_trace(go.Bar(x=[MODEL_LABEL.get(x, x).replace("Baseline ", "") for x in d["model"]], y=d[metric], name=sp_.capitalize() + (" (déjà consulté)" if sp_ == "test" else ""), marker_color=SPLIT_COL[sp_]))
                    fig.update_layout(barmode="group", hovermode="closest"); K.plot(fig, 320)
        if m3 is not None:
            with st.expander("Table complète des métriques par partition (Étape 3)"):
                d = m3.copy()
                K.show_table([{"Modèle": r.model, "Partition": r.split, "MSE": fmt_cell(r.mse, "sci"), "RMSE": fmt_cell(r.rmse, "sci"), "MAE": fmt_cell(r.mae, "sci"), "R²": fmt_cell(r.r2, "ratio", 4),
                               "Précision directionnelle": fmt_pct(r.directional_accuracy)} for r in d.itertuples()])

    # ------------------------------------------------------------ comparison
    with tabs[2]:
        if tc is None:
            K.unavailable("Comparaison des modèles")
        else:
            with K.card("Métriques Test — tous les modèles", "Jeu de Test déjà consulté ; MSE, RMSE, MAE en échelle de log-rendement"):
                K.html_table([{"Modèle": MODEL_LABEL.get(r.model, r.model), "MSE": fmt_cell(r.mse, "sci"), "RMSE": fmt_cell(r.rmse, "sci"), "MAE": fmt_cell(r.mae, "sci"), "R²": fmt_cell(r.r2, "ratio", 4),
                               "Écart MSE vs baseline": fmt_pct(r.delta_mse_vs_baseline_pct, 2) if r.model != C.BASELINE else "—", "Lecture": _vpill(r.verdict)} for r in tc.itertuples()],
                              {"MSE", "RMSE", "MAE", "R²", "Écart MSE vs baseline"})
            with K.card("Écart de MSE relatif au baseline", "Barres d'erreur = ±2 σ inter-graines (modèles à plusieurs graines)"):
                d = tc[tc["model"] != C.BASELINE]
                base = float(tc.loc[tc["model"] == C.BASELINE, "mse"].iloc[0])
                err = (2 * d["mse_std"].fillna(0) / base) * 100
                fig = go.Figure(go.Bar(x=[MODEL_LABEL.get(m, m) for m in d["model"]], y=d["delta_mse_vs_baseline_pct"] * 100, error_y=dict(type="data", array=err, color=T.MUTED, thickness=1.2),
                                       marker_color=[T.RED if v > 0.01 else "#7C8FB0" for v in d["delta_mse_vs_baseline_pct"]], hovertemplate="%{y:+.2f} %<extra></extra>"))
                fig.add_hline(y=0, line_color=T.MUTED); fig.add_hrect(y0=-1, y1=1, fillcolor=T.ORANGE, opacity=.08, line_width=0, annotation_text="zone « équivalent » (±1 %)", annotation_font_color=T.MUTED, annotation_position="top left")
                fig.update_yaxes(title_text="Δ MSE vs baseline (%) — négatif = meilleur", ticksuffix=" %"); fig.update_layout(hovermode="closest"); K.plot(fig, 320)

    # ------------------------------------------------------------ predictions
    with tabs[3]:
        models, splits = DM.prediction_models_splits(root, log)
        pm = [m for m in models if m in ("lstm", "gru")]
        if not pm:
            K.note("Fichier de prédictions indisponible (<b>n/d</b>). Les prédictions de l'Étape 4 ne sont pas exportées séparément.", "neutral")
        else:
            c = st.columns([1, 1, 3])
            mdl = c[0].selectbox("Modèle (Étape 3)", pm, index=pm.index("gru") if "gru" in pm else 0, key="dl_pm"); spl = c[1].selectbox("Partition", splits, index=1, key="dl_ps")
            d = DM.predictions(root, mdl, spl, log)
            if d is None:
                K.unavailable("Prédictions pour cette combinaison")
            else:
                d = d.assign(decision_date=pd.to_datetime(d["decision_date"]))
                corr = float(np.corrcoef(d["y_true"], d["y_pred"])[0, 1]); ratio = float(d["y_pred"].std() / d["y_true"].std())
                K.kpis([("Observations", fmt_int(len(d)), spl, None, True), ("Corrélation ŷ / y", fmt_ratio(corr, 3), None, None, True), ("σ(ŷ) / σ(y)", fmt_ratio(ratio, 3), "≪ 1 : amplitude non suivie", None, True),
                        ("Précision directionnelle", fmt_pct(float((np.sign(d["y_pred"]) == np.sign(d["y_true"])).mean())), "séances à signe non nul", None, True)], cols=4)
                a, b = st.columns([2, 1])
                with a:
                    with K.card("Prédictions vs valeurs réelles", f"{mdl.upper()} · {spl}"):
                        fig = go.Figure()
                        fig.add_trace(go.Scatter(x=d["decision_date"], y=d["y_true"], name="Rendement réel", mode="lines", line=dict(color="#4A5B75", width=1)))
                        fig.add_trace(go.Scatter(x=d["decision_date"], y=d["y_pred"], name=f"Prédiction {mdl.upper()}", mode="lines", line=dict(color=T.BLUE, width=1.8)))
                        fig.update_yaxes(title_text="Log-rendement", tickformat=".1%"); K.plot(fig, 340)
                with b:
                    with K.card("ŷ contre y", "diagonale = prédiction parfaite"):
                        lim = float(np.quantile(np.abs(d["y_true"]), 0.995))
                        fig = go.Figure(go.Scattergl(x=d["y_true"], y=d["y_pred"], mode="markers", marker=dict(size=4, color=T.BLUE, opacity=.5), hovertemplate="réel %{x:.2%}<br>prédit %{y:.2%}<extra></extra>"))
                        fig.add_trace(go.Scatter(x=[-lim, lim], y=[-lim, lim], mode="lines", line=dict(color=T.MUTED, dash="dash"), hoverinfo="skip"))
                        fig.update_xaxes(range=[-lim, lim], title_text="Réel", tickformat=".0%"); fig.update_yaxes(title_text="Prédit", tickformat=".1%"); fig.update_layout(showlegend=False, hovermode="closest"); K.plot(fig, 340)

    # ------------------------------------------------------------ erreurs
    with tabs[4]:
        models, splits = DM.prediction_models_splits(root, log)
        pm = [m for m in models if m in ("lstm", "gru")]
        if not pm:
            K.note("Prédictions indisponibles (<b>n/d</b>).", "neutral")
        else:
            c = st.columns([1, 1, 3])
            mdl = c[0].selectbox("Modèle (Étape 3)", pm, index=pm.index("gru") if "gru" in pm else 0, key="dl_em"); spl = c[1].selectbox("Partition", splits, index=2 if len(splits) > 2 else 0, key="dl_es")
            d = DM.predictions(root, mdl, spl, log); z = DM.predictions(root, "zero_return", spl, log)
            if d is None:
                K.unavailable("Erreurs pour cette combinaison")
            else:
                d = d.assign(decision_date=pd.to_datetime(d["decision_date"]))
                a, b = st.columns(2)
                with a:
                    with K.card("Distribution des résidus", "résidu = réel − prédit"):
                        fig = go.Figure()
                        lim = float(np.quantile(np.abs(d["residual"]), 0.995))
                        fig.add_trace(go.Histogram(x=d["residual"].clip(-lim, lim), name=mdl.upper(), marker_color=T.BLUE, opacity=.6, nbinsx=70, histnorm="probability density"))
                        if z is not None:
                            fig.add_trace(go.Histogram(x=z["residual"].clip(-lim, lim), name="Zero-return", marker_color="#9FB0C8", opacity=.45, nbinsx=70, histnorm="probability density"))
                        fig.update_layout(barmode="overlay", hovermode="closest"); fig.update_xaxes(title_text="Résidu (tronqué au quantile 99,5 %)", tickformat=".0%"); K.plot(fig, 310)
                with b:
                    with K.card("Erreur absolue glissante", "moyenne sur 60 séances"):
                        fig = go.Figure()
                        fig.add_trace(go.Scatter(x=d["decision_date"], y=d["residual"].abs().rolling(60).mean(), name=mdl.upper(), mode="lines", line=dict(color=T.BLUE, width=2)))
                        if z is not None:
                            zz = z.assign(decision_date=pd.to_datetime(z["decision_date"]))
                            fig.add_trace(go.Scatter(x=zz["decision_date"], y=zz["residual"].abs().rolling(60).mean(), name="Zero-return", mode="lines", line=dict(color="#9FB0C8", width=1.6, dash="dot")))
                        fig.update_yaxes(title_text="MAE glissante", tickformat=".2%"); K.plot(fig, 310)
                if z is not None and float(z["residual"].abs().mean()) > 0:
                    rr = float(d["residual"].abs().mean() / z["residual"].abs().mean())
                    st.caption(f"MAE du modèle / MAE de la prévision nulle = {fmt_ratio(rr, 3)} ({'pas de réduction de l’erreur' if rr >= 0.99 else 'réduction de l’erreur à confirmer par la règle de supériorité'}).")

    # ------------------------------------------------------------ baseline
    with tabs[5]:
        if tc is None:
            K.unavailable("Comparaison au baseline")
        else:
            base = float(tc.loc[tc["model"] == C.BASELINE, "mse"].iloc[0])
            tm = tc.loc[tc["model"] == "train_mean", "mse"]
            rows = []
            for r in tc[~tc["model"].isin([C.BASELINE, "train_mean"])].itertuples():
                rel = (base - r.mse) / base; sd = r.mse_std if pd.notna(r.mse_std) else None; ns = int(r.n_seeds) if pd.notna(r.n_seeds) else 0
                c1 = rel >= C.BETTER_REL_MARGIN
                c2 = (ns >= 2 and sd is not None and (base - r.mse) >= 2 * sd) if ns >= 2 else None
                rows.append({"Modèle": MODEL_LABEL.get(r.model, r.model), "Gain de MSE vs baseline": fmt_pct(rel, 2), "Critère 1 : gain ≥ 1 %": K.pill("OUI" if c1 else "NON", "ok" if c1 else "bad", dot=False),
                             "Critère 2 : gain ≥ 2 σ": K.pill("n/a (1 graine)" if c2 is None else ("OUI" if c2 else "NON"), "neutral" if c2 is None else ("ok" if c2 else "bad"), dot=False),
                             "Verdict": _vpill(r.verdict)})
            with K.card("Règle de supériorité", "Un modèle n'est dit « meilleur » que si les deux critères sont satisfaits"):
                K.html_table(rows, {"Gain de MSE vs baseline"})
            c = st.columns(2)
            with c[0]:
                with K.card("Précision directionnelle Test", "50 % = hasard"):
                    d = tc.dropna(subset=["da"])
                    fig = go.Figure(go.Bar(x=[MODEL_LABEL.get(m, m) for m in d["model"]], y=d["da"], marker_color="#7C8FB0", text=[f"{v:.1%}" for v in d["da"]], textposition="outside", cliponaxis=False))
                    fig.add_hline(y=0.5, line_dash="dash", line_color=T.MUTED); fig.update_yaxes(range=[0.4, 0.6], tickformat=".0%"); fig.update_layout(hovermode="closest"); K.plot(fig, 290)
            with c[1]:
                with K.card("Signal du système complet", "forecast_quality.json — 976 prévisions du backtest"):
                    if fqd:
                        K.html_table([{"Indicateur": "IC de Pearson", "Valeur": fmt_cell(fqd.get("pearson_ic"), "ratio", 3)}, {"Indicateur": "IC de Spearman", "Valeur": fmt_cell(fqd.get("spearman_ic"), "ratio", 3)},
                                      {"Indicateur": "R² hors échantillon vs zéro", "Valeur": fmt_cell(fqd.get("oos_r2_vs_zero"), "ratio", 4)}, {"Indicateur": "Précision directionnelle", "Valeur": fmt_pct(fqd.get("directional_accuracy"))},
                                      {"Indicateur": "Test de Welch BUY vs reste (p)", "Valeur": fmt_cell(fqd.get("buy_vs_rest_welch_p"), "ratio", 3)}], {"Valeur"})
                        st.caption("IC proches de 0 et p-value élevée : aucun pouvoir prédictif démontrable.")
                    else:
                        K.unavailable("Qualité des prévisions")

    # ------------------------------------------------------------ graines
    with tabs[6]:
        sd = DM.seed_table(root, log)
        if sd is None or tc is None:
            K.unavailable("Résultats par graine")
        else:
            base = float(tc.loc[tc["model"] == C.BASELINE, "mse"].iloc[0])
            sd = sd.dropna(subset=["seed"])
            a, b = st.columns([1.4, 1])
            with a:
                with K.card("MSE Test par graine (Étape 4)", "chaque point = une graine ; ligne = baseline Zero-return"):
                    fig = go.Figure()
                    for m in sorted(sd["model"].unique()):
                        d = sd[sd["model"] == m]
                        fig.add_trace(go.Scatter(x=[MODEL_LABEL.get(m, m)] * len(d), y=d["mse"], mode="markers+text", text=[f"s{int(s)}" for s in d["seed"]], textposition="middle right", textfont=dict(color=T.MUTED, size=10),
                                                 marker=dict(size=11, color=MODEL_COL.get(m.split("_")[0], T.BLUE), line=dict(color=T.BG, width=1)), name=m, showlegend=False, hovertemplate="MSE %{y:.4e}<extra></extra>"))
                    fig.add_hline(y=base, line_dash="dash", line_color=T.ORANGE, annotation_text="baseline Zero-return", annotation_font_color=T.ORANGE, annotation_position="top left")
                    fig.update_yaxes(title_text="MSE Test", tickformat=".4e"); fig.update_layout(hovermode="closest"); K.plot(fig, 340)
            with b:
                with K.card("Dispersion inter-graines", "relative au MSE du baseline"):
                    rows = []
                    for m, d in sd.groupby("model"):
                        rows.append({"Modèle": MODEL_LABEL.get(m, m), "MSE moyen": fmt_cell(d["mse"].mean(), "sci"), "σ": fmt_cell(d["mse"].std(ddof=1), "sci"),
                                     "Étendue / baseline": fmt_pct((d["mse"].max() - d["mse"].min()) / base, 3), "Écart moyen vs baseline": fmt_pct((d["mse"].mean() - base) / base, 3)})
                    K.html_table(rows, {"MSE moyen", "σ", "Étendue / baseline", "Écart moyen vs baseline"})
                    st.caption("L'écart entre graines est du même ordre que l'écart au baseline : le classement des modèles n'est pas robuste.")
            with st.expander("Table par graine"):
                K.show_table([{"Modèle": r.model, "Graine": fmt_cell(r.seed, "int"), "MSE": fmt_cell(r.mse, "sci"), "RMSE": fmt_cell(r.rmse, "sci"), "MAE": fmt_cell(r.mae, "sci"), "R²": fmt_cell(r.r2, "ratio", 4),
                               "Précision directionnelle": fmt_pct(r.directional_accuracy)} for r in sd.itertuples()])

    # ------------------------------------------------------------ robustesse statistique (Étape 8, ajout en lecture seule)
    with tabs[7]:
        _tab_robustness(root, log)
    K.data_problems(log)
