# Rowe League: terminal version

A basketball general manager game that runs in the terminal. You pick a team and run it through as many seasons as you like.

Written in Python 3 using only the standard library. Developed and tested on Python 3.13.

## Run it

From this folder:

```
python RLmenu.py
```

The start screen lets you start a new game, load a save or quit.

## Run the tests

```
python -m unittest RLtesting
```

The tests seed the random number generator, so any failure can be repeated.

## How a season works

The game is driven by a calendar. Each phase has its own main-menu action.

| Phase | What happens |
|---|---|
| Regular Season | 60 games per team on a dated schedule. Sim to your next game, a week, 30 days, the last day before the trade deadline or the end of the season. A sim that would pass the deadline asks first, so it can't be missed by accident. |
| Trade Deadline | Trading closes. |
| Playoffs | 7 seeds per conference, a day-by-day bracket, sim by game, round or all at once. |
| Draft | Lottery, two rounds, then you decide on every player whose contract has run out. |
| Free Agency | Day by day, with CPU teams signing players alongside you. |

## What is in it

**Teams and games**
- 24 teams in two conferences, each with generated players, positions and archetypes.
- A box-score engine decides each game from player stats, so results and stat lines come from the same simulation.
- Season and playoff stats, box scores and stat leaders.

**Money**
- Soft salary cap ($140M) with a luxury tax line ($165M) and a tax rate on the excess.
- Trades over the cap have to match salaries. Rookies are exempt from the cap, and minimum contracts can always be signed.
- Roster limits: 10 players minimum to start a season, 15 maximum.

**Contracts**
- Contracts run down each season. You are warned about final-year players and must decide on every expired contract before free agency opens.
- Players decide whether to sign using a willingness model: how good the team is, the role he would have, and the money. A player who refuses tells you the salary he would take, if there is one.
- CPU teams are turned down by free agents in the same way.

**Trading**
- Trade players and draft picks with any CPU team. CPU teams value deals by their own tier (rebuilding, contender and so on), protect their best young players, and decline lopsided offers.
- Stars are valued far above their rating alone, so a superstar costs several good assets.
- CPU teams trade with each other and send you offers. Simulations stop on the day an offer arrives.

**Draft**
- A lottery for non-playoff teams, then round two in reverse order of record.
- CPU teams pick by a mix of current rating, potential and team need. You can pick yourself, pass or auto-pick.
- Each team owns picks for the next three drafts, and they can be traded.

**Free agency**
- Free agents sign day by day. Players nobody wants eventually retire, so the pool stays a sensible size.

**History**
- Season awards: MVP, Defensive Player of the Year, Rookie of the Year, Sixth Man, Finals MVP, three All-League teams and stat leaders.
- League history, award winners, most awards all-time and a view of the current award race.

**Saving**
- Numbered save slots with load, rename and delete, plus an autosave at each new season.
- Saves are gzip-compressed JSON, not Python pickle, because pickle can run code when it loads a file. Only a whitelist of the game's own classes can be loaded.

**Difficulty**
- Easy: choose any team. Normal: choose from the weakest half of the league. Hard: choose from the three weakest. Difficulty only decides which teams you can start with.

## Choices I made on purpose

- No injuries. I felt they would be tedious for the player.
- No team budget model. The cap and luxury tax already cover the money side.

## Files

| File | Purpose |
|---|---|
| `RLmenu.py` | Entry point |
| `RLui.py` | Every menu and everything that is printed |
| `RLleague.py` | The league: calendar-driven simulation, contracts rollover, free agency, offers |
| `RLteam.py` | Teams, cap rules, roster limits |
| `RLplayer.py` | Players and rookies, development, contract asks |
| `RLarchetypes.py` | Player archetypes |
| `RLgame.py` | The box-score game engine |
| `RLstats.py` | Stat lines |
| `RLschedule.py` | The dated 60-game schedule |
| `RLplayoffs.py` | The playoff bracket |
| `RLcalendar.py` | Calendar and phases |
| `RLtrades.py` | Trade rules, trade values, CPU trading |
| `RLpicks.py` | Draft picks and their value |
| `RLdraft.py` | Lottery, CPU picks and the user's draft screen |
| `RLcontracts.py` | The player willingness model |
| `RLawards.py` | Awards and history |
| `RLsave.py` | Save and load |
| `RLdifficulty.py` | Difficulty levels |
| `RLdata.py` | Team names and roster blueprints |
| `RLtesting.py` | Unit tests |

## Design notes

- Game state is plain data (teams, players, picks, history), which is what lets a save be stored as JSON instead of pickle.
- Modules that would import each other in a circle are kept apart on purpose. `RLpicks.py` and `RLcontracts.py` import nothing from the other game files for that reason.
- Balance was checked with headless 15-season simulations: league strength stays steady, parity stays reasonable, payroll and the free agent pool stay bounded.
