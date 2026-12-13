"""Classifying market names into the kinds we arb, and normalizing prop stats.

Books name the same market differently ("Money Line" / "Moneyline" / MONEY_LINE).
We only accept full-game markets that are on an explicit allow-list, because a
mis-classified market (a 1st-half spread read as a full-game spread) would show a
fake arb. Anything not recognized is dropped, never guessed.
"""
from __future__ import annotations

import re
from typing import Optional

from .models import MONEYLINE, SPREAD, TOTAL


def _norm(s: str) -> str:
    s = (s or "").lower().strip()
    s = s.replace("_", " ")
    s = re.sub(r"[^a-z0-9+/&() .-]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_ML = {
    "moneyline", "money line", "game moneyline", "match moneyline", "moneyline game",
    "money line game", "money line (incl. ot)", "moneyline (incl. ot)", "to win",
    "money line incl ot", "moneyline incl ot", "game money line", "head to head",
}
_SPREAD = {
    "spread", "point spread", "game spread", "run line", "spread game", "handicap",
    "match handicap (2-way)", "match handicap", "point spread game", "game run line",
    "spread (incl. ot)", "spread incl ot", "run line game",
}
_TOTAL = {
    "total", "totals", "total points", "game total", "total runs", "game total points",
    "total match points", "total points (incl. ot)", "totals (incl. ot)", "total incl ot",
    "total points (over/under)", "total runs (over/under)", "total game points", "over/under",
    "total game", "game totals", "totals game", "total points game",
}

# Machine codes some books use in addition to display names.
_CODE_KIND = {
    "MONEY_LINE": MONEYLINE,
    "MONEYLINE": MONEYLINE,
    "MATCH_HANDICAP_(2-WAY)": SPREAD,
    "MATCH_HANDICAP": SPREAD,
    "RUN_LINE": SPREAD,
    "POINT_SPREAD": SPREAD,
    "TOTAL_POINTS_(OVER/UNDER)": TOTAL,
    "TOTAL_RUNS_(OVER/UNDER)": TOTAL,
    "TOTAL_POINTS": TOTAL,
}


def classify_game_market(name: str = "", code: str = "") -> Optional[str]:
    """Return MONEYLINE / SPREAD / TOTAL for full-game main markets, else None."""
    if code:
        k = _CODE_KIND.get(code.strip().upper())
        if k:
            return k
    n = _norm(name)
    if n in _ML:
        return MONEYLINE
    if n in _SPREAD:
        return SPREAD
    if n in _TOTAL:
        return TOTAL
    return None


# ---------------------------------------------------------------- player props

# Words that mean "not a plain full-game over/under on one stat". Checked first.
_PROP_REJECT = re.compile(
    r"\b(?:1st|2nd|3rd|4th|first|second|third|fourth|half|quarter|qtr|inning|period|"
    r"1h|2h|1q|2q|3q|4q|alt|alternate|milestone|ladder|to record|to score|"
    r"anytime|first td|last td|double double|triple double|fantasy|offensive|defensive|"
    r"or more|most|race|head to head|h2h|vs|parlay|sgp|boost|yes|no|both|either|combined|any player|"
    r"dunks?|team|exact|odd|even|leader)s?\b|\d+\s*\+"
)

# Order matters: combined / multi-word stats before generic single words.
_STATS = [
    # combos
    ("pts_reb_ast", r"(points?|pts)\s*(\+|and|,)\s*(rebounds?|reb|rebs)\s*(\+|and|,)\s*(assists?|ast|asts)|\bpra\b"),
    ("pts_reb", r"(points?|pts)\s*(\+|and)\s*(rebounds?|reb|rebs)\b"),
    ("pts_ast", r"(points?|pts)\s*(\+|and)\s*(assists?|ast|asts)\b"),
    ("reb_ast", r"(rebounds?|reb|rebs)\s*(\+|and)\s*(assists?|ast|asts)\b|(assists?|ast|asts)\s*(\+|and)\s*(rebounds?|reb|rebs)\b"),
    ("stl_blk", r"(steals?|stl)\s*(\+|and)\s*(blocks?|blk)\b"),
    ("rush_rec_yds", r"rush(ing)?\s*(\+|and|&)\s*rec(eiving)?\s*(yards|yds)"),
    ("pass_rush_yds", r"pass(ing)?\s*(\+|and|&)\s*rush(ing)?\s*(yards|yds)"),
    ("tackles_ast", r"tackles?\s*(\+|and)\s*assists?"),
    ("hits_runs_rbis", r"hits?\s*(\+|and)\s*runs?\s*(\+|and)\s*(rbis?|runs batted in)"),
    # multi-word specifics
    ("threes", r"3[- ]?(pt|point|pointers?)s?( field goals)?( made)?|threes( made)?|three[- ]pointers?( made)?|\b3pm\b"),
    ("kicking_points", r"kicking points"),
    ("field_goals", r"field goals? made"),
    ("longest_completion", r"longest (pass(ing)? )?completion"),
    ("longest_reception", r"longest reception"),
    ("longest_rush", r"longest rush"),
    ("pass_yds", r"pass(ing)? (yards|yds)"),
    ("pass_tds", r"pass(ing)? (touchdowns?|tds?)"),
    ("pass_attempts", r"pass(ing)? attempts?"),
    ("pass_completions", r"(pass(ing)? )?completions?"),
    ("interceptions", r"interceptions?( thrown)?|\bints?\b"),
    ("rush_yds", r"rush(ing)? (yards|yds)"),
    ("rush_attempts", r"rush(ing)? attempts?|\bcarries\b"),
    ("rec_yds", r"rec(eiving)? (yards|yds)"),
    ("outs", r"outs recorded|pitching outs|\bouts\b"),
    ("hits_allowed", r"hits allowed"),
    ("earned_runs", r"earned runs"),
    ("walks_allowed", r"walks allowed"),
    ("batter_strikeouts", r"batter strikeouts|strikeouts \(batter\)"),
    ("total_bases", r"total bases"),
    ("home_runs", r"home runs?|\bhrs?\b"),
    ("stolen_bases", r"stolen bases?"),
    # single words
    ("strikeouts", r"strikeouts?|\bks\b"),
    ("receptions", r"\breceptions?\b|\bcatches\b"),
    ("sacks", r"\bsacks?\b"),
    ("points", r"\bpoints?\b|\bpts\b"),
    ("rebounds", r"\brebounds?\b|\brebs?\b"),
    ("assists", r"\bassists?\b|\basts?\b"),
    ("steals", r"\bsteals?\b"),
    ("blocks", r"\bblocks?\b|blocked shots"),
    ("turnovers", r"\bturnovers?\b"),
    ("rbis", r"\brbis?\b|runs batted in"),
    ("singles", r"\bsingles?\b"),
    ("doubles", r"\bdoubles?\b"),
    ("walks", r"\bwalks\b"),
    ("hits", r"\bhits?\b"),
    ("runs", r"\bruns?( scored)?\b"),
]
_STATS_RE = [(k, re.compile(p)) for k, p in _STATS]

