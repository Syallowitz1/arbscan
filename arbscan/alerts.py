"""Email alerts for unattended (scheduled) scans.

Settings come from environment variables, which GitHub Actions fills from your
repository's secrets, so no password is ever stored in the code:

  ARB_EMAIL_FROM      the Gmail address that sends the alert
  ARB_EMAIL_PASSWORD  a Gmail *app password* for that account (not your normal password)
  ARB_EMAIL_TO        where alerts go (comma-separated for several); defaults to ARB_EMAIL_FROM
  ARB_SMTP_HOST / ARB_SMTP_PORT   only if you don't use Gmail (defaults smtp.gmail.com / 465)

A small state file remembers what was already emailed, so the same arb isn't
sent every hour, and tracks books that keep failing so you hear about a broken
scanner once instead of never.
"""
from __future__ import annotations

import json
import os
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage

from .books import DISPLAY
from .odds import fmt_american
from .report import local, money

STATE_FILE = ".arbscan_state.json"
REALERT_AFTER = timedelta(hours=6)     # same arb, same books: don't email again for 6 hours
FORGET_AFTER = timedelta(days=3)
FAILING_RUNS_BEFORE_ALERT = 3          # a book must fail this many scans in a row before we email


class EmailNotConfigured(Exception):
    pass


# ----------------------------------------------------------------- state

def load_state(path: str = STATE_FILE) -> dict:
    try:
        with open(path) as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    s.setdefault("alerted", {})
    s.setdefault("book_failures", {})
    s.setdefault("book_failure_alerted", {})
    return s


def save_state(state: dict, path: str = STATE_FILE) -> None:
    now = datetime.now(timezone.utc)
    state["alerted"] = {k: v for k, v in state["alerted"].items()
                        if now - datetime.fromisoformat(v) < FORGET_AFTER}
    with open(path, "w") as f:
        json.dump(state, f, indent=1)


def arb_key(a) -> str:
    legs = sorted(f"{l.book}|{l.description}" for l in a.legs)
    start = a.event.start.isoformat() if a.event.start else ""
    return " ~ ".join([a.event.title, start, a.market_desc] + legs)


def new_arbs(arbs: list, state: dict, now: datetime | None = None) -> list:
    """Arbs not emailed in the last REALERT_AFTER. Marks them as sent in state."""
    now = now or datetime.now(timezone.utc)
    fresh = []
    for a in arbs:
        k = arb_key(a)
        last = state["alerted"].get(k)
        if last and now - datetime.fromisoformat(last) < REALERT_AFTER:
            continue
        fresh.append(a)
        state["alerted"][k] = now.isoformat()
    return fresh


def update_book_health(results_by_league: dict, state: dict) -> list[str]:
    """Track books that fail (errors and no prices) in every league scanned. Returns problem messages to email."""
    per_book: dict[str, dict] = {}
    for league, results in results_by_league.items():
        for book, r in results.items():
            d = per_book.setdefault(book, {"ok": False, "errors": []})
            if r.offers or not r.errors:
                d["ok"] = True
            d["errors"].extend(f"{league.upper()}: {e}" for e in r.errors[:2])
    problems = []
    for book, d in per_book.items():
        if d["ok"]:
            state["book_failures"][book] = 0
            state["book_failure_alerted"][book] = False
            continue
        n = state["book_failures"].get(book, 0) + 1
        state["book_failures"][book] = n
        if n >= FAILING_RUNS_BEFORE_ALERT and not state["book_failure_alerted"].get(book):
            state["book_failure_alerted"][book] = True
            problems.append(f"{DISPLAY.get(book, book)} has failed {n} scans in a row:\n  "
                            + "\n  ".join(d["errors"][:4]))
    return problems


# ----------------------------------------------------------------- email

def format_arb(a) -> str:
    lines = [f"+{a.margin_pct:.2f}%  {a.event.title}  ({local(a.event.start)} ET)",
             f"{a.market_desc}"]
    for l in a.legs:
        lines.append(f"  Bet {money(l.stake)} on {l.description} at {DISPLAY.get(l.book, l.book)} "
                     f"({fmt_american(l.american)}), pays {money(l.payout)}")
    prof = f"Stake {money(a.total_stake)}, guaranteed profit {money(a.min_profit)}"
    if a.max_profit - a.min_profit >= 0.01:
        prof += f" (up to {money(a.max_profit)})"
    lines.append(prof)
    for w in a.warnings:
        lines.append(f"  ! {w}")
    return "\n".join(lines)


def compose(arbs: list, problems: list[str], scanned_at: datetime) -> tuple[str, str]:
    if arbs:
        best = max(arbs, key=lambda a: a.margin_pct)
        subject = (f"Arb: +{best.margin_pct:.2f}% {best.event.title}"
                   + (f" (+{len(arbs) - 1} more)" if len(arbs) > 1 else ""))
    else:
        subject = "Arb scanner needs attention"
    parts = []
    if arbs:
        parts.append(f"{len(arbs)} new arbitrage opportunit{'y' if len(arbs) == 1 else 'ies'} "
                     f"found at {local(scanned_at, '%I:%M %p')} ET. Check both prices in the apps before betting; "
                     "place the bet at the book whose price is out of line first.\n")
        parts.extend(format_arb(a) + "\n" for a in sorted(arbs, key=lambda a: -a.margin_pct))
    if problems:
        parts.append("Scanner problems:\n" + "\n".join(problems)
                     + "\n\nIf this keeps happening, run the scan in Colab with --dump and send the dumps.")
    return subject, "\n".join(parts)


def send_email(subject: str, body: str) -> None:
    sender = os.environ.get("ARB_EMAIL_FROM", "").strip()
    password = os.environ.get("ARB_EMAIL_PASSWORD", "").replace(" ", "").strip()
    to = [t.strip() for t in (os.environ.get("ARB_EMAIL_TO") or sender).split(",") if t.strip()]
    if not (sender and password and to):
        raise EmailNotConfigured("set ARB_EMAIL_FROM, ARB_EMAIL_PASSWORD (and optionally ARB_EMAIL_TO)")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = subject, sender, ", ".join(to)
    msg.set_content(body)
    host = os.environ.get("ARB_SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("ARB_SMTP_PORT", "465"))
    with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
        s.login(sender, password)
        s.send_message(msg)
