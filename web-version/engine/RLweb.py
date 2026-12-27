"""The bridge between the game engine and the web page.

The page talks to this file through one function, call(name, args_json). Every API function below takes plain
values and returns plain data (dicts, lists, strings, numbers), so the page never touches a game object and the
engine never prints to a screen. Whatever the engine prints while an action runs is collected into "log".

Each call returns JSON text: {"ok": true, "data": ..., "log": [...]} or {"ok": false, "error": "..."}.

Add this file's folder and the terminal-version folder to the Python path, then import RLweb.
"""
import base64
import builtins
import contextlib
import io
import json
import traceback

import RLsave
import RLui
from RLdifficulty import DIFFICULTIES
from RLleague import League
from RLteam import MAX_ROSTER, MIN_ROSTER

league = None      # the game being played
candidate = None   # a league that has been generated but whose team hasn't been chosen yet

# Slice 1 has no offers screen yet, so a CPU trade offer shouldn't stop a simulation. The trades update turns this on.
STOP_ON_OFFERS = False


class ApiError(Exception):
    """A problem the player should see, such as asking for something the game phase doesn't allow."""


def _need_game():
    if league is None:
        raise ApiError("No game is loaded.")
    return league


def _team(team_id):
    game = _need_game()
    team = next((t for t in game.teams if t.team_id == team_id), None)
    if team is None:
        raise ApiError("That team doesn't exist.")
    return team


# ---------------------------------------------------------------------------
# Starting a game
# ---------------------------------------------------------------------------

def new_league():
    """Generates a new random league and returns who can be picked at each difficulty."""
    global candidate
    candidate = League()
    candidate.stop_on_offers = STOP_ON_OFFERS
    teams = sorted(candidate.teams, key=lambda t: t.team_id)
    return {
        "teams": [{"id": t.team_id, "name": t.team_name, "conference": t.conference, "division": t.division,
                   "ovr": round(t.get_average_overall(), 1)} for t in teams],
        "pools": {level: [t.team_id for t in candidate.starting_teams(level)] for level in DIFFICULTIES},
        "difficulties": dict(DIFFICULTIES),
    }


def choose_team(team_id, difficulty):
    """Starts the game with the chosen team. Only teams allowed at that difficulty can be chosen."""
    global league, candidate
    if candidate is None:
        raise ApiError("Generate a league first.")
    if difficulty not in DIFFICULTIES:
        raise ApiError("Unknown difficulty.")
    team = next((t for t in candidate.starting_teams(difficulty) if t.team_id == team_id), None)
    if team is None:
        raise ApiError(f"That team isn't available on {difficulty}.")
    candidate.user_team = team
    candidate.difficulty = difficulty
    league, candidate = candidate, None
    return state()


# ---------------------------------------------------------------------------
# The current state of the game
# ---------------------------------------------------------------------------

def state():
    """What the header and the dashboard show."""
    game = _need_game()
    team = game.user_team
    cal = game.calendar
    banners = []
    notice = RLui.contracts_banner(game)
    if notice:
        banners.append(notice)
    if cal.phase in ("Draft", "Free Agency") and team.roster_count() < MIN_ROSTER:
        banners.append(f"Roster: {team.roster_count()} players. You need at least {MIN_ROSTER} before the season starts.")
    games = game.get_team_schedule(team)
    return {
        "team": {"id": team.team_id, "name": team.team_name, "conference": team.conference, "division": team.division,
                 "wins": team.wins, "losses": team.losses, "ovr": round(team.get_average_overall(), 1)},
        "date": cal.current_date.strftime("%B %d, %Y"),
        "iso_date": cal.current_date.isoformat(),
        "phase": cal.phase,
        "season_label": cal.get_season_label(),
        "season": game.season,
        "difficulty": game.difficulty,
        "next": RLui.next_milestone(game),
        "action": RLui.phase_action(game)[0],
        "can_sim": cal.phase in ("Regular Season", "Trade Deadline"),
        "can_sim_to_deadline": cal.phase == "Regular Season",
        "games_left": sum(1 for g in games if g.winner is None),
        "payroll": team.total_payroll(),
        "cap": team.salary_cap,
        "cap_text": game.cap_status(team),
        "roster_count": team.roster_count(),
        "min_roster": MIN_ROSTER,
        "max_roster": MAX_ROSTER,
        "banners": banners,
        "offers": len(game.pending_offers),
        "champions": list(game.champions),
    }


def teams():
    """Every team, for the team picker on the roster screen."""
    game = _need_game()
    return [{"id": t.team_id, "name": t.team_name, "wins": t.wins, "losses": t.losses, "ovr": round(t.get_average_overall(), 1),
             "user": t is game.user_team} for t in sorted(game.teams, key=lambda t: t.team_name)]


