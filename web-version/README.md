# Rowe League: web version

The same game as the [terminal version](../terminal-version/), running in the browser with no server.

**Status:** complete. The whole game is playable on screens: new game, regular season, playoffs with a clickable bracket, draft, contracts, free agency, trades (with draft picks and CPU offers), stat leaders, team stats, award races, payroll and luxury tax, league history and awards. A simulation stops when a CPU team sends you an offer. Saves live in the browser and can be downloaded.

## How it works

The game rules are the Python files in `terminal-version/`, unchanged. The page runs them with [Pyodide](https://pyodide.org) (Python compiled to WebAssembly) inside a Web Worker, so a long simulation doesn't freeze the page. The screens are plain HTML, CSS and JavaScript with no build step and no framework.

```
index.html          the page
css/style.css       styling
js/app.js           the screens: asks the engine for data and draws it
js/engine.js        sends requests to the worker and returns the answers
js/worker.js        loads Pyodide and the Python files, runs requests
js/storage.js       saved games in the browser (IndexedDB)
engine/RLweb.py     the bridge: turns the game into plain JSON for the page
engine/modules.json which terminal-version files the worker loads
tests/              tests for the bridge
```

The page never contains game rules. It calls actions such as `roster`, `sim` or `box_score` on `RLweb.py` and draws the JSON that comes back.

## Run it locally

The page has to be served over HTTP (browsers block modules and workers from `file://`). From the **repository root**, not this folder:

```
python -m http.server 8000
```

Then open <http://localhost:8000/web-version/>. It must be the root because the worker loads the engine from `terminal-version/`. The first load downloads Pyodide (about 10 MB) from a CDN; the browser caches it after that.

## Tests

```
cd web-version
python -m unittest discover -s tests
```

## Hosting (GitHub Pages)

The site is static files, so any static host works. For GitHub Pages:

1. Push the repository to GitHub.
2. Repository Settings, Pages, Build and deployment: Source "Deploy from a branch", branch `main`, folder `/ (root)`.
3. After a minute the game is at `https://<user>.github.io/<repository>/`. The root `index.html` forwards to `web-version/`.

The worker loads the game files from `terminal-version/`, so deploy the whole repository, not just `web-version/`. Pyodide itself loads from the jsDelivr CDN and is cached by the browser after the first visit.

After you change a Python or JavaScript file, bump `VERSION` in `js/engine.js` so returning visitors fetch the new game files instead of cached ones.

## Notes

- A draft in progress can't be saved (the draft isn't part of a save file), so finish it in one sitting. Everything else can be saved at any time.
- The page autosaves a moment after each change (a sim, a trade, a signing), except while a draft is in progress. Each autosave replaces the last one, so use a named save to keep a point you want to return to.
- Saves are kept in the browser's own storage. Clearing site data deletes them, so use Download to keep a copy.
