from .betmgm import BetMGM
from .draftkings import DraftKings
from .fanduel import FanDuel
from .thescore import TheScore

BOOKS = {b.key: b for b in (DraftKings, FanDuel, BetMGM, TheScore)}
ALIASES = {"dk": "draftkings", "fd": "fanduel", "mgm": "betmgm", "score": "thescore", "espn": "thescore"}
DISPLAY = {k: v.display for k, v in BOOKS.items()}
