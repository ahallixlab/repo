"""Chargeurs partagés et mis en cache (Streamlit) : chaîne blockchain et vérification cryptographique.

Les objets en cache ne sont JAMAIS modifiés (les simulations de falsification travaillent sur une copie)."""
from __future__ import annotations

from pathlib import Path

import streamlit as st

from . import blockchain_model as M
from . import config as C
from .data_access import SourceLog, _resolve, file_sha256


def sha(root: Path, rel: str) -> str:
    p = _resolve(root, rel)
    try:
        return file_sha256(p) if p and p.is_file() and p.stat().st_size else "absent"
    except OSError:
        return "illisible"


@st.cache_resource(show_spinner="Chargement du ledger…", max_entries=6)
def chain_bundle(root_s: str, key: str, sha_: str):
    chain, _ = M.load_chain(Path(root_s), key, SourceLog())
    if chain is None:
        return None
    if key == "unified":
        from . import unified_chain as U
        chain["_root"] = root_s
        bdf, df = U.annotate_frames(chain, M.blocks_df(chain), M.tx_df(chain))
        return chain, df, bdf
    return chain, M.tx_df(chain), M.blocks_df(chain)


def _unified_sig(root: Path) -> str:
    return "|".join(sha(root, r) for r in (C.CHAIN_MAIN, C.LIVE_SEGMENT, C.ANCHOR_LOG))


def get_chain(root: Path, key: str):
    s = _unified_sig(root) if key == "unified" else sha(root, M.CHAINS[key][1])
    return chain_bundle(str(root), key, s) if s not in ("absent", "illisible") and not s.startswith("absent|") else None


def verification_sig(root: Path, key: str, chain: dict) -> str:
    if key == "unified":
        import os
        pin = os.environ.get("DTS_EXTERNAL_ANCHOR") or ""
        return _unified_sig(root) + "|" + (sha(root, pin) if pin and Path(pin).is_file() else "nopin")
    parts = [sha(root, C.CHAINS_ALL[key]), sha(root, C.BC_REGISTRY), sha(root, C.BC_PROOFS), sha(root, C.BC_RESULTS), sha(root, C.LEDGER)]
    if key == "main":   # fichiers sources enregistrés dans la chaîne : taille + date de modification
        for b in chain["blocks"]:
            for t in b["transactions"]:
                if t["tx_type"] == "REPORT_HASH":
                    p = _resolve(root, str(t["payload"].get("path", "")))
                    parts.append(f"{t['payload'].get('path')}:{p.stat().st_size}:{p.stat().st_mtime_ns}" if p and p.is_file() else f"{t['payload'].get('path')}:absent")
    return "|".join(parts)


@st.cache_data(show_spinner="Vérification cryptographique en cours…", max_entries=8)
def _verification(root_s: str, key: str, sig: str):
    log = SourceLog()
    chain, _ = M.load_chain(Path(root_s), key, log)
    if chain is None:
        return None
    refs = M.references(Path(root_s), log)
    rep = M.run_verification(chain, key, refs, Path(root_s))
    if key == "unified":
        from . import unified_chain as U
        return {"report": rep, "cross": U.cross_check(Path(root_s)), "reconcile": [], "refs_ok": True}
    return {"report": rep, "cross": M.crosscheck_project_lib(chain), "reconcile": M.reconcile_with_stage7(rep, refs["results"]), "refs_ok": refs["keys"] is not None}


def get_verification(root: Path, key: str, chain: dict):
    return _verification(str(root), key, verification_sig(root, key, chain))


def clear_verification() -> None:
    _verification.clear()
