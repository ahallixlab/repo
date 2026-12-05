"""Page 1 — Overview : comprendre le projet et ses résultats en moins de 30 secondes."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from .. import agents_model as AM
from .. import charts as CH
from .. import components as K
from .. import config as C
from .. import market_model as MM
from .. import overview_model as OM
from .. import risk_model as RM
from .. import services as S
from .. import unified_chain as U
from ..data_access import SourceLog
from ..formatting import ND, fmt_int, fmt_pct, fmt_ratio, fmt_usd
from . import _shared as SH


def render(root: Path) -> None:
    log = SourceLog()
    core = SH.core(root, log)
    perf, d, b = core["perf"], core["perf"].get(SH.DTS, {}), core["perf"].get(SH.BH, {})
    px = MM.raw_prices(root, log); ds = MM.dataset_summary(px)

    K.page_header("01 · Overview", "DeepTradeSim", "Système d'investissement multi-agents simulé sur Cisco Systems (CSCO) : prévision LSTM/GRU, gestion du risque, portefeuille et registre signé.",
                  [K.pill("Simulation", "neutral"), K.pill(f"Expérience {C.HISTORICAL_EXPERIMENT}", "blue", dot=False), K.pill("Période Test", "neutral", dot=False)])
    K.integrity_strip(["test", "no_edge", "below_bh", "local_chain"])

    g = lambda row, k, f: f(row.get(k)) if row else ND  # noqa: E731
    K.kpis([
        ("Dataset", "CSCO", f"{fmt_int(ds['n'])} séances · {ds['first'] or ND} → {ds['last'] or ND}", None),
        ("Capital initial", g(d, "initial_capital", lambda v: fmt_usd(v, 0)), "Capital virtuel", None),
        ("Capital final", g(d, "final_value", fmt_usd), f"Buy & Hold : {g(b, 'final_value', fmt_usd)}", None),
        ("Total Return", g(d, "total_return", fmt_pct), f"Buy & Hold : {g(b, 'total_return', fmt_pct)}", None),
        ("CAGR", g(d, "cagr", fmt_pct), f"Buy & Hold : {g(b, 'cagr', fmt_pct)}", None),
        ("Sharpe Ratio", g(d, "sharpe_ratio", fmt_ratio), f"Buy & Hold : {g(b, 'sharpe_ratio', fmt_ratio)}", None),
        ("Max Drawdown", g(d, "max_drawdown", fmt_pct), f"Buy & Hold : {g(b, 'max_drawdown', fmt_pct)}", None),
    ], cols=7)

    left, right = st.columns([2, 1])
    with left:
        with K.card("Equity Curve — DeepTradeSim vs Buy & Hold", "Valeur du portefeuille ($)"):
            if core["dts"] is None:
                K.unavailable("Courbe d'équité")
            else:
                curves = {SH.DTS: core["dts"]}
                if core["bh"]["series"] is not None:
                    curves[SH.BH] = core["bh"]["series"]
                K.plot(CH.equity_fig(curves), 340)
                if core["bh"]["ok"]:
                    st.caption("Buy & Hold reconstruit depuis les Open exportés et `config/trading.yaml` ; valeur finale identique à `performance_metrics.csv`.")
                elif core["bh"]["series"] is not None:
                    K.note("Buy & Hold reconstruit : <b>écart avec performance_metrics.csv</b> — série affichée à titre indicatif.", "warn")
    with right:
        with K.card("Performance summary", "Période Test complète"):
            rows = []
            for lab, key, f in (("Total Return", "total_return", fmt_pct), ("CAGR", "cagr", fmt_pct), ("Volatilité ann.", "volatility", fmt_pct), ("Sharpe", "sharpe_ratio", fmt_ratio),
                                ("Sortino", "sortino_ratio", fmt_ratio), ("Max Drawdown", "max_drawdown", fmt_pct), ("Calmar", "calmar_ratio", fmt_ratio)):
                rows.append({"Indicateur": lab, "DeepTradeSim": g(d, key, f), "Buy & Hold": g(b, key, f)})
            K.html_table(rows, {"DeepTradeSim", "Buy & Hold"})
            st.caption("Sharpe et Sortino : écarts dans le bruit statistique (voir Backtesting & Risk).")

    c1, c2, c3 = st.columns(3)
    with c1:
        with K.card("Risk indicators", "DeepTradeSim"):
            ex = OM.exposure_note(root, log)
            rpd = RM.risk_profile(root, log)
            rp = {r['strategy']: r for r in rpd.to_dict('records')} if rpd is not None else {}
            dr = rp.get(SH.DTS, {})
            K.kpis([("VaR 95 % (jour)", g(d, "var_95", fmt_pct), None, None, True), ("Pire journée", g(dr, "max_single_day_loss", fmt_pct), None, None, True),
                    ("Temps sous l'eau", g(dr, "pct_time_under_water", fmt_pct), None, None, True), ("Exposition moy.", fmt_pct(ex["avg"]), None, None, True),
                    ("Exposition max", fmt_pct(ex["observed_max"]), f"Plafond à l'ordre {fmt_pct(ex['limit'], 0)}", None, True), ("Volatilité", g(d, "volatility", fmt_pct), None, None, True)], cols=2)
    with c2:
        with K.card("Multi-agent system", "Expérience historique"):
            dec, act = AM.decisions(root, log), AM.activity(root, log)
            if dec is None:
                K.unavailable("Décisions des agents")
            else:
                st.markdown('<div class="dts-strip">' + "".join(K.pill(n, "blue", dot=False) for n in ("Prediction", "Strategy", "Risk", "Execution")) + "</div>", unsafe_allow_html=True)
                K.html_table([{"Cycles": fmt_int(len(dec)), "BUY": fmt_int((dec["action"] == "BUY").sum()), "SELL": fmt_int((dec["action"] == "SELL").sum()), "HOLD": fmt_int((dec["action"] == "HOLD").sum())}], {"Cycles", "BUY", "SELL", "HOLD"})
                K.html_table([{"Approuvés": fmt_int((dec["risk_status"] == "APPROVED").sum()), "Modifiés": fmt_int((dec["risk_status"] == "MODIFIED").sum()),
                               "Rejetés": fmt_int((dec["risk_status"] == "REJECTED").sum()), "Exécutés": fmt_int((dec["exec_status"] == "EXECUTED").sum())}], {"Approuvés", "Modifiés", "Rejetés", "Exécutés"})
    with c3:
        with K.card("Blockchain verification", "Vérification locale, exécutée maintenant"):
            b_ = S.get_chain(root, "unified") or S.get_chain(root, "main")
            ck = "unified" if (b_ and b_[0].get("unified")) else "main"
            v = S.get_verification(root, ck, b_[0]) if b_ else None
            if not v:
                K.unavailable("Vérification de la chaîne")
            else:
                rep = v["report"]; stt = rep["stats"]; ok = rep["result"] == "PASS"
                st.markdown(K.pill("CHAÎNE VALIDE" if ok else "ANOMALIES DÉTECTÉES", "ok" if ok else "bad"), unsafe_allow_html=True)
                K.kpis([("Blocs", fmt_int(stt["blocks"]), None, None, True), ("Transactions", fmt_int(stt["transactions"]), None, None, True),
                        ("Signatures Ed25519", fmt_int(stt["signatures_verified"]), None, None, True), ("Réseau", "Permissionné", "mono-autorité, local", None, True)], cols=2)

    ub = S.get_chain(root, "unified")
    if ub:
        U_, uv = ub[0], S.get_verification(root, "unified", ub[0])
        ov = U.overview(U_); st_ok = uv and uv["report"]["result"] == "PASS"
        a, b2 = st.columns([1.3, 1])
        with a:
            with K.card("Blockchain unifiée", f"blocs 0 → {ov['head_index']} (chain.json + live_segment.jsonl)"):
                K.kpis([("Blocs", fmt_int(ov["blocks"]), None, None, True), ("Transactions", fmt_int(ov["transactions"]), None, None, True), ("Dernier bloc", f"#{ov['head_index']}", f"{ov['head_timestamp_utc']} · {ov['head_hash'][:10]}…", None, True),
                        ("Dernière date enregistrée", ov["last_event_date"] or ND, f"depuis {ov['first_event_date'] or ND}", None, True),
                        ("Vérification", "VALIDE" if st_ok else ("ANOMALIES" if uv else "n/d"), "calculée à l'instant", "ok" if st_ok else ("bad" if uv else None), True)], cols=5)
                st.markdown('<div class="dts-strip"><span class="lab">Provenance des blocs</span>' + "".join(K.pill(f"{k} : {v_}", "ok" if k == "LIVE_DAILY" else "neutral", dot=False) for k, v_ in ov["provenance"].items()) + "</div>", unsafe_allow_html=True)
                st.caption("REPLAY_HISTORIQUE et REPLAY_FORWARD = rejeu sur des données déjà connues, pas du trading réel ; seul LIVE_DAILY est enregistré avant l'Open d'exécution.")
        with b2:
            with K.card("Portefeuille simulé — segment live", "dernier état enregistré on-chain"):
                pf = U.portfolio_latest(U_)
                if not pf:
                    K.unavailable("Portefeuille du segment live")
                else:
                    K.html_table([{"Expérience": r["experiment"], "Cash": fmt_usd(r["cash"]), "Actions": fmt_int(r["shares"]), "Valeur": fmt_usd(r["value"]), "Cycle": r["cycle"]} for r in pf], {"Cash", "Actions", "Valeur"})
                    st.caption("Valeur à l'Open d'exécution ; simulation uniquement.")

    checks = OM.reconciliation(root, log)
    n_ok = sum(c.status == "OK" for c in checks); n_bad = sum(c.status == "ECART" for c in checks)
    st.markdown('<div class="dts-strip"><span class="lab">Cohérence inter-étapes</span>' + K.pill(f"{n_ok}/{len(checks)} contrôles cohérents", "ok" if n_bad == 0 and n_ok == len(checks) else "bad" if n_bad else "warn")
                + "</div>", unsafe_allow_html=True)
    if n_bad:
        st.error(f"Écart détecté entre étapes : {n_bad} contrôle(s) en écart (détail : Research & Audit › Scientific Results).")
    K.data_problems(log)
