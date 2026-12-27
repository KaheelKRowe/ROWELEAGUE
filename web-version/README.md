# Rowe League: web version

Status: planned. Nothing is built yet.

The web version will be the same game as the [terminal version](../terminal-version/) in a browser.

## Goals

- Same rules and features as the terminal version: cap and tax, contracts and player willingness, drafting and pick trading, free agency, awards and history.
- Save and load from the browser.
- Replace the numbered terminal menus with screens for the roster, trades, draft board, standings and history.

## What is already prepared

- Saves are plain JSON, not Python-only data, so a save format the web version can read already exists.
- League history (awards, champions, season records) is stored as plain data.
- The rules are split into their own modules (cap and trades, contracts, draft, awards, saving). Printing and prompts are still mixed into some of them, such as the draft and the league simulation, so those will need separating first.

## Not decided yet

- The technology stack.
- Whether the game rules run in the browser or on a server.
