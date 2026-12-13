"""Endpoints, league IDs and settings.

Sportsbooks change these without notice. Every value here can be overridden in
`arbscan.json` (in the folder you run from) or `~/.arbscan.json` without touching
code; see arbscan.example.json. The `capture` command writes theScore Bet's
settings there for you.
"""
from __future__ import annotations

import copy
import json
import os

STATE = "ma"  # Massachusetts

LEAGUES = ["nfl", "ncaaf", "nba", "ncaab", "mlb"]

DEFAULTS = {
    "state": STATE,
    "max_total_stake": 200.0,
    "round_to": 1.0,
    "max_prop_events": 15,   # per book per run, to keep a props scan to a minute or two
    # Books scanned by default. BetMGM and theScore Bet are parked (they need extra setup);
    # include them with --books all or --books dk,fd,mgm,score.
    "books": ["draftkings", "fanduel"],

    "draftkings": {
        # DraftKings' state code for Massachusetts. If MA returns errors, check the
        # site code in your browser's Network tab (requests to sportsbook-nash...).
        "site": "dkusma",
        "base": "https://sportsbook-nash.draftkings.com/api/sportscontent/{site}/v1",
        "nav": "https://sportsbook-nash.draftkings.com/api/sportscontent/navigation/{site}/v1/nav/leagues/{league_id}",
        "league_ids": {"nfl": 88808, "ncaaf": 87637, "nba": 42648, "ncaab": 92483, "mlb": 84240},
        # Used only if category discovery fails: {"nba": [[category_id, subcategory_id], ...]}
        "prop_subcategories": {},
        "headers": {"Origin": "https://sportsbook.draftkings.com",
                    "Referer": "https://sportsbook.draftkings.com/"},
    },

    "fanduel": {
        "base": "https://sbapi.{state}.sportsbook.fanduel.com/api",
        # Public app key FanDuel's own website sends with every request.
        "ak": "FhMFpcPWXMeyZxOx",
        "pages": {"nfl": "nfl", "ncaaf": "ncaaf", "nba": "nba", "ncaab": "ncaab", "mlb": "mlb"},
        "prop_tabs": {
            "nba": ["player-points", "player-rebounds", "player-assists", "player-threes", "player-combos",
                    "player-defense"],
            "nfl": ["passing-props", "rushing-props", "receiving-props", "player-props"],
            "mlb": ["pitcher-props", "batter-props"],
        },
        "headers": {"Origin": "https://sportsbook.fanduel.com",
                    "Referer": "https://sportsbook.fanduel.com/"},
    },

    "betmgm": {
        "base": "https://sports.{state}.betmgm.com",
        # BetMGM's public access id (sent by its website as x-bwin-accessid). The tool
        # tries to read it from the site automatically; paste it here if that fails.
        "access_id": "",
        "sports": {"nfl": [11, 35], "ncaaf": [11, 211], "nba": [7, 6004], "ncaab": [7, 264], "mlb": [23, 75]},
        "headers": {},
    },

    "thescore": {
        # theScore Bet's odds come from a GraphQL API whose request format changes and
        # isn't documented. Run `python arb.py capture thescore <league> "<curl>"` once
        # per league (see README) to record a working request here.
        "requests": {},        # league -> {"method", "url", "headers", "body"}
        "event_requests": {},  # league -> {"method", "url", "headers", "body", "event_id"}
    },
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def config_paths() -> list[str]:
    return [os.path.expanduser("~/.arbscan.json"), os.path.join(os.getcwd(), "arbscan.json")]


def load_config(extra_path: str | None = None) -> dict:
    cfg = copy.deepcopy(DEFAULTS)
    for p in config_paths() + ([extra_path] if extra_path else []):
        if p and os.path.exists(p):
            with open(p) as f:
                cfg = _merge(cfg, json.load(f))
    return cfg


def save_user_config(updates: dict, path: str | None = None) -> str:
    """Deep-merge `updates` into ./arbscan.json (created if missing)."""
    path = path or os.path.join(os.getcwd(), "arbscan.json")
    current = {}
    if os.path.exists(path):
        with open(path) as f:
            current = json.load(f)
    with open(path, "w") as f:
        json.dump(_merge(current, updates), f, indent=2)
    return path
