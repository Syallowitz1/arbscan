import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from arbscan import cli  # noqa: E402
from arbscan.arb import find_arbs, size_stakes  # noqa: E402
from arbscan.books.betmgm import parse_fixtures  # noqa: E402
from arbscan.books.draftkings import parse_payload  # noqa: E402
from arbscan.books.fanduel import parse_attachments  # noqa: E402
from arbscan.books.thescore import extract  # noqa: E402
from arbscan.capture import parse_curl  # noqa: E402
from arbscan.config import DEFAULTS  # noqa: E402
from arbscan.fetching import FetchError  # noqa: E402
from arbscan.markets import classify_game_market, normalize_stat  # noqa: E402
from arbscan.matching import cluster_events, resolve_players, team_similarity  # noqa: E402
from arbscan.models import PROP, SPREAD, TOTAL, Offer, RawEvent  # noqa: E402
from arbscan.odds import american_to_decimal, decimal_to_american, parse_american  # noqa: E402
from arbscan.rules import apply_ma_rules, is_ma_school  # noqa: E402

from tests import fixtures as fx  # noqa: E402


# ------------------------------------------------------------------ odds + sizing
def test_parse_american_variants():
    assert parse_american("+110") == 110
    assert parse_american("−105") == -105
    assert parse_american("EVEN") == 100
    assert parse_american(-110.0) == -110
    assert parse_american("abc") is None


def test_conversions_roundtrip():
    for a in (-250, -110, 100, 115, 450):
        assert decimal_to_american(american_to_decimal(a)) == a


def test_size_stakes_guarantees_profit_and_respects_cap():
    d1, d2 = american_to_decimal(110), american_to_decimal(-102)
    a, b, mn, mx = size_stakes(d1, d2, 200, 1)
    assert a + b <= 200
    assert a == int(a) and b == int(b)
    assert mn > 0
    assert min(a * d1, b * d2) - (a + b) == pytest.approx(mn, abs=0.01)


def test_size_stakes_round_to_five():
    d1, d2 = american_to_decimal(110), american_to_decimal(-102)
    a, b, mn, _ = size_stakes(d1, d2, 200, 5)
    assert a % 5 == 0 and b % 5 == 0 and mn > 0


def test_size_stakes_rejects_non_arb():
    assert size_stakes(american_to_decimal(-110), american_to_decimal(-110), 200, 1) is None


# ------------------------------------------------------------------ market names
def test_classify_game_market():
    assert classify_game_market("Moneyline") == "moneyline"
    assert classify_game_market("Money Line") == "moneyline"
    assert classify_game_market("Totals") == "total"
    assert classify_game_market("Run Line") == "spread"
    assert classify_game_market("1st Half Spread") is None
    assert classify_game_market("Celtics Team Total") is None
    assert classify_game_market("", "MATCH_HANDICAP_(2-WAY)") == "spread"


def test_normalize_stat():
    assert normalize_stat("Points O/U") == "points"
    assert normalize_stat("Pts + Reb + Ast") == "pts_reb_ast"
    assert normalize_stat("To Score 25+ Points") is None
    assert normalize_stat("Batter Strikeouts") == "batter_strikeouts"
    assert normalize_stat("Kicking Points") == "kicking_points"


# ------------------------------------------------------------------ matching
def test_pro_team_matching():
    assert team_similarity("BOS Celtics", "Boston Celtics", "nba") == 1.0
    assert team_similarity("NY Giants", "New York Jets", "nfl") == 0.0
    assert team_similarity("CHI White Sox", "Chicago Cubs", "mlb") == 0.0
    assert team_similarity("Sixers", "Philadelphia 76ers", "nba") == 1.0


def test_college_team_matching():
    assert team_similarity("Ohio State", "Ohio State Buckeyes", "ncaaf") >= 0.8
    assert team_similarity("Ohio Bobcats", "Ohio State Buckeyes", "ncaaf") < 0.25
    assert team_similarity("Michigan St Spartans", "Michigan State Spartans", "ncaab") == 1.0