def roster(team_id=None):
    """A team's players with this season's averages. Defaults to the user's team."""
    game = _need_game()
    team = _team(team_id) if team_id else game.user_team
    players = []
    for p in team.roster:
        st = p.season_stats
        players.append({
            "id": p.player_id, "name": f"{p.player_first} {p.player_last}", "position": p.position_label, "age": p.age,
            "ovr": p.overall, "archetype": p.archetype, "potential": p.get_potential_grade(), "salary": p.salary,
            "years": p.contract_years, "expired": p.contract_years <= 0, "minutes": p.minutes,
            "games": st.games, "ppg": round(st.per_game("pts"), 1), "rpg": round(st.per_game("reb"), 1), "apg": round(st.per_game("ast"), 1),
        })
    return {
        "team": {"id": team.team_id, "name": team.team_name, "conference": team.conference, "division": team.division,
                 "ovr": round(team.get_average_overall(), 1), "payroll": team.active_payroll(), "dead_cap": team.dead_cap,
                 "cap_text": game.cap_status(team), "wins": team.wins, "losses": team.losses, "is_user": team is game.user_team},
        "players": players,
    }


def standings():
    """Standings by conference and division."""
    game = _need_game()
    conferences = []
    for conference, divisions in (("Eastern", ("Atlantic", "Central", "Southeast")), ("Western", ("Northwest", "Pacific", "Southwest"))):
        rows = []
        for division in divisions:
            members = sorted((t for t in game.teams if t.conference == conference and t.division == division), key=lambda t: t.win_pct, reverse=True)
            teams_data = []
            for t in members:
                played = t.wins + t.losses
                teams_data.append({"id": t.team_id, "name": t.team_name, "wins": t.wins, "losses": t.losses, "pct": round(t.win_pct, 3),
                                   "diff": round((t.points_for - t.points_against) / played, 1) if played else 0.0,
                                   "user": t is game.user_team})
            rows.append({"division": division, "teams": teams_data})
        conferences.append({"conference": conference, "divisions": rows})
    return {"conferences": conferences}


def schedule():
    """The user's recent results and upcoming games. "index" identifies a played game for box_score()."""
    game = _need_game()
    user = game.user_team
    all_games = game.get_team_schedule(user)

    def row(index, g):
        item = {"index": index, "date": g.date.strftime("%b %d"), "home": g.home is user, "opponent": g.opponent_of(user).team_name, "played": g.winner is not None}
        if g.winner is not None:
            item["win"] = g.winner is user
            item["score"] = g.box.score_text() if g.box else ""
        return item

    played = [row(i, g) for i, g in enumerate(all_games) if g.winner is not None]
    upcoming = [row(i, g) for i, g in enumerate(all_games) if g.winner is None]
    return {"played": played[-15:][::-1], "upcoming": upcoming[:15], "wins": user.wins, "losses": user.losses, "left": len(upcoming)}


def _box_team(box, team, score):
    lines = sorted(box.lines[team.team_id], key=lambda pl: pl[1].min, reverse=True)
    rows = []
    totals = {"min": 0, "pts": 0, "reb": 0, "ast": 0, "stl": 0, "blk": 0, "tov": 0, "fgm": 0, "fga": 0, "tpm": 0, "tpa": 0, "ftm": 0, "fta": 0}
    for player, line in lines:
        for key in totals:
            totals[key] += getattr(line, key)
        rows.append({"name": f"{player.player_first[0]}. {player.player_last}", "pos": player.position, "min": round(line.min), "pts": line.pts,
                     "reb": line.reb, "ast": line.ast, "stl": line.stl, "blk": line.blk, "tov": line.tov,
                     "fg": f"{line.fgm}-{line.fga}", "tp": f"{line.tpm}-{line.tpa}", "ft": f"{line.ftm}-{line.fta}"})
    total_row = {"name": "Team", "pos": "", "min": round(totals["min"]), "pts": totals["pts"], "reb": totals["reb"], "ast": totals["ast"],
                 "stl": totals["stl"], "blk": totals["blk"], "tov": totals["tov"],
                 "fg": f"{totals['fgm']}-{totals['fga']}", "tp": f"{totals['tpm']}-{totals['tpa']}", "ft": f"{totals['ftm']}-{totals['fta']}"}
    return {"team": team.team_name, "score": score, "players": rows, "total": total_row}


