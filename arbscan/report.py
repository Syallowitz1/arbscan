"""Terminal output."""
from __future__ import annotations

import os
import sys
from datetime import datetime

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    ET = None

from .books import DISPLAY
from .odds import fmt_american

_COLOR = sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


def _c(code: str, s: str) -> str:
    return f"\033[{code}m{s}\033[0m" if _COLOR else s


def bold(s): return _c("1", s)
def green(s): return _c("32", s)
def yellow(s): return _c("33", s)
def red(s): return _c("31", s)
def dim(s): return _c("2", s)


def local(dt: datetime | None, fmt: str = "%a %b %d %I:%M %p") -> str:
    if dt is None:
        return "time TBD"
    if ET is not None:
        dt = dt.astimezone(ET)
    out = dt.strftime(fmt).replace(" 0", " ")
    return out[1:] if out.startswith("0") else out


def money(x: float) -> str:
    return f"${x:,.0f}" if abs(x - round(x)) < 0.005 else f"${x:,.2f}"


def print_header(league: str, results: dict, n_events: int, props: bool, scanned_at: datetime, notes: list[str]):
    print()
    print(bold(f"{league.upper()}") + dim(f"  ·  scanned {local(scanned_at, '%I:%M:%S %p')} ET"
                                         f"  ·  {'game lines + props' if props else 'game lines'}"))
    for key, res in results.items():
        name = DISPLAY.get(key, key).ljust(13)
        if res is None:
            continue
        if res.events or res.offers:
            line = f"  {name} {len(res.events):>3} games  {len(res.offers):>5} prices  {dim(f'({res.requests} requests)')}"
            print(line)
        elif not res.errors:
            print(f"  {name} " + dim(" ; ".join(res.notes) or "nothing listed"))
        for e in res.errors[:3]:
            print(f"  {name if not (res.events or res.offers) else ' ' * 13} " + yellow(f"! {e}"))
        if len(res.errors) > 3:
            print(" " * 16 + yellow(f"! ...and {len(res.errors) - 3} more errors (use --verbose)"))
    print(dim(f"  {n_events} games appear at 2+ books"))
    for n in notes:
        print(dim(f"  {n}"))


def print_arbs(arbs: list, show: int):
    if not arbs:
        print("\n  No arbitrage opportunities right now.")
        return
    print()
    print(green(bold(f"  {len(arbs)} arbitrage opportunit{'y' if len(arbs) == 1 else 'ies'}")))
    for i, a in enumerate(arbs[:show], 1):
        print()
        print(f"  {bold(f'{i})')} {green(f'+{a.margin_pct:.2f}%')}  {bold(a.event.title)}  {dim('· ' + local(a.event.start))}")
        print(f"     {a.market_desc}")
        w = max(len(l.description) for l in a.legs)
        for leg in a.legs:
            print(f"       {bold(money(leg.stake).rjust(5))}  {leg.description.ljust(w)}  "
                  f"{DISPLAY.get(leg.book, leg.book).ljust(12)} {fmt_american(leg.american).rjust(5)}   "
                  f"{dim('pays ' + money(leg.payout))}")
        prof = f"guaranteed profit {money(a.min_profit)}"
        if a.max_profit - a.min_profit >= 0.01:
            prof += f" (up to {money(a.max_profit)})"
        print(f"     Stake {money(a.total_stake)}  ·  {green(prof)}")
        for wmsg in a.warnings:
            print(yellow(f"     ! {wmsg}"))
    if len(arbs) > show:
        print(dim(f"\n  ...{len(arbs) - show} more (use --show {len(arbs)})"))


def print_near(rows: list):
    if not rows:
        return
    print(dim("\n  Closest markets (not arbs; shown so you can see the scan is working):"))
    for edge, desc, ev, a, b in rows:
        print(dim(f"    {edge:+.2f}%  {ev.title}  ·  {desc}  ·  "
                  f"{DISPLAY.get(a[0], a[0])} {a[1]} {fmt_american(a[2])}  /  "
                  f"{DISPLAY.get(b[0], b[0])} {b[1]} {fmt_american(b[2])}"))
