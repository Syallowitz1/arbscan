"""Synthetic responses shaped like each book's API, with three arbs planted:

1. Celtics @ Knicks total 224.5: FanDuel Over +110 vs DraftKings Under -102  (~1.9%)
2. Lakers @ Nuggets spread: BetMGM Lakers +4.5 +105 vs theScore Nuggets -4.5 +100 (~1.2%)
3. Jayson Tatum points 26.5: DraftKings Over +115 vs FanDuel Under -105 (~2.3%)

Everything else is priced normally (no arb), plus traps that must be ignored:
a DraftKings 1st-half spread with silly odds, and a started game.
"""
from datetime import datetime, timedelta, timezone

NOW = datetime.now(timezone.utc)
T1 = (NOW + timedelta(hours=8)).replace(microsecond=0)
T2 = (NOW + timedelta(hours=10, minutes=30)).replace(microsecond=0)
PAST = (NOW - timedelta(hours=1)).replace(microsecond=0)


def iso(dt, z=True):
    s = dt.strftime("%Y-%m-%dT%H:%M:%S")
    return s + ".0000000Z" if z else s + "+00:00"


# ------------------------------------------------------------------ DraftKings
def dk_league():
    def sel(sid, mid, label, amer, outcome, points=None, participants=None):
        d = {"id": sid, "marketId": mid, "label": label, "displayOdds": {"american": amer},
             "outcomeType": outcome, "participants": participants or []}
        if points is not None:
            d["points"] = points
        return d
    return {
        "events": [
            {"id": "e1", "name": "BOS Celtics @ NY Knicks", "startEventDate": iso(T1), "status": "NOT_STARTED",
             "participants": [{"name": "BOS Celtics", "venueRole": "Away"}, {"name": "NY Knicks", "venueRole": "Home"}]},
            {"id": "e2", "name": "LA Lakers @ DEN Nuggets", "startEventDate": iso(T2), "status": "NOT_STARTED",
             "participants": [{"name": "LA Lakers", "venueRole": "Away"}, {"name": "DEN Nuggets", "venueRole": "Home"}]},
            {"id": "e3", "name": "MIA Heat @ ORL Magic", "startEventDate": iso(PAST), "status": "STARTED",
             "participants": [{"name": "MIA Heat", "venueRole": "Away"}, {"name": "ORL Magic", "venueRole": "Home"}]},
        ],
        "markets": [
            {"id": "m1", "eventId": "e1", "name": "Moneyline", "marketType": {"name": "Moneyline"}},
            {"id": "m2", "eventId": "e1", "name": "Spread", "marketType": {"name": "Spread"}},
            {"id": "m3", "eventId": "e1", "name": "Total", "marketType": {"name": "Total"}},
            {"id": "m4", "eventId": "e1", "name": "1st Half Spread", "marketType": {"name": "1st Half Spread"}},
            {"id": "m5", "eventId": "e2", "name": "Spread", "marketType": {"name": "Spread"}},
            {"id": "m6", "eventId": "e3", "name": "Moneyline", "marketType": {"name": "Moneyline"}},
        ],
        "selections": [
            sel("s1", "m1", "BOS Celtics", "−150", "Away"), sel("s2", "m1", "NY Knicks", "+130", "Home"),
            sel("s3", "m2", "BOS Celtics", "−110", "Away", -3.5), sel("s4", "m2", "NY Knicks", "−110", "Home", 3.5),
            sel("s5", "m3", "Over", "−118", "Over", 224.5), sel("s6", "m3", "Under", "−102", "Under", 224.5),
            sel("s7", "m4", "BOS Celtics", "+400", "Away", -1.5), sel("s8", "m4", "NY Knicks", "+400", "Home", 1.5),
            sel("s9", "m5", "LA Lakers", "−112", "Away", 4.5), sel("s10", "m5", "DEN Nuggets", "−108", "Home", -4.5),
            sel("s11", "m6", "MIA Heat", "+500", "Away"), sel("s12", "m6", "ORL Magic", "+500", "Home"),
        ],
    }


def dk_nav():
    return {"league": {"id": 42648, "categories": [
        {"id": 1215, "name": "Player Points", "subcategories": [{"id": 12488, "name": "Points O/U"},
                                                                 {"id": 16477, "name": "Points Milestones"}]},
        {"id": 487, "name": "Game Lines", "subcategories": [{"id": 4511, "name": "Game"}]},
    ]}}


