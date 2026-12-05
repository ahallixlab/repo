"""Constructeurs de figures Plotly réutilisables. Chaque figure répond à une question précise (voir docstring) ; le gabarit est appliqué par components.plot."""
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from . import theme as T


def _color(name: str, i: int) -> str:
    return T.series_color(name, i)


def equity_fig(curves: dict[str, pd.Series], base100: bool = False, log_y: bool = False) -> go.Figure:
    """Quelle valeur a eu le portefeuille, comparée à la référence passive ?"""
    fig = go.Figure()
    for i, (name, s) in enumerate(curves.items()):
        y = s / s.iloc[0] * 100 if base100 else s
        fig.add_trace(go.Scatter(x=s.index, y=y, name=name, mode="lines", line=dict(color=_color(name, i), width=2.2 if i == 0 else 1.6, dash="solid" if name in ("DeepTradeSim", "Buy & Hold") else "dot"),
                                 hovertemplate="%{y:,.2f}" + ("" if base100 else " $")))
    fig.update_yaxes(title_text="Base 100" if base100 else "Valeur du portefeuille ($)", type="log" if log_y else "linear", tickformat=",.0f")
    return fig


def drawdown_fig(curves: dict[str, pd.Series]) -> go.Figure:
    """Quelle perte depuis le dernier sommet, et pendant combien de temps ?"""
    fig = go.Figure()
    for i, (name, s) in enumerate(curves.items()):
        dd = s / s.cummax() - 1
        c = _color(name, i)
        fig.add_trace(go.Scatter(x=dd.index, y=dd, name=name, mode="lines", line=dict(color=c, width=1.6), fill="tozeroy" if i == 0 else None,
                                 fillcolor="rgba(67,139,255,.12)" if i == 0 else None, hovertemplate="%{y:.2%}"))
    fig.update_yaxes(title_text="Drawdown", tickformat=".0%")
    return fig


def exposure_fig(dates, exposure: pd.Series, cap: float | None) -> go.Figure:
    """L'exposition réelle dépasse-t-elle le plafond vérifié à l'ordre ?"""
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=dates, y=exposure, name="Exposition réelle", mode="lines", line=dict(color=T.BLUE, width=1.8), fill="tozeroy", fillcolor="rgba(67,139,255,.10)", hovertemplate="%{y:.1%}"))
    if cap is not None:
        over = exposure.where(exposure > cap + 1e-12)
        fig.add_trace(go.Scatter(x=dates, y=over, name="Au-dessus du plafond", mode="lines", line=dict(color=T.ORANGE, width=2.4), hovertemplate="%{y:.1%}"))
        fig.add_hline(y=cap, line_dash="dash", line_color=T.MUTED, annotation_text=f"Plafond à l'ordre {cap:.0%}", annotation_font_color=T.MUTED, annotation_position="top left")
    fig.update_yaxes(title_text="Position / valeur du portefeuille", tickformat=".0%", rangemode="tozero")
    return fig


def price_volume_fig(df: pd.DataFrame, kind: str = "Candles", log_y: bool = False, spans: list[tuple] | None = None) -> go.Figure:
    """Comment le cours et le volume ont-ils évolué ? (prix en haut, volume en bas, axe commun)"""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.74, 0.26], vertical_spacing=0.03)
    if kind == "Candles":
        fig.add_trace(go.Candlestick(x=df["Date"], open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"], name="OHLC", increasing_line_color=T.GREEN, decreasing_line_color=T.RED,
                                     increasing_fillcolor=T.GREEN, decreasing_fillcolor=T.RED, line=dict(width=1)), row=1, col=1)
    else:
        fig.add_trace(go.Scatter(x=df["Date"], y=df["Close"], name="Close", mode="lines", line=dict(color=T.BLUE, width=1.6)), row=1, col=1)
    up = (df["Close"] >= df["Open"])
    fig.add_trace(go.Bar(x=df["Date"], y=df["Volume"], name="Volume", marker_color=np.where(up, "rgba(32,180,134,.55)", "rgba(228,92,105,.55)"), hovertemplate="%{y:,.0f}"), row=2, col=1)
    for x0, x1, label, col in (spans or []):
        fig.add_vrect(x0=x0, x1=x1, fillcolor=col, opacity=0.07, line_width=0, row="all", col=1, annotation_text=label, annotation_position="top left", annotation_font_color=T.MUTED)
    fig.update_yaxes(title_text="Prix ($)", type="log" if log_y else "linear", row=1, col=1)
    fig.update_yaxes(title_text="Volume", row=2, col=1)
    fig.update_xaxes(rangeslider_visible=False)
    fig.update_layout(showlegend=False, hovermode="x unified", xaxis_rangeslider_visible=False)
    return fig


