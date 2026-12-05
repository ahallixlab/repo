"""Page 4 — Multi-Agent System : architecture à quatre agents, flux de décisions, activité et historique (données exportées uniquement)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .. import agents_model as AM
from .. import analytics as A
from .. import charts as CH
from .. import components as K
from .. import config as C
from .. import theme as T
from ..data_access import SourceLog
from ..formatting import ND, fmt_cell, fmt_int, fmt_pct, fmt_usd

RESP = {"PredictionAgent": "Prévoit le rendement Open→Open (GRU, 3 graines) et sa dispersion inter-graines.",
        "StrategyAgent": "Convertit la prévision en BUY / SELL / HOLD selon un seuil dérivé des coûts.",
        "RiskManagementAgent": "Approuve, modifie ou rejette l'ordre (plafond d'exposition, montants min/max).",
        "ExecutionAgent": "Exécute l'ordre approuvé à l'Open de t+1, avec frais et slippage."}


def _chain_decisions(root: Path) -> None:
    """Décisions des quatre agents telles qu'enregistrées dans la blockchain unifiée (HOLD et rejets inclus) ; aucune donnée reconstruite."""
    from .. import services as S
    from .. import unified_chain as U
    K.section("Decision Ledger", "événements des agents lus dans la blockchain unifiée (blocs 0 → N)")
    ub = S.get_chain(root, "unified")
    if not ub:
        K.unavailable("Blockchain unifiée")
        return
    chain = ub[0]; d = U.decisions_df(chain); dup = U.duplicate_events(chain); pend = U.pending_cycles(chain); hold = U.hold_cycles(chain)
    c = st.columns(4)
    f1 = c[0].multiselect("Agent", sorted(d["Agent"].unique()), placeholder="Tous", key="dl_agent")
    f2 = c[1].multiselect("Décision / statut", sorted(d["Décision"].astype(str).str.split().str[0].unique()), placeholder="Tous (BUY, SELL, HOLD, REJECTED…)", key="dl_dec")
    f3 = c[2].multiselect("Provenance", sorted(d["Provenance"].unique()), placeholder="Toutes", key="dl_prov")
    f4 = c[3].multiselect("Expérience", sorted(d["Expérience"].unique()), placeholder="Toutes", key="dl_exp")
    f = d
    if f1: f = f[f["Agent"].isin(f1)]
    if f2: f = f[f["Décision"].astype(str).str.split().str[0].isin(f2)]
    if f3: f = f[f["Provenance"].isin(f3)]
    if f4: f = f[f["Expérience"].isin(f4)]
    st.caption(f"{fmt_int(len(f))} événement(s) sur {fmt_int(len(d))} ({fmt_int(dup['events'])} événements d'agents, {dup['duplicates']} doublon(s)).")
    K.df(f.drop(columns=["Pos.", "Type"]).sort_values(["Bloc"], ascending=False).head(1500), hide_index=True, height=320)
    if pend:
        K.note("<b>Ordres réels en attente d'exécution</b> (Open de la séance suivante pas encore connu) : " + ", ".join(f"{p['experiment']} · {p['cycle']} ({p['action']})" for p in pend)
               + ". Ces décisions BUY/SELL sont enregistrées mais n'ont pas encore de résultat d'exécution.", "blue")
    if hold:
        hold_txt = ", ".join(h["experiment"] + " · " + str(h["cycle"]) for h in hold)
        K.note(f"<b>Cycles HOLD sans exécution : {len(hold)}</b> ({hold_txt}) — la stratégie a décidé de ne rien faire, donc aucun ordre n'existe et aucune exécution n'est attendue (ce ne sont pas des ordres en attente). "
               "Ils expliquent l'écart entre le nombre de décisions et d'exécutions du segment live.", "neutral")
    K.note("Blocs 0–982 : événements signés par l'outil de migration (rejeu de l'étape 5), pas par les agents eux-mêmes. Blocs 983+ : chaque agent signe avec sa propre clé v2.", "neutral")


def _threshold(root: Path) -> float | None:
    d = AM.experiments(root, SourceLog())
    if d is None:
        return None
    r = d[d["experiment"] == C.HISTORICAL_EXPERIMENT]
    return float(r["threshold"].iloc[0]) if len(r) and pd.notna(r["threshold"].iloc[0]) else None


