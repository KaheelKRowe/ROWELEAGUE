# Rowe League

Rowe League is a basketball general manager game. You run one team in a 24-team league: set the roster, work the trade market, manage contracts and the salary cap, draft, sign free agents, and play out seasons, playoffs and history.

This repository holds both versions of the project.

| Version | Folder | Status |
|---|---|---|
| Terminal (Python) | [`terminal-version/`](terminal-version/) | Complete and playable |
| Web | [`web-version/`](web-version/) | In progress: new game, season sim, roster, standings, schedule, saves |

## Try the terminal version

You need Python 3 and nothing else (standard library only).

```
cd terminal-version
python RLmenu.py
```

See [`terminal-version/README.md`](terminal-version/README.md) for how the game works, what is in it and how it is built.

## About the project

- Built by Kaheel Rowe as a portfolio project. The core architecture, logic, problem-solving, and feature design of this project were independently conceptualized and developed by me. AI tools were utilized strictly as a pair-programming aid for boilerplate structuring and debugging assistance.
- The terminal version is plain Python with no dependencies, and saves are plain JSON, which makes a web version practical.
- The terminal version has a unit test suite and headless season simulations that were used to check balance (league strength, parity, payroll, free agent pool) over 15-season runs.
