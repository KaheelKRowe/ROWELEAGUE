# Rowe League: web version

The same game as the [terminal version](../terminal-version/), running in the browser with no server.

**Status:** second slice done. You can play a full season and offseason on screens: start a game (Easy, Normal or Hard), simulate the regular season, play the playoffs, run the draft, re-sign or release your players, sign free agents and move into the next season. Trades and CPU offers are not built as screens yet. A "skip the offseason" button plays the offseason automatically if you want it.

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

## Hosting

Any static host works. For GitHub Pages: repository Settings, Pages, deploy from the `main` branch, root folder. The game is then at `https://<user>.github.io/roweleague/web-version/`.

## Notes

- A draft in progress can't be saved (the draft isn't part of a save file), so finish it in one sitting. Everything else can be saved at any time.
- The page autosaves when a new season starts.

## Next

1. Trades, CPU offers and draft picks (and stopping simulations when an offer arrives).
2. History and awards, polish, deployment.
