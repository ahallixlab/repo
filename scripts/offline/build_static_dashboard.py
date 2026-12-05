#!/usr/bin/env python
"""Construit `Dashboard_Hors_Ligne/index.html` : version STATIQUE du dashboard (graphiques interactifs Plotly embarqués), à ouvrir par double-clic
sur n'importe quel PC (Chrome/Edge/Firefox), sans Python, sans localhost, sans Internet. Lecture seule des fichiers du projet.

    python scripts/offline/build_static_dashboard.py [--out DOSSIER]

Le dossier produit contient index.html + verifier_blockchain_hors_ligne.html (page de vérification de la blockchain)."""
from __future__ import annotations
import argparse, collections, json, shutil, sys
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs

ROOT = Path(__file__).resolve().parents[2]
BT = ROOT / "outputs/backtesting"
sys.path.insert(0, str(Path(__file__).parent))

C1, C2, C3, GRID = "#0b5cab", "#c77d0a", "#2e8b57", "#e3e6ec"


def lay(fig, h=380, title=None):
    fig.update_layout(height=h, title=dict(text=title, y=0.97, yanchor="top"), margin=dict(l=50, r=20, t=90 if title else 30, b=40), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)",
                      legend=dict(orientation="h", y=1.0, yanchor="bottom"), font=dict(family="system-ui,Segoe UI,Arial", size=13), hovermode="x unified")
    fig.update_xaxes(gridcolor=GRID); fig.update_yaxes(gridcolor=GRID)
    return fig