def render(root: Path) -> None:
    log = SourceLog()
    dec, act = AM.decisions(root, log), AM.activity(root, log)
    ex_df = AM.experiments(root, log)
    K.page_header("04 · Multi-Agent System", "Architecture à quatre agents", f"Expérience historique `{C.HISTORICAL_EXPERIMENT}` · décision après la clôture de t, exécution à l'Open de t+1.",
                  [K.pill("Mode AUTO", "neutral", dot=False), K.pill("Journal d'audit signé", "blue", dot=False)])
    K.integrity_strip(["test", "simulation"])

    K.section("Pipeline")
    if dec is None:
        K.unavailable("Décisions des agents")
        nodes = [{"n": "SOURCE", "title": "Market Data", "role": "Cotations CSCO", "src": True}] + [{"n": f"AGENT {i}", "title": t, "role": RESP[t]} for i, t in enumerate(RESP, 1)] + [{"n": "SORTIE", "title": "Portfolio", "role": "PortfolioSimulator", "src": True}]
    else:
        n = lambda col, v: int((dec[col] == v).sum())  # noqa: E731
        fees = float(dec["fees"].sum()) if "fees" in dec else None
        fin = None
        if ex_df is not None:
            r = ex_df[ex_df["experiment"] == C.HISTORICAL_EXPERIMENT]
            fin = float(r["final_value"].iloc[0]) if len(r) else None
        nodes = [
            {"n": "SOURCE", "title": "Market Data", "role": "Clôture de t : OHLCV et 19 features", "metrics": [("Cycles", fmt_int(len(dec)))], "src": True},
            {"n": "AGENT 1", "title": "Prediction Agent", "role": RESP["PredictionAgent"], "metrics": [("Prévisions", fmt_int(dec["predicted_return"].notna().sum())), ("Modèle", "GRU × 3")]},
            {"n": "AGENT 2", "title": "Strategy Agent", "role": RESP["StrategyAgent"], "metrics": [("BUY", fmt_int(n("action", "BUY"))), ("SELL", fmt_int(n("action", "SELL"))), ("HOLD", fmt_int(n("action", "HOLD")))]},
            {"n": "AGENT 3", "title": "Risk Management Agent", "role": RESP["RiskManagementAgent"], "metrics": [("Approuvés", fmt_int(n("risk_status", "APPROVED"))), ("Modifiés", fmt_int(n("risk_status", "MODIFIED"))), ("Rejetés", fmt_int(n("risk_status", "REJECTED")))]},
            {"n": "AGENT 4", "title": "Execution Agent", "role": RESP["ExecutionAgent"], "metrics": [("Ordres exécutés", fmt_int(n("exec_status", "EXECUTED"))), ("Frais", fmt_usd(fees))]},
            {"n": "SORTIE", "title": "Portfolio", "role": "PortfolioSimulator : cash, positions, valeur", "metrics": [("Valeur finale", fmt_usd(fin))], "src": True},
        ]
    K.flow(nodes)

    if dec is not None:
        K.section("Interaction entre les agents", "flux réels de decisions.csv")
        a, b = st.columns([1.7, 1])
        flows = A.decision_flows(dec)
        with a:
            with K.card("Décision → contrôle du risque → exécution", f"{fmt_int(int((dec['action'] != 'HOLD').sum()))} ordres proposés · {fmt_int(int((dec['action'] == 'HOLD').sum()))} HOLD exclus (aucun ordre)"):
                K.plot(CH.sankey_fig(flows["table"]), 330)
        with b:
            with K.card("Raisons du Risk Management Agent", "occurrences"):
                rs = (act or {}).get("risk_reasons")
                if rs:
                    d = pd.DataFrame(sorted(rs.items(), key=lambda kv: -kv[1]), columns=["Raison", "n"])
                    d = d[~d["Raison"].str.startswith("HOLD")]
                    K.plot(CH.hbar(d, "n", "Raison", T.BLUE, ",.0f"), 330)
                else:
                    K.unavailable("Raisons de risque")

        K.section("Agent activity")
        a, b = st.columns([1.7, 1])
        with a:
            with K.card("Signal de prévision et seuil de décision θ", "BUY / SELL / ordre exécuté"):
                d2 = dec.dropna(subset=["predicted_return"]).copy(); d2["decision_date"] = pd.to_datetime(d2["decision_date"])
                thr = _threshold(root)
                fig = go.Figure(go.Scatter(x=d2["decision_date"], y=d2["predicted_return"], mode="lines", line=dict(color="#4A5B75", width=1), name="Rendement prédit"))
                for act_, col, sym in (("BUY", T.BLUE, "triangle-up"), ("SELL", T.ORANGE, "triangle-down")):
                    s = d2[d2["action"] == act_]
                    fig.add_trace(go.Scatter(x=s["decision_date"], y=s["predicted_return"], mode="markers", name=act_, marker=dict(color=col, size=8, symbol=sym)))
                e = d2[d2["exec_status"] == "EXECUTED"]
                fig.add_trace(go.Scatter(x=e["decision_date"], y=e["predicted_return"], mode="markers", name="Exécuté", marker=dict(color=T.GREEN, size=11, symbol="circle-open", line=dict(width=2))))
                if thr is not None:
                    fig.add_hline(y=thr, line_dash="dash", line_color=T.ORANGE, annotation_text="seuil θ", annotation_font_color=T.ORANGE, annotation_position="top left")
                fig.update_yaxes(title_text="Rendement prédit", tickformat=".2%"); K.plot(fig, 320)
        with b:
            with K.card("Décisions BUY / SELL par mois", "HOLD exclus"):
                m = A.monthly_activity(dec)
                if m is None:
                    K.unavailable("Activité mensuelle")
                else:
                    fig = go.Figure()
                    for act_, col in (("BUY", T.BLUE), ("SELL", T.ORANGE)):
                        s = m[m["action"] == act_]
                        fig.add_trace(go.Bar(x=s["Mois"], y=s["Décisions"], name=act_, marker_color=col))
                    fig.update_layout(barmode="stack", hovermode="closest"); fig.update_xaxes(tickangle=-60); K.plot(fig, 320)

        K.section("Agent responsibilities")
        r_ = lambda col, v: int((dec[col] == v).sum())  # noqa: E731
        K.html_table([{"Agent": "PredictionAgent", "Responsabilité": RESP["PredictionAgent"], "Activité": f"{fmt_int(dec['predicted_return'].notna().sum())} prévisions"},
                      {"Agent": "StrategyAgent", "Responsabilité": RESP["StrategyAgent"], "Activité": f"{r_('action', 'BUY')} BUY · {r_('action', 'SELL')} SELL · {r_('action', 'HOLD')} HOLD"},
                      {"Agent": "RiskManagementAgent", "Responsabilité": RESP["RiskManagementAgent"], "Activité": f"{r_('risk_status', 'APPROVED')} approuvés · {r_('risk_status', 'MODIFIED')} modifié(s) · {r_('risk_status', 'REJECTED')} rejetés"},
                      {"Agent": "ExecutionAgent", "Responsabilité": RESP["ExecutionAgent"], "Activité": f"{r_('exec_status', 'EXECUTED')} ordres exécutés"}])

        K.section("Decision history")
        c = st.columns([1.2, 1.2, 1.2, 2])
        acts = c[0].multiselect("Action", ["BUY", "SELL", "HOLD"], default=["BUY", "SELL"], placeholder="Tous", key="ag_f_act")
        rsk = c[1].multiselect("Statut du risque", sorted(dec["risk_status"].unique()), placeholder="Tous", key="ag_f_risk")
        exs = c[2].multiselect("Exécution", sorted(dec["exec_status"].unique()), placeholder="Tous", key="ag_f_exec")
        dts = pd.to_datetime(dec["decision_date"])
        lo, hi = dts.min().date(), dts.max().date()
        rng = c[3].slider("Période (date de décision)", lo, hi, (lo, hi), key="ag_f_dates")
        f = dec[(dts.dt.date >= rng[0]) & (dts.dt.date <= rng[1])]
        if acts: f = f[f["action"].isin(acts)]
        if rsk: f = f[f["risk_status"].isin(rsk)]
        if exs: f = f[f["exec_status"].isin(exs)]
        st.caption(f"{fmt_int(len(f))} cycle(s) sur {fmt_int(len(dec))}")
        view = pd.DataFrame({"Décision": f["decision_date"], "Exécution": f["execution_date"], "Action": f["action"], "Rendement prédit": f["predicted_return"].map(lambda v: fmt_pct(v, 3)),
                             "Proposées": f["proposed_shares"], "Approuvées": f["approved_shares"], "Risque": f["risk_status"], "Raison": f["risk_reasons"], "Statut exéc.": f["exec_status"], "Exécutées": f["executed_shares"],
                             "Frais ($)": f["fees"].map(lambda v: fmt_cell(v, "usd"))})
        K.df(view, hide_index=True, height=300)
        with st.expander("Traçabilité d'un cycle dans le journal d'audit (AuditLedger)"):
            evs = AM.ledger_events(root, log); ls = AM.ledger_summary(evs)
            if evs is None:
                K.unavailable("Journal d'audit")
            else:
                ex = dec[dec["exec_status"] == "EXECUTED"]
                dl = list(dec["decision_date"]); default = ex["decision_date"].iloc[0] if len(ex) else dl[0]
                cyc = st.selectbox("Cycle (date de décision)", dl, index=dl.index(default), key="ag_cycle")
                sel = AM.events_for_cycle(evs, cyc)
                st.caption(f"{fmt_int(ls['n'])} événements au total · tête de chaîne `{ls['head'][:16]}…`")
                K.show_table([{"Index": e["index"], "Type": e["type"], "Hash": e["hash"][:16] + "…", "Charge utile": str(e.get("payload"))[:160]} for e in sel] if sel else [{"Index": ND}])

        rows = AM.consistency(dec, act)
        if rows:
            ok = all(r[3] == "✅" for r in rows)
            st.markdown('<div class="dts-strip"><span class="lab">Recoupement decisions.csv ↔ agent_activity.json</span>' + K.pill("cohérent" if ok else "écart détecté", "ok" if ok else "bad") + "</div>", unsafe_allow_html=True)
            if not ok:
                st.error("ÉCART détecté entre decisions.csv et agent_activity.json.")
            with st.expander("Détail du recoupement"):
                K.show_table([{"Contrôle": a, "decisions.csv": b, "agent_activity.json": c_, "Statut": "OK" if d == "✅" else "ÉCART"} for a, b, c_, d in rows])

    _chain_decisions(root)
    K.section("Experiments", "chaque ligne est une expérience distincte ; les demo_* sont des démonstrations, pas des variantes optimisées")
    if ex_df is None:
        K.unavailable("Historique des expériences")
    else:
        a, b = st.columns([1.6, 1])
        with a:
            K.show_table([{"Expérience": r["experiment"], "Mode": r["mode"], "Seuil θ": fmt_pct(r.get("threshold"), 3), "Cycles": fmt_int(r.get("cycles")), "Valeur finale": fmt_cell(r.get("final_value"), "usd"),
                           "Rendement": fmt_pct(r.get("return")), "Drawdown max": fmt_pct(r.get("max_drawdown")), "Ordres": fmt_int(r.get("n_orders_executed")), "Rejets risque": fmt_int(r.get("n_risk_rejected")),
                           "Exposition max": fmt_pct(r.get("max_exposure")), "Ledger valide": "oui" if r.get("ledger_ok") is True or str(r.get("ledger_ok")) == "True" else str(r.get("ledger_ok"))} for r in ex_df.to_dict("records")])
        with b:
            with K.card("Rendement par expérience"):
                d = ex_df.copy()
                fig = go.Figure(go.Bar(x=d["experiment"], y=d["return"], marker_color=[T.BLUE if e == C.HISTORICAL_EXPERIMENT else "#6D7F9B" for e in d["experiment"]], text=[f"{v:.1%}" for v in d["return"]], textposition="outside", cliponaxis=False))
                fig.update_yaxes(tickformat=".0%"); fig.update_layout(hovermode="closest"); K.plot(fig, 250)
    K.data_problems(log)
