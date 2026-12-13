"""Matching the same game / player across books that name things differently.

Pro leagues: every team is reduced to its nickname ("BOS Celtics", "Boston Celtics",
"Celtics" -> "celtics"), which is unambiguous within a league.

College: there are hundreds of teams and no nickname list, so we use token-prefix
similarity ("Ohio State" vs "Ohio State Buckeyes" match; "Ohio" vs "Ohio State" score
low) and require BOTH teams to match and the start times to be close. A wrong match
would produce a fake arb, so the thresholds lean toward missing a match rather
than inventing one, and the report flags any arb that looks too good to be true.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import timedelta
from difflib import SequenceMatcher
from typing import Iterable, Optional

from .models import Event, RawEvent

COLLEGE_LEAGUES = {"ncaaf", "ncaab"}

_NICKNAMES = {
    "nfl": [
        "cardinals", "falcons", "ravens", "bills", "panthers", "bears", "bengals", "browns",
        "cowboys", "broncos", "lions", "packers", "texans", "colts", "jaguars", "chiefs",
        "raiders", "chargers", "rams", "dolphins", "vikings", "patriots", "saints", "giants",
        "jets", "eagles", "steelers", "49ers", "seahawks", "buccaneers", "titans", "commanders",
    ],
    "nba": [
        "hawks", "celtics", "nets", "hornets", "bulls", "cavaliers", "mavericks", "nuggets",
        "pistons", "warriors", "rockets", "pacers", "clippers", "lakers", "grizzlies", "heat",
        "bucks", "timberwolves", "pelicans", "knicks", "thunder", "magic", "76ers", "suns",
        "trail blazers", "kings", "spurs", "raptors", "jazz", "wizards",
    ],
    "mlb": [
        "diamondbacks", "braves", "orioles", "red sox", "cubs", "white sox", "reds", "guardians",
        "rockies", "tigers", "astros", "royals", "angels", "dodgers", "marlins", "brewers",
        "twins", "mets", "yankees", "athletics", "phillies", "pirates", "padres", "giants",
        "mariners", "cardinals", "rays", "rangers", "blue jays", "nationals",
    ],
}
_ALIASES = {
    "nfl": {"niners": "49ers", "bucs": "buccaneers"},
    "nba": {"cavs": "cavaliers", "mavs": "mavericks", "wolves": "timberwolves", "sixers": "76ers",
            "blazers": "trail blazers"},
    "mlb": {"d backs": "diamondbacks", "dbacks": "diamondbacks", "a s": "athletics", "as": "athletics",
            "jays": "blue jays"},
}


def norm_text(s: str) -> str:
    """lowercase, strip accents and punctuation, collapse spaces."""
    s = unicodedata.normalize("NFKD", s or "")
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.lower().replace("&", " and ").replace("'", "").replace("’", "")
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _college_tokens(name: str) -> list[str]:
    toks = norm_text(name).split()
    out = []
    for i, t in enumerate(toks):
        if t == "st":
            t = "saint" if i == 0 else "state"
        elif t in ("univ", "university", "the", "of") and len(toks) > 1:
            continue
        out.append(t)
    return out


def canonical_team(name: str, league: str) -> str:
    """Canonical key for a team within a league."""
    n = norm_text(name)
    if league in _NICKNAMES:
        padded = f" {n} "
        for alias, nick in _ALIASES.get(league, {}).items():
            if f" {alias} " in padded:
                return nick
        for nick in sorted(_NICKNAMES[league], key=len, reverse=True):
            if f" {nick} " in padded:
                return nick
        return n
    return " ".join(_college_tokens(name))


def team_similarity(a: str, b: str, league: str) -> float:
    """0..1 similarity between two team names in the same league."""
    ca, cb = canonical_team(a, league), canonical_team(b, league)
    if ca == cb:
        return 1.0
    if league in _NICKNAMES:
        known = set(_NICKNAMES[league])
        if ca in known and cb in known:
            return 0.0  # two different known teams
    ta, tb = ca.split(), cb.split()
    if not ta or not tb:
        return 0.0
    short, long_ = (ta, tb) if len(ta) <= len(tb) else (tb, ta)
    if long_[: len(short)] == short:
        score = len(short) / len(long_)
        # "ohio state" vs "ohio state buckeyes" (extra mascot) should beat "ohio" vs "ohio state"
        score = max(score, 0.85 if len(long_) - len(short) == 1 and len(short) >= 2 else score)
    else:
        common = 0
        for x, y in zip(ta, tb):
            if x != y:
                break
            common += 1
        score = 0.5 * common / len(long_)
    ratio = SequenceMatcher(None, ca, cb).ratio()
    if ratio >= 0.9:
        score = max(score, ratio)
    return score


MAX_START_GAP = timedelta(hours=3)
_MIN_TEAM_SIM = 0.25
_MIN_EVENT_SIM = 1.0  # sum of both teams' similarity (max 2.0)


def _event_score(ev: Event, raw: RawEvent) -> tuple[float, bool]:
    """Best (score, swapped) of raw against the cluster's known names."""
    if ev.start and raw.start and abs(ev.start - raw.start) > MAX_START_GAP:
        return 0.0, False
    best = (0.0, False)
    for src, swapped in ev.sources.values():
        h0, a0 = (src.away, src.home) if swapped else (src.home, src.away)  # names in team0/team1 slots
        straight = (team_similarity(h0, raw.home, ev.league), team_similarity(a0, raw.away, ev.league))
        crossed = (team_similarity(h0, raw.away, ev.league), team_similarity(a0, raw.home, ev.league))
        for pair, sw in ((straight, False), (crossed, True)):
            if min(pair) >= _MIN_TEAM_SIM and sum(pair) > best[0]:
                best = (sum(pair), sw)
    return best