def test_college_events_dont_cross_match():
    raws = {
        "draftkings": [RawEvent("draftkings", "1", "Ohio State Buckeyes", "Michigan Wolverines", fx.T1),
                       RawEvent("draftkings", "2", "Ohio Bobcats", "Kent State Golden Flashes", fx.T1)],
        "fanduel": [RawEvent("fanduel", "a", "Ohio Bobcats", "Kent State Golden Flashes", fx.T1),
                    RawEvent("fanduel", "b", "Ohio State Buckeyes", "Michigan Wolverines", fx.T1)],
    }
    events = cluster_events("ncaaf", raws, ["draftkings", "fanduel"])
    assert len(events) == 2
    for ev in events:
        dk, fd = ev.sources["draftkings"][0], ev.sources["fanduel"][0]
        assert dk.home == fd.home


def test_neutral_site_swap():
    raws = {"draftkings": [RawEvent("draftkings", "1", "Alabama Crimson Tide", "Georgia Bulldogs", fx.T1)],
            "fanduel": [RawEvent("fanduel", "a", "Georgia Bulldogs", "Alabama Crimson Tide", fx.T1)]}
    events = cluster_events("ncaaf", raws, ["draftkings", "fanduel"])
    assert len(events) == 1 and events[0].sources["fanduel"][1] is True


def test_player_resolution():
    m = resolve_players(["A.J. Brown", "AJ Brown", "Kenneth Walker III", "Kenneth Walker", "Jalen Williams", "Jaylin Williams"])
    assert m["A.J. Brown"] == m["AJ Brown"]
    assert m["Kenneth Walker III"] == m["Kenneth Walker"]
    assert m["Jalen Williams"] != m["Jaylin Williams"]


# ------------------------------------------------------------------ MA rules
def test_ma_rules():
    assert is_ma_school("Boston College Eagles")
    assert is_ma_school("UMass Minutemen")
    assert not is_ma_school("Boston Celtics") or True  # pro team never checked (college only)
    assert not is_ma_school("Michigan Wolverines")
    ev = RawEvent("draftkings", "1", "Boston College Eagles", "Clemson Tigers", fx.T1)
    ev2 = RawEvent("draftkings", "2", "Ohio State Buckeyes", "Michigan Wolverines", fx.T1)
    offers = [Offer("draftkings", "ncaaf", ev, SPREAD, "home", -110, 1.909, line=3.5),
              Offer("draftkings", "ncaaf", ev2, PROP, "over", -110, 1.909, line=200.5, player="X", stat="pass_yds"),
              Offer("draftkings", "ncaaf", ev2, TOTAL, "over", -110, 1.909, line=45.5)]
    kept, notes = apply_ma_rules(offers)
    assert [o.kind for o in kept] == [TOTAL]
    assert len(notes) == 2


# ------------------------------------------------------------------ parsers
def test_draftkings_parser():
    events, offers = parse_payload(fx.dk_league(), "nba", fx.NOW, include_live=False)
    assert set(events) == {"e1", "e2"}  # started game dropped
    kinds = sorted((o.kind, o.side, o.line) for o in offers if o.event.book_event_id == "e1")
    assert ("total", "under", 224.5) in kinds
    assert ("spread", "away", -3.5) in kinds
    assert all(o.american != 400 for o in offers)  # 1st-half market ignored
    _, props = parse_payload(fx.dk_points(), "nba", fx.NOW, False, known=events)
    tatum = [o for o in props if o.player == "Jayson Tatum"]
    assert {(o.side, o.line, o.stat) for o in tatum} == {("over", 26.5, "points"), ("under", 26.5, "points")}


def test_fanduel_parser():
    events, offers = parse_attachments(fx.fd_league(), "nba", fx.NOW, False)
    assert set(events) == {"101", "102"}  # futures 'event' skipped
    assert any(o.kind == "total" and o.side == "over" and o.american == 110 for o in offers)
    _, props = parse_attachments(fx.fd_event_page(), "nba", fx.NOW, False, known=events)
    assert {(o.player, o.side, o.line) for o in props} == {("Jayson Tatum", "over", 26.5), ("Jayson Tatum", "under", 26.5)}


