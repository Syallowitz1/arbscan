"""DraftKings adapter.

DraftKings' website loads odds from sportsbook-nash.draftkings.com. A league
request returns three flat lists (events, markets, selections) linked by id;
props come from the same endpoint scoped to a category/subcategory, one request
per stat for the whole slate.
"""
from __future__ import annotations

import re
from collections import defaultdict
from datetime import datetime, timezone

from ..fetching import FetchError
from ..markets import classify_game_market, normalize_stat, parse_over_under, split_trailing_line
from ..matching import match_side_to_team
from ..models import AWAY, HOME, MONEYLINE, OVER, PROP, SPREAD, TOTAL, UNDER, RawEvent
from ..odds import parse_line
from .base import Book, BookResult, is_started, make_offer, parse_time, prices, split_matchup, walk

BOOK = "draftkings"

_PROP_CATEGORY_RE = re.compile(r"player|passing|rushing|receiving|pitcher|batter|points|rebounds|assists|threes|"
                               r"defense|blocks|steals|strikeouts|hits|props", re.I)
_PROP_CATEGORY_SKIP = re.compile(r"quarter|half|inning|period|td scorer|touchdown scorer|milestone|special|"
                                 r"futures|awards|game lines|parlay|sgp|first|combined|either|both|h2h|"
                                 r"leaders|team|game props|quick hits|next team", re.I)


class DraftKings(Book):
    key = BOOK
    display = "DraftKings"

    def _base(self) -> str:
        return self.bcfg["base"].format(site=self.bcfg["site"])

    def fetch(self, league, props, max_prop_events, include_live=False) -> BookResult:
        res = BookResult(BOOK)
        lid = self.bcfg["league_ids"].get(league)
        if not lid:
            res.errors.append(f"no DraftKings league id configured for {league}")
            return res
        payload = self.get(f"{self._base()}/leagues/{lid}")
        res.requests += 1
        res.fetched_at = datetime.now(timezone.utc)
        events, offers = parse_payload(payload, league, res.fetched_at, include_live)
        res.events.extend(events.values())
        res.offers.extend(offers)
        if not events:
            res.notes.append("no upcoming games listed")
            return res

        if props:
            subcats = self._prop_subcategories(league, lid, payload)
            if not subcats:
                res.errors.append("couldn't find DraftKings player-prop categories (see README: prop_subcategories)")
            for cat, sub in subcats:
                url = f"{self._base()}/leagues/{lid}/categories/{cat}" + (f"/subcategories/{sub}" if sub else "")
                try:
                    p = self.get(url)
                    res.requests += 1
                except FetchError as e:
                    res.errors.append(str(e))
                    continue
                ev2, off2 = parse_payload(p, league, datetime.now(timezone.utc), include_live, known=events)
                res.offers.extend(o for o in off2 if o.kind == PROP)
        return res

    def _prop_subcategories(self, league, lid, league_payload) -> list[tuple]:
        """Pick the per-player over/under pages.

        DraftKings lists categories ("Player Points", "Player Combos", ...) and subcategories
        with a categoryId. The plain over/unders are the subcategories named "... O/U"
        ("Points O/U", "Pts + Reb O/U"); the others are milestones, races, multi-player
        or quarter markets that can't be arbed against a plain over/under.
        """
        manual = (self.bcfg.get("prop_subcategories") or {}).get(league)
        if manual:
            return [tuple(x) if isinstance(x, (list, tuple)) else (x, None) for x in manual]
        sources = [league_payload]
        if not league_payload.get("subcategories"):
            try:
                sources.append(self.get(self.bcfg["nav"].format(site=self.bcfg["site"], league_id=lid)))
            except FetchError:
                pass
        cats, subs = {}, []
        for src in sources:
            for d in walk(src):
                if "id" in d and "name" in d and isinstance(d.get("subcategories"), list):
                    cats[str(d["id"])] = str(d["name"])
                    for sub in d["subcategories"]:
                        if isinstance(sub, dict) and "id" in sub:
                            subs.append((str(d["id"]), str(sub["id"]), str(sub.get("name", ""))))
            for c in src.get("categories") or []:
                if isinstance(c, dict) and "id" in c:
                    cats[str(c["id"])] = str(c.get("name", ""))
            for sub in src.get("subcategories") or []:
                if isinstance(sub, dict) and "categoryId" in sub:
                    subs.append((str(sub["categoryId"]), str(sub["id"]), str(sub.get("name", ""))))

        def good_cat(cid):
            n = cats.get(cid, "")
            return bool(_PROP_CATEGORY_RE.search(n)) and not _PROP_CATEGORY_SKIP.search(n)

        seen, ou, other = set(), [], []
        for cid, sid, name in subs:
            if (cid, sid) in seen or not good_cat(cid):
                continue
            seen.add((cid, sid))
            if not normalize_stat(name.replace("O/U", "")) and not normalize_stat(f"{cats.get(cid, '')} {name}"):
                continue
            (ou if re.search(r"\bO/U\b", name, re.I) else other).append((cid, sid))
        # When the league has "O/U" pages, those are exactly the ones we want.
        return (ou or other)[:30]