def sankey_fig(table: pd.DataFrame) -> go.Figure:
    """Comment une décision devient-elle (ou non) un ordre exécuté ? Flux réels décision → risque → exécution."""
    table = table[table["action"] != "HOLD"]   # les HOLD (aucun ordre) écrasent le diagramme : leur nombre est indiqué à côté
    cols = {"action": "Décision", "risk_status": "Risque", "exec_status": "Exécution"}
    labels, idx = [], {}
    for c, pre in cols.items():
        for v in table[c].unique():
            idx[(c, v)] = len(labels)
            labels.append(f"{v}")
    src, tgt, val = [], [], []
    for a, b in (("action", "risk_status"), ("risk_status", "exec_status")):
        g = table.groupby([a, b])["n"].sum().reset_index()
        for r in g.itertuples(index=False):
            src.append(idx[(a, r[0])]); tgt.append(idx[(b, r[1])]); val.append(int(r[2]))
    ncol = {"BUY": T.BLUE, "SELL": T.ORANGE, "HOLD": "#4A5B75", "APPROVED": T.GREEN, "MODIFIED": T.ORANGE, "REJECTED": T.RED, "EXECUTED": T.GREEN, "NOT_EXECUTED": "#4A5B75"}
    fig = go.Figure(go.Sankey(arrangement="snap", node=dict(label=labels, pad=18, thickness=14, line=dict(color=T.BORDER, width=1), color=[ncol.get(l, T.MUTED) for l in labels]),
                              link=dict(source=src, target=tgt, value=val, color="rgba(132,149,172,.22)")))
    fig.update_layout(hovermode="closest", font=dict(size=12))
    return fig


def heatmap_fig(pivot: pd.DataFrame, fmt: str = ".1%", colorbar: str = "") -> go.Figure:
    """Comment une métrique varie-t-elle selon deux paramètres (lecture descriptive) ?"""
    z = pivot.to_numpy(dtype=float)
    fig = go.Figure(go.Heatmap(z=z, x=[str(c) for c in pivot.columns], y=[str(i) for i in pivot.index], colorscale=[[0, "#16263F"], [1, T.BLUE]], text=[[format(v, fmt) for v in row] for row in z],
                               texttemplate="%{text}", hovertemplate="%{y} × %{x}: %{text}<extra></extra>", colorbar=dict(title=colorbar, thickness=10, tickfont=dict(color=T.MUTED)), xgap=2, ygap=2))
    fig.update_layout(hovermode="closest")
    return fig


def hbar(df: pd.DataFrame, x: str, y: str, color: str | None = None, fmt: str = ",.0f", height: int | None = None) -> go.Figure:
    fig = go.Figure(go.Bar(x=df[x], y=df[y], orientation="h", marker_color=color or T.BLUE, text=[format(v, fmt) for v in df[x]], textposition="outside", cliponaxis=False, textfont=dict(color=T.MUTED, size=11),
                           hovertemplate="%{y}: %{x:" + fmt + "}<extra></extra>"))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(hovermode="closest")
    return fig


def merkle_fig(levels: list[list[str]], path: list[int] | None = None, max_leaves: int = 32) -> go.Figure:
    """Arbre de Merkle d'un bloc : feuilles = hashs de transactions, racine en haut. `path` = indices du chemin de preuve (par niveau)."""
    fig = go.Figure()
    nlev = len(levels)
    xs = {}
    n0 = len(levels[0])
    for L, lvl in enumerate(levels):
        for i in range(len(lvl)):
            if L == 0:
                xs[(L, i)] = i
            else:
                kids = [k for k in (2 * i, 2 * i + 1) if k < len(levels[L - 1])]
                xs[(L, i)] = float(np.mean([xs[(L - 1, k)] for k in kids]))
    ex, ey = [], []
    for L in range(1, nlev):
        for i in range(len(levels[L])):
            for k in (2 * i, 2 * i + 1):
                if k < len(levels[L - 1]):
                    ex += [xs[(L, i)], xs[(L - 1, k)], None]; ey += [L, L - 1, None]
    fig.add_trace(go.Scatter(x=ex, y=ey, mode="lines", line=dict(color=T.BORDER, width=1), hoverinfo="skip", showlegend=False))
    onpath = {(L, p) for L, p in enumerate(path or [])}
    sib = {(L, p ^ 1) for L, p in enumerate(path or []) if L < nlev - 1 and (p ^ 1) < len(levels[L])}
    for L, lvl in enumerate(levels):
        px_ = [xs[(L, i)] for i in range(len(lvl))]
        cols = [T.BLUE if (L, i) in onpath else (T.ORANGE if (L, i) in sib else ("#4A5B75" if L == 0 else T.MUTED)) for i in range(len(lvl))]
        size = [13 if (L, i) in onpath or (L, i) in sib else (9 if L == 0 else 11) for i in range(len(lvl))]
        if L == nlev - 1:
            cols, size = [T.GREEN], [16]
        fig.add_trace(go.Scatter(x=px_, y=[L] * len(lvl), mode="markers", marker=dict(color=cols, size=size, line=dict(color=T.BG, width=1)), showlegend=False,
                                 text=[f"niveau {L} · nœud {i}<br>{h[:20]}…" for i, h in enumerate(lvl)], hovertemplate="%{text}<extra></extra>"))
    fig.update_yaxes(showticklabels=True, tickvals=list(range(nlev)), ticktext=["Feuilles (tx)"] + [f"Niveau {i}" for i in range(1, nlev - 1)] + ["Racine"] if nlev > 1 else ["Racine"], gridcolor="rgba(0,0,0,0)")
    fig.update_xaxes(showticklabels=False, gridcolor="rgba(0,0,0,0)", zeroline=False)
    fig.update_layout(hovermode="closest")
    return fig
