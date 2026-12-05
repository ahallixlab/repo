"""Système de design DeepTradeSim : jetons de couleur, CSS global, gabarit Plotly.

Une seule source pour les couleurs : toutes les pages et tous les graphiques en dérivent."""
from __future__ import annotations

BG = "#080F1D"
SIDEBAR = "#0D1729"
CARD = "#111E32"
BORDER = "#22324A"
TEXT = "#E8EEF7"
MUTED = "#8495AC"
BLUE = "#438BFF"
GREEN = "#20B486"
RED = "#E45C69"
ORANGE = "#E6A34A"
GRID = "#1A2A42"

TONES = {"neutral": MUTED, "blue": BLUE, "ok": GREEN, "bad": RED, "warn": ORANGE}
# Séries : DeepTradeSim = bleu, Buy & Hold = gris bleuté, autres expériences = nuances discrètes (jamais vert/rouge, réservés au sens).
SERIES = {"DeepTradeSim": BLUE, "Buy & Hold": "#9FB0C8", "Cash": "#4A5B75", "Passive 50%": "#6D7F9B", "Rules-only": "#B8A27A"}
SERIES_EXTRA = ["#7FB2FF", "#C7B28A", "#7C8FB0", "#5E7396"]
FONT = "Inter, 'Segoe UI', system-ui, -apple-system, sans-serif"
MONO = "'JetBrains Mono', 'IBM Plex Mono', 'SF Mono', Menlo, Consolas, 'DejaVu Sans Mono', monospace"


def series_color(name: str, i: int = 0) -> str:
    return SERIES.get(name, SERIES_EXTRA[i % len(SERIES_EXTRA)])


def plotly_layout(height: int | None = None) -> dict:
    lay = dict(
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, color=TEXT, size=12),
        colorway=[BLUE, "#9FB0C8", ORANGE, GREEN, RED, "#7FB2FF"],
        margin=dict(l=8, r=8, t=8, b=8),
        xaxis=dict(gridcolor=GRID, linecolor=BORDER, zerolinecolor=BORDER, tickfont=dict(color=MUTED, size=11), title_font=dict(color=MUTED, size=11), showspikes=False),
        yaxis=dict(gridcolor=GRID, linecolor=BORDER, zerolinecolor=BORDER, tickfont=dict(color=MUTED, size=11), title_font=dict(color=MUTED, size=11)),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0, font=dict(color=MUTED, size=11), bgcolor="rgba(0,0,0,0)"),
        hoverlabel=dict(bgcolor=SIDEBAR, bordercolor=BORDER, font=dict(family=FONT, color=TEXT, size=12)),
        hovermode="x unified",
        separators=",\u202f",
    )
    if height:
        lay["height"] = height
    return lay


CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap');
:root{{--bg:{BG};--side:{SIDEBAR};--card:{CARD};--bd:{BORDER};--tx:{TEXT};--mu:{MUTED};--bl:{BLUE};--gr:{GREEN};--rd:{RED};--or:{ORANGE};--mono:{MONO}}}
html,body,[class*="css"],.stApp{{font-family:{FONT};}}
.stApp{{background:var(--bg);color:var(--tx)}}
/* chrome Streamlit */
#MainMenu,footer,[data-testid="stToolbar"],[data-testid="stDecoration"],[data-testid="stStatusWidget"],.stDeployButton{{display:none!important;visibility:hidden}}
header[data-testid="stHeader"]{{background:transparent;height:0}}
.block-container{{max-width:1480px;padding:1.6rem 2.2rem 3rem 2.2rem}}
h1,h2,h3,h4{{font-family:{FONT};letter-spacing:-.01em;color:var(--tx)}}
p,li{{color:var(--tx)}}
a{{color:var(--bl)}}
/* sidebar */
[data-testid="stSidebar"]{{background:var(--side);border-right:1px solid var(--bd)}}
[data-testid="stSidebar"] .block-container,[data-testid="stSidebarContent"]{{padding-top:1rem}}
[data-testid="stSidebar"] [role="radiogroup"]{{gap:2px}}
[data-testid="stSidebar"] [role="radiogroup"] label{{width:100%;padding:8px 12px;border-radius:3px;border-left:2px solid transparent;cursor:pointer;margin:0}}
[data-testid="stSidebar"] [role="radiogroup"] label:hover{{background:rgba(67,139,255,.07)}}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child{{display:none}}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div{{margin-left:0}}
[data-testid="stSidebar"] [role="radiogroup"] label p{{font-size:.86rem;font-weight:500;color:var(--mu);letter-spacing:.01em}}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked){{background:rgba(67,139,255,.12);border-left:2px solid var(--bl)}}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) p{{color:var(--tx);font-weight:600}}
.dts-brand{{padding:2px 4px 14px 4px;border-bottom:1px solid var(--bd);margin-bottom:14px}}
.dts-brand b{{display:block;font-size:1.02rem;letter-spacing:.14em;color:var(--tx);font-weight:700}}
.dts-brand span{{font-size:.68rem;color:var(--mu);letter-spacing:.08em;text-transform:uppercase}}
.dts-sidefoot{{font-size:.72rem;color:var(--mu);border-top:1px solid var(--bd);padding-top:10px;margin-top:18px;line-height:1.55}}
.dts-sidefoot code{{font-size:.7rem}}
/* en-tête de page */
.dts-eyebrow{{font-size:.7rem;letter-spacing:.14em;text-transform:uppercase;color:var(--bl);font-weight:600;margin-bottom:2px}}
.dts-title{{font-size:1.75rem;font-weight:700;letter-spacing:-.02em;margin:0;line-height:1.2}}
.dts-sub{{color:var(--mu);font-size:.9rem;margin:4px 0 0 0}}
.dts-head{{display:flex;justify-content:space-between;align-items:flex-end;gap:16px;flex-wrap:wrap;padding-bottom:14px;border-bottom:1px solid var(--bd);margin-bottom:14px}}
.dts-meta{{display:flex;gap:6px;flex-wrap:wrap}}
/* sections */
.dts-sec{{display:flex;align-items:baseline;gap:10px;margin:26px 0 10px 0}}
.dts-sec h3{{font-size:.78rem;font-weight:600;letter-spacing:.12em;text-transform:uppercase;color:var(--mu);margin:0}}
.dts-sec i{{flex:1;height:1px;background:var(--bd)}}
.dts-sec small{{color:var(--mu);font-size:.76rem}}
/* pills */
.dts-pill{{display:inline-flex;align-items:center;gap:6px;padding:2px 9px;border-radius:3px;font-size:.72rem;font-weight:600;letter-spacing:.02em;border:1px solid var(--bd);background:rgba(132,149,172,.08);color:var(--mu);white-space:nowrap}}
.dts-pill:before{{content:"";width:6px;height:6px;border-radius:50%;background:currentColor;opacity:.9}}
.dts-pill.nodot:before{{display:none}}
.dts-pill.ok{{color:var(--gr);border-color:rgba(32,180,134,.4);background:rgba(32,180,134,.09)}}
.dts-pill.bad{{color:var(--rd);border-color:rgba(228,92,105,.45);background:rgba(228,92,105,.09)}}
.dts-pill.warn{{color:var(--or);border-color:rgba(230,163,74,.45);background:rgba(230,163,74,.09)}}
.dts-pill.blue{{color:var(--bl);border-color:rgba(67,139,255,.45);background:rgba(67,139,255,.09)}}
.dts-strip{{display:flex;gap:6px;flex-wrap:wrap;margin:2px 0 6px 0;align-items:center}}
.dts-strip .lab{{font-size:.68rem;letter-spacing:.1em;text-transform:uppercase;color:var(--mu);margin-right:4px}}
/* KPI */
.dts-kpis{{display:grid;gap:10px;margin:6px 0 4px 0}}
.dts-kpi{{background:var(--card);border:1px solid var(--bd);border-radius:4px;padding:12px 14px 11px 14px;min-width:0}}
.dts-kpi .l{{font-size:.68rem;letter-spacing:.09em;text-transform:uppercase;color:var(--mu);font-weight:600}}
.dts-kpi .v{{font-size:1.55rem;font-weight:600;margin-top:4px;font-variant-numeric:tabular-nums;font-feature-settings:"tnum";letter-spacing:-.01em;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.dts-kpi .v.sm{{font-size:1.15rem;padding-top:5px}}
.dts-kpi .d{{font-size:.74rem;color:var(--mu);margin-top:3px;font-variant-numeric:tabular-nums}}
.dts-kpi.ok .v{{color:var(--gr)}}.dts-kpi.bad .v{{color:var(--rd)}}.dts-kpi.warn .v{{color:var(--or)}}.dts-kpi.blue .v{{color:var(--bl)}}
/* cartes (conteneurs bordés) */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"] .dts-card-h){{background:var(--card);border:1px solid var(--bd)!important;border-radius:4px!important;padding:4px 6px}}
.dts-card-h{{display:flex;justify-content:space-between;align-items:baseline;margin:2px 0 4px 0}}
.dts-card-h b{{font-size:.86rem;font-weight:600;color:var(--tx)}}
.dts-card-h span{{font-size:.72rem;color:var(--mu)}}
/* pipeline */
.dts-flow{{display:flex;align-items:stretch;gap:0;overflow-x:auto;padding:4px 0}}
.dts-node{{flex:1 1 0;min-width:140px;background:var(--card);border:1px solid var(--bd);border-radius:4px;padding:12px 13px}}
.dts-node .n{{font-size:.66rem;letter-spacing:.1em;color:var(--bl);font-weight:600}}
.dts-node .t{{font-size:.92rem;font-weight:600;margin:3px 0 2px 0}}
.dts-node .r{{font-size:.76rem;color:var(--mu);line-height:1.4;min-height:2.1em}}
.dts-node .m{{margin-top:9px;padding-top:8px;border-top:1px solid var(--bd);font-size:.8rem;font-variant-numeric:tabular-nums;line-height:1.55}}
.dts-node .m em{{font-style:normal;color:var(--mu)}}
.dts-node.src{{border-style:dashed}}
.dts-arrow{{flex:0 0 26px;display:flex;align-items:center;justify-content:center;color:var(--mu)}}
.dts-arrow:after{{content:"";width:9px;height:9px;border-top:2px solid var(--bd);border-right:2px solid var(--bd);transform:rotate(45deg);margin-left:-5px}}
/* callout / notices */
.dts-note{{border:1px solid var(--bd);border-left:3px solid var(--mu);background:rgba(17,30,50,.7);padding:10px 14px;border-radius:3px;font-size:.84rem;color:var(--tx);margin:6px 0}}
.dts-note.warn{{border-left-color:var(--or)}}.dts-note.bad{{border-left-color:var(--rd)}}.dts-note.ok{{border-left-color:var(--gr)}}.dts-note.blue{{border-left-color:var(--bl)}}
.dts-note b{{font-weight:600}}
.dts-banner{{display:flex;align-items:center;gap:14px;border:1px solid var(--bd);border-radius:4px;padding:14px 18px;margin:8px 0 12px 0;background:var(--card)}}
.dts-banner.ok{{border-color:rgba(32,180,134,.55);background:linear-gradient(0deg,rgba(32,180,134,.08),rgba(32,180,134,.08)),var(--card)}}
.dts-banner.fail{{border-color:rgba(228,92,105,.6);background:linear-gradient(0deg,rgba(228,92,105,.1),rgba(228,92,105,.1)),var(--card)}}
.dts-banner .big{{font-size:1.05rem;font-weight:700;letter-spacing:.04em}}
.dts-banner.ok .big{{color:var(--gr)}}.dts-banner.fail .big{{color:var(--rd)}}
.dts-banner .txt{{color:var(--tx);font-size:.88rem}}
.dts-hash{{font-family:var(--mono);font-size:.76rem;color:var(--tx);background:rgba(8,15,29,.8);border:1px solid var(--bd);padding:3px 8px;border-radius:3px;word-break:break-all;display:inline-block}}
.dts-kv{{display:grid;grid-template-columns:150px 1fr;gap:6px 14px;font-size:.84rem;margin:4px 0}}
.dts-kv .k{{color:var(--mu)}}
table.dts-t{{width:100%;border-collapse:collapse;font-size:.84rem;font-variant-numeric:tabular-nums}}
table.dts-t th{{text-align:left;font-size:.68rem;letter-spacing:.08em;text-transform:uppercase;color:var(--mu);font-weight:600;padding:7px 10px;border-bottom:1px solid var(--bd)}}
table.dts-t td{{padding:7px 10px;border-bottom:1px solid rgba(34,50,74,.6)}}
table.dts-t td.n,table.dts-t th.n{{text-align:right}}
table.dts-t tr:last-child td{{border-bottom:none}}
/* widgets */
.stTabs [data-baseweb="tab-list"]{{gap:2px;border-bottom:1px solid var(--bd)}}
.stTabs [data-baseweb="tab"]{{height:40px;padding:0 14px;background:transparent;color:var(--mu);font-weight:500;font-size:.86rem}}
.stTabs [aria-selected="true"]{{color:var(--tx)!important;font-weight:600}}
.stTabs [data-baseweb="tab-highlight"]{{background:var(--bl);height:2px}}
.stTabs [data-baseweb="tab-border"]{{display:none}}
[data-testid="stExpander"]{{border:1px solid var(--bd);border-radius:4px;background:rgba(17,30,50,.55)}}
[data-testid="stExpander"] summary{{font-size:.86rem;font-weight:500;color:var(--tx)}}
[data-testid="stAlert"]{{border-radius:3px;border:1px solid var(--bd);background:rgba(17,30,50,.8)}}
.stButton>button,.stDownloadButton>button{{border-radius:3px;border:1px solid var(--bd);background:var(--card);color:var(--tx);font-weight:500;font-size:.84rem}}
.stButton>button:hover,.stDownloadButton>button:hover{{border-color:var(--bl);color:var(--bl)}}
.stButton>button[kind="primary"],.stDownloadButton>button[kind="primary"]{{background:var(--bl);border-color:var(--bl);color:#fff}}
[data-baseweb="select"]>div,[data-baseweb="input"]>div,.stNumberInput input{{border-radius:3px!important;background:var(--card)!important;border-color:var(--bd)!important}}
label,.stMarkdown label{{font-size:.76rem!important;color:var(--mu)!important}}
[data-testid="stDataFrame"]{{border:1px solid var(--bd);border-radius:4px}}
code{{font-family:var(--mono);font-size:.78rem;background:rgba(8,15,29,.8);color:#BFD3F2;border:1px solid var(--bd);border-radius:3px;padding:1px 5px}}
pre code{{border:none;background:transparent}}
[data-testid="stCode"] pre{{background:rgba(8,15,29,.9)!important;border:1px solid var(--bd);border-radius:3px;font-size:.76rem}}
hr{{border-color:var(--bd)}}
::-webkit-scrollbar{{height:8px;width:8px}}::-webkit-scrollbar-thumb{{background:var(--bd);border-radius:4px}}
</style>
"""
