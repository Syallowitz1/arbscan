"""Command-line entry point.

  python arb.py nba                 # game lines
  python arb.py nfl --props         # game lines + player props
  python arb.py all                 # every league
  python arb.py capture thescore nba "<curl command>"
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from . import __version__
from .arb import closest_markets, find_arbs
from .books import ALIASES, BOOKS
from .books.base import BookResult, looks_like_esports
from .capture import parse_curl
from .config import LEAGUES, load_config, save_user_config
from .fetching import BlockedError, FetchError, Fetcher
from .matching import cluster_events
from .report import print_arbs, print_header, print_near, red, yellow
from .rules import apply_ma_rules

BOOK_ORDER = ["draftkings", "fanduel", "betmgm", "thescore"]
LEAGUE_ALIASES = {"cfb": "ncaaf", "cbb": "ncaab", "college-football": "ncaaf", "college-basketball": "ncaab",
                  "ncaam": "ncaab"}


def _run_book(book, league, args, cfg) -> BookResult:
    try:
        return book.fetch(league, props=args.props, max_prop_events=args.max_prop_events,
                          include_live=args.include_live)
    except BlockedError as e:
        r = BookResult(book.key)
        r.errors.append(f"{e}. The site may be blocking automated requests; try again in a few minutes, "
                        "or install curl_cffi (pip install curl_cffi).")
        return r
    except FetchError as e:
        r = BookResult(book.key)
        r.errors.append(str(e))
        return r
    except Exception as e:  # a parser blew up on an unexpected response shape
        r = BookResult(book.key)
        r.errors.append(f"unexpected {type(e).__name__}: {e} (run with --dump and send me the folder)")
        return r


def scan(league: str, args, cfg, fetcher):
    """Scan one league, print the report, and return (arbs, per-book results)."""
    books = [BOOKS[k](fetcher, cfg) for k in BOOK_ORDER if k in args.books]
    with ThreadPoolExecutor(max_workers=len(books)) as pool:
        futures = {b.key: pool.submit(_run_book, b, league, args, cfg) for b in books}
        results = {k: f.result() for k, f in futures.items()}

    offers = [o for r in results.values() for o in r.offers
              if not looks_like_esports(f"{o.event.home} {o.event.away}", league)]
    offers, notes = apply_ma_rules(offers, allow_instate=args.allow_instate)
    raws_by_book = {}
    for k, r in results.items():
        allowed = {o.event.book_event_id for o in offers if o.book == k}
        raws_by_book[k] = [e for e in r.events if e.book_event_id in allowed]
    events = cluster_events(league, raws_by_book, BOOK_ORDER)
    multi = [e for e in events if len(e.sources) >= 2]

    stats: dict = {}
    arbs = find_arbs(multi, offers, cap=args.max, unit=args.round, min_margin_pct=args.min_pct, stats=stats)
    print_header(league, results, len(multi), args.props, datetime.now(timezone.utc), notes)
    print_arbs(arbs, args.show)
    if stats.get("rounding_dropped"):
        n = stats["rounding_dropped"]
        print(yellow(f"\n  {n} more arb{'s' if n > 1 else ''} found, but with stakes rounded to "
                     f"${args.round:g} and a ${args.max:g} cap there's no guaranteed profit left. "
                     f"Try --round 1."))
    if args.near or (not arbs and multi):
        print_near(closest_markets(multi, offers, n=args.near or 5))
    return arbs, results


def cmd_capture(argv):
    p = argparse.ArgumentParser(prog="arb.py capture", description="Save a theScore Bet request copied from your browser.")
    p.add_argument("book", choices=["thescore"])
    p.add_argument("league", choices=LEAGUES)
    p.add_argument("curl", help='the "Copy as cURL (bash)" text, in quotes (or "-" to read it from stdin)')
    p.add_argument("--event-id", help="for a single-game (props) request: the game id that appears in it")
    a = p.parse_args(argv)
    text = sys.stdin.read() if a.curl == "-" else a.curl
    req = parse_curl(text)
    if a.event_id:
        if a.event_id not in req["url"] and a.event_id not in str(req.get("body")):
            sys.exit(red(f"event id {a.event_id} doesn't appear in that request; copy the request from a game page"))
        req["event_id"] = a.event_id
        path = save_user_config({"thescore": {"event_requests": {a.league: req}}})
        print(f"Saved theScore Bet {a.league.upper()} single-game request to {path}")
    else:
        path = save_user_config({"thescore": {"requests": {a.league: req}}})
        print(f"Saved theScore Bet {a.league.upper()} league request to {path}")
    if req["headers"].get("Cookie") or req["headers"].get("cookie"):
        print(yellow("Note: the request includes cookies; they're stored only in that file on your computer."))


def cmd_test_email(argv):
    from .alerts import EmailNotConfigured, send_email
    try:
        send_email("Arb scanner test email",
                   "If you're reading this, arb alerts will reach you.\n\n"
                   f"Sent {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    except EmailNotConfigured as e:
        sys.exit(red(f"Email isn't set up: {e}"))
    except Exception as e:
        sys.exit(red(f"Sending failed: {type(e).__name__}: {e}\n"
                     "For Gmail, ARB_EMAIL_PASSWORD must be an app password, not your normal password."))
    print("Test email sent.")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "capture":
        return cmd_capture(argv[1:])
    if argv and argv[0] == "test-email":
        return cmd_test_email(argv[1:])

    p = argparse.ArgumentParser(prog="arb.py", description="On-demand arbitrage scanner for DraftKings, FanDuel, "
                                "BetMGM and theScore Bet (Massachusetts).")
    p.add_argument("league", help="nfl, ncaaf, nba, ncaab, mlb, or all")
    p.add_argument("--props", action="store_true", help="also scan player props (pro leagues only in MA)")
    p.add_argument("--max", type=float, default=None, help="max total stake across both bets (default 200)")
    p.add_argument("--round", type=float, default=None, help="round each stake to this many dollars (default 1; try 5)")
    p.add_argument("--min-pct", type=float, default=0.0, help="only show arbs with at least this edge, e.g. 0.5")
    p.add_argument("--books", default=None, help="comma list of dk,fd,mgm,score, or 'all' (default: dk,fd)")
    p.add_argument("--show", type=int, default=15, help="max arbs to print per league")
    p.add_argument("--near", type=int, default=0, help="also print the N markets closest to an arb")
    p.add_argument("--max-prop-events", type=int, default=None, help="games per book to pull props for (default 15)")
    p.add_argument("--allow-instate", action="store_true", help="include Massachusetts colleges (tournaments only!)")
    p.add_argument("--include-live", action="store_true", help="include games already in progress")
    p.add_argument("--dump", metavar="DIR", help="save every raw response to DIR (send it to me if a book breaks)")
    p.add_argument("--replay", metavar="DIR", help="read responses from DIR instead of the internet")
    p.add_argument("--config", help="extra config file to merge on top of arbscan.json")
    p.add_argument("--alert", action="store_true", help="email any arbs not already emailed (for scheduled runs)")
    p.add_argument("--state", default=None, help="where --alert remembers what it already sent")
    p.add_argument("--verbose", "-v", action="store_true", help="print every request")
    p.add_argument("--version", action="version", version=f"arbscan {__version__}")
    args = p.parse_args(argv)

    cfg = load_config(args.config)
    args.max = args.max if args.max is not None else float(cfg["max_total_stake"])
    args.round = args.round if args.round is not None else float(cfg["round_to"])
    args.max_prop_events = args.max_prop_events or int(cfg["max_prop_events"])
    if args.books is None:
        args.books = set(cfg.get("books") or BOOKS)
    elif args.books.strip().lower() == "all":
        args.books = set(BOOKS)
    else:
        args.books = {ALIASES.get(b.strip().lower(), b.strip().lower()) for b in args.books.split(",") if b.strip()}
    unknown = args.books - set(BOOKS)
    if unknown:
        p.error(f"unknown book(s): {', '.join(sorted(unknown))}")

    league = LEAGUE_ALIASES.get(args.league.lower(), args.league.lower())
    leagues = LEAGUES if league == "all" else [league]
    if any(l not in LEAGUES for l in leagues):
        p.error(f"league must be one of: {', '.join(LEAGUES)}, all")

    fetcher = Fetcher(dump_dir=args.dump, replay_dir=args.replay, verbose=args.verbose)
    if fetcher.backend == "requests":
        print(yellow("Tip: `pip install curl_cffi` makes requests look like Chrome and gets blocked far less."))
    all_arbs, results_by_league = [], {}
    for lg in leagues:
        arbs, results = scan(lg, args, cfg, fetcher)
        all_arbs.extend(arbs)
        results_by_league[lg] = results
    if args.alert:
        _alert(all_arbs, results_by_league, args)
    if args.dump:
        print(f"\nRaw responses saved to {args.dump}/")
    print()
    return 0


def _alert(arbs, results_by_league, args):
    from .alerts import STATE_FILE, compose, load_state, new_arbs, save_state, send_email, update_book_health
    path = args.state or STATE_FILE
    state = load_state(path)
    fresh = new_arbs(arbs, state)
    problems = update_book_health(results_by_league, state)
    if fresh or problems:
        subject, body = compose(fresh, problems, datetime.now(timezone.utc))
        try:
            send_email(subject, body)
            print(f"\nEmailed: {subject}")
        except Exception as e:
            # don't mark these as sent, so the next run tries again
            for a in fresh:
                from .alerts import arb_key
                state["alerted"].pop(arb_key(a), None)
            save_state(state, path)
            print(red(f"\nCouldn't send the alert email: {type(e).__name__}: {e}"))
            sys.exit(1)
    else:
        skipped = len(arbs) - len(fresh)
        print(f"\nNo new arbs to email" + (f" ({skipped} already sent recently)." if skipped else "."))
    save_state(state, path)


if __name__ == "__main__":
    sys.exit(main())
