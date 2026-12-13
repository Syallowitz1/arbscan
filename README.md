# arbscan

An on-demand arbitrage scanner for **DraftKings, FanDuel, BetMGM and theScore Bet**, set up for Massachusetts.
You tell it a league, it reads all four sportsbook sites, matches the same games and players across them, and
lists every two-way bet where taking both sides at different books guarantees a profit. It also tells you how
much to put on each side, keeping the total at or under $200.

```
NBA  ·  scanned 11:57:42 AM ET  ·  game lines + props
  DraftKings     11 games    842 prices  (9 requests)
  FanDuel        11 games    790 prices  (67 requests)
  ...

  1) +1.92%  Boston Celtics @ New York Knicks  · Fri Dec 11 7:30 PM
     Game total 224.5
         $97  Over 224.5 total   FanDuel       +110   pays $203.70
        $103  Under 224.5 total  DraftKings    -102   pays $203.98
     Stake $200  ·  guaranteed profit $3.70 (up to $3.98)
```

## Setup (once)

You need Python 3.10 or newer.

```bash
cd arbscan
pip install -r requirements.txt
```

`curl_cffi` makes the tool's requests look like Chrome, which matters: without it the sportsbooks are much more
likely to block it. Run the tool from your own computer in Massachusetts. FanDuel and BetMGM serve odds by
state, and the tool asks for Massachusetts prices.

### Running it in Google Colab instead

Cell 1 (run it every time Colab resets, and choose `arbscan.zip` when asked):
```python
%cd /content
!rm -rf /content/arbscan /content/arbscan.zip
from google.colab import files
files.upload()
!unzip -q -o /content/arbscan.zip -d /content
%cd /content/arbscan
!pip install -q -r requirements.txt
```
Cell 2: `!python arb.py nba --near 5` (put `!` in front of any command below).

## Using it

```bash
python arb.py nba                 # game lines: moneyline, spread, total
python arb.py nfl --props         # game lines + player props
python arb.py ncaaf               # college football (no props in MA; see below)
python arb.py all                 # every league: nfl, ncaaf, nba, ncaab, mlb
```

Useful options:

| Option | What it does |
|---|---|
| `--props` | Also scan player props. Slower: FanDuel and BetMGM need one request per game. |
| `--max 200` | Most you'll put down across both bets (default 200). |
| `--round 5` | Round each bet to $5 so the stakes look less like a calculator picked them (default $1). |
| `--min-pct 0.5` | Hide tiny arbs. |
| `--books all` | Also try BetMGM and theScore Bet (default is DraftKings + FanDuel only). |
| `--near 5` | Also show the 5 markets *closest* to an arb. Good for confirming everything works. |
| `--dump dumps/` | Save every raw response. If a book misbehaves, zip this folder and send it to me. |
| `--verbose` | Print every request as it happens. |

Settings you change often can go in `arbscan.json` (copy `arbscan.example.json`), for example
`{"max_total_stake": 150, "round_to": 5}`.

## Your first run: please do this

I wrote the four site readers from what I know about how each site sends its odds, but I couldn't test them
against the live sites from where I built this. Expect a round of fixes. The first time, run:

```bash
python arb.py nba --near 5 --dump dumps
```

You're looking for every book to show a game count and a price count. A book that shows an error or
**0 prices** is one whose site format has drifted. Zip the `dumps` folder, send it to me, and I'll fix that
reader against the real data. You can replay a dump without hitting the sites: `python arb.py nba --replay dumps`.

### BetMGM access id

BetMGM's site sends a public "access id" with every odds request. The tool tries to find it automatically. If you
see *"couldn't find BetMGM's access id"*:

1. Open sports.ma.betmgm.com in Chrome, press F12, and click the **Network** tab.
2. Click into any league. In the filter box type `cds-api`.
3. Click any request and find `x-bwin-accessid=...` in its URL.
4. Put it in `arbscan.json`: `{"betmgm": {"access_id": "PASTE_IT_HERE"}}`

It rarely changes.

### theScore Bet (one-time capture per league)

