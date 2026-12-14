"""Page 6 — Blockchain Explorer : registre PERMISSIONNÉ vérifié LOCALEMENT (exploration, vérification réelle, preuves, falsification simulée, export)."""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from .. import analytics as A
from .. import blockchain_model as M
from .. import charts as CH
from .. import components as K
from .. import config as C
from .. import services as S
from .. import theme as T
from .. import unified_chain as U
from ..data_access import SourceLog
from ..formatting import fmt_int

CHAINS_REL = {k: v[1] for k, v in M.CHAINS.items()}
ST_PILL = {"PASS": ("OK", "ok"), "FAIL": ("ÉCHEC", "bad"), "SKIP": ("Non réalisé", "neutral")}


def render_verification(v: dict) -> None:
    """Résultat réel de la vérification cryptographique (exécutée à l'instant par le code de audit_bundle/verify_ledger.py)."""
    rep = v["report"]; ok = rep["result"] == "PASS"; s = rep["stats"]
    if ok:
        K.status_banner(True, f"{fmt_int(s['blocks'])} blocs · {fmt_int(s['transactions'])} transactions · {fmt_int(s['signatures_verified'])} signatures Ed25519 vérifiées · aucune anomalie.", "CHAÎNE VALIDE")
    else:
        K.status_banner(False, f"{len(rep['issues'])} anomalie(s) : la chaîne ne doit pas être considérée comme intègre.", "ANOMALIES DÉTECTÉES")
    K.html_table([{"Contrôle": c["label"], "Statut": K.pill(*ST_PILL[c["status"]]), "Détail": c["detail"]} for c in rep["checks"]])
    if rep["issues"]:
        st.error("Anomalies localisées (code, bloc, détail) :")
        K.df(pd.DataFrame([{"Bloc": i["block"], "Code": i["code"], "Signification": M.CODE_FR.get(i["code"], i["code"]), "Détail": i["detail"]} for i in rep["issues"][:500]]), hide_index=True)
    st.caption(f"Moteur de signatures : {rep['engine']} · vérification exécutée à l'instant par le code de `audit_bundle/verify_ledger.py` (identique au script autonome de l'Audit Bundle).")
    cross = v.get("cross")
    if cross is not None and cross.get("ok") is not None:
        agree = cross["ok"] == ok
        K.note(f"<b>Recoupement avec l'implémentation du projet</b> (<code>src/blockchain</code>, Étape 7) : {'valide' if cross['ok'] else 'invalide'} ({cross['n_blocks']} blocs) — " + ("accord des deux implémentations." if agree else "DÉSACCORD entre les implémentations."), "ok" if agree else "bad")
    elif cross is not None:
        K.note(f"Recoupement avec <code>src/blockchain</code> indisponible ici ({cross.get('error', 'n/d')}). Le vérificateur autonome reste la référence.", "neutral")
    if v.get("reconcile"):
        st.markdown("**Recoupement avec les résultats enregistrés à l'Étape 7** (`outputs/blockchain/results.json`)")
        K.html_table([{**r, "Statut": K.pill("OK" if r["Statut"] == "✅" else "ÉCART", "ok" if r["Statut"] == "✅" else "bad")} for r in v["reconcile"]])


def _unified_banner(chain: dict) -> None:
    """Une seule chaîne logique : segments, registres, provenance et limites de sécurité (jamais masquées)."""
    sg = " · ".join(f"<b>{x['name']}</b> : blocs {x['first']}–{x['last']} (registre {x['registry']}, {x['kind']})" for x in chain["segments"])
    K.note(f"<b>Une seule blockchain logique</b>, deux fichiers physiques append-only. {sg}.", "blue")
    if chain.get("rotation"):
        r = chain["rotation"]
        K.note(f"<b>Rotation de clés au bloc {r['at_block']}</b> : les clés v1 (blocs 0–{r['at_block'] - 1}) sont remplacées par un registre v2. Cette transition n'est <b>pas authentifiée par les anciennes clés</b> (perdues) ; elle n'est attestée que par l'ancre. Ce n'est pas une authentification complète.", "warn")
    with st.expander("Limites de sécurité"):
        for t_ in U.LIMITS:
            st.markdown(f"- {t_}")


