"""Point d'entrée : `streamlit run dashboard/app.py` (depuis la racine du projet).

Variable optionnelle : DTS_PROJECT_ROOT (racine du projet à lire). Lecture seule : aucune écriture dans le projet."""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import streamlit as st  # noqa: E402

from dashboard import components as K  # noqa: E402
from dashboard import config as C  # noqa: E402
from dashboard.views import agents, backtest_risk, blockchain, deep_learning, market_data, overview, research_audit  # noqa: E402

VIEWS = {"overview": overview, "market_data": market_data, "deep_learning": deep_learning, "agents": agents,
         "backtest_risk": backtest_risk, "blockchain": blockchain, "research_audit": research_audit}


def main() -> None:
    st.set_page_config(page_title="DeepTradeSim — Quantitative Research Platform", page_icon=":material/monitoring:", layout="wide", initial_sidebar_state="expanded")
    K.inject_theme()
    root = C.project_root()
    labels = dict(C.SECTIONS) | dict(C.ANNEX_SECTIONS)
    ids = [s for s, _ in C.SECTIONS]
    annex_ids = [s for s, _ in C.ANNEX_SECTIONS]
    if "section" not in st.session_state:
        q = st.query_params.get("page")
        st.session_state["section"] = q if q in ids else ids[0]
        if q in annex_ids: st.session_state["annex"] = q
    with st.sidebar:
        st.markdown('<div class="dts-brand"><b>DEEPTRADESIM</b><span>Quantitative Research Platform</span></div>', unsafe_allow_html=True)
        section = st.radio("Navigation", ids, format_func=lambda s: f":material/{C.SECTION_ICONS[s]}:  {labels[s]}", key="section", label_visibility="collapsed")
        annex = st.selectbox("Annexes", [None] + annex_ids, format_func=lambda s: "— Annexes —" if s is None else labels[s], key="annex")
        section = annex or section
        st.markdown(f'<div class="dts-sidefoot">Simulation uniquement — aucun trading réel.<br>Lecture seule des sorties du projet.<br>Racine : <code>{root.name}</code></div>', unsafe_allow_html=True)
    if st.query_params.get("page") != section:
        st.query_params["page"] = section
    try:
        VIEWS[section].render(root)
    except Exception as e:  # dernier filet : la page échoue visiblement, sans effacer les avertissements scientifiques
        st.error(f"Erreur inattendue dans la section « {labels[section]} » : {type(e).__name__} : {e}")
        K.integrity_strip(["test"])


main()
