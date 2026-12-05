"""Page 2 — Market Data : jeu de données CSCO, indépendant des modèles (lecture seule, aucune observation modifiée)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .. import charts as CH
from .. import components as K
from .. import config as C
from .. import market_model as MM
from .. import theme as T
from ..data_access import SourceLog, load_csv
from ..formatting import ND, fmt_cell, fmt_int, fmt_usd

FEATURE_GROUPS = {
    "Rendements": [("return_cc_1", "Rendement log Close→Close"), ("return_oo_1", "Rendement log Open→Open (jusqu'à Open[t])"), ("overnight_gap", "Open[t] / Close[t−1] − 1"),
                   ("intraday_return", "Close[t] / Open[t] − 1"), ("return_cc_lag_1", "Rendement C→C retardé de 1 séance"), ("return_cc_lag_2", "Retardé de 2 séances"),
                   ("return_cc_lag_3", "Retardé de 3 séances"), ("return_cc_lag_5", "Retardé de 5 séances")],
    "Tendance": [("sma_ratio_5", "SMA 5 / Close − 1"), ("sma_ratio_10", "SMA 10 / Close − 1"), ("sma_ratio_20", "SMA 20 / Close − 1"), ("rsi_14", "RSI de Wilder, 14 séances")],
    "Volatilité": [("volatility_5", "Écart-type roulant des rendements C→C, 5 séances"), ("volatility_10", "… 10 séances"), ("volatility_20", "… 20 séances"), ("hl_range_rel", "(High − Low) / Close"),
                   ("close_position_hl", "Position du Close dans [Low, High]")],
    "Volume": [("volume_change_1", "Log-variation du volume"), ("volume_ratio_20", "Volume / moyenne 20 séances")],
}
SPLIT_COL = {"train": T.BLUE, "validation": "#7C8FB0", "test": T.ORANGE}


def _resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    if rule == "Daily":
        return df
    r = {"Weekly": "W", "Monthly": "ME"}[rule]
    g = df.set_index("Date").resample(r).agg({"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}).dropna().reset_index()
    return g


def render(root: Path) -> None:
    log = SourceLog()
    df = MM.raw_prices(root, log); s = MM.dataset_summary(df)
    info = MM.preprocessing_info(root, log); meta = info["meta"] or {}; feats = info["features"] or []
    raw = (meta.get("raw_csv") or {})
    sp = log.add(load_csv(root, C.SPLITS, ["split", "n", "first_decision", "last_decision", "usage"]))

    K.page_header("02 · Market Data", "Cisco Systems (CSCO)", "Cotations quotidiennes OHLCV, qualité des données et découpage temporel — indépendant des modèles.",
                  [K.pill("Lecture seule", "neutral", dot=False), K.pill("Aucune observation modifiée", "ok", dot=False)])
    last_close = fmt_usd(df["Close"].iloc[-1]) if df is not None else ND
    K.kpis([("Observations", fmt_int(s["n"]), "séances", None), ("Première date", s["first"] or ND, None, None), ("Dernière date", s["last"] or ND, f"Close {last_close}", None),
            ("Période", f"{fmt_cell(s['years'], 'ratio', 1)} ans", None, None), ("Features", fmt_int(len(feats)) if feats else ND, "causales (≤ t)", None),
            ("Valeurs manquantes", fmt_int(raw.get("n_missing")), f"Doublons de dates : {fmt_int(raw.get('n_duplicate_dates'))}", "ok" if raw.get("n_missing") == 0 else None)], cols=6)

    # ---------------------------------------------------------------- prix & volume
    K.section("Historical Price & Volume")
    if df is None:
        K.unavailable("Historique des prix")
    else:
        c = st.columns([2.2, 1.4, 1.9, 1, 1])
        rng = c[0].segmented_control("Période", ["1A", "3A", "5A", "10A", "Tout"], default="Tout", key="md_range")
        kind = c[1].segmented_control("Type", ["Candles", "Line"], default="Candles", key="md_kind")
        res = c[2].segmented_control("Résolution", ["Daily", "Weekly", "Monthly"], default="Weekly", key="md_res")
        log_y = c[3].toggle("Échelle log", value=False, key="md_log")
        show_sp = c[4].toggle("Découpage", value=True, key="md_spans")
        d = df
        yrs = {"1A": 1, "3A": 3, "5A": 5, "10A": 10}.get(rng or "Tout")
        if yrs:
            d = df[df["Date"] >= df["Date"].max() - pd.DateOffset(years=yrs)]
        d = _resample(d, res or "Weekly")
        spans = []
        if show_sp and sp.ok:
            for r in sp.data[sp.data["split"].isin(SPLIT_COL)].itertuples():
                spans.append((r.first_decision, r.last_decision, r.split.capitalize(), SPLIT_COL.get(r.split, T.MUTED)))
        with K.card("OHLC et volume", f"{fmt_int(len(d))} barres · {res or 'Weekly'}"):
            K.plot(CH.price_volume_fig(d, kind or "Candles", log_y, spans), 520)

    # ---------------------------------------------------------------- stats + timeline
    K.section("Dataset Statistics & Timeline")
    a, b = st.columns([1, 1.15])
    with a:
        with K.card("Statistiques descriptives", "Prix en $, volume en actions"):
            if df is None:
                K.unavailable("Statistiques")
            else:
                rows = []
                for col in ("Open", "High", "Low", "Close", "Volume"):
                    x = df[col]
                    f = (lambda v: fmt_cell(v, "int")) if col == "Volume" else (lambda v: fmt_cell(v, "ratio", 2))
                    rows.append({"Série": col, "Min": f(x.min()), "Médiane": f(x.median()), "Moyenne": f(x.mean()), "Max": f(x.max()), "σ": f(x.std())})
                lr = np.log(df["Adj Close"]).diff().dropna()
                rows.append({"Série": "Rendement log (Adj Close)", "Min": fmt_cell(lr.min(), "ratio", 4), "Médiane": fmt_cell(lr.median(), "ratio", 4), "Moyenne": fmt_cell(lr.mean(), "ratio", 4),
                             "Max": fmt_cell(lr.max(), "ratio", 4), "σ": fmt_cell(lr.std(), "ratio", 4)})
                K.html_table(rows, {"Min", "Médiane", "Moyenne", "Max", "σ"})
    with b:
        with K.card("Temporal Train / Validation / Test Split", "Découpage chronologique par date de cible, embargo 1 séance"):
            if not sp.ok:
                K.unavailable("Découpage temporel")
            else:
                fig = go.Figure()
                rows = [("Dataset", s["first"], s["last"], T.MUTED)] if s["first"] else []
                for r in sp.data.itertuples():
                    rows.append((r.split.capitalize(), r.first_decision, r.last_decision, SPLIT_COL.get(r.split, T.MUTED)))
                for name, x0, x1, col in rows:
                    fig.add_trace(go.Bar(y=[name], x=[(pd.Timestamp(x1) - pd.Timestamp(x0)).total_seconds() * 1000], base=[pd.Timestamp(x0)], orientation="h", marker=dict(color=col, opacity=.9 if name != "Dataset" else .35),
                                         hovertemplate=f"{name}: {x0} → {x1}<extra></extra>", showlegend=False, width=0.55))
                fig.update_xaxes(type="date"); fig.update_yaxes(autorange="reversed"); fig.update_layout(hovermode="closest")
                K.plot(fig, 190)
                tb = []
                for r in sp.data.itertuples():
                    tb.append({"Partition": r.split.capitalize(), "Séances": fmt_int(r.n), "Début": r.first_decision, "Fin": r.last_decision,
                               "Statut": K.pill("Déjà consulté", "warn") if r.split == "test" else K.pill("Usage normal", "neutral", dot=False)})
                K.html_table(tb, {"Séances"})
    if sp.ok:
        with st.expander("Rôle de chaque partition"):
            K.show_table([{"Partition": r.split, "Usage": r.usage} for r in sp.data.itertuples()])

    # ---------------------------------------------------------------- features
    K.section("Feature Engineering", f"{len(feats)} variables causales" if feats else None)
    fu = log.add(load_csv(root, C.FEATURES_UNSCALED, ["decision_date", "split"] + feats)) if feats else None
    a, b = st.columns([1, 1.35])
    with a:
        with K.card("Catalogue des variables", "Toutes calculées avec des données ≤ t"):
            if not feats:
                K.unavailable("Liste des variables")
            else:
                rows = [{"Groupe": g, "Variable": f"{n}", "Définition": dsc} for g, items in FEATURE_GROUPS.items() for n, dsc in items if n in feats]
                K.df(pd.DataFrame(rows), hide_index=True, height=360)
    with b:
        with K.card("Feature Distribution", "Comparaison Train / Validation / Test"):
            if fu is None or not fu.ok:
                K.unavailable("Distribution des variables")
            else:
                f = st.selectbox("Variable", feats, index=feats.index("return_cc_1") if "return_cc_1" in feats else 0, key="md_feat")
                d = fu.data
                lo, hi = d[f].quantile([0.005, 0.995])
                fig = go.Figure()
                for sname, col in SPLIT_COL.items():
                    x = d.loc[d["split"] == sname, f].clip(lo, hi)
                    fig.add_trace(go.Histogram(x=x, name=sname.capitalize(), marker_color=col, opacity=.55, histnorm="probability density", nbinsx=60))
                fig.update_layout(barmode="overlay", hovermode="closest")
                fig.update_xaxes(title_text=f"{f} (tronquée aux quantiles 0,5 % – 99,5 %)"); fig.update_yaxes(title_text="Densité")
                K.plot(fig, 300)
    if fu is not None and fu.ok:
        with st.expander("Statistiques par variable et par partition"):
            d = fu.data
            K.df(d.groupby("split")[feats].agg(["mean", "std"]).T.unstack().round(5))

    # ---------------------------------------------------------------- qualité
    K.section("Data Quality")
    a, b = st.columns([1, 1.5])
    with a:
        with K.card("Contrôles d'intégrité", "Audit de l'Étape 1, revalidé au preprocessing"):
            if not raw:
                K.unavailable("Contrôles de qualité")
            else:
                oh = raw.get("ohlc_inconsistencies") or {}
                chk = [("Valeurs manquantes", raw.get("n_missing") == 0), ("Dates dupliquées", raw.get("n_duplicate_dates") == 0), ("Dates triées", bool(raw.get("dates_sorted"))),
                       ("Prix ≤ 0", raw.get("n_nonpositive_prices") == 0), ("Volume ≤ 0", raw.get("n_nonpositive_volume") == 0),
                       ("High < max(Open, Close)", oh.get("high_lt_max_open_close") == 0), ("Low > min(Open, Close)", oh.get("low_gt_min_open_close") == 0), ("High < Low", oh.get("high_lt_low") == 0)]
                for r in meta.get("audit_revalidation", []):
                    chk.append((f"Audit : {r.get('check')}", bool(r.get("ok"))))
                if raw.get("hash_matches_stage1") is not None:
                    chk.append(("Empreinte SHA-256 = Étape 1", bool(raw.get("hash_matches_stage1"))))
                K.html_table([{"Contrôle": n, "Résultat": K.pill("OK" if ok else "ÉCART", "ok" if ok else "bad")} for n, ok in chk])
    with b:
        with K.card("Anomalies : rendements quotidiens extrêmes", "Conservées dans le dataset, signalées uniquement"):
            if df is None:
                K.unavailable("Rendements")
            else:
                lr = np.log(df["Adj Close"]).diff()
                ext = lr.abs() > 0.10
                fig = go.Figure(go.Scattergl(x=df["Date"], y=lr, mode="markers", marker=dict(size=3, color="#4A5B75"), name="Rendement log", hovertemplate="%{x|%Y-%m-%d}: %{y:.2%}<extra></extra>"))
                fig.add_trace(go.Scattergl(x=df["Date"][ext], y=lr[ext], mode="markers", marker=dict(size=6, color=T.ORANGE), name="|r| > 10 %", hovertemplate="%{x|%Y-%m-%d}: %{y:.2%}<extra></extra>"))
                fig.update_yaxes(tickformat=".0%", title_text="Rendement log quotidien"); fig.update_layout(hovermode="closest")
                K.plot(fig, 270)
    with st.expander("Anomalies documentées : recalcul vs rapport d'audit"):
        an = MM.detected_anomalies(df, meta); doc = an["documented"]
        K.show_table([{"Indicateur": "Séances à |rendement log| > 10 %", "Recalculé": fmt_int(an["extreme_10"]), "Documenté": doc["extreme_10"]},
                      {"Indicateur": "Séances à |rendement log| > 20 %", "Recalculé": fmt_int(an["extreme_20"]), "Documenté": doc["extreme_20"]},
                      {"Indicateur": "Gaps overnight > 10 %", "Recalculé": fmt_int(an["gaps_10"]), "Documenté": doc["gaps_10"]}])
        st.markdown("**Séances à volume suspect (conservées, signalées)**")
        K.show_table(an["volume_dates"] or [{"Date": ND}])
        txt = MM.audit_report_anomalies(root, log)
        if txt:
            st.markdown(txt)
    with st.expander("Preprocessing et données transformées"):
        if meta:
            tg, dr, sc, spl = meta.get("target", {}), meta.get("dropped_rows", {}), meta.get("scaler", {}), meta.get("split", {})
            K.show_table([{"Élément": "Cible (par défaut)", "Valeur": f"{tg.get('default', ND)} : {tg.get('definition_raw', ND)}"},
                          {"Élément": "Lignes en entrée → conservées", "Valeur": f"{fmt_int(dr.get('rows_input'))} → {fmt_int(dr.get('rows_kept'))}"},
                          {"Élément": "Préchauffage retiré des exemples", "Valeur": fmt_int(dr.get("warmup_rows_dropped"))},
                          {"Élément": "Dernières séances sans cible", "Valeur": fmt_int(dr.get("tail_rows_without_target"))},
                          {"Élément": "Scaler", "Valeur": f"{sc.get('method', ND)}, ajusté sur {sc.get('fit_on', ND)} ({fmt_int(sc.get('n_fit_rows'))} lignes)"},
                          {"Élément": "Découpage", "Valeur": f"{spl.get('method', ND)} ; embargo {spl.get('embargo_sessions', ND)} séance(s)"}])
        else:
            K.unavailable("Métadonnées de preprocessing")
    K.data_problems(log)
