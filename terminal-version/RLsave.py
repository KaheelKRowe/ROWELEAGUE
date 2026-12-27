"""Saving and loading a game.

A save is a gzip-compressed JSON file. Instead of Python's pickle, which can run code when it loads a file,
this only ever rebuilds the game's own classes (the CLASSES list below), so a save file can't do anything else.
The same format can be read by a web version later.

How it works: every game object (league, team, player, box score...) is written once into a table and given an id.
Anywhere else it is used, only {"$ref": id} is written. That keeps shared objects shared: a player on a team's roster
and the same player in a box score are still one player after loading.
"""
import gzip
import json
import os
from collections import deque
from datetime import date, datetime

from RLcalendar import Calendar
from RLgame import BoxScore
from RLleague import League
from RLpicks import DraftPick
from RLplayer import Player, Rookie
from RLplayoffs import Playoffs, Series
from RLschedule import Game
from RLstats import StatLine
from RLteam import Team
from RLtrades import TradeOffer

SAVE_FORMAT = "rowe-league-save"
SAVE_VERSION = 1
SAVE_EXTENSION = ".rlsave"
SAVE_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saves")

# The only classes a save file is allowed to contain
CLASSES = {cls.__name__: cls for cls in (League, Team, Player, Rookie, Calendar, StatLine, Game, Playoffs, Series, BoxScore, TradeOffer, DraftPick)}


class SaveError(Exception):
    """Raised for a save file that can't be written or read."""


def _state_of(obj):
    """The attributes of a game object, whether it stores them in __dict__ or __slots__."""
    if hasattr(obj, "__dict__"):
        return dict(vars(obj))
    return {name: getattr(obj, name) for cls in type(obj).__mro__ for name in getattr(cls, "__slots__", ()) if hasattr(obj, name)}


def encode(league):
    """Turns the league into plain JSON-friendly data."""
    table = {}          # id -> {"class": name, "state": {...}}
    ids = {}            # python id() of an object -> our id
    queue = deque()
    keep_alive = []     # keeps objects from being garbage collected while their python id() is in use

    def ref(obj):
        key = id(obj)
        if key not in ids:
            if type(obj).__name__ not in CLASSES:
                raise SaveError(f"Can't save an object of type {type(obj).__name__}.")
            ids[key] = len(ids) + 1
            keep_alive.append(obj)
            queue.append(obj)
        return {"$ref": ids[key]}

    def enc(value):
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, (date, datetime)):
            return {"$date": value.isoformat()}
        if isinstance(value, list):
            return [enc(v) for v in value]
        if isinstance(value, tuple):
            return {"$tuple": [enc(v) for v in value]}
        if isinstance(value, dict):
            return {"$dict": [[enc(k), enc(v)] for k, v in value.items()]}
        return ref(value)

    root = ref(league)
    while queue:
        obj = queue.popleft()
        table[str(ids[id(obj)])] = {"class": type(obj).__name__, "state": {k: enc(v) for k, v in _state_of(obj).items()}}

    return {"root": root, "objects": table, "counters": {"player": Player.id_counter, "team": Team.id_counter}}


def decode(data):
    """Rebuilds the league from data made by encode()."""
    try:
        table = data["objects"]
        objects = {}
        for key, entry in table.items():
            cls = CLASSES.get(entry["class"])
            if cls is None:
                raise SaveError(f"Unknown object type in save: {entry['class']}")
            objects[key] = cls.__new__(cls)

        def dec(value):
            if isinstance(value, list):
                return [dec(v) for v in value]
            if isinstance(value, dict):
                if "$ref" in value:
                    return objects[str(value["$ref"])]
                if "$date" in value:
                    text = value["$date"]
                    return datetime.fromisoformat(text) if "T" in text else date.fromisoformat(text)
                if "$tuple" in value:
                    return tuple(dec(v) for v in value["$tuple"])
                if "$dict" in value:
                    return {dec(k): dec(v) for k, v in value["$dict"]}
                raise SaveError("Unrecognised data in save.")
            return value

        for key, entry in table.items():
            obj = objects[key]
            for name, value in entry["state"].items():
                setattr(obj, name, dec(value))

        Player.id_counter = max(Player.id_counter, data["counters"]["player"])
        Team.id_counter = max(Team.id_counter, data["counters"]["team"])
        league = objects[str(data["root"]["$ref"])]
    except SaveError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as error:
        raise SaveError(f"The save file is damaged ({error}).") from error
    if not isinstance(league, League):
        raise SaveError("The save file doesn't contain a league.")
    return league


