"""Finding arbs among matched offers, and sizing the two bets."""
from __future__ import annotations

import math
from collections import defaultdict
from itertools import product
from typing import Optional

from .markets import STAT_LABELS
from .matching import resolve_players
from .models import (AWAY, HOME, MONEYLINE, OVER, PROP, SPREAD, TOTAL, UNDER, Arb, Event, Leg,
                     Offer)
from .odds import fmt_american

SUSPICIOUS_MARGIN_PCT = 8.0


def size_stakes(d1: float, d2: float, cap: float, unit: float = 1.0):
    """Choose stakes (multiples of `unit`, total <= cap) that maximize the guaranteed profit.

    Returns (stake1, stake2, min_profit, max_profit) or None if no rounded split profits.
    """
    if d1 <= 1 or d2 <= 1 or cap <= 0 or unit <= 0:
        return None
    p1, p2 = 1 / d1, 1 / d2
    n = int(math.floor(cap / unit + 1e-9))
    best = None
    for t in range(n, 1, -1):
        total = t * unit
        ideal = total * p1 / (p1 + p2) / unit
        for a_units in {math.floor(ideal) - 1, math.floor(ideal), math.ceil(ideal), math.ceil(ideal) + 1}:
            if not 1 <= a_units < t:
                continue
            a = a_units * unit
            b = total - a
            r1, r2 = a * d1 - total, b * d2 - total
            cand = (round(min(r1, r2), 2), round(total, 2), round(max(r1, r2), 2), a, b)
            if best is None or cand[:2] > best[:2]:
                best = cand
    if best is None or best[0] <= 0:
        return None
    mn, _total, mx, a, b = best
    return round(a, 2), round(b, 2), mn, mx


class _Slot:
    """All offers for one market (same game, same line, same player/stat) across books."""

    def __init__(self, event: Event, kind: str, line: Optional[float], player: Optional[str], stat: Optional[str]):
        self.event, self.kind, self.line, self.player, self.stat = event, kind, line, player, stat
        self.sides: dict[str, dict[str, Offer]] = defaultdict(dict)  # side -> book -> best offer
        self.player_display: Optional[str] = None

    def add(self, side: str, offer: Offer):
        cur = self.sides[side].get(offer.book)
        if cur is None or offer.decimal > cur.decimal:
            self.sides[side][offer.book] = offer


def _side_desc(slot: _Slot, side: str, offer: Offer) -> str:
    ev = slot.event
    if slot.kind == MONEYLINE:
        team = ev.team0 if side == "t0" else ev.team1
        return f"{team} to win (moneyline)"
    if slot.kind == SPREAD:
        team = ev.team0 if side == "t0" else ev.team1
        line = slot.line if side == "t0" else -slot.line
        return f"{team} {line:+g}"
    if slot.kind == TOTAL:
        return f"{side.title()} {slot.line:g} total"
    stat = STAT_LABELS.get(slot.stat, slot.stat)
    return f"{offer.player} {side.title()} {slot.line:g} {stat}"


def _market_desc(slot: _Slot) -> str:
    if slot.kind == MONEYLINE:
        return "Moneyline"
    if slot.kind == SPREAD:
        return f"Spread ({slot.event.team0} {slot.line:+g})"
    if slot.kind == TOTAL:
        return f"Game total {slot.line:g}"
    return f"Player prop: {slot.player_display} {STAT_LABELS.get(slot.stat, slot.stat)} {slot.line:g}"


def build_slots(events: list[Event], offers: list[Offer]) -> list[_Slot]:
    """Put every offer into its market slot, orienting home/away onto each Event's team0/team1."""
    # (book, book_event_id) -> (Event, swapped)
    index = {}
    for ev in events:
        for book, (raw, swapped) in ev.sources.items():
            index[(book, raw.book_event_id)] = (ev, swapped)

    # canonical player names per event
    players_by_event = defaultdict(set)
    for o in offers:
        if o.kind == PROP and o.player:
            hit = index.get((o.book, o.event.book_event_id))
            if hit:
                players_by_event[id(hit[0])].add(o.player)
    player_canon = {eid: resolve_players(names) for eid, names in players_by_event.items()}

    slots: dict[tuple, _Slot] = {}
    for o in offers:
        hit = index.get((o.book, o.event.book_event_id))
        if not hit:
            continue
        ev, swapped = hit
        if o.kind in (MONEYLINE, SPREAD):
            if o.side not in (HOME, AWAY):
                continue
            is_t0 = (o.side == HOME) != swapped
            side = "t0" if is_t0 else "t1"
            if o.kind == MONEYLINE:
                key = (id(ev), MONEYLINE, None, None, None)
                line = None
            else:
                if o.line is None:
                    continue
                line = o.line if is_t0 else -o.line  # always expressed as team0's handicap
                line = round(line, 1) + 0.0
                key = (id(ev), SPREAD, line, None, None)
            slot = slots.get(key) or slots.setdefault(key, _Slot(ev, o.kind, line, None, None))
        elif o.kind == TOTAL:
            if o.side not in (OVER, UNDER) or o.line is None:
                continue
            side = o.side
            key = (id(ev), TOTAL, round(o.line, 1), None, None)
            slot = slots.get(key) or slots.setdefault(key, _Slot(ev, TOTAL, round(o.line, 1), None, None))
        elif o.kind == PROP:
            if o.side not in (OVER, UNDER) or o.line is None or not o.player or not o.stat:
                continue
            side = o.side
            pk = player_canon.get(id(ev), {}).get(o.player)
            if not pk:
                continue
            key = (id(ev), PROP, round(o.line, 1), pk, o.stat)
            slot = slots.get(key)
            if slot is None:
                slot = slots.setdefault(key, _Slot(ev, PROP, round(o.line, 1), pk, o.stat))
                slot.player_display = o.player
        else:
            continue
        slot.add(side, o)
    return list(slots.values())


