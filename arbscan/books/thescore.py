"""theScore Bet adapter.

theScore Bet's site gets odds from a GraphQL API with "persisted queries": each
request names a query hash that changes whenever Penn ships a site update, so
it can't be hard-coded reliably. Instead you capture one working request per
league from your browser once (`python arb.py capture thescore nba "<curl>"`) and the
tool replays it. The response is read by a general-purpose extractor that looks
for event / market / selection shaped objects rather than exact field names,
so it keeps working through most schema tweaks.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from ..fetching import FetchError
from ..markets import classify_game_market, normalize_stat, parse_over_under, split_trailing_line
from ..matching import COLLEGE_LEAGUES, match_side_to_team, norm_text
from ..models import AWAY, HOME, MONEYLINE, OVER, PROP, SPREAD, TOTAL, UNDER, RawEvent
from ..odds import parse_line
from .base import Book, BookResult, is_started, make_offer, parse_time, prices, split_matchup

BOOK = "thescore"

START_KEYS = ("startTime", "startsAt", "startDate", "startDateTime", "scheduledStart", "scheduledTime",
              "startEventDate", "kickoff", "eventTime", "openDate")
PART_KEYS = ("participants", "competitors", "teams", "contestants")
NAME_KEYS = ("name", "fullName", "displayName", "mediumName", "label", "title", "shortName")
SEL_LIST_KEYS = ("selections", "outcomes", "options", "runners")
LINE_KEYS = ("points", "line", "handicap", "spread", "total", "handicapValue", "pointsValue")
AMER_KEYS = ("american", "americanOdds", "oddsAmerican", "formattedAmerican", "americanPrice")
DEC_KEYS = ("decimal", "decimalOdds", "oddsDecimal", "decimalPrice")
PRICE_NEST = ("odds", "price", "displayOdds", "currentPrice", "prices", "currentOdds")


class TheScore(Book):
    key = BOOK
    display = "theScore Bet"

    def _send(self, req: dict, sub: tuple | None = None):
        url, body = req["url"], req.get("body")
        if sub:
            old, new = sub
            url = url.replace(old, new)
            if body is not None:
                body = json.loads(json.dumps(body).replace(old, new)) if not isinstance(body, str) else body.replace(old, new)
        return self.http.request(BOOK, url, method=req.get("method", "GET"), headers=req.get("headers") or {},
                                 body=body)

    def fetch(self, league, props, max_prop_events, include_live=False) -> BookResult:
        res = BookResult(BOOK)
        req = (self.bcfg.get("requests") or {}).get(league)
        if not req:
            res.errors.append(f"not set up for {league.upper()} yet: run the one-time capture step (README: theScore Bet)")
            return res
        payload = self._send(req)
        res.requests += 1
        res.fetched_at = datetime.now(timezone.utc)
        events, offers = extract(payload, league, res.fetched_at, include_live)
        res.events.extend(events.values())
        res.offers.extend(offers)
        if not events:
            res.notes.append("no games found in response (league empty, or the captured request has expired; re-capture)")
            return res
        ereq = (self.bcfg.get("event_requests") or {}).get(league)
        if props and league not in COLLEGE_LEAGUES:
            if not ereq:
                res.notes.append("props skipped: no event request captured (README: theScore Bet props)")
            else:
                upcoming = sorted(events.values(), key=lambda e: e.start or res.fetched_at)[:max_prop_events]
                for ev in upcoming:
                    try:
                        p = self._send(ereq, (ereq["event_id"], ev.book_event_id))
                        res.requests += 1
                    except FetchError as e:
                        res.errors.append(str(e))
                        continue
                    _, off = extract(p, league, datetime.now(timezone.utc), include_live, force_event=ev)
                    res.offers.extend(o for o in off if o.kind == PROP)
        return res


# ------------------------------------------------------------ generic extractor

class _Graph:
    """Resolves Apollo-style {'__ref': 'Type:id'} links so nested walking sees real objects."""

    def __init__(self, payload):
        self.cache = {}
        stack = [payload]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if isinstance(v, dict) and isinstance(k, str) and re.match(r"^[A-Z][A-Za-z0-9]+:.+", k):
                        self.cache[k] = v
                    stack.append(v)
            elif isinstance(cur, list):
                stack.extend(cur)

    def deref(self, x):
        if isinstance(x, dict) and set(x.keys()) <= {"__ref", "__typename"} and "__ref" in x:
            return self.cache.get(x["__ref"], {})
        return x

    def walk(self, root, stop=None):
        seen, stack = set(), [root]
        while stack:
            cur = self.deref(stack.pop())
            if isinstance(cur, dict):
                if id(cur) in seen:
                    continue
                seen.add(id(cur))
                if stop is not None and cur is not root and stop(cur):
                    continue
                yield cur
                stack.extend(cur.values())
            elif isinstance(cur, list):
                stack.extend(cur)


def _name(d) -> str:
    if isinstance(d, str):
        return d
    if not isinstance(d, dict):
        return ""
    for k in NAME_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
        if isinstance(v, dict):
            inner = _name(v)
            if inner:
                return inner
    return ""


def _start(d) -> object:
    for k in START_KEYS:
        if d.get(k):
            return d[k]
    return None


def _event_teams(g: _Graph, d: dict):
    parts = None
    for k in PART_KEYS:
        if isinstance(d.get(k), list) and len(d[k]) >= 2:
            parts = [g.deref(p) for p in d[k]]
            break
    home = away = None
    if parts:
        for p in parts:
            if not isinstance(p, dict):
                continue
            nm = _name(p) or _name(p.get("team") if isinstance(p.get("team"), dict) else {})
            role = str(p.get("venueRole") or p.get("homeAway") or p.get("side") or p.get("alignment")
                       or p.get("role") or p.get("qualifier") or "").lower()
            if p.get("isHome") is True or p.get("home") is True or role == "home":
                home = nm
            elif p.get("isHome") is False or p.get("home") is False or role == "away":
                away = nm
        if not (home and away) and len(parts) == 2:
            away, home = _name(parts[0]), _name(parts[1])  # US listings put the away team first
    for hk, ak in (("homeTeam", "awayTeam"), ("home", "away")):
        if not (home and away) and d.get(hk) and d.get(ak):
            home, away = _name(g.deref(d[hk])), _name(g.deref(d[ak]))
    if not (home and away):
        sm = split_matchup(_name(d))
        if sm:
            away, home = sm
    return (home, away) if home and away else (None, None)


def _is_event(g: _Graph, d: dict) -> bool:
    if not isinstance(d, dict) or _start(d) is None:
        return False
    tn = str(d.get("__typename") or "")
    if tn and re.search(r"market|selection|outcome", tn, re.I):
        return False
    h, a = _event_teams(g, d)
    return bool(h and a)


def _is_market(g: _Graph, d: dict) -> bool:
    return isinstance(d, dict) and any(isinstance(d.get(k), list) and d[k] for k in SEL_LIST_KEYS) and bool(_name(d))


def _selection_price(d: dict):
    cands = [d] + [d[k] for k in PRICE_NEST if isinstance(d.get(k), dict)]
    for c in cands:
        a = next((c[k] for k in AMER_KEYS if c.get(k) not in (None, "")), None)
        dec = next((c[k] for k in DEC_KEYS if c.get(k) not in (None, "")), None)
        if dec is None and isinstance(c.get("price"), (int, float)):
            dec = c["price"]
        pr = prices(a, dec)
        if pr:
            return pr
    return None


def _selection_line(d: dict):
    for k in LINE_KEYS:
        v = d.get(k)
        if isinstance(v, (int, float, str)) and v not in ("",):
            ln = parse_line(v)
            if ln is not None:
                return ln
    return None


def _selection_side(d: dict):
    for k in ("type", "outcomeType", "side", "selectionType", "position"):
        v = str(d.get(k) or "").lower()
        if v in ("over", "under", "home", "away"):
            return v
    return None


def _player_of(g: _Graph, sel: dict, market: dict):
    for src in (sel, market):
        for k in ("player", "participant", "athlete", "competitor"):
            v = g.deref(src.get(k)) if isinstance(src, dict) else None
            if isinstance(v, dict) and _name(v):
                return _name(v)
    return None


def extract(payload, league: str, fetched_at, include_live: bool, force_event: RawEvent | None = None):
    g = _Graph(payload)
    events: dict[str, RawEvent] = {}
    event_nodes: list[tuple[RawEvent, dict]] = []
    if force_event is not None:
        events[force_event.book_event_id] = force_event
        event_nodes.append((force_event, payload))
    else:
        for d in g.walk(payload):
            if not _is_event(g, d):
                continue
            eid = str(d.get("id") or d.get("eventId") or "")
            if not eid or eid in events:
                continue
            start = parse_time(_start(d))
            status = str(d.get("status") or d.get("state") or "").lower()
            if not include_live and (is_started(start) or status in ("live", "in_progress", "started", "inplay")):
                continue
            home, away = _event_teams(g, d)
            ev = RawEvent(BOOK, eid, home, away, start)
            events[eid] = ev
            event_nodes.append((ev, d))

    offers = []
    claimed = set()
    for ev, node in event_nodes:
        stop = (lambda x: _is_event(g, x)) if force_event is None else None
        for m in g.walk(node, stop=stop):
            if not _is_market(g, m) or id(m) in claimed:
                continue
            claimed.add(id(m))
            offers.extend(_market_offers(g, m, ev, league, fetched_at))
    # flat layout: markets that point at events by id instead of being nested
    if force_event is None:
        for m in g.walk(payload):
            if id(m) in claimed or not _is_market(g, m):
                continue
            eid = str(m.get("eventId") or (g.deref(m.get("event")) or {}).get("id") or "")
            if eid in events:
                claimed.add(id(m))
                offers.extend(_market_offers(g, m, events[eid], league, fetched_at))
    return events, offers


def _market_offers(g: _Graph, m: dict, ev: RawEvent, league: str, fetched_at):
    mname = _name(m)
    mtype = str(m.get("type") or m.get("marketType") or "") if isinstance(m.get("type") or m.get("marketType"), str) else ""
    if m.get("suspended") or str(m.get("status") or "open").lower() in ("suspended", "closed", "settled"):
        return []
    sels = []
    for k in SEL_LIST_KEYS:
        if isinstance(m.get(k), list):
            sels = [g.deref(s) for s in m[k] if isinstance(g.deref(s), dict)]
            break
    sels = [s for s in sels if not s.get("suspended") and str(s.get("status") or "open").lower() not in ("suspended", "closed")]
    if len(sels) != 2:
        return []
    kind = classify_game_market(mname, mtype)
    out = []
    if kind:
        for s in sels:
            pr = _selection_price(s)
            if not pr:
                continue
            sname = _name(s)
            hint = _selection_side(s)
            line = _selection_line(s)
            if kind == TOTAL:
                ou, ln = parse_over_under(sname)
                side = hint if hint in (OVER, UNDER) else ou
                line = line if line is not None else ln
                if side and line:
                    out.append(make_offer(BOOK, league, ev, TOTAL, side, pr, line=abs(line), label=f"{mname}: {sname}",
                                          fetched_at=fetched_at))
                continue
            name, ln = split_trailing_line(sname)
            side = hint if hint in (HOME, AWAY) else match_side_to_team(name, ev, league)
            if side not in (HOME, AWAY):
                continue
            if kind == MONEYLINE:
                out.append(make_offer(BOOK, league, ev, MONEYLINE, side, pr, label=f"{mname}: {sname}",
                                      fetched_at=fetched_at))
            else:
                line = line if line is not None else ln
                if line is not None:
                    out.append(make_offer(BOOK, league, ev, SPREAD, side, pr, line=line,
                                          label=f"{mname}: {name} {line:+g}", fetched_at=fetched_at))
        return out

    # props
    player = _player_of(g, sels[0], m)
    stat_text = mname
    if " - " in mname:
        left, right = mname.split(" - ", 1)
        player = player or left.strip()
        stat_text = right
    elif player and norm_text(player) in norm_text(mname):
        stat_text = re.sub(re.escape(player), "", mname, flags=re.I)
    stat = normalize_stat(stat_text)
    if not stat or not player:
        return []
    parsed = []
    for s in sels:
        ou, ln = parse_over_under(_name(s))
        side = _selection_side(s) if _selection_side(s) in (OVER, UNDER) else ou
        line = _selection_line(s)
        line = line if line is not None else ln
        pr = _selection_price(s)
        if side and line and pr:
            parsed.append((side, line, pr))
    if sorted(x[0] for x in parsed) != [OVER, UNDER] or parsed[0][1] != parsed[1][1]:
        return []
    return [make_offer(BOOK, league, ev, PROP, side, pr, line=line, player=player, stat=stat,
                       label=f"{mname}: {side.title()} {line:g}", fetched_at=fetched_at) for side, line, pr in parsed]