def describe(league):
    """A short summary of a league, stored at the top of the save so the load screen can list it without reading everything."""
    team = league.user_team
    return {
        "team": team.team_name if team else None,
        "season": league.calendar.get_season_label(),
        "date": league.calendar.current_date.isoformat(),
        "phase": league.calendar.phase,
        "record": f"{team.wins}-{team.losses}" if team else "",
        "saved_at": datetime.now().isoformat(timespec="seconds"),
    }


def save_path(name, folder=SAVE_FOLDER):
    """The file for a save called `name`. Only letters, digits, spaces, dashes and underscores are kept in the file name."""
    clean = "".join(c for c in name.strip() if c.isalnum() or c in " -_").strip()
    if not clean:
        raise SaveError("Please use a name with at least one letter or number.")
    return os.path.join(folder, clean + SAVE_EXTENSION)


def dumps(league):
    """The save as bytes: gzip-compressed text, a summary line and then the game itself. The web version stores these bytes in the browser."""
    header = {"format": SAVE_FORMAT, "version": SAVE_VERSION, "summary": describe(league)}
    text = json.dumps(header) + "\n" + json.dumps(encode(league), separators=(",", ":"))
    return gzip.compress(text.encode("utf-8"), compresslevel=6)


def loads(blob):
    """Reads save bytes (see dumps) and returns the League."""
    try:
        text = gzip.decompress(blob).decode("utf-8")
        header_line, _, body = text.partition("\n")
        header = json.loads(header_line)
        if header.get("format") != SAVE_FORMAT:
            raise SaveError("That file isn't a Rowe League save.")
        if header.get("version", 0) > SAVE_VERSION:
            raise SaveError("That save was made by a newer version of the game.")
        data = json.loads(body)
    except (OSError, EOFError, ValueError) as error:
        raise SaveError(f"Couldn't read the save file ({error}).") from error
    return decode(data)


def save_game(league, path):
    """Writes the league to `path` (a .rlsave file). The first line holds a summary, the second the game itself."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    temporary = path + ".tmp"
    try:
        blob = dumps(league)
        with open(temporary, "wb") as handle:
            handle.write(blob)
        os.replace(temporary, path)   # the old save is only replaced once the new one is completely written
    except OSError as error:
        raise SaveError(f"Couldn't write the save file ({error}).") from error
    return path


def read_header(path):
    """The summary line of a save, without reading the whole game. Returns None if the file isn't a Rowe League save."""
    try:
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            header = json.loads(handle.readline())
        if header.get("format") == SAVE_FORMAT:
            return header
    except (OSError, ValueError, EOFError):
        pass
    return None


def load_game(path):
    """Reads a save file and returns the League."""
    try:
        with open(path, "rb") as handle:
            blob = handle.read()
    except FileNotFoundError as error:
        raise SaveError("That save file doesn't exist.") from error
    except OSError as error:
        raise SaveError(f"Couldn't read the save file ({error}).") from error
    return loads(blob)


def delete_save(path):
    """Deletes a save file."""
    try:
        os.remove(path)
    except OSError as error:
        raise SaveError(f"Couldn't delete the save: {error}")


def rename_save(path, new_name):
    """Renames a save. Returns the new path. Refuses to replace a different save that already has that name."""
    new_path = save_path(new_name, os.path.dirname(path))
    if os.path.normcase(new_path) == os.path.normcase(path):
        return path
    if os.path.exists(new_path):
        raise SaveError(f"A save called '{os.path.basename(new_path)[:-len(SAVE_EXTENSION)]}' already exists.")
    try:
        os.rename(path, new_path)
    except OSError as error:
        raise SaveError(f"Couldn't rename the save: {error}")
    return new_path


def list_saves(folder=SAVE_FOLDER):
    """[(name, path, summary)] for every save in the folder, newest first."""
    saves = []
    if os.path.isdir(folder):
        for filename in os.listdir(folder):
            if filename.endswith(SAVE_EXTENSION):
                path = os.path.join(folder, filename)
                header = read_header(path)
                if header:
                    saves.append((filename[:-len(SAVE_EXTENSION)], path, header.get("summary", {})))
    saves.sort(key=lambda s: s[2].get("saved_at", ""), reverse=True)
    return saves