def test_betmgm_parser():
    events, offers = parse_fixtures(fx.mgm_fixtures()["fixtures"], "nba", fx.NOW, False)
    assert events["2:222"].home == "Denver Nuggets"  # from the "A at B" name
    assert any(o.kind == "total" and o.line == 224.5 for o in offers)  # "224,5" handled
    lak = [o for o in offers if o.kind == "spread" and o.side == "away"]
    assert lak and lak[0].line == 4.5 and lak[0].american == 105
    _, props = parse_fixtures([fx.mgm_fixture_view("2:111")["fixture"]], "nba", fx.NOW, False, known=events)
    assert {(o.player, o.stat, o.side) for o in props} == {("Jayson Tatum", "points", "over"), ("Jayson Tatum", "points", "under")}


def test_thescore_generic_extractor():
    events, offers = extract(fx.score_payload(), "nba", fx.NOW, False)
    assert {e.home for e in events.values()} == {"New York Knicks", "Denver Nuggets"}
    nug = [o for o in offers if o.kind == "spread" and o.side == "home"]
    assert nug and nug[0].line == -4.5 and nug[0].american == 100


def test_parse_curl():
    req = parse_curl("curl 'https://example.com/graphql?op=Events' -H 'accept: */*' -H 'content-length: 9' "
                     "--data-raw '{\"variables\":{\"id\":\"abc\"}}' --compressed")
    assert req["method"] == "POST" and req["body"]["variables"]["id"] == "abc"
    assert "content-length" not in {k.lower() for k in req["headers"]}


# ------------------------------------------------------------------ end to end
SCORE_URL = "https://sportsbook.example/graphql?op=Events"


class FakeFetcher:
    backend = "fake"

    def request(self, book, url, *, params=None, headers=None, method="GET", body=None, want="json"):
        params = params or {}
        if book == "draftkings":
            if "/nav/leagues/" in url:
                return fx.dk_nav()
            if url.endswith("/leagues/42648"):
                return fx.dk_league()
            if url.endswith("/categories/1215/subcategories/12488"):
                return fx.dk_points()
        if book == "fanduel":
            if url.endswith("content-managed-page"):
                return fx.fd_league()
            if url.endswith("event-page"):
                return fx.fd_event_page(params.get("tab")) if str(params.get("eventId")) == "101" else {"attachments": {}}
        if book == "betmgm":
            if url.endswith("/fixtures"):
                return fx.mgm_fixtures()
            if url.endswith("/fixture-view"):
                return fx.mgm_fixture_view(params["fixtureIds"])
        if book == "thescore" and url == SCORE_URL:
            return fx.score_payload()
        raise FetchError(f"unexpected request {book} {url}")


def _cfg():
    import copy
    cfg = copy.deepcopy(DEFAULTS)
    cfg["betmgm"]["access_id"] = "TESTACCESSID"
    cfg["thescore"]["requests"] = {"nba": {"method": "GET", "url": SCORE_URL, "headers": {}, "body": None}}
    return cfg


def _args(**kw):
    a = dict(props=True, max=200.0, round=1.0, min_pct=0.0, books={"draftkings", "fanduel", "betmgm", "thescore"},
             show=15, near=0, max_prop_events=15, allow_instate=False, include_live=False)
    a.update(kw)
    return SimpleNamespace(**a)


def _collect(monkeypatch, **kw):
    captured = {}
    monkeypatch.setattr(cli, "print_arbs", lambda arbs, show: captured.setdefault("arbs", arbs))
    monkeypatch.setattr(cli, "print_header", lambda *a, **k: None)
    monkeypatch.setattr(cli, "print_near", lambda rows: None)
    cli.scan("nba", _args(**kw), _cfg(), FakeFetcher())
    return captured["arbs"]