def dk_points():
    tatum = [{"name": "Jayson Tatum", "type": "Player"}]
    brunson = [{"name": "Jalen Brunson", "type": "Player"}]
    return {
        "events": [{"id": "e1", "name": "BOS Celtics @ NY Knicks", "startEventDate": iso(T1),
                    "participants": [{"name": "BOS Celtics", "venueRole": "Away"}, {"name": "NY Knicks", "venueRole": "Home"}]}],
        "markets": [
            {"id": "p1", "eventId": "e1", "name": "Jayson Tatum Points O/U", "marketType": {"name": "Points O/U"}},
            {"id": "p2", "eventId": "e1", "name": "Jalen Brunson Points O/U", "marketType": {"name": "Points O/U"}},
        ],
        "selections": [
            {"id": "x1", "marketId": "p1", "label": "Over", "outcomeType": "Over", "points": 26.5, "displayOdds": {"american": "+115"}, "participants": tatum},
            {"id": "x2", "marketId": "p1", "label": "Under", "outcomeType": "Under", "points": 26.5, "displayOdds": {"american": "−145"}, "participants": tatum},
            {"id": "x3", "marketId": "p2", "label": "Over", "outcomeType": "Over", "points": 27.5, "displayOdds": {"american": "−115"}, "participants": brunson},
            {"id": "x4", "marketId": "p2", "label": "Under", "outcomeType": "Under", "points": 27.5, "displayOdds": {"american": "−105"}, "participants": brunson},
        ],
    }


# ------------------------------------------------------------------ FanDuel
def _fd_runner(name, amer, rtype=None, handicap=0):
    r = {"selectionId": hash(name) % 10**6, "runnerName": name, "handicap": handicap, "runnerStatus": "ACTIVE",
         "winRunnerOdds": {"americanDisplayOdds": {"americanOdds": amer, "americanOddsInt": amer}}}
    if rtype:
        r["result"] = {"type": rtype}
    return r


def fd_league():
    return {"attachments": {
        "events": {
            "101": {"eventId": 101, "name": "Boston Celtics @ New York Knicks", "openDate": iso(T1, z=False)[:-6] + ".000Z"},
            "102": {"eventId": 102, "name": "Los Angeles Lakers @ Denver Nuggets", "openDate": iso(T2, z=False)[:-6] + ".000Z"},
            "103": {"eventId": 103, "name": "NBA Championship 2027", "openDate": iso(T2, z=False)[:-6] + ".000Z"},
        },
        "markets": {
            "1.1": {"marketId": "1.1", "eventId": 101, "marketName": "Moneyline", "marketType": "MONEY_LINE", "marketStatus": "OPEN",
                    "runners": [_fd_runner("Boston Celtics", -155, "AWAY"), _fd_runner("New York Knicks", 135, "HOME")]},
            "1.2": {"marketId": "1.2", "eventId": 101, "marketName": "Spread", "marketType": "MATCH_HANDICAP_(2-WAY)", "marketStatus": "OPEN",
                    "runners": [_fd_runner("Boston Celtics", -108, "AWAY", -3.5), _fd_runner("New York Knicks", -112, "HOME", 3.5)]},
            "1.3": {"marketId": "1.3", "eventId": 101, "marketName": "Total Points", "marketType": "TOTAL_POINTS_(OVER/UNDER)", "marketStatus": "OPEN",
                    "runners": [_fd_runner("Over", 110, "OVER", 224.5), _fd_runner("Under", -134, "UNDER", 224.5)]},
            "1.4": {"marketId": "1.4", "eventId": 102, "marketName": "Spread", "marketType": "MATCH_HANDICAP_(2-WAY)", "marketStatus": "OPEN",
                    "runners": [_fd_runner("Los Angeles Lakers", -110, "AWAY", 4.5), _fd_runner("Denver Nuggets", -110, "HOME", -4.5)]},
        }}}


def fd_event_page(tab=None):
    if tab not in (None, "player-points"):
        return {"attachments": {"events": {}, "markets": {}}}
    return {"layout": {"tabs": {"1": {"title": "Popular"}, "2": {"title": "Player Points"}}},
            "attachments": {
                "events": {"101": {"eventId": 101, "name": "Boston Celtics @ New York Knicks", "openDate": iso(T1, z=False)[:-6] + ".000Z"}},
                "markets": {
                    "9.1": {"marketId": "9.1", "eventId": 101, "marketName": "Jayson Tatum - Points", "marketType": "PLAYER_A_TOTAL_POINTS",
                            "marketStatus": "OPEN", "runners": [_fd_runner("Jayson Tatum Over", -150, None, 26.5),
                                                                _fd_runner("Jayson Tatum Under", -105, None, 26.5)]},
                    "9.2": {"marketId": "9.2", "eventId": 101, "marketName": "Jayson Tatum - To Score 25+ Points", "marketType": "TO_SCORE_25+",
                            "marketStatus": "OPEN", "runners": [_fd_runner("Yes", 300), _fd_runner("No", 300)]},
                }}} if tab is None or tab == "player-points" else {}


