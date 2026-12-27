# Rowe League

Rowe League is a basketball general manager game. You run one team in a 24-team league: set the roster, work the trade market, manage contracts and the salary cap, draft, sign free agents, and play out seasons, playoffs and history.

This repository holds both versions of the project.

| Version | Folder | Status |
|---|---|---|
| Terminal (Python) | [`terminal-version/`](terminal-version/) | Complete and playable |
| Web | [`web-version/`](web-version/) | Playable in the browser (no install, no server) |

## Try the terminal version

You need Python 3 and nothing else (standard library only).

```
cd terminal-version
python RLmenu.py
```

See [`terminal-version/README.md`](terminal-version/README.md) for how the game works, what is in it and how it is built.

## Play the web version

Serve the repository root and open the web version (the page has to be served over HTTP, not opened as a file):

```
python -m http.server 8000
```

Then open <http://localhost:8000/web-version/>. See [`web-version/README.md`](web-version/README.md) for how it works and how to host it free on GitHub Pages.

## About the project

- Built by Kaheel Rowe as a portfolio project, with Claude (Anthropic) writing and explaining the code while I directed what got built.
- The terminal version is plain Python with no dependencies, and saves are plain JSON, which makes a web version practical.
- The terminal version has a unit test suite and headless season simulations that were used to check balance (league strength, parity, payroll, free agent pool) over 15-season runs.