def _block_detail(chain: dict, i: int) -> None:
    b = chain["blocks"][i]
    if chain.get("annotations"):
        a = chain["annotations"][i]
        st.markdown('<div class="dts-strip"><span class="lab">Provenance</span>' + K.pill(f"segment {a['segment']}", "neutral", dot=False) + K.pill(f"registre {a['registre']}", "blue", dot=False)
                    + K.pill(a["provenance"], "ok" if a["provenance"] == "LIVE_DAILY" else "neutral", dot=False) + (K.pill("rotation de clés (non authentifiée par les anciennes clés)", "warn", dot=False) if chain.get("registry_split") == i else "") + "</div>", unsafe_allow_html=True)
    K.kpis([("Index", fmt_int(b["index"]), None, None, True), ("Transactions", fmt_int(len(b["transactions"])), None, None, True), ("Proposeur", b.get("proposer") or "— (Genesis)", None, None, True), ("Horodatage", M.utc(b["timestamp"]), None, None, True)], cols=4)
    K.kv([("Hash du bloc", K.hash_chip(b["hash"])), ("Hash précédent", K.hash_chip(b["previous_hash"])), ("Racine de Merkle", K.hash_chip(b["merkle_root"])),
          ("Signature proposeur", K.hash_chip(b.get("signature") or "— (Genesis : aucune signature)"))])
    ok_hash = M.V.hash_obj(M.V.header_of(b)) == b["hash"]
    prev_ok = (i == 0 and b["previous_hash"] == M.V.ZERO_HASH) or (i > 0 and b["previous_hash"] == chain["blocks"][i - 1]["hash"])
    mr_ok = M.V.merkle_root([M.V.hash_obj(M.V.tx_body(x)) for x in b["transactions"]]) == b["merkle_root"]
    st.markdown('<div class="dts-strip"><span class="lab">Contrôles du bloc</span>' + K.pill("hash recalculé", "ok" if ok_hash else "bad") + K.pill("chaînage", "ok" if prev_ok else "bad") + K.pill("racine de Merkle", "ok" if mr_ok else "bad") + "</div>", unsafe_allow_html=True)
    if b["transactions"]:
        d = M.tx_df({"blocks": [b]})
        K.df(d.drop(columns=["Bloc", "Agent concerné (conception)"]), hide_index=True, height=240)
    else:
        K.note("Le bloc Genesis ne contient aucune transaction (racine de Merkle = SHA-256 de la chaîne vide).", "neutral")