def _side_from_outcome(sel: dict):
    ot = str(sel.get("outcomeType") or "").lower()
    if ot in ("home", "away", "over", "under"):
        return ot
    return None


def _player_name(sel: dict, market: dict):
    for p in sel.get("participants") or []:
        if str(p.get("type", "")).lower() == "player" and p.get("name"):
            return p["name"]
    mname = str(market.get("name") or "")
    mtype = str((market.get("marketType") or {}).get("name") or "")
    if mtype and mname.lower().endswith(mtype.lower()) and len(mname) > len(mtype):
        return mname[: -len(mtype)].strip(" -:")
    # "Jayson Tatum Points O/U" -> strip from the first stat-ish word
    m = re.match(r"^(.+?)\s+(points|rebounds|assists|threes|pts|passing|rushing|receiving|receptions|"
                 r"strikeouts|hits|total bases|home runs|rbis|runs|outs|steals|blocks|turnovers|"
                 r"3-pointers|longest|interceptions|completions|pass|rush|rec)\b", mname, re.I)
    return m.group(1).strip(" -:") if m else None


def parse_payload(payload: dict, league: str, fetched_at, include_live: bool, known: dict | None = None):
    events: dict[str, RawEvent] = dict(known or {})
    for e in payload.get("events") or []:
        eid = str(e.get("id") or e.get("eventId") or "")
        if not eid or eid in events:
            continue
        start = parse_time(e.get("startEventDate") or e.get("startDate"))
        status = str(e.get("status") or "").upper()
        if not include_live and (is_started(start) or status in ("STARTED", "IN_PROGRESS", "LIVE")):
            continue
        home = away = None
        for p in e.get("participants") or []:
            role = str(p.get("venueRole") or "").lower()
            if role == "home":
                home = p.get("name")
            elif role == "away":
                away = p.get("name")
        if not (home and away):
            sm = split_matchup(e.get("name", ""))
            if sm:
                away, home = sm
        if home and away:
            events[eid] = RawEvent(BOOK, eid, home, away, start)

    markets = {str(m.get("id")): m for m in payload.get("markets") or []}
    by_market = defaultdict(list)
    for s in payload.get("selections") or []:
        if s.get("isSuspended") or s.get("isDisabled"):
            continue
        by_market[str(s.get("marketId"))].append(s)

    offers = []
    for mid, sels in by_market.items():
        m = markets.get(mid)
        if not m or m.get("isSuspended"):
            continue
        ev = events.get(str(m.get("eventId")))
        if not ev:
            continue
        mname = str(m.get("name") or "")
        mtype = str((m.get("marketType") or {}).get("name") or "")
        kind = classify_game_market(mname) or classify_game_market(mtype)
        if kind:
            if len(sels) != 2:
                continue
            for s in sels:
                pr = prices((s.get("displayOdds") or {}).get("american"), s.get("trueOdds"))
                if not pr:
                    continue
                label = str(s.get("label") or "")
                side = _side_from_outcome(s)
                if kind == TOTAL:
                    ou, ln = parse_over_under(label)
                    side = side if side in (OVER, UNDER) else ou
                    line = parse_line(s.get("points")) if s.get("points") is not None else ln
                    if side not in (OVER, UNDER) or line is None:
                        continue
                    offers.append(make_offer(BOOK, league, ev, TOTAL, side, pr, line=abs(line), label=f"{mname}: {label} {line:g}", fetched_at=fetched_at))
                else:
                    name, ln = split_trailing_line(label)
                    if side not in (HOME, AWAY):
                        side = match_side_to_team(name, ev, league)
                    if side not in (HOME, AWAY):
                        continue
                    if kind == MONEYLINE:
                        offers.append(make_offer(BOOK, league, ev, MONEYLINE, side, pr, label=f"{mname}: {label}", fetched_at=fetched_at))
                    else:
                        line = parse_line(s.get("points")) if s.get("points") is not None else ln
                        if line is None:
                            continue
                        offers.append(make_offer(BOOK, league, ev, SPREAD, side, pr, line=line, label=f"{mname}: {label} {line:+g}", fetched_at=fetched_at))
            continue

        # ---- player props: Over/Under selections
        groups = defaultdict(list)
        for s in sels:
            side = _side_from_outcome(s)
            ou, ln = parse_over_under(str(s.get("label") or ""))
            side = side if side in (OVER, UNDER) else ou
            if side not in (OVER, UNDER):
                continue
            line = parse_line(s.get("points")) if s.get("points") is not None else ln
            player = _player_name(s, m)
            if line is None or not player:
                continue
            groups[(player, line)].append((side, s))
        if not groups:
            continue
        stat = normalize_stat(mtype) or normalize_stat(mname)
        if not stat:
            continue
        for (player, line), items in groups.items():
            if sorted(x[0] for x in items) != [OVER, UNDER]:
                continue
            for side, s in items:
                pr = prices((s.get("displayOdds") or {}).get("american"), s.get("trueOdds"))
                if pr:
                    offers.append(make_offer(BOOK, league, ev, PROP, side, pr, line=line, player=player, stat=stat,
                                             label=f"{mname}: {side.title()} {line:g}", fetched_at=fetched_at))
    return events, offers
