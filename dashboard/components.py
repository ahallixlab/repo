"""Composants d'interface réutilisables (système de design DeepTradeSim).

Les avertissements scientifiques sont INCONDITIONNELS : `integrity_strip` s'affiche même si aucun fichier n'est lisible."""
from __future__ import annotations

from html import escape

import pandas as pd
import streamlit as st

from . import theme as T
from .data_access import LoadResult, SourceLog, Status

STATUS_FR = {Status.OK: "OK", Status.MISSING: "fichier absent", Status.EMPTY: "fichier vide", Status.CORRUPTED: "fichier corrompu"}

# ---------------------------------------------------------------- avertissements scientifiques (une définition, plusieurs pages)
CONTAMINATION_TITLE = "Jeu de Test déjà consulté"
CONTAMINATION_TEXT = (
    "Le jeu de Test (2022-11-03 → 2026-09-25) a déjà été utilisé aux Étapes 3, 4 et 5, puis rejoué à l'Étape 6. "
    "Ce n'est pas un échantillon vierge : les performances affichées ne constituent pas une évaluation hors échantillon indépendante, "
    "et aucune période inutilisée n'existe dans les données. Elles décrivent un comportement simulé, pas une performance future."
)
BLOCKCHAIN_SCOPE_TEXT = (
    "Vérification locale d'un registre (ledger) exporté — ce n'est pas un réseau distribué en production, "
    "ni un déploiement sur un testnet ou mainnet."
)
BACKTEST_LIMITS = (
    "Un seul actif (CSCO), long-only, une seule période (Test, déjà consultée) ; un seul trade clôturé pour la configuration historique "
    "(statistiques par trade non significatives) ; coûts proportionnels constants ; dividendes non simulés ; sensibilités descriptives, jamais utilisées pour choisir un paramètre. "
    "Le rendement provient surtout de l'exposition à un marché haussier, pas d'un pouvoir prédictif démontré."
)
CAVEATS: dict[str, tuple[str, str, str]] = {
    "test": ("warn", CONTAMINATION_TITLE, CONTAMINATION_TEXT),
    "no_edge": ("warn", "Aucune supériorité prédictive démontrée", "Aucun modèle LSTM/GRU n'est démontré supérieur au baseline Zero-return : les écarts de MSE Test sont inférieurs à 1 % ou dans le bruit inter-graines (R² ≈ 0)."),
    "below_bh": ("warn", "Inférieur au Buy & Hold", "DeepTradeSim est inférieur au Buy & Hold en rendement, équivalent en Sharpe (écart dans le bruit statistique). Son drawdown plus faible vient d'une exposition moyenne plus faible, pas d'un avantage prédictif démontré."),
    "limits": ("neutral", "Portée limitée du backtest", BACKTEST_LIMITS),
    "local_chain": ("blue", "Vérification locale", BLOCKCHAIN_SCOPE_TEXT + " Chaîne permissionnée, mono-autorité (quorum 0) : intégrité et authenticité, pas de consensus distribué."),
    "simulation": ("neutral", "Simulation uniquement", "Aucun ordre réel, aucun capital réel. Les données et décisions sont issues d'un rejeu historique."),
}
PILL_LABEL = {"test": "Test déjà consulté", "no_edge": "Pas d'edge prédictif démontré", "below_bh": "Inférieur au Buy & Hold", "limits": "1 actif · long-only · 1 période",
              "local_chain": "Vérification locale", "simulation": "Simulation"}


def inject_theme() -> None:
    st.markdown(T.CSS, unsafe_allow_html=True)


# ---------------------------------------------------------------- briques
def pill(text: str, tone: str = "neutral", dot: bool = True) -> str:
    return f'<span class="dts-pill {tone}{"" if dot else " nodot"}">{escape(str(text))}</span>'


def page_header(eyebrow: str, title: str, subtitle: str | None = None, pills: list[str] | None = None) -> None:
    sub = f'<p class="dts-sub">{escape(subtitle)}</p>' if subtitle else ""
    meta = f'<div class="dts-meta">{"".join(pills)}</div>' if pills else ""
    st.markdown(f'<div class="dts-head"><div><div class="dts-eyebrow">{escape(eyebrow)}</div><h1 class="dts-title">{escape(title)}</h1>{sub}</div>{meta}</div>', unsafe_allow_html=True)


def section(title: str, note: str | None = None) -> None:
    n = f"<small>{escape(note)}</small>" if note else ""
    st.markdown(f'<div class="dts-sec"><h3>{escape(title)}</h3><i></i>{n}</div>', unsafe_allow_html=True)


def kpis(items: list[tuple], cols: int | None = None) -> None:
    """items : (libellé, valeur, détail|None, ton|None[, petit]). Grille CSS responsive ; chiffres tabulaires."""
    cols = cols or min(len(items), 6)
    cells = []
    for it in items:
        lab, val, det, tone = (list(it) + [None] * 4)[:4]
        small = len(it) > 4 and it[4]
        cells.append(f'<div class="dts-kpi {tone or ""}"><div class="l">{escape(str(lab))}</div><div class="v{" sm" if small else ""}">{escape(str(val))}</div>'
                     + (f'<div class="d">{escape(str(det))}</div>' if det else "") + "</div>")
    st.markdown(f'<div class="dts-kpis" style="grid-template-columns:repeat({cols},minmax(0,1fr))">{"".join(cells)}</div>', unsafe_allow_html=True)


