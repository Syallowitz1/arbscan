"""FanDuel adapter.

FanDuel's website reads from sbapi.<state>.sportsbook.fanduel.com. League pages
come from /content-managed-page, and each game's prop tabs from /event-page.
Both return {"attachments": {"events": {...}, "markets": {...}}}, where each
market carries its own "runners" (selections) with prices.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from ..fetching import FetchError
from ..markets import classify_game_market, normalize_stat, parse_over_under, split_trailing_line
from ..matching import COLLEGE_LEAGUES, match_side_to_team
from ..models import AWAY, HOME, MONEYLINE, OVER, PROP, SPREAD, TOTAL, UNDER, RawEvent
from ..odds import parse_line
from .base import (Book, BookResult, is_started, looks_like_esports, make_offer, parse_time, prices,
                   split_matchup, walk)

BOOK = "fanduel"
_TAB_RE = re.compile(r"player|passing|rushing|receiving|pitcher|batter|points|rebounds|assists|threes|combos|"
                     r"defense|props", re.I)
_TAB_SKIP = re.compile(r"quarter|half|inning|td scorer|touchdown|milestone|special|same game|sgp|popular|all|team|"
                       r"game props|1st|first", re.I)
# Competitions on a league page that aren't the real league (FanDuel's NBA page carries NBA 2K esports).
_COMP_SKIP = re.compile(r"\be(basketball|football|soccer|hockey|baseball)\b|e-?sports?|virtual|simulat|h2h gg|"
                        r"futures|awards|specials", re.I)


def _slug(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


class FanDuel(Book):
    key = BOOK
    display = "FanDuel"

    def _base(self) -> str:
        return self.bcfg["base"].format(state=self.state)

    def _params(self, **kw) -> dict:
        p = {"_ak": self.bcfg["ak"], "timezone": "America/New_York"}
        p.update(kw)
        return p

    def fetch(self, league, props, max_prop_events, include_live=False) -> BookResult:
        res = BookResult(BOOK)
        page = self.bcfg["pages"].get(league)
        payload = self.get(f"{self._base()}/content-managed-page",
                           params=self._params(page="CUSTOM", customPageId=page, pbHorizontal="false"))
        res.requests += 1
        res.fetched_at = datetime.now(timezone.utc)
        events, offers = parse_attachments(payload, league, res.fetched_at, include_live)
        res.events.extend(events.values())
        res.offers.extend(offers)
        if not events:
            res.notes.append("no upcoming games listed")
            return res

        if props and league not in COLLEGE_LEAGUES:
            tabs = list(self.bcfg.get("prop_tabs", {}).get(league, []))
            upcoming = sorted(events.values(), key=lambda e: e.start or res.fetched_at)[:max_prop_events]
            discovered = False
            for ev in upcoming:
                if not discovered:
                    discovered = True
                    try:
                        first = self.get(f"{self._base()}/event-page", params=self._params(eventId=ev.book_event_id))
                        res.requests += 1
                        for t in _discover_tabs(first):
                            if t not in tabs:
                                tabs.append(t)
                        _, off = parse_attachments(first, league, datetime.now(timezone.utc), include_live, known=events)
                        res.offers.extend(o for o in off if o.kind == PROP)
                    except FetchError as e:
                        res.errors.append(str(e))
                for tab in tabs:
                    try:
                        p = self.get(f"{self._base()}/event-page",
                                     params=self._params(eventId=ev.book_event_id, tab=tab))
                        res.requests += 1
                    except FetchError as e:
                        res.errors.append(f"{tab}: {e}")
                        continue
                    _, off = parse_attachments(p, league, datetime.now(timezone.utc), include_live, known=events)
                    res.offers.extend(o for o in off if o.kind == PROP)
        return res


def _discover_tabs(payload) -> list[str]:
    out = []
    for d in walk(payload.get("layout") or {}):
        title = d.get("title")
        if isinstance(title, str) and _TAB_RE.search(title) and not _TAB_SKIP.search(title):
            slug = d.get("tabId") if isinstance(d.get("tabId"), str) and not str(d.get("tabId")).isdigit() else _slug(title)
            if slug not in out:
                out.append(slug)
    return out[:10]


def _price(r: dict):
    wro = r.get("winRunnerOdds") or {}
    amer = (wro.get("americanDisplayOdds") or {})
    a = amer.get("americanOddsInt", amer.get("americanOdds"))
    dec = (((wro.get("trueOdds") or {}).get("decimalOdds") or {}).get("decimalOdds"))
    return prices(a, dec)


def parse_attachments(payload: dict, league: str, fetched_at, include_live: bool, known: dict | None = None):
    att = payload.get("attachments") or {}
    events: dict[str, RawEvent] = dict(known or {})
    comp_names = {str(c.get("competitionId") or k): str(c.get("name") or "")
                  for k, c in (att.get("competitions") or {}).items() if isinstance(c, dict)}
    for eid, e in (att.get("events") or {}).items():
        eid = str(e.get("eventId") or eid)
        if eid in events:
            continue
        if _COMP_SKIP.search(comp_names.get(str(e.get("competitionId")), "")) or looks_like_esports(str(e.get("name") or ""), league):
            continue
        start = parse_time(e.get("openDate"))
        if not include_live and (e.get("inPlay") or is_started(start)):
            continue
        sm = split_matchup(str(e.get("name") or ""))
        if not sm:
            continue  # futures / outrights
        away, home = sm
        events[eid] = RawEvent(BOOK, eid, home, away, start)

    offers = []
    for mid, m in (att.get("markets") or {}).items():
        if str(m.get("marketStatus") or "OPEN").upper() != "OPEN" or m.get("inplay"):
            continue
        ev = events.get(str(m.get("eventId")))
        if not ev:
            continue
        mname = str(m.get("marketName") or "")
        mtype = str(m.get("marketType") or "")
        runners = [r for r in m.get("runners") or [] if str(r.get("runnerStatus") or "ACTIVE").upper() == "ACTIVE"]
        kind = classify_game_market(mname, mtype)
        if kind:
            if len(runners) != 2:
                continue
            for r in runners:
                pr = _price(r)
                if not pr:
                    continue
                rname = str(r.get("runnerName") or "")
                rtype = str((r.get("result") or {}).get("type") or "").lower()
                hc = parse_line(r.get("handicap"))
                if kind == TOTAL:
                    ou, ln = parse_over_under(rname)
                    side = rtype if rtype in (OVER, UNDER) else ou
                    line = hc if hc else ln
                    if side in (OVER, UNDER) and line:
                        offers.append(make_offer(BOOK, league, ev, TOTAL, side, pr, line=abs(line),
                                                 label=f"{mname}: {rname} {abs(line):g}", fetched_at=fetched_at))
                    continue
                name, ln = split_trailing_line(rname)
                side = rtype if rtype in (HOME, AWAY) else match_side_to_team(name, ev, league)
                if side not in (HOME, AWAY):
                    continue
                if kind == MONEYLINE:
                    offers.append(make_offer(BOOK, league, ev, MONEYLINE, side, pr, label=f"{mname}: {rname}",
                                             fetched_at=fetched_at))
                else:
                    line = hc if hc is not None and (hc != 0 or ln is None) else ln
                    if line is None:
                        continue
                    offers.append(make_offer(BOOK, league, ev, SPREAD, side, pr, line=line,
                                             label=f"{mname}: {name} {line:+g}", fetched_at=fetched_at))
            continue

        # ---- props: "Jayson Tatum - Points" with Over/Under runners
        if len(runners) != 2:
            continue
        player, stat_text = None, mname
        if " - " in mname:
            player, stat_text = [x.strip() for x in mname.split(" - ", 1)]
        stat = normalize_stat(stat_text)
        if not stat:
            continue
        parsed = []
        for r in runners:
            rname = str(r.get("runnerName") or "")
            ou, ln = parse_over_under(rname)
            line = parse_line(r.get("handicap")) or ln
            p = player
            if not p:
                p = re.sub(r"\b(over|under)\b.*$", "", rname, flags=re.I).strip(" -")
            pr = _price(r)
            if ou and line and p and pr:
                parsed.append((ou, line, p, pr, rname))
        if sorted(x[0] for x in parsed) != [OVER, UNDER] or parsed[0][1] != parsed[1][1]:
            continue
        for ou, line, p, pr, rname in parsed:
            offers.append(make_offer(BOOK, league, ev, PROP, ou, pr, line=line, player=p, stat=stat,
                                     label=f"{mname}: {ou.title()} {line:g}", fetched_at=fetched_at))
    return events, offers