# ------------------------------------------------------------------ BetMGM
def mgm_fixtures():
    def res(name, amer, attr=None):
        d = {"id": hash(name) % 10**6, "name": {"value": name}, "americanOdds": amer, "visibility": "Visible"}
        if attr is not None:
            d["attr"] = attr
        return d
    return {"fixtures": [
        {"id": "2:111", "name": {"value": "Boston Celtics at New York Knicks"}, "startDate": iso(T1, z=False)[:-6] + "Z",
         "participants": [{"name": {"value": "Boston Celtics"}, "properties": {"type": "AwayTeam"}},
                          {"name": {"value": "New York Knicks"}, "properties": {"type": "HomeTeam"}}],
         "games": [
             {"id": 1, "name": {"value": "Money Line"}, "visibility": "Visible", "results": [res("Boston Celtics", -160), res("New York Knicks", 135)]},
             {"id": 2, "name": {"value": "Totals"}, "visibility": "Visible", "results": [res("Over 224,5", -115), res("Under 224,5", -105)]},
         ]},
        {"id": "2:222", "name": {"value": "Los Angeles Lakers at Denver Nuggets"}, "startDate": iso(T2, z=False)[:-6] + "Z",
         "participants": [],
         "optionMarkets": [
             {"id": 7, "name": {"value": "Spread"}, "status": "Visible", "options": [
                 {"name": {"value": "Los Angeles Lakers"}, "attr": "+4.5", "price": {"americanOdds": 105}, "status": "Visible"},
                 {"name": {"value": "Denver Nuggets"}, "attr": "-4.5", "price": {"americanOdds": -125}, "status": "Visible"}]},
         ]},
    ]}


def mgm_fixture_view(fid):
    if fid != "2:111":
        return {"fixture": {"id": fid, "games": []}}
    return {"fixture": {"id": "2:111", "games": [
        {"id": 50, "name": {"value": "How many points will Jayson Tatum (BOS) score?"}, "visibility": "Visible",
         "results": [{"name": {"value": "Over 26.5"}, "americanOdds": -125, "visibility": "Visible"},
                     {"name": {"value": "Under 26.5"}, "americanOdds": -105, "visibility": "Visible"}]},
    ]}}


# ------------------------------------------------------------------ theScore (Apollo-normalized GraphQL)
def score_payload():
    return {"data": {"marketplace": {"__ref": "Marketplace:1"}},
            "cache": {
                "Marketplace:1": {"events": [{"__ref": "Event:a1"}, {"__ref": "Event:a2"}]},
                "Event:a1": {"__typename": "Event", "id": "a1", "startTime": iso(T1, z=False),
                             "participants": [{"__ref": "Participant:p1"}, {"__ref": "Participant:p2"}],
                             "markets": [{"__ref": "Market:k1"}]},
                "Participant:p1": {"name": "Boston Celtics", "isHome": False},
                "Participant:p2": {"name": "New York Knicks", "isHome": True},
                "Market:k1": {"__typename": "Market", "name": "Moneyline", "selections": [{"__ref": "Selection:s1"}, {"__ref": "Selection:s2"}]},
                "Selection:s1": {"name": "Celtics", "odds": {"american": "-150", "decimal": 1.667}},
                "Selection:s2": {"name": "Knicks", "odds": {"american": "+125", "decimal": 2.25}},
                "Event:a2": {"__typename": "Event", "id": "a2", "startTime": iso(T2, z=False),
                             "participants": [{"__ref": "Participant:p3"}, {"__ref": "Participant:p4"}],
                             "markets": [{"__ref": "Market:k2"}]},
                "Participant:p3": {"name": "Los Angeles Lakers", "isHome": False},
                "Participant:p4": {"name": "Denver Nuggets", "isHome": True},
                "Market:k2": {"__typename": "Market", "name": "Spread", "selections": [{"__ref": "Selection:s3"}, {"__ref": "Selection:s4"}]},
                "Selection:s3": {"name": "Lakers", "points": 4.5, "odds": {"american": "-120"}},
                "Selection:s4": {"name": "Nuggets", "points": -4.5, "odds": {"american": "+100"}},
            }}