def render(root: Path) -> None:
    log = SourceLog()
    K.page_header("06 · Blockchain Explorer", "Registre signé des événements", "Chaîne permissionnée (autorité unique, quorum 0) : intégrité et authenticité des événements, vérifiées localement.",
                  [K.pill("Non déployé sur un réseau public", "blue", dot=False), K.pill("Vérification locale", "neutral", dot=False)])
    K.integrity_strip(["local_chain", "simulation"])
    key = st.segmented_control("Chaîne explorée", list(M.CHAINS), default="unified", format_func=lambda k: {"unified": "Blockchain unifiée (blocs 0 → N)", "main": "Fichier historique seul (chain.json)", "live": "Ancien rejeu Étape 7 (hors chaîne principale)"}[k], key="bc_chain") or "unified"
    b = S.get_chain(root, key)
    if b is None:
        chain, r = M.load_chain(root, key, log)
        K.data_problems(log)
        K.note("Le ledger n'est pas exploitable : aucune statistique n'est affichée (<b>n/d</b>). Les autres sections restent disponibles.", "warn")
        return
    chain, df, bdf = b
    v = S.get_verification(root, key, chain)
    sm = M.summary(chain)
    # --- Affichage : segment live seul (blocs 983 → N) ou chaîne complète. Affichage UNIQUEMENT : la chaîne et sa vérification restent complètes.
    split = chain.get("registry_split")
    live_only = False
    if key == "unified" and split:
        mode = st.segmented_control("Affichage", ["live", "full"], default="live", key="bc_view",
                                    format_func=lambda k: f"Segment live seul (blocs {split} → {len(chain['blocks']) - 1})" if k == "live" else "Chaîne complète (historique + live)") or "live"
        live_only = mode == "live"
    if live_only:
        bdf = bdf[bdf["Bloc"] >= split].reset_index(drop=True)
        df = df[df["Bloc"] >= split].reset_index(drop=True)
        lb = chain["blocks"][split:]
        lts = [x["timestamp"] for x in lb if x["timestamp"]]
        sm = {**sm, "blocks": len(lb), "transactions": sum(len(x["transactions"]) for x in lb), "types": Counter(t["tx_type"] for x in lb for t in x["transactions"]),
              "first_ts": min(lts) if lts else None, "last_ts": max(lts) if lts else None}
        K.note(f"<b>Segment live</b> : blocs {split} → {len(chain['blocks']) - 1} (REPLAY_FORWARD + LIVE_DAILY), enregistrés à partir de {M.utc(sm['first_ts'])}. "
               f"La vérification porte sur la <b>chaîne complète</b> (le bloc {split} est lié par hash au dernier bloc de l'historique).", "blue")
    rep_ok = v is not None and v["report"]["result"] == "PASS"
    K.kpis([("Total Blocks", fmt_int(sm["blocks"]), None, None), ("Total Transactions", fmt_int(sm["transactions"]), None, None), ("Public Signers", fmt_int(sm["signers"]), "clés publiques Ed25519", None),
            ("Event Types", fmt_int(len(sm["types"])), None, None), ("Verification Status", ("VALIDE" if rep_ok else "ANOMALIES") if v else "n/d", "calculé à l'instant", "ok" if rep_ok else ("bad" if v else None))], cols=5)

    if key == "unified" and not live_only:
        _unified_banner(chain)
    tabs = st.tabs(["Overview", "Block Explorer", "Transaction Explorer", "Signatures", "Merkle Tree", "Verification", "Integrity Tests", "Export & Proofs"])

    # ------------------------------------------------------------ overview
    with tabs[0]:
        a, bb = st.columns([1, 1.5])
        with a:
            with K.card("Identité de la chaîne"):
                K.kv([("Réseau", f"<code>{sm['network_id']}</code>"), ("Mode", sm["mode"]), ("Quorum", str(sm["quorum"])), ("Autorité(s)", ", ".join(sm["authorities"]) or "n/d"), ("En attente", str(sm["pending"])),
                      ("Enregistrement", f"{M.utc(sm['first_ts'])} → {M.utc(sm['last_ts'])}"), ("Hash Genesis", K.hash_chip(sm["genesis"])), ("Hash de tête", K.hash_chip(sm["head"]))])
        with bb:
            with K.card("Blockchain Activity Timeline", "transactions par bloc et cumul"):
                b2 = bdf.assign(Cumul=bdf["Transactions"].cumsum())
                fig = go.Figure()
                fig.add_trace(go.Bar(x=b2["Bloc"], y=b2["Transactions"], name="Transactions par bloc", marker_color="#4A5B75"))
                fig.add_trace(go.Scatter(x=b2["Bloc"], y=b2["Cumul"], name="Cumul", mode="lines", line=dict(color=T.BLUE, width=2), yaxis="y2"))
                fig.update_layout(yaxis2=dict(overlaying="y", side="right", showgrid=False, rangemode="tozero", tickfont=dict(color=T.MUTED)), hovermode="x unified")
                fig.update_xaxes(title_text="Index du bloc"); K.plot(fig, 290)
        a, bb = st.columns(2)
        with a:
            with K.card("Transaction Distribution", "par type d'événement"):
                tc = df["Type"].value_counts().rename_axis("Type").reset_index(name="Transactions")
                K.plot(CH.hbar(tc, "Transactions", "Type", T.BLUE), 300)
        with bb:
            with K.card("Chronologie de marché", "événements datés, par mois"):
                ch = M.chronology(df)
                if ch.empty:
                    K.unavailable("Événements datés")
                else:
                    fig = go.Figure()
                    for i, (t_, g) in enumerate(ch.groupby("Type")):
                        fig.add_trace(go.Bar(x=g["Mois"], y=g["Transactions"], name=t_, marker_color=[T.BLUE, "#7FB2FF", "#9FB0C8", "#6D7F9B", T.ORANGE, "#4A5B75", "#B8A27A"][i % 7]))
                    fig.update_layout(barmode="stack", hovermode="closest"); fig.update_xaxes(tickangle=-60); K.plot(fig, 300)
                    st.caption(f"{fmt_int(ch['Transactions'].sum())} événements datés sur {fmt_int(len(df))} ; les autres (empreintes de rapports, migration) n'ont pas de date de marché.")
        st.caption("Les horodatages des blocs sont les instants d'enregistrement dans le ledger, distincts des dates de marché.")

    # ------------------------------------------------------------ blocks
    with tabs[1]:
        b_min, b_max = int(bdf["Bloc"].min()), int(bdf["Bloc"].max())
        lo, hi = st.slider("Intervalle d'index", b_min, b_max, (max(b_min, b_max - 24), b_max), key=f"blk_rng_{key}_{live_only}")
        view = bdf[(bdf["Bloc"] >= lo) & (bdf["Bloc"] <= hi)].sort_values("Bloc", ascending=False).drop(columns=["_ts", "Hash précédent", "Racine de Merkle"])
        ev = K.df(view, hide_index=True, height=290, on_select="rerun", selection_mode="single-row", key=f"blk_tbl_{key}")
        sel_rows = (ev.selection.rows if ev is not None and hasattr(ev, "selection") else []) or []
        default = int(view.iloc[sel_rows[0]]["Bloc"]) if sel_rows else int(hi)
        i = int(st.number_input("Aller au bloc n°", b_min, b_max, default, key=f"blk_idx_{key}_{live_only}_{default}"))
        with K.card(f"Bloc {i}", "sélectionnez une ligne ou saisissez un index"):
            _block_detail(chain, i)

    # ------------------------------------------------------------ transactions
    with tabs[2]:
        c = st.columns(4)
        types = c[0].multiselect("Type d'événement", sorted(df["Type"].unique()), placeholder="Tous", key=f"f_type_{key}")
        signers = c[1].multiselect("Signataire", sorted(df["Signataire"].unique()), placeholder="Tous", key=f"f_sig_{key}")
        exps = c[2].multiselect("Expérience", sorted(df["Expérience"].unique()), placeholder="Tous", key=f"f_exp_{key}")
        cyc = c[3].text_input("Cycle contient", "", key=f"f_cyc_{key}")
        extra = {}
        if "Provenance" in df.columns:
            c2 = st.columns(3)
            extra = {"Agent concerné (conception)": c2[0].multiselect("Agent", sorted(x for x in df["Agent concerné (conception)"].unique() if x != "—"), placeholder="Tous", key=f"f_ag_{key}"),
                     "Décision": c2[1].multiselect("Décision / statut", sorted(x for x in df["Décision"].unique() if x != "—"), placeholder="Tous", key=f"f_dec_{key}"),
                     "Provenance": c2[2].multiselect("Provenance", sorted(df["Provenance"].unique()), placeholder="Toutes", key=f"f_prov_{key}")}
        c = st.columns(3)
        d0, d1 = c[0].text_input("Date de marché ≥ (AAAA-MM-JJ)", "", key=f"f_d0_{key}"), c[1].text_input("Date de marché ≤", "", key=f"f_d1_{key}")
        hq = c[2].text_input("Hash de transaction (préfixe ≥ 6 car.)", "", key=f"f_h_{key}")
        f = df
        if types: f = f[f["Type"].isin(types)]
        if signers: f = f[f["Signataire"].isin(signers)]
        if exps: f = f[f["Expérience"].isin(exps)]
        if cyc: f = f[f["Cycle"].str.contains(cyc, regex=False)]
        for col_, vals_ in extra.items():
            if vals_: f = f[f[col_].isin(vals_)]
        if d0: f = f[f["Date de marché"] >= d0]
        if d1: f = f[f["Date de marché"] <= d1]
        if hq: f = f[f["Hash de transaction"].str.startswith(hq.strip().lower())]
        st.caption(f"{fmt_int(len(f))} transaction(s) correspondent aux filtres.")
        if f.empty:
            K.note("Aucune transaction ne correspond aux filtres.", "neutral")
        else:
            evt = K.df(f.drop(columns=["Agent concerné (conception)"]).head(2000), hide_index=True, height=300, on_select="rerun", selection_mode="single-row", key=f"tx_tbl_{key}")
            if len(f) > 2000:
                st.caption("Affichage limité aux 2 000 premières lignes ; l'export contient toutes les transactions.")
            rows = (evt.selection.rows if evt is not None and hasattr(evt, "selection") else []) or []
            nsel = (rows[0] + 1) if rows else 1
            n_ = int(st.number_input("Ouvrir la ligne n° (du tableau filtré)", 1, min(len(f), 2000), nsel, key=f"tx_n_{key}_{nsel}"))
            row = f.iloc[n_ - 1]; blk = chain["blocks"][int(row["Bloc"])]; pos = int(row["Pos."]); t = blk["transactions"][pos]
            with K.card(f"Transaction — bloc {blk['index']}, position {pos}", M.TYPE_FR.get(t["tx_type"], t["tx_type"])):
                K.kv([("Type", f"{M.TYPE_FR.get(t['tx_type'], t['tx_type'])} (<code>{t['tx_type']}</code>)"), ("Cycle", f"<code>{t['cycle_id']}</code>"), ("Date de marché", f"<code>{t['event_date']}</code>"),
                      ("Signataire", f"<code>{t['signer_id']}</code> — {M.SIGNER_ROLE.get(t['signer_id'], 'n/d')}"), ("Agent concerné", M.TYPE_AGENT.get(t["tx_type"], "—")),
                      ("Expérience", f"<code>{t['payload'].get('experiment_id', '—')}</code>"), ("Enregistré", M.utc(t["created_at"]))])
                if t["signer_id"] in {"migration", "backtest_engine"}:
                    K.note("Signé par l'outil de migration / le moteur de backtest : la signature atteste l'enregistrement de l'historique de l'Étape 5, pas une signature de l'agent lui-même. Les transactions signées par les agents figurent dans le rejeu en direct.", "blue")
                st.json(t["payload"], expanded=False)
                tr = M.trace_tx(chain, blk, pos)
                bsig = tr["block_signature_ok"]
                st.markdown('<div class="dts-strip"><span class="lab">Preuve d\'inclusion recalculée</span>' + K.pill("hash de la transaction", "ok" if tr["tx_hash_ok"] else "bad") + K.pill("signature Ed25519", "ok" if tr["tx_signature_ok"] else "bad")
                            + K.pill(f"preuve de Merkle ({len(tr['merkle_proof'])} étapes)", "ok" if tr["merkle_ok"] else "bad") + K.pill("hash du bloc", "ok" if tr["block_hash_ok"] else "bad")
                            + K.pill("signature du bloc", "neutral" if bsig is None else ("ok" if bsig else "bad")) + "</div>", unsafe_allow_html=True)
                st.code(f"tx_hash   {t.get('tx_hash')}\nsignature {t.get('signature')}\nclé publique du signataire {tr['signer_public_key']}\nracine de Merkle du bloc {tr['merkle_root']}", language=None)
                evs = M.cycle_events(df, t["cycle_id"], t["payload"].get("experiment_id"))
                if len(evs) > 1:
                    st.markdown(f"**Traçabilité du cycle `{t['cycle_id']}`** — {len(evs)} événements")
                    K.df(evs[["Bloc", "Pos.", "Événement", "Signataire", "Résumé"]], hide_index=True)
                st.download_button("Télécharger la preuve de cette transaction (JSON)", M.export_tx_proof(chain, blk, pos), file_name=f"preuve_tx_{str(t.get('tx_hash'))[:12]}.json", mime="application/json", key=f"dl_proof_{key}")

    # ------------------------------------------------------------ signatures
    with tabs[3]:
        ag = M.agent_activity(df, chain["registry"])
        s_ = v["report"]["stats"] if v else {}
        K.kpis([("Signataires enregistrés", fmt_int(sm["signers"]), None, None, True), ("Signatures de transactions vérifiées", fmt_int(s_.get("signatures_verified")), "Ed25519", "ok" if rep_ok else None, True),
                ("Autorité de scellement", ", ".join(sm["authorities"]) or "n/d", "signe les blocs", None, True)], cols=3)
        a, bb = st.columns([1.5, 1])
        with a:
            with K.card("Registre des clés publiques", "seules les clés publiques sont publiées"):
                K.show_table([{"Signataire": r.Signataire, "Rôle": r.Rôle, "Transactions signées": fmt_int(r.Transactions), "Types": fmt_int(r.Types), "Clé publique (début)": r._5} for r in ag.itertuples()])
        with bb:
            with K.card("Activité par signataire"):
                K.plot(CH.hbar(ag.rename(columns={"Signataire": "S"}), "Transactions", "S", T.BLUE), 300)
        if set(df["Signataire"]) <= {"migration", "backtest_engine", "authority1"}:
            K.note("Dans cette chaîne, les événements de l'Étape 5 sont signés par l'outil de migration : l'activité par agent se lit dans la colonne « Agent concerné » ou dans le rejeu en direct, où chaque agent signe avec sa propre clé.", "blue")

    # ------------------------------------------------------------ merkle
    with tabs[4]:
        cand = [int(r) for r in bdf.loc[bdf["Transactions"] >= 2, "Bloc"]]
        if not cand:
            K.unavailable("Blocs avec au moins 2 transactions")
        else:
            c = st.columns([1, 1, 3])
            default = next((x for x in cand if len(chain["blocks"][x]["transactions"]) <= 16), cand[0])
            bi = int(c[0].selectbox("Bloc", cand, index=cand.index(default), key=f"mk_blk_{key}"))
            blk = chain["blocks"][bi]; ntx = len(blk["transactions"])
            ti = int(c[1].number_input("Transaction", 0, ntx - 1, 0, key=f"mk_tx_{key}"))
            hashes = [M.V.hash_obj(M.V.tx_body(x)) for x in blk["transactions"]]
            levels = A.merkle_levels(hashes, M.V._leaf, M.V._node)
            path = []; p = ti
            for _ in range(len(levels)):
                path.append(p); p //= 2
            ok_root = levels[-1][0] == blk["merkle_root"]
            proof = M.merkle_proof(hashes, ti); ok_proof = M.V.merkle_verify(hashes[ti], proof, blk["merkle_root"])
            st.markdown('<div class="dts-strip">' + K.pill(f"{ntx} feuilles · {len(levels) - 1} niveaux", "neutral", dot=False) + K.pill("racine recalculée = racine du bloc", "ok" if ok_root else "bad") + K.pill("preuve d'inclusion valide", "ok" if ok_proof else "bad") + "</div>", unsafe_allow_html=True)
            if ntx <= 64:
                with K.card("Arbre de Merkle", "bleu : chemin de la transaction · orange : hashs frères de la preuve · vert : racine"):
                    K.plot(CH.merkle_fig(levels, path), 380)
            else:
                K.note(f"Ce bloc contient {ntx} transactions : l'arbre complet est illisible, seul le chemin de preuve est détaillé.", "neutral")
            with K.card("Chemin de preuve", "de la feuille à la racine"):
                K.html_table([{"Étape": i + 1, "Côté du frère": s["side"], "Hash frère": K.hash_chip(s["hash"][:32] + "…")} for i, s in enumerate(proof)] or [{"Étape": "—", "Côté du frère": "—", "Hash frère": "Une seule feuille"}])
                K.kv([("Hash de la feuille", K.hash_chip(hashes[ti])), ("Racine de Merkle", K.hash_chip(blk["merkle_root"]))])

    # ------------------------------------------------------------ verification
    with tabs[5]:
        if v is None:
            K.note("Vérification impossible : chaîne illisible.", "bad")
        else:
            if not v["refs_ok"]:
                st.warning("Registre de clés de référence (`outputs/blockchain/registry.json`) indisponible : les clés embarquées dans la chaîne sont utilisées (confiance moindre, contrôle « registre » non réalisé).")
            render_verification(v)
            if st.button("Revérifier maintenant", key=f"reverify_{key}"):
                S.clear_verification(); st.rerun()

    # ------------------------------------------------------------ integrity tests
    with tabs[6]:
        refs = M.references(root, SourceLog())
        a, bb = st.columns([1, 1.2])
        with a:
            with K.card("Simulation de falsification", "altère une copie en mémoire, puis exécute la vraie vérification"):
                scen = st.selectbox("Scénario", list(M.TAMPER_SCENARIOS), format_func=lambda k: M.TAMPER_SCENARIOS[k], key=f"tp_sc_{key}")
                idx = st.number_input("Bloc cible", 1, max(1, sm["blocks"] - 1), min(53, sm["blocks"] - 1), key=f"tp_idx_{key}")
                if st.button("Simuler et vérifier", key=f"tp_go_{key}", type="primary"):
                    res = M.simulate_tamper(chain, refs, scen, int(idx))
                    if "error" in res:
                        st.warning(res["error"])
                    else:
                        (st.success if res["detected"] else st.error)(f"{res['what']} → " + (f"falsification DÉTECTÉE · codes : {', '.join(res['codes'])} · premier bloc fautif : {res['first_bad']}" if res["detected"] else "NON détectée (anomalie du vérificateur)."))
                st.caption("Aucun fichier n'est modifié. Une réécriture complète de la chaîne (tous les hashs recalculés) n'est détectée que par les signatures Ed25519 et l'ancrage de la tête, pas par le seul chaînage.")
        with bb:
            with K.card("Résultats enregistrés à l'Étape 7", "non recalculés ici"):
                tam = (refs.get("results") or {}).get("tamper")
                if isinstance(tam, list) and tam:
                    K.html_table([{"Scénario": t_.get("scenario"), "Détecté": K.pill("OUI", "ok") if t_.get("detected") else K.pill("NON", "bad"), "Codes": ", ".join(t_.get("codes") or []) if isinstance(t_.get("codes"), list) else str(t_.get("codes")),
                                   "Premier bloc fautif": t_.get("first_bad_block")} for t_ in tam if isinstance(t_, dict)])
                else:
                    K.unavailable("Tests de falsification de l'Étape 7")

    # ------------------------------------------------------------ export
    with tabs[7]:
        raw = (root / (C.CHAIN_MAIN if key == "unified" else CHAINS_REL[key])).read_bytes()
        K.note("Exports générés en mémoire à partir des fichiers existants ; <b>aucune clé privée</b> n'est lue ni exportée (contrôle bloquant avant chaque export).", "blue")
        c = st.columns(3)
        c[0].download_button("chain.json (blocs 0–982)" if key == "unified" else "chain.json (ledger complet)", raw, file_name=Path(C.CHAIN_MAIN if key == "unified" else CHAINS_REL[key]).name, mime="application/json", key=f"x_chain_{key}")
        c[1].download_button("Transactions (CSV)", M.export_tx_csv(df), file_name=f"transactions_{key}.csv", mime="text/csv", key=f"x_csv_{key}")
        c[2].download_button("Blocs (CSV)", M.export_blocks_csv(bdf), file_name=f"blocs_{key}.csv", mime="text/csv", key=f"x_blk_{key}")
        c = st.columns(3)
        c[0].download_button("Ledger détaillé (JSONL)", M.export_ledger_jsonl(chain), file_name=f"ledger_{key}.jsonl", mime="application/x-ndjson", key=f"x_jl_{key}")
        c[1].download_button("Clés publiques (JSON)", M.public_keys_bytes(chain), file_name="public_keys.json", mime="application/json", key=f"x_pk_{key}")
        if v is not None:
            c[2].download_button("Rapport de vérification (JSON)", json.dumps(v["report"], indent=2, ensure_ascii=False).encode(), file_name=f"verification_{key}.json", mime="application/json", key=f"x_rep_{key}")
        if key == "unified":
            c3 = st.columns(2)
            for col_, rel_, lab_ in ((c3[0], C.LIVE_SEGMENT, "live_segment.jsonl (blocs 983+)"), (c3[1], C.ANCHOR_LOG, "anchors.log (ancres)")):
                if (root / rel_).is_file(): col_.download_button(lab_, (root / rel_).read_bytes(), file_name=Path(rel_).name, mime="application/octet-stream", key=f"x_{Path(rel_).stem}")
        with K.card("Éléments à comparer pour une vérification indépendante"):
            K.kv([("SHA-256 du fichier", K.hash_chip(hashlib.sha256(raw).hexdigest())), ("Hash Genesis", K.hash_chip(sm["genesis"])), ("Hash de tête", K.hash_chip(sm["head"])), ("Hauteur", fmt_int(sm["blocks"]))])
        if key == "unified":
            with K.card("Clé de sécurité et vérification hors ligne", "pour montrer la chaîne sans serveur localhost"):
                last_a = None
                try:
                    lines = [l for l in (root / C.ANCHOR_LOG).read_text(encoding="utf-8").splitlines() if l.strip()]
                    last_a = json.loads(lines[-1])
                except Exception:
                    pass
                K.kv([("Clé de sécurité = hash de tête", K.hash_chip(sm["head"])), ("Hauteur", fmt_int(sm["blocks"])),
                      ("Dernière ancre (n°, hash)", (f"#{last_a['seq']} · " + K.hash_chip(last_a["anchor_hash"])) if last_a else "n/d")])
                vp = root / "outputs/blockchain/verifier_blockchain_hors_ligne.html"
                if vp.is_file():
                    st.download_button("Télécharger le vérificateur hors ligne (HTML autonome)", vp.read_bytes(), file_name=vp.name, mime="text/html", key="x_offline_verifier")
                st.caption("Le fichier HTML s'ouvre par double-clic, sans Python ni Internet : il recalcule hash, Merkle, signatures et ancres. Régénération : "
                           "python scripts/offline/build_offline_verifier.py. Vérification en ligne de commande : python scripts/verify_chain.py --head <empreinte annoncée>.")
        K.note("L'<b>Audit Bundle</b> complet (chain.json, clés publiques, hash Genesis, preuves, <code>verify_ledger.py</code> autonome, README) se génère dans <b>Research &amp; Audit › Audit Bundle</b>.", "neutral")
    K.data_problems(log)