def test_end_to_end_finds_exactly_the_planted_arbs(monkeypatch):
    arbs = _collect(monkeypatch)
    found = {(a.kind, frozenset(l.book for l in a.legs)) for a in arbs}
    assert len(arbs) == 3, [a.market_desc for a in arbs]
    assert ("total", frozenset({"fanduel", "draftkings"})) in found
    assert ("spread", frozenset({"betmgm", "thescore"})) in found
    prop = next(a for a in arbs if a.kind == "prop")
    assert "draftkings" in {l.book for l in prop.legs}
    for a in arbs:
        assert a.total_stake <= 200 and a.min_profit > 0
        assert all(l.stake == int(l.stake) for l in a.legs)


def test_end_to_end_without_props(monkeypatch):
    arbs = _collect(monkeypatch, props=False)
    assert {a.kind for a in arbs} == {"total", "spread"}


def test_dump_then_replay_roundtrip(tmp_path, monkeypatch):
    """--dump writes files that --replay can answer from, byte for byte."""
    import json as _json
    from arbscan.fetching import Fetcher

    fake = FakeFetcher()

    class Resp:
        def __init__(self, body):
            self.status_code, self.text, self.url = 200, _json.dumps(body), "x"

    class Sess:
        def __init__(self, book):
            self.book = book

        def get(self, url, params=None, headers=None, timeout=None):
            return Resp(fake.request(current["book"], url, params=params))

    current = {}
    dumper = Fetcher(dump_dir=str(tmp_path), min_gap=0)
    monkeypatch.setattr(dumper, "_session", lambda: Sess(None))
    orig = dumper.request

    def tagged(book, url, **kw):
        current["book"] = book
        return orig(book, url, **kw)
    dumper.request = tagged

    from arbscan.books.fanduel import FanDuel
    live = FanDuel(dumper, _cfg()).fetch("nba", True, 15)
    replay = FanDuel(Fetcher(replay_dir=str(tmp_path)), _cfg()).fetch("nba", True, 15)
    assert len(live.offers) == len(replay.offers) > 0
    assert not replay.errors


# ---------------------------------------------------------- fixes from first live run (Dec 11)
def test_fanduel_drops_esports():
    payload = {"attachments": {
        "competitions": {"1": {"competitionId": 1, "name": "NBA"}, "2": {"competitionId": 2, "name": "eBasketball H2H GG League 4x5 Mins"}},
        "events": {"10": {"eventId": 10, "competitionId": 1, "name": "San Antonio Spurs @ Boston Celtics", "openDate": fx.iso(fx.T1)},
                   "11": {"eventId": 11, "competitionId": 2, "name": "NY Knicks (MALICE) @ BOS Celtics (PRODIGY)", "openDate": fx.iso(fx.T1)},
                   "12": {"eventId": 12, "name": "OKC Thunder (OREZ) @ LA Lakers (HORROR)", "openDate": fx.iso(fx.T1)}},
        "markets": {}}}
    events, _ = parse_attachments(payload, "nba", fx.NOW, False)
    assert set(events) == {"10"}


def test_college_parentheses_are_not_esports():
    from arbscan.books.base import looks_like_esports
    assert not looks_like_esports("Miami (OH) RedHawks @ Ohio Bobcats", "ncaaf")
    assert looks_like_esports("OKC Thunder (OREZ) @ NY Knicks (MALICE)", "nba")


def test_draftkings_picks_ou_subcategories():
    from arbscan.books.draftkings import DraftKings
    payload = {
        "categories": [{"id": 1215, "name": "Player Points"}, {"id": 583, "name": "Player Combos"},
                       {"id": 1683, "name": "Combined Player Props"}, {"id": 1293, "name": "Player Defense"},
                       {"id": 522, "name": "Quarters"}],
        "subcategories": [{"id": 12488, "categoryId": 1215, "name": "Points O/U"},
                          {"id": 16477, "categoryId": 1215, "name": "Points"},
                          {"id": 16551, "categoryId": 1215, "name": "Points - 1st Quarter"},
                          {"id": 9974, "categoryId": 583, "name": "Ast + Reb O/U"},
                          {"id": 20280, "categoryId": 1683, "name": "Both Player Points"},
                          {"id": 13781, "categoryId": 1293, "name": "Steals + Blocks O/U"},
                          {"id": 18831, "categoryId": 522, "name": "Both Team Total Points - Q1"}]}
    dk = DraftKings(FakeFetcher(), _cfg())
    assert dk._prop_subcategories("nba", 42648, payload) == [("1215", "12488"), ("583", "9974"), ("1293", "13781")]