def box_score(index):
    """The box score of one of the user's played games (an index from schedule())."""
    game = _need_game()
    games = game.get_team_schedule(game.user_team)
    if not 0 <= index < len(games) or games[index].box is None:
        raise ApiError("That game hasn't been played.")
    g = games[index]
    box = g.box
    return {"date": g.date.strftime("%B %d"), "result": box.score_text(), "away": _box_team(box, box.away, box.away_score),
            "home": _box_team(box, box.home, box.home_score)}


# ---------------------------------------------------------------------------
# Playing
# ---------------------------------------------------------------------------

SIM_MODES = ("game", "week", "month", "deadline", "season")


def sim(mode):
    """Simulates part of the regular season. The engine's own report of what happened comes back in "log"."""
    game = _need_game()
    if mode not in SIM_MODES:
        raise ApiError("Unknown simulation length.")
    if game.calendar.phase not in ("Regular Season", "Trade Deadline"):
        raise ApiError("Games are only played during the regular season.")
    if mode == "deadline" and game.calendar.phase != "Regular Season":
        raise ApiError("The trade deadline has already passed.")
    game.sim_regular_season(mode)
    return state()


def _auto_input(prompt=""):
    """Answers the engine's prompts during the quick offseason: don't show every pick, and auto-pick for the user."""
    return "n" if "show every pick" in str(prompt).lower() else "4"


def quick_offseason():
    """A stand-in until the page has screens for the playoffs, draft and free agency (the next updates). It plays the playoffs,
    auto-picks in the draft, re-signs the user's players who are willing, fills the roster and runs free agency to the end."""
    game = _need_game()
    if game.calendar.phase in ("Regular Season", "Trade Deadline"):
        raise ApiError("Finish the regular season first.")
    real_input = builtins.input
    builtins.input = _auto_input
    try:
        if game.calendar.phase == "Playoffs":
            if game.playoffs is None:
                game.start_playoffs()
            game.sim_playoffs("all")
            while game.calendar.phase == "Playoffs":
                game.advance_day(False)
        if game.calendar.phase == "Draft":
            if not game.draft_done:
                game.run_draft()
            game.auto_resolve_user_contracts()
            game.auto_fill_user_roster()
            while game.calendar.phase == "Draft":
                game.advance_day(False)
        game.auto_fill_user_roster()
        previous_label = game.calendar.get_season_label()
        while game.calendar.phase == "Free Agency":
            game.cpu_free_agency_day()
            previous_label = game.calendar.get_season_label()
            game.advance_day(False)
        game.end_of_season(previous_label)
    finally:
        builtins.input = real_input
    return state()


# ---------------------------------------------------------------------------
# Saving. The page keeps the bytes (as base64 text) in the browser's storage.
# ---------------------------------------------------------------------------

def export_save():
    game = _need_game()
    return {"data": base64.b64encode(RLsave.dumps(game)).decode("ascii"), "summary": RLsave.describe(game)}


def import_save(data):
    global league, candidate
    try:
        loaded = RLsave.loads(base64.b64decode(data))
    except (RLsave.SaveError, ValueError) as error:
        raise ApiError(str(error))
    loaded.stop_on_offers = STOP_ON_OFFERS
    league, candidate = loaded, None
    return state()


def save_summary(data):
    """The summary line stored at the top of a save, without loading the game."""
    import gzip
    try:
        header = json.loads(gzip.decompress(base64.b64decode(data)).decode("utf-8").partition("\n")[0])
    except (OSError, ValueError, EOFError):
        raise ApiError("That file isn't a Rowe League save.")
    if header.get("format") != RLsave.SAVE_FORMAT:
        raise ApiError("That file isn't a Rowe League save.")
    return header.get("summary", {})


# ---------------------------------------------------------------------------
# The one door the page uses
# ---------------------------------------------------------------------------

API = {fn.__name__: fn for fn in (new_league, choose_team, state, teams, roster, standings, schedule, box_score, sim,
                                  quick_offseason, export_save, import_save, save_summary)}


def call(name, args_json="[]"):
    """Runs one API function. Returns JSON text, always: {"ok": true, "data": ..., "log": [...]} or {"ok": false, "error": ...}."""
    printed = io.StringIO()
    try:
        function = API.get(name)
        if function is None:
            raise ApiError(f"Unknown action: {name}")
        with contextlib.redirect_stdout(printed):
            data = function(*json.loads(args_json))
        result = {"ok": True, "data": data}
    except ApiError as error:
        result = {"ok": False, "error": str(error)}
    except Exception as error:   # a bug: show it to the player without taking the page down
        result = {"ok": False, "error": f"Something went wrong: {error}", "trace": traceback.format_exc()}
    result["log"] = [line.strip() for line in printed.getvalue().splitlines() if line.strip()]
    return json.dumps(result)