def cluster_events(league: str, raws_by_book: dict[str, list[RawEvent]], book_order: Iterable[str]) -> list[Event]:
    """Group each book's games into cross-book Events. At most one game per book per Event."""
    events: list[Event] = []
    for book in book_order:
        for raw in raws_by_book.get(book, []):
            best_ev, best_score, best_sw = None, 0.0, False
            for ev in events:
                if book in ev.sources:
                    continue
                score, sw = _event_score(ev, raw)
                if score > best_score:
                    best_ev, best_score, best_sw = ev, score, sw
            if best_ev is not None and best_score >= _MIN_EVENT_SIM:
                best_ev.sources[book] = (raw, best_sw)
                # prefer the most descriptive names for display
                t0, t1 = (raw.away, raw.home) if best_sw else (raw.home, raw.away)
                if len(t0) > len(best_ev.team0):
                    best_ev.team0 = t0
                if len(t1) > len(best_ev.team1):
                    best_ev.team1 = t1
                if best_ev.start is None:
                    best_ev.start = raw.start
            else:
                events.append(Event(league=league, team0=raw.home, team1=raw.away, start=raw.start,
                                    sources={book: (raw, False)}))
    return events


# ---------------------------------------------------------------- players

_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "v"}


def player_key(name: str) -> str:
    toks = [t for t in norm_text(name).split() if t not in _SUFFIXES]
    return " ".join(toks)


def resolve_players(names: Iterable[str]) -> dict[str, str]:
    """Map each raw player name to a canonical key, merging obvious variants within one game.

    'A.J. Brown' / 'AJ Brown' / 'A J Brown' collapse via player_key; 'Gabe Davis' vs
    'Gabriel Davis' merge on (first initial, last name) only when that pair is unique.
    """
    names = list(set(names))
    keys = {n: player_key(n) for n in names}
    # collapse "a j brown" -> "aj brown"
    def squash(k: str) -> str:
        toks = k.split()
        out, buf = [], ""
        for t in toks:
            if len(t) == 1:
                buf += t
            else:
                if buf:
                    out.append(buf)
                    buf = ""
                out.append(t)
        if buf:
            out.append(buf)
        return " ".join(out)
    keys = {n: squash(k) for n, k in keys.items()}

    distinct = set(keys.values())
    by_initial_last: dict[tuple, set] = {}
    for k in distinct:
        toks = k.split()
        if len(toks) >= 2:
            by_initial_last.setdefault((toks[0][0], toks[-1]), set()).add(k)
    canon = {}
    for k in distinct:
        toks = k.split()
        group = by_initial_last.get((toks[0][0], toks[-1]), {k}) if len(toks) >= 2 else {k}
        canon[k] = k
        if len(group) == 2:
            a, b = sorted(group)
            fa, fb = a.split()[0], b.split()[0]
            # Gabe/Gabriel, Cam/Cameron merge; Jalen/Jaylin (different OKC players) do not.
            if min(len(fa), len(fb)) >= 3 and fa[:3] == fb[:3]:
                canon[k] = max(group, key=lambda x: (len(x), x))
    return {n: canon[k] for n, k in keys.items()}


def match_side_to_team(selection_name: str, raw: RawEvent, league: str) -> Optional[str]:
    """Decide whether a selection label like 'BOS Celtics' refers to the home or away team."""
    sh = team_similarity(selection_name, raw.home, league)
    sa = team_similarity(selection_name, raw.away, league)
    # also try substring of the raw name (books sometimes use just the city or abbreviation)
    n = norm_text(selection_name)
    if n and n in norm_text(raw.home):
        sh = max(sh, 0.8)
    if n and n in norm_text(raw.away):
        sa = max(sa, 0.8)
    if max(sh, sa) < 0.3 or abs(sh - sa) < 0.1:
        return None
    return "home" if sh > sa else "away"