theScore Bet's odds API uses query codes that change whenever Penn updates its site, so they can't be built
into the tool. Instead, you copy one real request from your browser and the tool replays it:

1. Open theScore Bet's website in Chrome and go to the league page (e.g. NBA). Press F12 → **Network** tab, and
   type `graphql` in the filter box. Reload the page.
2. Click through the requests and pick the one whose **Response** contains that league's games and odds (it's
   usually the largest).
3. Right-click it → **Copy** → **Copy as cURL (bash)**.
4. Run the capture command and paste:
   ```bash
   python arb.py capture thescore nba -
   ```
   Paste, then press Enter and Ctrl-D (Mac/Linux) or Ctrl-Z then Enter (Windows).

For **props**, also open a single game page, find the request that has that game's player props, copy it the
same way, and run it with the game's id (the id that appears in the page URL / request):

```bash
python arb.py capture thescore nba - --event-id THE_GAME_ID
```

If a capture stops working weeks later ("no games found ... re-capture"), Penn changed something. Repeat the steps.
If theScore Bet's website isn't available to you, leave it out with `--books dk,fd,mgm`.

## Hourly email alerts (GitHub Actions)

The `.github/workflows/scan.yml` file runs `python arb.py all --props --alert` every hour on GitHub's
servers and emails you any arb it hasn't already emailed in the last 6 hours. It also emails you once if a
sportsbook fails 3 scans in a row, so a broken scanner doesn't go unnoticed. You need three repository
secrets: `ARB_EMAIL_FROM` (your Gmail address), `ARB_EMAIL_PASSWORD` (a Gmail *app password*) and
`ARB_EMAIL_TO` (where alerts go). Use the **Send test email** workflow to check them. GitHub pauses scheduled
workflows in a public repository after 60 days without activity; it emails you first, and one click on
**Enable workflow** in the Actions tab turns it back on.

## Massachusetts rules built in

* **No college player props.** These are never shown for NCAAF or NCAAB.
* **No Massachusetts colleges** (Boston College, Harvard, UMass, Holy Cross, Northeastern, BU, Merrimack,
  Stonehill, UMass Lowell). These games are dropped, because betting on them is only legal during a tournament.
  During one, add `--allow-instate`.

## Before you place a pair of bets

* **Check both prices in the apps first.** The scan is a snapshot from a few seconds ago, and arbs often close fast.
* **Place the "odd one out" first.** The leg at the book whose price is out of line with the others is the one most
  likely to move. Lock it in, then place the other leg.
* **Read the warnings.** For props, make sure both books void the bet if the player sits. An edge above about 8%
  is flagged, because it's usually a mismatched market or a stale price, not free money.
* **Same line only.** The tool only pairs identical lines (Over 224.5 with Under 224.5). With identical lines,
  whole-number pushes refund both bets together, so there's no push risk.
* **Accounts get limited.** Books limit accounts that arb. Odd stake amounts and only ever betting arbs make it
  happen sooner. `--round 5` helps a little.
* **Taxes.** Winning bets count as gambling income, and losses are deductible only within limits if you itemize.
  Check with a tax professional before doing this in volume.

## How it works (for when something needs changing)

```
arbscan/
  books/draftkings.py   reads sportsbook-nash.draftkings.com (league + per-stat prop pages)
  books/fanduel.py      reads sbapi.ma.sportsbook.fanduel.com (league page + per-game prop tabs)
  books/betmgm.py       reads sports.ma.betmgm.com/cds-api (fixtures + per-game fixture-view)
  books/thescore.py     replays your captured GraphQL request; general-purpose response reader
  markets.py            which market names count (full-game only) and prop stat names
  matching.py           matching teams/games/players across books
  arb.py                finding arbs and sizing the stakes
  rules.py              Massachusetts restrictions
  config.py             every URL, league id and setting (all overridable in arbscan.json)
```

Each book reader turns its site's data into a common format, so a site change only breaks that one reader.
The tool only counts markets it positively recognizes as full-game lines. Anything ambiguous (halves,
quarters, alternate or milestone props, team totals) is skipped rather than guessed, because a misread
market would show a fake arb.

Run the tests with `python -m pytest -q`.
