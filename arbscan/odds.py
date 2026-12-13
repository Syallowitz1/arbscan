"""Odds conversions."""
from __future__ import annotations

import re
from typing import Optional, Union

_MINUS_CHARS = "−–—"  # unicode minus / en dash / em dash, which some books use


def parse_american(value: Union[str, int, float, None]) -> Optional[int]:
    """'+110', '-105', '−105', 'EVEN', 110, -105.0  ->  int, or None if unparseable."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        v = int(round(value))
        return v if abs(v) >= 100 else None
    s = str(value).strip().upper()
    for ch in _MINUS_CHARS:
        s = s.replace(ch, "-")
    if s in ("EVEN", "EV", "PK"):
        return 100
    m = re.fullmatch(r"([+-]?)\s*(\d+)", s)
    if not m:
        return None
    v = int(m.group(2))
    if v < 100:
        return None
    return -v if m.group(1) == "-" else v


def american_to_decimal(american: int) -> float:
    if american > 0:
        return 1.0 + american / 100.0
    return 1.0 + 100.0 / abs(american)


def decimal_to_american(decimal: float) -> int:
    if decimal <= 1.0:
        raise ValueError("decimal odds must be > 1")
    if decimal >= 2.0:
        return int(round((decimal - 1.0) * 100))
    return int(round(-100.0 / (decimal - 1.0)))


def implied_prob(decimal: float) -> float:
    return 1.0 / decimal


def fmt_american(american: int) -> str:
    return f"+{american}" if american > 0 else str(american)


def parse_line(value) -> Optional[float]:
    """'+3.5', '-3', '− 2.5', 'PK', 224.5 -> float."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = str(value).strip().upper()
    for ch in _MINUS_CHARS:
        s = s.replace(ch, "-")
    if s in ("PK", "PICK", "EVEN"):
        return 0.0
    s = s.replace(" ", "")
    try:
        return float(s)
    except ValueError:
        return None
