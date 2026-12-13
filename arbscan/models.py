"""Shared data structures.

Every sportsbook adapter turns its site's raw JSON into a flat list of `Offer`s.
Everything downstream (event matching, arb detection, stake sizing) only ever
sees `Offer`s, so a site change only ever breaks one adapter.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

# Market kinds we understand. All are full-game, two-way markets.
MONEYLINE = "moneyline"
SPREAD = "spread"
TOTAL = "total"
PROP = "prop"

# Which side of the market an offer is on.
HOME = "home"
AWAY = "away"
OVER = "over"
UNDER = "under"


@dataclass(frozen=True)
class RawEvent:
    """A game as one sportsbook describes it."""
    book: str
    book_event_id: str
    home: str
    away: str
    start: Optional[datetime]  # timezone-aware UTC when known


@dataclass
class Offer:
    """One bettable price at one book.

    kind = moneyline : side is HOME/AWAY, line None
    kind = spread    : side is HOME/AWAY, line is that team's handicap (e.g. -3.5)
    kind = total     : side is OVER/UNDER, line is the total
    kind = prop      : side is OVER/UNDER, line is the prop line, player + stat set
    """
    book: str
    league: str
    event: RawEvent
    kind: str
    side: str
    american: int
    decimal: float
    line: Optional[float] = None
    player: Optional[str] = None
    stat: Optional[str] = None
    label: str = ""          # human description as the book shows it
    fetched_at: Optional[datetime] = None


@dataclass
class Event:
    """A game matched across books. Team 0 / team 1 are canonical slots."""
    league: str
    team0: str
    team1: str
    start: Optional[datetime]
    # book -> (RawEvent, swapped) ; swapped=True means that book's home is our team1
    sources: dict = field(default_factory=dict)

    @property
    def title(self) -> str:
        return f"{self.team1} @ {self.team0}"


@dataclass
class Leg:
    book: str
    description: str
    american: int
    decimal: float
    stake: float
    label: str = ""

    @property
    def payout(self) -> float:
        return round(self.stake * self.decimal, 2)


@dataclass
class Arb:
    event: Event
    market_desc: str
    kind: str
    legs: list           # list[Leg], always 2
    margin_pct: float    # theoretical edge before rounding, e.g. 1.84
    total_stake: float
    min_profit: float    # guaranteed profit after rounding stakes
    max_profit: float
    warnings: list = field(default_factory=list)
