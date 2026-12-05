"""Page 5 — Backtesting & Risk : performance, risque, activité de trading, coûts, stress et sensibilités (aucun backtest recalculé)."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .. import analytics as A
from .. import backtest_model as BM
from .. import charts as CH
from .. import components as K
from .. import config as C
from .. import risk_model as RM
from .. import theme as T
from ..data_access import SourceLog, load_csv
from ..formatting import ND, fmt_cell, fmt_int, fmt_pct, fmt_ratio, fmt_usd
from . import _shared as SH

PERIODS = ["Tout", "2023", "2024", "2025", "2026"]


def _metric_cells(m: dict) -> dict:
    return {"total_return": fmt_pct(m.get("total_return")), "cagr": fmt_pct(m.get("cagr")), "sharpe_ratio": fmt_ratio(m.get("sharpe_ratio")), "sortino_ratio": fmt_ratio(m.get("sortino_ratio")),
            "volatility": fmt_pct(m.get("volatility")), "max_drawdown": fmt_pct(m.get("max_drawdown"))}


def render(root: Path) -> None:
    log = SourceLog()
    core = SH.core(root, log); perf = core["perf"]; eq = core["eq"]
    per = BM.period(root, log)
    K.page_header("05 · Backtesting & Risk", "Performance et risque", f"{BM.label_period(per)} · capital virtuel · frais 0,1 % · slippage 0,05 %.",
                  [K.pill("Rejeu de l'expérience historique", "neutral", dot=False), K.pill("Aucun backtest recalculé", "ok", dot=False)])
    K.integrity_strip(["test", "below_bh", "limits"])

    if eq is None or core["dts"] is None:
        K.unavailable("Courbe d'équité")
        K.data_problems(log)
        return

    # ------------------------------------------------------------ filtres
    dts_full = core["dts"]; bh_full = core["bh"]["series"]
    with st.container(border=True):
        c = st.columns([1.5, 1.7, 2.2, 0.9, 0.9])
        others = c[0].multiselect("Comparer avec (expériences multi-agents)", [e for e in C.MA_EXPERIMENTS if e != C.HISTORICAL_EXPERIMENT], placeholder="Tous", key="bt_exps")
        quick = c[1].selectbox("Année civile", PERIODS, index=0, key="bt_quick")
        lo, hi = dts_full.index.min().date(), dts_full.index.max().date()
        rng = c[2].slider("Fenêtre d'analyse", lo, hi, (lo, hi), key="bt_range", disabled=quick != "Tout")
        base100 = c[3].toggle("Base 100", value=False, key="bt_b100")
        log_y = c[4].toggle("Échelle log", value=False, key="bt_log")
    if quick != "Tout":
        y = int(quick); a_, b_ = pd.Timestamp(f"{y}-01-01"), pd.Timestamp(f"{y}-12-31")
    else:
        a_, b_ = pd.Timestamp(rng[0]), pd.Timestamp(rng[1])
    full = (a_ <= dts_full.index.min()) and (b_ >= dts_full.index.max())
    win = lambda s: None if s is None else s[(s.index >= a_) & (s.index <= b_)]  # noqa: E731
    curves = {SH.DTS: win(dts_full)}
    if bh_full is not None:
        curves[SH.BH] = win(bh_full)
    for e in others:
        s = A.ma_equity(root, e, log)
        if s is not None:
            curves[e] = win(s)
    curves = {k: v for k, v in curves.items() if v is not None and len(v) > 2}
    if SH.DTS not in curves:
        K.note("Fenêtre trop courte (moins de 3 séances) : élargir la période.", "warn")
        return

    # ------------------------------------------------------------ KPI
    if full:
        md, mb = ({k: perf.get(n, {}).get(k) for k in ("total_return", "cagr", "sharpe_ratio", "sortino_ratio", "volatility", "max_drawdown")} for n in (SH.DTS, SH.BH))
        src_lab = "Période complète : valeurs officielles de performance_metrics.csv"
    else:
        md, mb = A.window_metrics(curves[SH.DTS]), A.window_metrics(curves.get(SH.BH))
        src_lab = f"Fenêtre {a_.date()} → {b_.date()} : recalcul descriptif depuis la courbe d'équité"
    cd, cb = _metric_cells(md), _metric_cells(mb)
    st.caption(src_lab)
    K.kpis([(lab, cd[k], f"Buy & Hold : {cb[k]}", None) for lab, k in (("Total Return", "total_return"), ("CAGR", "cagr"), ("Sharpe Ratio", "sharpe_ratio"), ("Sortino Ratio", "sortino_ratio"),
                                                                            ("Volatilité", "volatility"), ("Max Drawdown", "max_drawdown"))], cols=6)

    tabs = st.tabs(["Performance", "Risk & Exposure", "Trading & Costs", "Stress & Sensitivity"])

    # ------------------------------------------------------------ performance
    with tabs[0]:
        with K.card("Equity Curve", "DeepTradeSim, Buy & Hold et expériences sélectionnées"):
            K.plot(CH.equity_fig(curves, base100, log_y), 360)
            if not core["bh"]["ok"]:
                K.note("Buy & Hold reconstruit non réconcilié avec performance_metrics.csv : série indicative.", "warn")
        a, b = st.columns(2)
        with a:
            with K.card("Drawdown Curve", "perte depuis le dernier sommet de la fenêtre"):
                K.plot(CH.drawdown_fig(curves), 300)
        with b:
            with K.card("Rendements par année civile", "yearly.csv"):
                yr = BM.yearly(root, log)
                if yr is None:
                    K.unavailable("Rendements annuels")
                else:
                    fig = go.Figure()
                    for i, (s_, g) in enumerate(yr.groupby("strategy")):
                        if s_ not in (SH.DTS, SH.BH):
                            continue
                        fig.add_trace(go.Bar(x=g["year"].astype(str) + np.where(g.get("partial_year", False) == True, "*", ""), y=g["total_return"], name=s_, marker_color=T.series_color(s_)))  # noqa: E712
                    fig.update_layout(barmode="group", hovermode="closest"); fig.update_xaxes(type="category"); fig.update_yaxes(tickformat=".0%"); K.plot(fig, 300)
                    st.caption("* année partielle")
        a, b = st.columns(2)
        with a:
            with K.card("Benchmark comparison", "benchmark_comparison_extended.csv — rendement total"):
                ex = BM.extended_table(root, log)
                if ex is None:
                    K.unavailable("Comparaison étendue")
                else:
                    d = ex.sort_values("total_return")
                    fig = go.Figure(go.Bar(x=d["total_return"], y=d["column"], orientation="h", marker_color=[T.BLUE if c_ == "DeepTradeSim" else "#6D7F9B" for c_ in d["column"]],
                                           text=[f"{v:.1%}" for v in d["total_return"]], textposition="outside", cliponaxis=False))
                    fig.update_xaxes(tickformat=".0%", range=[0, float(d["total_return"].max()) * 1.18]); fig.update_layout(hovermode="closest"); K.plot(fig, 330)
        with b:
            with K.card("Le Sharpe est-il significativement différent ?", "IC bootstrap à 95 % du Sharpe"):
                bs = log.add(load_csv(root, C.BOOTSTRAP, ["strategy", "sharpe_point", "ci95_low", "ci95_high"]))
                if not bs.ok:
                    K.unavailable("Bootstrap du Sharpe")
                else:
                    d = bs.data.iloc[::-1]
                    fig = go.Figure(go.Scatter(x=d["sharpe_point"], y=d["strategy"], mode="markers", marker=dict(size=10, color=[T.BLUE if s_ == SH.DTS else "#9FB0C8" for s_ in d["strategy"]]),
                                               error_x=dict(type="data", symmetric=False, array=d["ci95_high"] - d["sharpe_point"], arrayminus=d["sharpe_point"] - d["ci95_low"], color=T.MUTED, thickness=1.6, width=6),
                                               hovertemplate="Sharpe %{x:.2f}<extra></extra>"))
                    fig.update_xaxes(title_text="Sharpe annualisé"); fig.update_layout(hovermode="closest"); K.plot(fig, 330)
                    st.caption("Intervalles largement chevauchants : la différence de Sharpe n'est pas statistiquement établie.")

    # ------------------------------------------------------------ risque
    with tabs[1]:
        lim = RM.limit_fraction(root, log); es = RM.exposure_stats(eq, lim); rp = RM.risk_profile(root, log)
        rpd = {r["strategy"]: r for r in rp.to_dict("records")} if rp is not None else {}
        d_, r_ = perf.get(SH.DTS, {}), rpd.get(SH.DTS, {})
        K.kpis([("VaR 95 % (jour)", fmt_pct(d_.get("var_95")), None, None, True), ("CVaR 95 % (jour)", fmt_pct(d_.get("cvar_95")), None, None, True), ("Pire journée", fmt_pct(r_.get("max_single_day_loss")), None, None, True),
                ("Temps sous l'eau", fmt_pct(r_.get("pct_time_under_water")), f"plus longue : {fmt_int(r_.get('longest_underwater_sessions'))} séances", None, True),
                ("Perte max pic→creux", fmt_usd(r_.get("max_loss_usd_peak_to_trough"), 0), None, None, True), ("Exposition moyenne", fmt_pct(es["avg"]), None, None, True),
                ("Exposition max", fmt_pct(es["max"]), f"plafond à l'ordre {fmt_pct(lim, 0)}", None, True), ("Séances > plafond", fmt_int(es["n_over"]), fmt_pct(es["share_over"], 1), "warn" if es["n_over"] else None, True)], cols=4)
        with K.card("Exposure Analysis", "le plafond est vérifié à l'ordre, pas en continu : la dérive des prix peut le dépasser"):
            ee = eq.copy(); ee["date"] = pd.to_datetime(ee["date"]); ee = ee[(ee["date"] >= a_) & (ee["date"] <= b_)]
            K.plot(CH.exposure_fig(ee["date"], ee["exposure"].astype(float), lim), 300)
        a, b = st.columns(2)
        with a:
            with K.card("Volatilité glissante (60 séances)", "annualisée"):
                fig = go.Figure()
                for i, (n_, s) in enumerate(curves.items()):
                    if n_ in (SH.DTS, SH.BH):
                        rv = A.rolling_vol(s)
                        fig.add_trace(go.Scatter(x=rv.index, y=rv, name=n_, mode="lines", line=dict(color=T.series_color(n_, i), width=1.8)))
                fig.update_yaxes(tickformat=".0%"); K.plot(fig, 280)
        with b:
            with K.card("Épisodes de drawdown", "DeepTradeSim — 5 plus importants"):
                de = log.add(load_csv(root, C.DD_EPISODES, ["peak_date", "trough_date", "depth"]))
                if de.ok:
                    K.html_table([{"Sommet": r.peak_date, "Creux": r.trough_date, "Profondeur": fmt_pct(r.depth), "Durée (séances)": fmt_int(r.duration_sessions),
                                   "Récupération": ND if pd.isna(r.recovery_date) else str(r.recovery_date)} for r in de.data.itertuples()], {"Profondeur", "Durée (séances)"})
                    st.caption("Récupération « n/d » : le dernier drawdown n'est pas encore récupéré à la fin de la période.")
                else:
                    K.unavailable("Épisodes de drawdown")
        if es["episodes"]:
            with st.expander("Dépassements du plafond (dérive des prix, pas des violations d'ordre)"):
                K.show_table([{"Début": e["début"], "Fin": e["fin"], "Séances": e["séances"], "Exposition max": fmt_pct(e["exposition_max"])} for e in es["episodes"]])
        rw = RM.risk_windows(root, log)
        if rw is not None:
            with st.expander("Pires fenêtres glissantes réelles"):
                K.show_table([{"Fenêtre (séances)": fmt_int(r["window_sessions"]), "Début": r["start"], "Fin": r["end"], "Rendement": fmt_pct(r["window_return"]), "Exposition moy.": fmt_pct(r.get("avg_exposure")),
                               "Volatilité ann.": fmt_pct(r.get("volatility"))} for r in rw.to_dict("records")])
        with st.expander("Vérification indépendante des indicateurs (recalcul depuis la courbe d'équité)"):
            chk = BM.recompute_checks(eq, d_ or None)
            if chk:
                ok = all(c_["ok"] for c_ in chk)
                (st.success if ok else st.error)("Indicateurs rapportés cohérents avec la courbe d'équité." if ok else "ÉCART entre indicateurs rapportés et courbe d'équité.")
                K.show_table([{"Indicateur": c_["key"], "Rapporté": fmt_cell(c_["reported"], "ratio", 6), "Recalculé": fmt_cell(c_["recomputed"], "ratio", 6), "Statut": "OK" if c_["ok"] else "ÉCART"} for c_ in chk])

    # ------------------------------------------------------------ trading & coûts
    with tabs[2]:
        tr = BM.trades(root, log)
        a, b = st.columns([1.7, 1])
        with a:
            with K.card("Trading Activity", "cours d'ouverture, ordres exécutés et position détenue"):
                e2 = eq.copy(); e2["date"] = pd.to_datetime(e2["date"]); e2 = e2[(e2["date"] >= a_) & (e2["date"] <= b_)]
                fig = go.Figure()
                fig.add_trace(go.Scatter(x=e2["date"], y=e2["shares"], name="Actions détenues", mode="lines", line=dict(color="rgba(67,139,255,0)", width=0), fill="tozeroy", fillcolor="rgba(67,139,255,.16)", yaxis="y2", hovertemplate="%{y:,.0f} actions"))
                fig.add_trace(go.Scatter(x=e2["date"], y=e2["open"], name="Open CSCO", mode="lines", line=dict(color="#9FB0C8", width=1.4)))
                if tr is not None:
                    t2 = tr.assign(date=pd.to_datetime(tr["date"])); t2 = t2[(t2["date"] >= a_) & (t2["date"] <= b_)]
                    for side, col, sym in (("BUY", T.GREEN, "triangle-up"), ("SELL", T.RED, "triangle-down")):
                        s = t2[t2["side"] == side]
                        fig.add_trace(go.Scatter(x=s["date"], y=s["price"], mode="markers", name=side, marker=dict(color=col, size=11, symbol=sym, line=dict(color=T.BG, width=1)),
                                                 hovertemplate=side + " %{y:.2f} $<extra></extra>"))
                fig.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False, title="Actions", tickfont=dict(color=T.MUTED), title_font=dict(color=T.MUTED, size=11)))
                fig.update_layout(yaxis_title="Prix ($)"); K.plot(fig, 340)
        with b:
            with K.card("Coûts de transaction", "fichier trades.csv, toute la période"):
                if tr is None:
                    K.unavailable("Transactions")
                else:
                    fees, sl = float(tr["fee"].sum()), float(tr["slippage_cost"].sum())
                    K.html_table([{"Poste": "Ordres exécutés", "Valeur": fmt_int(len(tr))}, {"Poste": "Frais", "Valeur": fmt_usd(fees)}, {"Poste": "Slippage", "Valeur": fmt_usd(sl)}, {"Poste": "Coûts totaux", "Valeur": fmt_usd(fees + sl)},
                                  {"Poste": "Coûts / capital", "Valeur": fmt_pct((fees + sl) / float(perf.get(SH.DTS, {}).get("initial_capital") or np.nan), 3)},
                                  {"Poste": "Trades clôturés (FIFO)", "Valeur": fmt_int(perf.get(SH.DTS, {}).get("n_trades"))}], {"Valeur"})
                    st.caption("Un seul trade clôturé : taux de réussite et statistiques par trade non interprétables.")
        if tr is not None:
            with st.expander("Journal des ordres exécutés"):
                K.show_table([{"Date": r["date"], "Sens": r["side"], "Actions": fmt_int(r["shares"]), "Prix d'exécution": fmt_cell(r["price"], "usd"), "Frais": fmt_cell(r.get("fee"), "usd"),
                               "Slippage": fmt_cell(r.get("slippage_cost"), "usd"), "Actions après": fmt_int(r.get("shares_after"))} for r in tr.to_dict("records")])
        with K.card("Sensibilité aux coûts", "rendement total selon les frais et le slippage (seuil θ fixé) — descriptive"):
            sc = log.add(load_csv(root, C.SENS_COSTS, ["fee_rate", "slippage_rate", "total_return"]))
            if not sc.ok:
                K.unavailable("Sensibilité aux coûts")
            else:
                fig = go.Figure()
                for i, (sl_, g) in enumerate(sc.data.groupby("slippage_rate")):
                    g = g.sort_values("fee_rate")
                    fig.add_trace(go.Scatter(x=g["fee_rate"], y=g["total_return"], mode="lines+markers", name=f"slippage {sl_:.3%}", line=dict(color=T.SERIES_EXTRA[i % 4] if i else T.BLUE, width=1.8), marker=dict(size=6)))
                fig.update_xaxes(title_text="Frais (fraction du notionnel)", tickformat=".2%"); fig.update_yaxes(title_text="Rendement total", tickformat=".2%"); K.plot(fig, 290)

    # ------------------------------------------------------------ stress & sensibilité
    with tabs[3]:
        a, b = st.columns([1, 1.2])
        with a:
            with K.card("Stress Tests", "scénarios distincts de l'expérience historique"):
                stt = RM.stress(root, log)
                if stt is None:
                    K.unavailable("Tests de stress")
                else:
                    d = stt.iloc[::-1]
                    fig = go.Figure(go.Bar(x=d["total_return"], y=d["scenario"], orientation="h", marker_color=[T.BLUE if "×1" in str(s) else "#6D7F9B" for s in d["scenario"]],
                                           text=[f"{v:.1%}" for v in d["total_return"]], textposition="outside", cliponaxis=False))
                    fig.update_xaxes(tickformat=".0%", title_text="Rendement total"); fig.update_layout(hovermode="closest"); K.plot(fig, 300)
                    st.caption("Avec des coûts ×2 ou plus, le seuil dérivé des coûts dépasse le signal : plus aucun ordre n'est passé (fragilité).")
        with b:
            with K.card("Sensibilité seuil θ × plafond d'exposition", "expériences distinctes, jamais utilisée pour choisir un paramètre"):
                se = RM.sensitivity(root, log)
                if se is None:
                    K.unavailable("Sensibilité seuil × plafond")
                else:
                    metric = st.segmented_control("Métrique", ["total_return", "sharpe_ratio", "max_drawdown"], default="total_return", key="bt_sens_m", format_func=lambda m: {"total_return": "Rendement", "sharpe_ratio": "Sharpe", "max_drawdown": "Drawdown max"}[m]) or "total_return"
                    pv = se.pivot_table(index="threshold", columns="max_exposure", values=metric)
                    pv.index = [f"{v:.2%}" for v in pv.index]; pv.columns = [f"{v:.0%}" for v in pv.columns]
                    K.plot(CH.heatmap_fig(pv, ".1%" if metric != "sharpe_ratio" else ".2f"), 300)
        with st.expander("Table des stress tests"):
            if stt is not None:
                K.show_table([{"Scénario": r["scenario"], "Type": r.get("kind"), "Rendement": fmt_pct(r["total_return"]), "Drawdown max": fmt_pct(r["max_drawdown"]), "Ordres": fmt_int(r.get("n_fills"))} for r in stt.to_dict("records")])
        sp = log.add(load_csv(root, C.SENS_PARAMS, ["parameter", "value", "total_return"]))
        if sp.ok:
            with st.expander("Sensibilité aux paramètres (un paramètre à la fois)"):
                K.show_table([{"Paramètre": r.parameter, "Valeur": r.value, "Rendement": fmt_pct(r.total_return), "Sharpe": fmt_ratio(r.sharpe_ratio), "Drawdown max": fmt_pct(r.max_drawdown), "Ordres": fmt_int(r.n_fills)} for r in sp.data.itertuples()])
        pl = log.add(load_csv(root, C.PLACEBO, ["metric", "observed", "p_value_one_sided_ge"]))
        if pl.ok:
            with st.expander("Tests placebo (permutation)"):
                K.show_table([{"Métrique": r.metric, "Observé": fmt_cell(r.observed, "ratio", 4), "Placebo moyen": fmt_cell(r.placebo_mean, "ratio", 4), "Rang percentile": fmt_cell(r.percentile_rank, "ratio", 3), "p-value (unilatérale)": fmt_cell(r.p_value_one_sided_ge, "ratio", 3)} for r in pl.data.itertuples()])
    K.data_problems(log)