def blocks():
    c = json.loads((ROOT / "outputs/blockchain/chain.json").read_text(encoding="utf-8")); out = [("HIST", b) for b in c["blocks"]]
    for l in (ROOT / "outputs/blockchain/live/live_segment.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(l)
        if r.get("record") == "BLOCK": out.append(("LIVE", r["block"]))
    return out


def build(root: Path, outdir: Path) -> dict:
    eq = pd.read_csv(BT / "equity_curve.csv", parse_dates=["date", "decision_date"]); dec = pd.read_csv(BT / "decisions.csv", parse_dates=["decision_date", "execution_date"])
    pm = pd.read_csv(BT / "performance_metrics.csv").set_index("strategy"); bm = pd.read_csv(BT / "benchmark_comparison.csv").set_index("Metric")
    fq = json.loads((BT / "forecast_quality.json").read_text(encoding="utf-8")); pl = pd.read_csv(BT / "placebo_perm_summary.csv").set_index("metric")
    lots = pd.read_csv(BT / "open_lots_end.csv")
    d, p, b = pm.loc["DeepTradeSim"], pm.loc["DeepTradeSim"], pm.loc["Buy & Hold"]
    bh = 100000 * eq["open"] / eq["open"].iloc[0]
    figs = {}
    # 1. courbe de valeur
    f = go.Figure(); f.add_scatter(x=eq["date"], y=eq["value"], name="DeepTradeSim", line=dict(color=C1, width=2.5)); f.add_scatter(x=eq["date"], y=bh, name="Buy & Hold (courbe indicative)", line=dict(color=C2, width=1.8, dash="dot"))
    ex = dec[dec["exec_status"] == "EXECUTED"].merge(eq[["decision_date", "value"]], on="decision_date", how="left")
    for act, col, sym in (("BUY", C3, "triangle-up"), ("SELL", "#b42318", "triangle-down")):
        s = ex[ex["action"] == act]
        if len(s): f.add_scatter(x=s["execution_date"], y=s["value"], mode="markers", name=f"{act} exécuté ({len(s)})", marker=dict(color=col, size=12, symbol=sym, line=dict(color="white", width=1)))
    figs["equity"] = lay(f, 400, "Valeur du portefeuille (capital initial 100 000 $)")
    f = go.Figure(); f.add_scatter(x=eq["date"], y=eq["drawdown"] * 100, name="DeepTradeSim", fill="tozeroy", line=dict(color=C1)); f.add_scatter(x=eq["date"], y=(bh / bh.cummax() - 1) * 100, name="Buy & Hold", line=dict(color=C2))
    figs["dd"] = lay(f, 300, "Drawdown (% sous le plus haut)")
    f = go.Figure(); f.add_scatter(x=eq["date"], y=eq["exposure"] * 100, name="Exposition (% du portefeuille en actions)", fill="tozeroy", line=dict(color=C3))
    figs["expo"] = lay(f, 260, "Part du capital investie en actions (le reste = cash)")
    # 2. agents
    cnt = lambda s: s.value_counts()
    f = go.Figure(go.Bar(x=list(cnt(dec["action"]).index), y=list(cnt(dec["action"]).values), marker_color=[C1, C3, "#b42318"][: len(cnt(dec['action']))], text=list(cnt(dec["action"]).values), textposition="outside"))
    figs["act"] = lay(f, 300, "Décisions de l'agent Stratégie (976 séances)")
    f = go.Figure(go.Bar(x=["BUY proposés", "approuvés / réduits par le risque", "rejetés par le risque", "exécutés"], y=[int((dec.action == "BUY").sum()), int(((dec.action == "BUY") & (dec.risk_status != "REJECTED")).sum()), int(((dec.action == "BUY") & (dec.risk_status == "REJECTED")).sum()), int(((dec.action == "BUY") & (dec.exec_status == "EXECUTED")).sum())], marker_color=[C1, C3, "#b42318", C2], text=None))
    figs["buyflow"] = lay(f, 300, "Que deviennent les 39 signaux d'achat ?")
    f = go.Figure(); f.add_scatter(x=dec["decision_date"], y=dec["predicted_return"] * 100, mode="lines", name="rendement prévu (%)", line=dict(color=C1, width=1)); f.add_hline(y=fq["threshold"] * 100, line=dict(color="#b42318", dash="dash"), annotation_text="seuil BUY +0,3 %"); f.add_hline(y=-fq["threshold"] * 100, line=dict(color="#b42318", dash="dash"), annotation_text="seuil SELL −0,3 %")
    figs["pred"] = lay(f, 320, "Prévision du modèle par séance")
    # 3. blockchain
    bl = blocks(); tc = collections.Counter(); 
    for _, bk in bl:
        for t in bk["transactions"]: tc[t["tx_type"]] += 1
    ks = sorted(tc, key=tc.get, reverse=True)
    f = go.Figure(go.Bar(y=ks[::-1], x=[tc[k] for k in ks[::-1]], orientation="h", marker_color=C1, text=[tc[k] for k in ks[::-1]], textposition="outside")); figs["tx"] = lay(f, 380, "Transactions enregistrées par type"); figs["tx"].update_xaxes(range=[0, max(tc.values()) * 1.18])
    f = go.Figure(); f.add_scatter(x=list(range(len(bl))), y=[sum(len(b["transactions"]) for _, b in bl[: i + 1]) for i in range(len(bl))], line=dict(color=C1), name="transactions cumulées"); figs["cum"] = lay(f, 300, "Transactions cumulées par bloc")
    head = bl[-1][1]; ntx = sum(tc.values())
    fills = [(bk["index"], t["event_date"], fl) for _, bk in bl for t in bk["transactions"] if t["tx_type"] == "ORDER_EXECUTED" for fl in t["payload"].get("fills", [])]
    rows = "".join(f"<tr><td>#{i}</td><td>{dte}</td><td><b class='{ 'g' if fl['side']=='BUY' else 'r'}'>{fl['side']}</b></td><td>{fl['shares']}</td><td>{fl['price']:.2f} $</td><td>{fl['fee']+fl['slippage_cost']:.2f} $</td></tr>" for i, dte, fl in fills)
    fig_json = {k: json.loads(v.to_json()) for k, v in figs.items()}
    pct = lambda x: f"{x*100:+.2f} %".replace(".", ",")
    lot_html = "".join(f"<tr><td>{r.entry_date}</td><td>{int(r.shares)}</td><td>{r.entry_price:.2f} $</td></tr>" for r in lots.itertuples())
    plac = "".join(f"<tr><td>{m}</td><td>{pl.loc[m,'observed']:.3f}</td><td>{pl.loc[m,'placebo_mean']:.3f}</td><td>{pl.loc[m,'p_value_one_sided_ge']:.2f}</td></tr>" for m in ("total_return", "sharpe_ratio"))
    tpl = (Path(__file__).parent / "dashboard_template.html").read_text(encoding="utf-8")
    rep = {"__PLOTLY__": get_plotlyjs(), "__FIGS__": json.dumps(fig_json), "__BUILT__": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
           "__FINAL__": f"{d['final_value']:,.0f}".replace(",", " "), "__RET__": pct(d["total_return"]), "__BHRET__": pct(b["total_return"]), "__DD__": pct(d["max_drawdown"]), "__BHDD__": pct(b["max_drawdown"]),
           "__SH__": f"{d['sharpe_ratio']:.2f}", "__BHSH__": f"{b['sharpe_ratio']:.2f}", "__NB__": str(len(bl)), "__NTX__": f"{ntx:,}".replace(",", " "), "__HEAD__": head["hash"], "__HEADIDX__": str(head["index"]),
           "__FILLS__": rows, "__LOTS__": lot_html, "__PLAC__": plac, "__IC__": f"{fq['pearson_ic']:.3f}", "__DIR__": f"{fq['directional_accuracy']*100:.1f} %", "__R2__": f"{fq['oos_r2_vs_zero']*100:.2f} %",
           "__POSP__": f"{fq['share_pred_positive']*100:.0f} %", "__HIT__": f"{fq['buy_signal']['hit_rate_up']*100:.0f} %", "__NF__": str(fq["n_forecasts"]), "__YEARS__": f"{d['years']:.1f}".replace(".", ","),
           "__START__": str(eq["date"].iloc[0].date()), "__END__": str(eq["date"].iloc[-1].date()), "__NBUY__": str(len(fills))}
    for k, v in rep.items(): tpl = tpl.replace(k, v)
    outdir.mkdir(parents=True, exist_ok=True); (outdir / "index.html").write_text(tpl, encoding="utf-8")
    v = root / "outputs/blockchain/verifier_blockchain_hors_ligne.html"
    if v.is_file(): shutil.copy(v, outdir / v.name)
    return {"out": str(outdir / "index.html"), "bytes": (outdir / "index.html").stat().st_size, "blocks": len(bl)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0]); ap.add_argument("--out", default=str(ROOT / "outputs/Dashboard_Hors_Ligne")); a = ap.parse_args()
    print(json.dumps(build(ROOT, Path(a.out)), indent=1))