def card(title: str, sub: str | None = None):
    c = st.container(border=True)
    with c:
        st.markdown(f'<div class="dts-card-h"><b>{escape(title)}</b><span>{escape(sub) if sub else ""}</span></div>', unsafe_allow_html=True)
    return c


def note(text: str, tone: str = "neutral") -> None:
    st.markdown(f'<div class="dts-note {tone}">{text}</div>', unsafe_allow_html=True)


def status_banner(ok: bool, text: str, big: str | None = None) -> None:
    big = big or ("VALIDE" if ok else "ANOMALIES")
    st.markdown(f'<div class="dts-banner {"ok" if ok else "fail"}"><div class="big">{escape(big)}</div><div class="txt">{text}</div></div>', unsafe_allow_html=True)


def hash_chip(h) -> str:
    return f'<span class="dts-hash">{escape(str(h))}</span>'


def kv(rows: list[tuple[str, str]]) -> None:
    st.markdown('<div class="dts-kv">' + "".join(f'<div class="k">{escape(k)}</div><div>{v}</div>' for k, v in rows) + "</div>", unsafe_allow_html=True)


def flow(nodes: list[dict]) -> None:
    """Diagramme de pipeline : nodes = [{n, title, role, metrics:[(label, value)], src:bool}]."""
    parts = []
    for i, nd in enumerate(nodes):
        m = "".join(f"<div><em>{escape(str(a))}</em> {escape(str(b))}</div>" for a, b in nd.get("metrics", []))
        parts.append(f'<div class="dts-node{" src" if nd.get("src") else ""}"><div class="n">{escape(str(nd.get("n", i + 1)))}</div><div class="t">{escape(nd["title"])}</div>'
                     f'<div class="r">{escape(nd.get("role", ""))}</div>' + (f'<div class="m">{m}</div>' if m else "") + "</div>")
        if i < len(nodes) - 1:
            parts.append('<div class="dts-arrow"></div>')
    st.markdown(f'<div class="dts-flow">{"".join(parts)}</div>', unsafe_allow_html=True)


def html_table(rows: list[dict], num_cols: set[str] | None = None) -> None:
    """Petit tableau récapitulatif (≤ ~15 lignes) ; les cellules sont échappées sauf si elles commencent par '<span'."""
    if not rows:
        return
    num_cols = num_cols or set()
    cols = list(rows[0])
    head = "".join(f'<th class="{"n" if c in num_cols else ""}">{escape(c)}</th>' for c in cols)
    body = "".join("<tr>" + "".join(f'<td class="{"n" if c in num_cols else ""}">{r[c] if str(r[c]).startswith("<span") else escape(str(r[c]))}</td>' for c in cols) + "</tr>" for r in rows)
    st.markdown(f'<table class="dts-t"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>', unsafe_allow_html=True)


# ---------------------------------------------------------------- avertissements : bandeau + détails
def integrity_strip(keys: list[str], extra_details: list[tuple[str, str]] | None = None) -> None:
    """Bandeau de statuts sobre ; détails dans un panneau dépliable. Jamais conditionné à la présence des données."""
    pills = "".join(pill(PILL_LABEL[k], CAVEATS[k][0]) for k in keys)
    st.markdown(f'<div class="dts-strip"><span class="lab">Statut scientifique</span>{pills}</div>', unsafe_allow_html=True)
    with st.expander("Détails des avertissements scientifiques"):
        for k in keys:
            tone, title, text = CAVEATS[k]
            note(f"<b>{escape(title)}.</b> {escape(text)}", tone)
        for title, text in extra_details or []:
            note(f"<b>{escape(title)}.</b> {escape(text)}", "neutral")


# ---------------------------------------------------------------- données
def data_problems(log: SourceLog) -> None:
    """Signale chaque source défaillante ; ne masque jamais un problème."""
    for r in log.problems():
        st.error(f"Source indisponible : `{r.rel_path}` — {STATUS_FR[r.status]}. {r.message}")


def traceability_table(log: SourceLog) -> None:
    rows = [{"Fichier": r.rel_path, "Statut": STATUS_FR[r.status], "SHA-256": (r.sha256 or "—")[:16] + ("…" if r.sha256 else ""), "Détail": r.message}
            for r in sorted(log.items.values(), key=lambda x: x.rel_path)]
    df(pd.DataFrame(rows), hide_index=True)


def df(data, height: int | None = None, **kw):
    """st.dataframe pleine largeur, compatible avec les versions de Streamlit avant/après la dépréciation de use_container_width."""
    if height is not None:
        kw["height"] = height
    try:
        return st.dataframe(data, width="stretch", **kw)
    except TypeError:
        return st.dataframe(data, use_container_width=True, **kw)


def show_table(rows, caption: str | None = None, height: int | None = None) -> None:
    df(pd.DataFrame(rows), hide_index=True, height=height)
    if caption:
        st.caption(caption)


def unavailable(what: str) -> None:
    note(f"{escape(what)} — <b>n/d</b> (aucune donnée n'est affichée sans source lisible).", "neutral")


def plot(fig, height: int | None = None, key: str | None = None) -> None:
    """Graphique Plotly au gabarit DeepTradeSim."""
    fig.update_layout(**T.plotly_layout(height))
    try:
        st.plotly_chart(fig, width="stretch", config={"displayModeBar": False}, key=key)
    except TypeError:
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False}, key=key)


def short_hash(h, n: int = 12) -> str:
    return f"{h[:n]}…{h[-6:]}" if isinstance(h, str) and len(h) > n + 8 else (h or "—")
