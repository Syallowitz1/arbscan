"""Shared adapter plumbing."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterator, Optional

from ..fetching import Fetcher
from ..models import Offer, RawEvent
from ..odds import american_to_decimal, decimal_to_american, parse_american


@dataclass
class BookResult:
    book: str
    events: list = field(default_factory=list)   # list[RawEvent]
    offers: list = field(default_factory=list)   # list[Offer]
    errors: list = field(default_factory=list)   # human-readable problems
    notes: list = field(default_factory=list)
    fetched_at: Optional[datetime] = None
    requests: int = 0


class Book:
    key = "base"
    display = "Base"

    def __init__(self, fetcher: Fetcher, cfg: dict):
        self.http = fetcher
        self.cfg = cfg
        self.bcfg = cfg.get(self.key, {})
        self.state = cfg.get("state", "ma")

    def fetch(self, league: str, props: bool, max_prop_events: int, include_live: bool = False) -> BookResult:
        raise NotImplementedError

    def get(self, url: str, **kw) -> Any:
        headers = dict(self.bcfg.get("headers") or {})
        headers.update(kw.pop("headers", {}) or {})
        return self.http.request(self.key, url, headers=headers, **kw)


# ----------------------------------------------------------------- helpers

def parse_time(value) -> Optional[datetime]:
    """ISO strings (any fraction length, 'Z'), or epoch seconds/ms -> aware UTC datetime."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        v = float(value)
        if v > 1e12:
            v /= 1000.0
        return datetime.fromtimestamp(v, tz=timezone.utc)
    s = str(value).strip()
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    m = re.match(r"^(.*T\d{2}:\d{2}:\d{2})(\.\d+)?(.*)$", s)
    if m:
        frac = (m.group(2) or "")[:7]  # '.' + up to 6 digits
        s = m.group(1) + frac + m.group(3)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def is_started(start: Optional[datetime]) -> bool:
    return start is not None and start <= datetime.now(timezone.utc)


def prices(american=None, decimal=None) -> Optional[tuple[int, float]]:
    """Return (american, decimal) from whichever is available; prefer American as the book displays it."""
    a = parse_american(american)
    if a is not None:
        return a, american_to_decimal(a)
    try:
        d = float(str(decimal).replace(",", ".")) if decimal not in (None, "") else None
    except ValueError:
        d = None
    if d and d > 1.0:
        return decimal_to_american(d), d
    return None


_GAMER_TAG_RE = re.compile(r"\(\s*[A-Z0-9_]{3,}\s*\)")
_PRO = {"nfl", "nba", "mlb"}


def looks_like_esports(name: str, league: str) -> bool:
    """'OKC Thunder (OREZ) @ NY Knicks (MALICE)' -> True. College names like 'Miami (OH)' are left alone."""
    return league in _PRO and bool(_GAMER_TAG_RE.search(name or ""))


_AT_RE = re.compile(r"\s+(?:@|at)\s+", re.I)
_VS_RE = re.compile(r"\s+(?:vs\.?|v\.?)\s+", re.I)


def split_matchup(name: str) -> Optional[tuple[str, str]]:
    """'Away @ Home' / 'Away at Home' -> (away, home); 'Home vs Away' -> (away, home).

    Home/away only matters for display: event matching tolerates swapped orientation.
    """
    if not name:
        return None
    parts = _AT_RE.split(name, maxsplit=1)
    if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
    parts = _VS_RE.split(name, maxsplit=1)
    if len(parts) == 2:
        # "Home vs Away" is the common convention for 'vs' listings
        return parts[1].strip(), parts[0].strip()
    return None


def walk(obj: Any) -> Iterator[dict]:
    """Yield every dict nested anywhere inside obj."""
    stack = [obj]
    while stack:
        cur = stack.pop()
        if isinstance(cur, dict):
            yield cur
            stack.extend(cur.values())
        elif isinstance(cur, list):
            stack.extend(cur)


def text_of(v) -> str:
    """BetMGM-style {'value': 'x'} or plain string -> str."""
    if isinstance(v, dict):
        return str(v.get("value") or v.get("name") or v.get("short") or "")
    return "" if v is None else str(v)


def make_offer(book: str, league: str, ev: RawEvent, kind: str, side: str, price: tuple[int, float],
               line=None, player=None, stat=None, label: str = "", fetched_at=None) -> Offer:
    a, d = price
    return Offer(book=book, league=league, event=ev, kind=kind, side=side, american=a, decimal=d,
                 line=line, player=player, stat=stat, label=label, fetched_at=fetched_at)