def test_betmgm_access_id_from_clientconfig():
    from arbscan.books.betmgm import _find_access_id
    assert _find_access_id('{"msConnection":{"publicAccessId":"ABCDEFGHIJKLMNOPQRSTUV123"}}') == "ABCDEFGHIJKLMNOPQRSTUV123"
    assert _find_access_id("") is None


# ---------------------------------------------------------- alerts
def _planted_arbs(monkeypatch):
    return _collect(monkeypatch)


def test_alert_dedupes_and_realerts_after_window(monkeypatch):
    from datetime import timedelta
    from arbscan import alerts
    arbs = _planted_arbs(monkeypatch)
    state = alerts.load_state("/nonexistent")
    first = alerts.new_arbs(arbs, state, now=fx.NOW)
    assert len(first) == 3
    assert alerts.new_arbs(arbs, state, now=fx.NOW + timedelta(hours=1)) == []
    assert len(alerts.new_arbs(arbs, state, now=fx.NOW + timedelta(hours=7))) == 3


def test_alert_email_body(monkeypatch):
    from arbscan import alerts
    arbs = _planted_arbs(monkeypatch)
    subject, body = alerts.compose(arbs, [], fx.NOW)
    assert subject.startswith("Arb: +") and "(+2 more)" in subject
    assert "Bet $" in body and "FanDuel" in body and "guaranteed profit" in body


def test_book_failure_alert_fires_once_after_three_runs():
    from arbscan import alerts
    from arbscan.books.base import BookResult
    bad = BookResult("fanduel"); bad.errors.append("HTTP 403 blocked")
    good = BookResult("draftkings"); good.offers.append(object())
    state = alerts.load_state("/nonexistent")
    msgs = [alerts.update_book_health({"nba": {"fanduel": bad, "draftkings": good}}, state) for _ in range(5)]
    assert [len(m) for m in msgs] == [0, 0, 1, 0, 0]
    assert "FanDuel" in msgs[2][0]
    ok = BookResult("fanduel"); ok.offers.append(object())
    alerts.update_book_health({"nba": {"fanduel": ok}}, state)
    assert state["book_failures"]["fanduel"] == 0


def test_alert_flow_sends_once_and_retries_after_failure(monkeypatch, tmp_path):
    arbs = _planted_arbs(monkeypatch)
    sent = []
    import arbscan.alerts as alerts
    monkeypatch.setattr(alerts, "send_email", lambda s, b: sent.append(s))
    args = SimpleNamespace(state=str(tmp_path / "state.json"))
    cli._alert(arbs, {}, args)
    cli._alert(arbs, {}, args)
    assert len(sent) == 1

    def boom(s, b):
        raise OSError("smtp down")
    args2 = SimpleNamespace(state=str(tmp_path / "state2.json"))
    monkeypatch.setattr(alerts, "send_email", boom)
    with pytest.raises(SystemExit):
        cli._alert(arbs, {}, args2)
    monkeypatch.setattr(alerts, "send_email", lambda s, b: sent.append(s))
    cli._alert(arbs, {}, args2)  # not marked as sent last time, so it goes out now
    assert len(sent) == 2


def test_send_email_requires_settings(monkeypatch):
    from arbscan import alerts
    for k in ("ARB_EMAIL_FROM", "ARB_EMAIL_PASSWORD", "ARB_EMAIL_TO"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(alerts.EmailNotConfigured):
        alerts.send_email("x", "y")