def find_arbs(events: list[Event], offers: list[Offer], cap: float = 200.0, unit: float = 1.0,
              min_margin_pct: float = 0.0, stats: Optional[dict] = None) -> list[Arb]:
    """stats (optional dict) receives 'rounding_dropped': arbs whose edge vanishes once stakes are rounded."""
    arbs = []
    if stats is not None:
        stats["rounding_dropped"] = 0
    for slot in build_slots(events, offers):
        side_names = list(slot.sides.keys())
        if len(side_names) != 2:
            continue
        sa, sb = side_names
        best = None
        for (book_a, oa), (book_b, ob) in product(slot.sides[sa].items(), slot.sides[sb].items()):
            if book_a == book_b:
                continue
            s = 1 / oa.decimal + 1 / ob.decimal
            if s < 1 and (best is None or s < best[0]):
                best = (s, oa, ob)
        if best is None:
            continue
        s, oa, ob = best
        margin = (1 / s - 1) * 100
        if margin < min_margin_pct:
            continue
        sized = size_stakes(oa.decimal, ob.decimal, cap, unit)
        if sized is None:
            if stats is not None:
                stats["rounding_dropped"] += 1
            continue
        stake_a, stake_b, mn, mx = sized
        legs = [
            Leg(oa.book, _side_desc(slot, sa, oa), oa.american, oa.decimal, stake_a, oa.label),
            Leg(ob.book, _side_desc(slot, sb, ob), ob.american, ob.decimal, stake_b, ob.label),
        ]
        warnings = []
        if margin >= SUSPICIOUS_MARGIN_PCT:
            warnings.append("Unusually large edge: make sure both bets really are the same game and line "
                            "(a mismatched market or a stale price is more likely than free money).")
        if slot.kind == PROP:
            warnings.append("Prop: confirm both books void the bet if the player doesn't play.")
            if slot.event.league == "mlb" and slot.stat in ("strikeouts", "outs", "hits_allowed",
                                                            "earned_runs", "walks_allowed"):
                warnings.append("Pitcher prop: check each book's 'listed pitcher must start' rule.")
        if slot.kind == MONEYLINE and slot.event.league == "nfl":
            warnings.append("NFL moneyline: confirm both books refund (push) if the game ends in a tie.")
        arbs.append(Arb(event=slot.event, market_desc=_market_desc(slot), kind=slot.kind, legs=legs,
                        margin_pct=round(margin, 2), total_stake=round(stake_a + stake_b, 2),
                        min_profit=mn, max_profit=mx, warnings=warnings))
    arbs.sort(key=lambda a: (-a.margin_pct, -a.min_profit))
    return arbs


__all__ = ["find_arbs", "size_stakes", "build_slots", "fmt_american"]


def closest_markets(events: list[Event], offers: list[Offer], n: int = 5) -> list[tuple]:
    """The n markets closest to being an arb (for confirming the scan works when none are found).

    Returns [(edge_pct, market_desc, event, (book_a, desc_a, american_a), (book_b, desc_b, american_b))];
    edge_pct is negative when it is not an arb (e.g. -0.8 means 0.8% short).
    """
    rows = []
    for slot in build_slots(events, offers):
        if len(slot.sides) != 2:
            continue
        sa, sb = list(slot.sides.keys())
        best = None
        for (book_a, oa), (book_b, ob) in product(slot.sides[sa].items(), slot.sides[sb].items()):
            if book_a == book_b:
                continue
            s = 1 / oa.decimal + 1 / ob.decimal
            if best is None or s < best[0]:
                best = (s, oa, ob)
        if best:
            s, oa, ob = best
            rows.append(((1 / s - 1) * 100, _market_desc(slot), slot.event,
                         (oa.book, _side_desc(slot, sa, oa), oa.american),
                         (ob.book, _side_desc(slot, sb, ob), ob.american)))
    rows.sort(key=lambda r: -r[0])
    return rows[:n]
