"""Massachusetts wagering rules applied as a safety net.

The books should already hide these markets from Massachusetts users, but a book
slipping up (it has happened) shouldn't put a prohibited bet on your screen.

* No player props on college athletes.
* No bets on Massachusetts colleges unless they're in a tournament. We can't tell
  tournament games apart automatically, so those games are dropped unless you
  pass --allow-instate during a tournament.
"""
from __future__ import annotations

from .matching import COLLEGE_LEAGUES, norm_text
from .models import PROP, Offer

# Massachusetts schools that play Division I football or basketball.
MA_SCHOOL_PATTERNS = [
    "boston college", "boston university", "boston u ", "harvard", "holy cross", "northeastern",
    "umass", "massachusetts", "merrimack", "stonehill",
]


def is_ma_school(team_name: str) -> bool:
    n = f" {norm_text(team_name)} "
    return any(f" {p.strip()} " in n for p in MA_SCHOOL_PATTERNS)


def apply_ma_rules(offers: list[Offer], allow_instate: bool = False) -> tuple[list[Offer], list[str]]:
    kept, notes = [], set()
    for o in offers:
        if o.league in COLLEGE_LEAGUES:
            if o.kind == PROP:
                notes.add("Dropped college player props (not allowed in Massachusetts).")
                continue
            if not allow_instate and (is_ma_school(o.event.home) or is_ma_school(o.event.away)):
                notes.add(f"Dropped {o.event.away} @ {o.event.home}: Massachusetts school "
                          "(use --allow-instate during a tournament).")
                continue
        kept.append(o)
    return kept, sorted(notes)
