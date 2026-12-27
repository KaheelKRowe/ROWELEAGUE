# Rowe League

A basketball general manager game. You run one team in a 24-team league: build the roster, manage the salary cap and contracts, trade with CPU teams, draft, sign free agents, and play out seasons, playoffs and league history.

**[Play it in your browser](https://kaheelkrowe.github.io/ROWELEAGUE/)**. There is nothing to install, and your saves stay in your browser.

![The playoff bracket](docs/screenshots/bracket.png)

| Dashboard | Trades |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Trade screen](docs/screenshots/trades.png) |

## Two versions, one game

| Version | Folder | Status |
|---|---|---|
| Web | [`web-version/`](web-version/) | Playable in the browser |
| Terminal | [`terminal-version/`](terminal-version/) | Complete and playable |

Both run the same game code. The terminal version is plain Python with no dependencies. The web version runs that same Python in the browser with [Pyodide](https://pyodide.org) (Python compiled to WebAssembly), so it needs no server and can be hosted for free. Only the screens are separate, written in plain HTML, CSS and JavaScript with no framework.

## What is in the game

- **Season:** 60 games per team on a dated schedule. A box-score engine decides each game from player stats, so results and stat lines come from the same simulation.
- **Playoffs:** 7 seeds per conference with a clickable bracket. You can open any series to see its games and box scores.
- **Money:** a $140M soft cap, a $165M luxury tax line, salary matching in trades, and a roster of 10 to 15 players.
- **Contracts:** players decide whether to sign based on your team's chances to win, their role and the money. A player who says no tells you what it would take, if anything.
- **Rosters:** a depth chart for any team shows who plays each position and for how many minutes. A League tab lists every player in the league, free agents included, with filters and sorting.
- **Trades:** players and draft picks, with each side's positional needs shown before and after the deal. CPU teams value deals by their own situation (rebuilding, contender and so on), protect their best young players, and send you offers.
- **Draft:** a lottery, two rounds, and your own picks. Pick a prospect or auto-pick.
- **Free agency:** day by day, with CPU teams signing players alongside you.
- **History:** season summaries, awards, All-League teams, stat leaders and payroll.
- **Difficulty:** Easy lets you pick any team. Normal limits you to the weaker half of the league. Hard limits you to the three weakest.

## Run it yourself

The web version has to be served over HTTP. From this folder:

```
python -m http.server 8000
```

Then open <http://localhost:8000/web-version/>.

The terminal version needs only Python 3:

```
cd terminal-version
python RLmenu.py
```

More detail is in [`web-version/README.md`](web-version/README.md) and [`terminal-version/README.md`](terminal-version/README.md).

## How it is checked

- 171 unit tests for the game engine (`terminal-version/RLtesting.py`) and 65 tests for the layer between the engine and the web page (`web-version/tests/`). The random number generator is seeded, so a failure can be repeated.
- Headless simulations of many seasons to check balance: league strength, how many different teams win titles, payrolls and the size of the free agent pool. These found real problems, such as superstars being too cheap to trade for and the free agent pool growing without limit, and both were fixed.
- The web version was run end to end in a headless browser: a full season, playoffs, draft, contracts, free agency and trades.

## How it was built

I designed the game and decided what went into it: the cap and tax rules, how players decide on contracts, how difficulty works, and what to cut (injuries and team budgets). Claude (Anthropic) wrote the code and explained it as we went. The code is organised into small modules (schedule, game engine, playoffs, draft, contracts, trades, awards, saving) so each part can be read and tested on its own.
