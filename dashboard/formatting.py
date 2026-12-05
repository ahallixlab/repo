"""Formats d'affichage français (virgule décimale, espace des milliers). Valeur absente → « n/d » (jamais 0)."""
from __future__ import annotations

import math

ND = "n/d"


def _ok(x) -> bool:
    try:
        return x is not None and math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def _fr(s: str) -> str:
    return s.replace(",", "\u202f").replace(".", ",")


def fmt_pct(x, d: int = 2) -> str:
    return _fr(f"{float(x) * 100:,.{d}f}") + "\u00a0%" if _ok(x) else ND


def fmt_usd(x, d: int = 2) -> str:
    return _fr(f"{float(x):,.{d}f}") + "\u00a0$" if _ok(x) else ND


def fmt_ratio(x, d: int = 3) -> str:
    return _fr(f"{float(x):,.{d}f}") if _ok(x) else ND


def fmt_int(x) -> str:
    return _fr(f"{int(round(float(x))):,}") if _ok(x) else ND


FORMATTERS = {"pct": fmt_pct, "usd": fmt_usd, "ratio": fmt_ratio, "int": fmt_int}


def fmt_cell(x, kind: str = "ratio", d: int | None = None) -> str:
    """Format d'une cellule de tableau ; NaN/None/non numérique → « n/d » (jamais 0)."""
    if kind == "text":
        return ND if x is None or (isinstance(x, float) and math.isnan(x)) or str(x).strip() == "" else str(x)
    if kind == "sci":
        return _fr(f"{float(x):.3e}") if _ok(x) else ND
    f = FORMATTERS[kind]
    return f(x, d) if (d is not None and kind != "int") else f(x)