# Display names for output.
STAT_LABELS = {
    "pts_reb_ast": "Pts+Reb+Ast", "pts_reb": "Pts+Reb", "pts_ast": "Pts+Ast", "reb_ast": "Reb+Ast",
    "stl_blk": "Stl+Blk", "threes": "3-Pointers Made", "points": "Points", "rebounds": "Rebounds",
    "assists": "Assists", "steals": "Steals", "blocks": "Blocks", "turnovers": "Turnovers",
    "rush_rec_yds": "Rush+Rec Yards", "pass_rush_yds": "Pass+Rush Yards",
    "longest_completion": "Longest Completion", "longest_reception": "Longest Reception",
    "longest_rush": "Longest Rush", "pass_yds": "Passing Yards", "pass_tds": "Passing TDs",
    "pass_completions": "Completions", "pass_attempts": "Pass Attempts",
    "interceptions": "Interceptions Thrown", "rush_yds": "Rushing Yards",
    "rush_attempts": "Rush Attempts", "rec_yds": "Receiving Yards", "receptions": "Receptions",
    "tackles_ast": "Tackles+Assists", "sacks": "Sacks", "kicking_points": "Kicking Points",
    "field_goals": "Field Goals Made", "hits_runs_rbis": "Hits+Runs+RBIs", "outs": "Pitching Outs",
    "hits_allowed": "Hits Allowed", "earned_runs": "Earned Runs", "walks_allowed": "Walks Allowed",
    "batter_strikeouts": "Batter Strikeouts", "strikeouts": "Strikeouts (pitcher)",
    "total_bases": "Total Bases", "home_runs": "Home Runs", "rbis": "RBIs",
    "stolen_bases": "Stolen Bases", "singles": "Singles", "doubles": "Doubles",
    "walks": "Walks (batter)", "hits": "Hits", "runs": "Runs Scored",
}


def normalize_stat(text: str) -> Optional[str]:
    """Map a book's prop description ('Player Points', 'Points O/U', 'Pass Yds') to a canonical stat key.

    Returns None for anything that isn't a plain single-stat full-game over/under.
    """
    t = (text or "").lower()
    t = t.replace("o/u", " ").replace("over/under", " ")
    t = re.sub(r"\s+", " ", t).strip()
    if not t or _PROP_REJECT.search(t):
        return None
    for key, rx in _STATS_RE:
        if rx.search(t):
            return key
    return None


# ------------------------------------------------------------- shared parsing

_OU_RE = re.compile(r"^\s*(over|under|o|u)\b\.?\s*([+-]?\d+(?:\.\d+)?)?\s*$", re.I)


def parse_over_under(label: str):
    """'Over 224.5' -> ('over', 224.5); 'U 7' -> ('under', 7.0); 'Over' -> ('over', None)."""
    if not label:
        return None, None
    m = _OU_RE.match(label.strip())
    if not m:
        # "Jayson Tatum Over" / "Jayson Tatum - Over 26.5"
        m2 = re.search(r"\b(over|under)\b\s*([+-]?\d+(?:\.\d+)?)?\s*$", label.strip(), re.I)
        if not m2:
            return None, None
        side, num = m2.group(1), m2.group(2)
    else:
        side, num = m.group(1), m.group(2)
    side = "over" if side.lower().startswith("o") else "under"
    return side, (float(num) if num is not None else None)


_TRAILING_LINE_RE = re.compile(r"\s*\(?\s*([+\-−]\s*\d+(?:\.\d+)?|pk|PK|EVEN)\s*\)?\s*$")


def split_trailing_line(label: str):
    """'Boston Celtics -3.5' -> ('Boston Celtics', -3.5). No line -> (label, None)."""
    from .odds import parse_line
    if not label:
        return label, None
    m = _TRAILING_LINE_RE.search(label)
    if not m:
        return label.strip(), None
    return label[: m.start()].strip(), parse_line(m.group(1))
