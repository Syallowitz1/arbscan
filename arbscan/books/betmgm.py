"""BetMGM adapter.

BetMGM's website (sports.<state>.betmgm.com) reads from its "cds-api". Requests
need a public access id that the site embeds in its pages; we read it from the
site automatically, or you can paste it into arbscan.json (see README).

League lists come from /cds-api/bettingoffer/fixtures; a single game's full
market list (props included) from /cds-api/bettingoffer/fixture-view. Markets
appear either as "games" -> "results" (older) or "optionMarkets" -> "options"
(newer); both are handled.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import quote

from ..fetching import FetchError
from ..markets import classify_game_market, normalize_stat, parse_over_under, split_trailing_line
from ..matching import COLLEGE_LEAGUES, match_side_to_team
from ..models import AWAY, HOME, MONEYLINE, OVER, PROP, SPREAD, TOTAL, UNDER, RawEvent
from ..odds import parse_line
from .base import Book, BookResult, is_started, make_offer, parse_time, prices, split_matchup, text_of, walk

BOOK = "betmgm"
_DEC_COMMA = re.compile(r"(\d),(\d)")
_ID_PATTERNS = [
    re.compile(r"x-bwin-accessid[\"']?\s*[:=]\s*[\"']?([A-Za-z0-9+/=_-]{20,})", re.I),
    re.compile(r"[\"'](?:public)?accessId[\"']\s*:\s*[\"']([A-Za-z0-9+/=_-]{20,})[\"']", re.I),
]


def _find_access_id(text: str):
    """Find the access id in a clientconfig JSON (any key containing 'accessid') or in raw text."""
    if not text:
        return None
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if data is not None:
        for d in walk(data):
            for k, v in d.items():
                if isinstance(v, str) and "accessid" in k.lower().replace("_", "") and len(v) >= 20:
                    return v
    for rx in _ID_PATTERNS:
        m = rx.search(text)
        if m:
            return m.group(1)
    return None


class BetMGM(Book):
    key = BOOK
    display = "BetMGM"
    _cached_access_id = None

    def _base(self) -> str:
        return self.bcfg["base"].format(state=self.state)

    def _common(self) -> dict:
        return {"x-bwin-accessid": self._access_id(), "lang": "en-us", "country": "US", "userCountry": "US",
                "subdivision": f"US-{self.state.upper()}"}

    def _access_id(self) -> str:
        if self.bcfg.get("access_id"):
            return self.bcfg["access_id"]
        if BetMGM._cached_access_id:
            return BetMGM._cached_access_id
        # The sports page boots by calling /en/api/clientconfig once per "endpoint" it lists
        # (host-app, sports, sf), with a few x-bwin-* headers; the response holds the access id.
        html = ""
        try:
            html = self.get(self._base() + "/en/sports", want="text")
        except FetchError:
            pass
        endpoints = {"host-app": None, "sports": "prod", "sf": "prod"}
        m = re.search(r"_endpoints'\]\s*=\s*Object\.entries\((\{.*?\})\);", html, re.S)
        if m:
            try:
                endpoints = {k: (v or {}).get("header") for k, v in json.loads(m.group(1)).items()
                             if (v or {}).get("enabled", True)}
            except ValueError:
                pass
        browser_url = quote(f"http://www.{self.state}.betmgm.com/en/sports", safe="")
        # Built by hand (not via params) so the already-encoded browserUrl isn't encoded twice.
        config_url = f"{self._base()}/en/api/clientconfig?browserUrl={browser_url}"
        texts = [html]
        for name, header in endpoints.items():
            headers = {"x-bwin-browser-url": browser_url, "x-from-product": "host-app",
                       "Referer": f"{self._base()}/en/sports", "Accept": "*/*",
                       "Sec-Fetch-Mode": "cors", "Sec-Fetch-Site": "same-origin", "Sec-Fetch-Dest": "empty"}
            if header:
                headers[f"x-bwin-{name}-api"] = header
            try:
                texts.append(self.get(config_url, headers=headers, want="text"))
            except FetchError:
                continue
            found = _find_access_id(texts[-1])
            if found:
                BetMGM._cached_access_id = found
                return found
        for t in texts:
            found = _find_access_id(t)
            if found:
                BetMGM._cached_access_id = found
                return found
        raise FetchError("couldn't find BetMGM's access id automatically; paste it into arbscan.json "
                         "as betmgm.access_id (README: 'BetMGM access id')")

    def fetch(self, league, props, max_prop_events, include_live=False) -> BookResult:
        res = BookResult(BOOK)
        sport_id, comp_id = self.bcfg["sports"][league]
        fixtures = []
        for page in range(4):
            params = self._common()
            params.update({"fixtureTypes": "Standard", "state": "Latest", "offerMapping": "Filtered",
                           "offerCategories": "Gridable", "fixtureCategories": "Gridable,NonGridable,Other",
                           "sportIds": sport_id, "competitionIds": comp_id, "isPriceBoost": "false",
                           "statisticsModes": "None", "skip": page * 50, "take": 50, "sortBy": "Tags"})
            payload = self.get(f"{self._base()}/cds-api/bettingoffer/fixtures", params=params)
            res.requests += 1
            batch = payload.get("fixtures") or []
            fixtures.extend(batch)
            if len(batch) < 50:
                break
        res.fetched_at = datetime.now(timezone.utc)
        events, offers = parse_fixtures(fixtures, league, res.fetched_at, include_live)
        res.events.extend(events.values())
        res.offers.extend(offers)
        if not events:
            res.notes.append("no upcoming games listed")
            return res

        if props and league not in COLLEGE_LEAGUES:
            upcoming = sorted(events.values(), key=lambda e: e.start or res.fetched_at)[:max_prop_events]
            for ev in upcoming:
                params = self._common()
                params.update({"offerMapping": "All", "scoreboardMode": "None", "fixtureIds": ev.book_event_id,
                               "state": "Latest", "includePrecreatedBetBuilder": "false", "supportVirtual": "false",
                               "useRegionalisedConfiguration": "true", "includeRelatedFixtures": "false",
                               "statisticsModes": "None"})
                try:
                    p = self.get(f"{self._base()}/cds-api/bettingoffer/fixture-view", params=params)
                    res.requests += 1
                except FetchError as e:
                    res.errors.append(str(e))
                    continue
                fx = p.get("fixture") or p
                _, off = parse_fixtures([fx], league, datetime.now(timezone.utc), include_live,
                                        known={ev.book_event_id: ev})
                res.offers.extend(o for o in off if o.kind == PROP)
        return res


def _markets(fx: dict):
    """Yield (market_name, [(sel_name, american, decimal, attr)], market_attr, player_hint) for both formats."""
    for g in fx.get("games") or []:
        if str(g.get("visibility", "Visible")) != "Visible":
            continue
        sels = []
        for r in g.get("results") or []:
            if str(r.get("visibility", "Visible")) != "Visible":
                continue
            sels.append((text_of(r.get("name")), r.get("americanOdds"), r.get("odds"), r.get("attr")))
        yield text_of(g.get("name")), sels, g.get("attr"), text_of(g.get("player1"))
    for m in fx.get("optionMarkets") or []:
        if str(m.get("status", "Visible")) not in ("Visible", "Open"):
            continue
        sels = []
        for o in m.get("options") or []:
            if str(o.get("status", "Visible")) not in ("Visible", "Open"):
                continue
            price = o.get("price") or {}
            sels.append((text_of(o.get("name")), price.get("americanOdds", o.get("americanOdds")),
                         price.get("odds", o.get("odds")), o.get("attr")))
        yield text_of(m.get("name")), sels, m.get("attr"), text_of(m.get("player1"))


_PROP_PATTERNS = [
    re.compile(r"^how many (?P<s>.+?) will (?P<p>.+?)(?:\s*\([A-Za-z]{2,4}\))? (?:record|score|have|throw|make|get|"
               r"hit|allow|register|collect|complete|attempt|gain|rush|catch|pitch|rack up)\b", re.I),
    re.compile(r"^(?P<p>[^:]+?)(?:\s*\([A-Za-z]{2,4}\))?\s*:\s*(?P<s>.+)$"),
    re.compile(r"^(?P<p>.+?) - (?P<s>.+)$"),
]


def _split_prop_name(mname: str, hint: str):
    for rx in _PROP_PATTERNS:
        m = rx.match(mname.strip())
        if m:
            return (hint or m.group("p")).strip(), m.group("s").strip()
    if hint:
        return hint, mname.replace(hint, "")
    return None, None


def parse_fixtures(fixtures: list, league: str, fetched_at, include_live: bool, known: dict | None = None):
    events: dict[str, RawEvent] = dict(known or {})
    offers = []
    for fx in fixtures:
        fid = str(fx.get("id") or "")
        if not fid:
            continue
        if fid not in events:
            start = parse_time(fx.get("startDate") or fx.get("cutOffDate"))
            live = str(fx.get("stage") or "").lower() == "live" or fx.get("isLive")
            if not include_live and (live or is_started(start)):
                continue
            home = away = None
            for p in fx.get("participants") or []:
                ptype = str((p.get("properties") or {}).get("type") or p.get("type") or "").lower()
                if ptype in ("hometeam", "home"):
                    home = text_of(p.get("name"))
                elif ptype in ("awayteam", "away"):
                    away = text_of(p.get("name"))
            if not (home and away):
                sm = split_matchup(text_of(fx.get("name")))
                if not sm:
                    continue
                away, home = sm
            events[fid] = RawEvent(BOOK, fid, home, away, start)
        ev = events[fid]

        for mname, sels, mattr, hint in _markets(fx):
            kind = classify_game_market(mname)
            if kind:
                if len(sels) != 2:
                    continue
                for sname, amer, dec, attr in sels:
                    pr = prices(amer, dec)
                    if not pr:
                        continue
                    sname_c = _DEC_COMMA.sub(r"\1.\2", sname)
                    if kind == TOTAL:
                        ou, ln = parse_over_under(sname_c)
                        line = ln if ln is not None else parse_line(_DEC_COMMA.sub(r"\1.\2", str(attr or mattr or "")))
                        if ou and line:
                            offers.append(make_offer(BOOK, league, ev, TOTAL, ou, pr, line=abs(line),
                                                     label=f"{mname}: {sname_c}", fetched_at=fetched_at))
                        continue
                    name, ln = split_trailing_line(sname_c)
                    side = match_side_to_team(name, ev, league)
                    if side not in (HOME, AWAY):
                        continue
                    if kind == MONEYLINE:
                        offers.append(make_offer(BOOK, league, ev, MONEYLINE, side, pr, label=f"{mname}: {sname}",
                                                 fetched_at=fetched_at))
                    else:
                        line = ln if ln is not None else parse_line(_DEC_COMMA.sub(r"\1.\2", str(attr or "")))
                        if line is None:
                            continue
                        offers.append(make_offer(BOOK, league, ev, SPREAD, side, pr, line=line,
                                                 label=f"{mname}: {name} {line:+g}", fetched_at=fetched_at))
                continue

            # ---- props
            if len(sels) != 2:
                continue
            player, stat_text = _split_prop_name(mname, hint)
            stat = normalize_stat(stat_text or "")
            if not (player and stat):
                continue
            parsed = []
            for sname, amer, dec, attr in sels:
                sname_c = _DEC_COMMA.sub(r"\1.\2", sname)
                ou, ln = parse_over_under(sname_c)
                line = ln if ln is not None else parse_line(_DEC_COMMA.sub(r"\1.\2", str(attr or mattr or "")))
                pr = prices(amer, dec)
                if ou and line and pr:
                    parsed.append((ou, line, pr))
            if sorted(x[0] for x in parsed) != [OVER, UNDER] or parsed[0][1] != parsed[1][1]:
                continue
            for ou, line, pr in parsed:
                offers.append(make_offer(BOOK, league, ev, PROP, ou, pr, line=line, player=player, stat=stat,
                                         label=f"{mname}: {ou.title()} {line:g}", fetched_at=fetched_at))
    return events, offers
