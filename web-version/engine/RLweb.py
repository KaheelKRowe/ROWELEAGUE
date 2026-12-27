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

import RLawards
import RLpicks
import RLsave
import RLui
from RLcontracts import ContractsPending, evaluate_offer, min_acceptable_salary, motivation_text
from RLdifficulty import DIFFICULTIES
from RLdraft import Draft
from RLleague import League
from RLteam import MAX_ROSTER, MIN_ROSTER, POSITIONS, SALARY_CAP, TAX_LINE, TAX_RATE, RosterTooSmall, Team
from RLtrades import Trade, calculate_trade_value, is_trading_open

league = None      # the game being played
candidate = None   # a league that has been generated but whose team hasn't been chosen yet
draft = None       # the draft in progress (or just finished). It isn't part of a save, so saving waits until it is over.
draft_year = None  # the year that draft belongs to, so an old draft is dropped when the next season begins

# A simulation stops on the day a CPU team sends you a trade offer, so you get a chance to answer it.
STOP_ON_OFFERS = True


class ApiError(Exception):
    """A problem the player should see, such as asking for something the game phase doesn't allow."""


def _need_game():
    global draft
    if league is None:
        raise ApiError("No game is loaded.")
    if draft is not None and draft_year != league.calendar.get_draft_year():
        draft = None    # last season's draft is over: the next one starts fresh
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
    global league, candidate, draft
    if candidate is None:
        raise ApiError("Generate a league first.")
    if difficulty not in DIFFICULTIES:
        raise ApiError("Unknown difficulty.")
    team = next((t for t in candidate.starting_teams(difficulty) if t.team_id == team_id), None)
    if team is None:
        raise ApiError(f"That team isn't available on {difficulty}.")
    candidate.user_team = team
    candidate.difficulty = difficulty
    league, candidate, draft = candidate, None, None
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
    days_left = game.days_to_deadline()
    if days_left is not None and days_left <= 1:
        banners.append(f"Today is the last day to make trades. The trade deadline is {cal.trade_deadline.strftime('%B %d')}, and the next day passes it.")
    elif days_left is not None and days_left <= 7:
        banners.append(f"The trade deadline is in {days_left} days ({cal.trade_deadline.strftime('%B %d')}). Trading closes until the next draft.")
    games = game.get_team_schedule(team)
    game.expire_offers()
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
        "can_sim_to_deadline": cal.phase == "Regular Season" and game.days_to_deadline() > 1,
        "days_to_deadline": game.days_to_deadline(),
        "deadline": cal.trade_deadline.strftime("%B %d"),
        "games_left": sum(1 for g in games if g.winner is None),
        "payroll": team.total_payroll(),
        "cap": team.salary_cap,
        "cap_text": game.cap_status(team),
        "roster_count": team.roster_count(),
        "min_roster": MIN_ROSTER,
        "max_roster": MAX_ROSTER,
        "banners": banners,
        "offers": len(game.pending_offers) if is_trading_open(game) else 0,
        "trading_open": is_trading_open(game),
        "draft_done": game.draft_done,
        "expired": len(game.expired_players(team)),
        "champions": list(game.champions),
    }


def set_stop_on_offers(value):
    """Whether simulations stop on the day a CPU team sends you a trade offer. Applies to the game in progress and to later games."""
    global STOP_ON_OFFERS
    STOP_ON_OFFERS = bool(value)
    for game in (league, candidate):
        if game is not None:
            game.stop_on_offers = STOP_ON_OFFERS
    return {"stop_on_offers": STOP_ON_OFFERS}


def teams():
    """Every team, for the team picker on the roster screen."""
    game = _need_game()
    return [{"id": t.team_id, "name": t.team_name, "wins": t.wins, "losses": t.losses, "ovr": round(t.get_average_overall(), 1),
             "user": t is game.user_team, "tier": None if t is game.user_team else t.tier} for t in sorted(game.teams, key=lambda t: t.team_name)]


def roster(team_id=None):
    """A team's players with this season's averages. Defaults to the user's team."""
    game = _need_game()
    team = _team(team_id) if team_id else game.user_team
    players = []
    for p in team.roster:
        st = p.season_stats
        players.append({
            "id": p.player_id, "name": f"{p.player_first} {p.player_last}", "position": p.position_label, "age": p.age,
            "ovr": p.overall, "archetype": p.archetype, "potential": p.get_potential_grade(), "pot_rank": _pot_rank(p), "salary": p.salary,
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


def _pot_rank(player):
    """Potential grades as a number (D=0 up to S=4) so a list can be sorted by potential and not alphabetically."""
    return "DCBAS".index(player.get_potential_grade())


def _depth_numbers(players):
    """How many players' worth of depth a group of players gives at each position, and which positions are short (under two)."""
    depth = {pos: Team.depth_of(players, pos) for pos in POSITIONS}
    return {"depth": depth, "needs": [pos for pos in POSITIONS if depth[pos] < 2]}


def depth_chart(team_id=None):
    """Who plays each position on a team and how many of the 48 minutes they get there. Defaults to the user's team."""
    game = _need_game()
    team = _team(team_id) if team_id else game.user_team
    chart = team.depth_chart()
    positions = []
    for pos in POSITIONS:
        rows = []
        for rank, (p, minutes, rating, own) in enumerate(chart[pos]):
            rows.append({"id": p.player_id, "name": f"{p.player_first} {p.player_last}", "age": p.age, "ovr": p.overall, "rating": rating,
                         "own": own, "listed": p.position_label, "minutes": round(minutes, 1), "role": "Starter" if rank == 0 else ("Backup" if rank == 1 else "Reserve")})
        positions.append({"position": pos, "players": rows})
    shown = {row["id"] for entry in positions for row in entry["players"]}
    out = [{"id": p.player_id, "name": f"{p.player_first} {p.player_last}", "position": p.position_label, "ovr": p.overall, "age": p.age}
           for p in sorted(team.roster, key=lambda p: -p.overall) if p.player_id not in shown]
    numbers = _depth_numbers(team.roster)
    for entry in positions:
        entry["depth"] = numbers["depth"][entry["position"]]
        entry["need"] = entry["position"] in numbers["needs"]
    return {"team": {"id": team.team_id, "name": team.team_name, "is_user": team is game.user_team}, "positions": positions, "out": out,
            "needs": numbers["needs"]}


def league_players():
    """Every player in the league, with his team (or "Free agent"), for the all-players list."""
    game = _need_game()
    rows = []

    def add(p, team):
        st = p.season_stats
        rows.append({"id": p.player_id, "name": f"{p.player_first} {p.player_last}", "team": team.team_name if team else "Free agent",
                     "team_id": team.team_id if team else None, "user": team is game.user_team, "position": p.position_label,
                     "age": p.age, "ovr": p.overall, "potential": p.get_potential_grade(), "pot_rank": _pot_rank(p), "archetype": p.archetype,
                     "salary": p.salary, "years": p.contract_years, "games": st.games,
                     "ppg": round(st.per_game("pts"), 1), "rpg": round(st.per_game("reb"), 1), "apg": round(st.per_game("ast"), 1)})

    for team in game.teams:
        for p in team.roster:
            add(p, team)
    for p in game.free_agents:
        add(p, None)
    return {"players": rows, "teams": [t.team_name for t in sorted(game.teams, key=lambda t: t.team_name)]}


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


def _box_data(box, date_text):
    return {"date": date_text, "result": box.score_text(), "away": _box_team(box, box.away, box.away_score),
            "home": _box_team(box, box.home, box.home_score)}


def box_score(index):
    """The box score of one of the user's played games (an index from schedule())."""
    game = _need_game()
    games = game.get_team_schedule(game.user_team)
    if not 0 <= index < len(games) or games[index].box is None:
        raise ApiError("That game hasn't been played.")
    return _box_data(games[index].box, games[index].date.strftime("%B %d"))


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


def sim_check(mode):
    """Whether a simulation of this length would pass the trade deadline, and how many days are left before it."""
    game = _need_game()
    if mode not in SIM_MODES:
        raise ApiError("Unknown simulation length.")
    days = game.days_to_deadline()
    return {"crosses": game.sim_crosses_deadline(mode), "days_to_deadline": days, "last_day": days is not None and days <= 1,
            "deadline": game.calendar.trade_deadline.strftime("%B %d")}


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
# Playoffs
# ---------------------------------------------------------------------------

def _series_data(series, playoffs, round_index=0, series_index=0):
    def side(team):
        return {"id": team.team_id, "name": team.team_name, "seed": playoffs.seed_of(team) if series.conference else None,
                "user": team is league.user_team}
    return {"team1": side(series.team1), "team2": side(series.team2), "wins1": series.wins1, "wins2": series.wins2,
            "winner": series.winner.team_id if series.winner else None, "status": series.score_text() if (series.wins1 or series.wins2) else "not started",
            "user": series.involves(league.user_team), "round": round_index, "index": series_index, "games": len(series.boxes), "conference": series.conference}


def playoffs():
    """The seeds, every round so far and the champion. Starts the bracket the first time it is asked for during the playoffs."""
    game = _need_game()
    if game.playoffs is None:
        if game.calendar.phase != "Playoffs":
            raise ApiError("The playoffs are not open.")
        game.start_playoffs()
    bracket = game.playoffs
    seeds = {conf: [{"seed": i, "id": t.team_id, "name": t.team_name, "wins": t.wins, "losses": t.losses, "user": t is game.user_team}
                    for i, t in enumerate(order, start=1)]
             for conf, order in (("Eastern", bracket.eastern_seeds), ("Western", bracket.western_seeds))}
    mine = bracket.series_for(game.user_team)
    return {
        "seeds": seeds,
        "rounds": [{"name": r[0].round_name, "series": [_series_data(x, bracket, ri, si) for si, x in enumerate(r)]} for ri, r in enumerate(bracket.rounds)],
        "current_round": bracket.current_round_name if bracket.rounds else None,
        "complete": bracket.is_complete,
        "champion": bracket.champion.team_name if bracket.champion else None,
        "user_champion": bracket.champion is game.user_team if bracket.champion else False,
        "your_series": mine.score_text() if mine and (mine.wins1 or mine.wins2) else ("your series hasn't started" if mine else None),
        "in_playoffs": mine is not None,
        "phase": game.calendar.phase,
    }


def _series(round_index, series_index):
    game = _need_game()
    try:
        return game.playoffs.rounds[round_index][series_index]
    except (AttributeError, IndexError, TypeError):
        raise ApiError("That series doesn't exist.")


def series_games(round_index, series_index):
    """Game by game results of one series."""
    series = _series(round_index, series_index)
    return {"round": series.round_name, "team1": series.team1.team_name, "team2": series.team2.team_name, "status": series.score_text(),
            "games": [{"n": n, "home": b.home.team_name, "away": b.away.team_name, "score": b.score_text(), "winner": b.winner.team_name}
                      for n, b in enumerate(series.boxes, start=1)]}


def series_box(round_index, series_index, game_number):
    """The box score of one playoff game."""
    series = _series(round_index, series_index)
    if not 1 <= game_number <= len(series.boxes):
        raise ApiError("That game hasn't been played.")
    return _box_data(series.boxes[game_number - 1], f"{series.round_name}, game {game_number}")


def sim_playoffs(mode):
    """Plays part of the playoffs: a day of games, the rest of the round, up to the Finals, or all of it."""
    game = _need_game()
    if mode not in ("game", "round", "finals", "all"):
        raise ApiError("Unknown simulation length.")
    if game.calendar.phase != "Playoffs":
        raise ApiError("The playoffs are not open.")
    if game.playoffs is None:
        game.start_playoffs()
    if game.playoffs.is_complete:
        raise ApiError("The playoffs are over.")
    game.sim_playoffs(mode)
    return state()


def finish_playoffs():
    """Moves from the end of the playoffs to the draft."""
    game = _need_game()
    if game.calendar.phase != "Playoffs":
        raise ApiError("The playoffs are not open.")
    if game.playoffs is None or not game.playoffs.is_complete:
        raise ApiError("The playoffs aren't finished yet.")
    while game.calendar.phase == "Playoffs":
        game.advance_day(False)
    return state()


# ---------------------------------------------------------------------------
# The draft
# ---------------------------------------------------------------------------

def _rookie_row(player):
    return {"id": player.player_id, "name": f"{player.player_first} {player.player_last}", "position": player.position_label, "age": player.age,
            "ovr": player.overall, "potential": player.get_potential_grade(), "pot_value": player.potential, "archetype": player.archetype}


def _need_draft():
    game = _need_game()
    if game.calendar.phase != "Draft":
        raise ApiError("The draft isn't open.")
    return game


def _progress_draft():
    """CPU teams pick until it is the user's turn. When the last pick is made, the draft is wrapped up."""
    game = league
    draft.pick_log = []   # "picks since your last turn" starts over after each move of yours
    draft.run_cpu_picks()
    if draft.is_over and not game.draft_done:
        draft.finish()
        game.draft_done = True
        game.ensure_draft_picks()


def draft_status():
    """Where the draft stands: whose turn it is, the picks made, the prospects left and your picks to come."""
    game = _need_draft()
    user = game.user_team
    info = {"phase": game.calendar.phase, "done": game.draft_done, "started": draft is not None, "year": game.calendar.get_draft_year(),
            "roster_count": user.roster_count(), "max_roster": MAX_ROSTER,
            # players whose contracts have run out may leave, so the needs count only the players still under contract
            "needs": _depth_numbers([p for p in user.roster if p.contract_years > 0])}
    if draft is None:
        return info
    on_clock = draft.team_on_clock()
    info.update({
        "total_picks": draft.total_picks, "current_pick": min(draft.current_pick, draft.total_picks),
        "pick_label": draft.pick_label() if not draft.is_over else None,
        "on_clock": on_clock.team_name if on_clock else None,
        "your_turn": on_clock is user,
        "your_picks": [i + 1 for i, t in enumerate(draft.draft_order) if t is user and i + 1 >= draft.current_pick],
        "lottery": [t.team_name for t in draft.slots_top()],
        "recent": list(draft.pick_log),
        "picks": [{"pick": n, "team": t.team_name, "player": _rookie_row(r), "salary": r.salary, "user": t is user, "kept": r in t.roster}
                  for (n, t, r) in draft.picks_made],
        "prospects": [_rookie_row(r) for r in sorted(draft.rookie_pool, key=lambda r: r.overall, reverse=True)],
        "signable": [{"id": p.player_id, "name": f"{p.player_first} {p.player_last}", "ovr": p.overall, "salary": p.salary,
                      "position": p.position_label} for p in user.roster if p.contract_years > 0],
    })
    return info


def draft_start():
    """Runs the lottery and the draft up to the user's first pick."""
    global draft, draft_year
    game = _need_draft()
    if game.draft_done:
        raise ApiError("The draft is already finished.")
    if draft is not None:
        raise ApiError("The draft has already started.")
    draft = Draft(game)
    draft_year = game.calendar.get_draft_year()
    draft.show_all = False
    draft.begin()
    _progress_draft()
    return draft_status()


def _need_turn():
    _need_draft()
    if draft is None or draft.is_over:
        raise ApiError("There is no pick to make.")
    if draft.team_on_clock() is not league.user_team:
        raise ApiError("It isn't your turn.")


def draft_pick(player_id, sign=True):
    """Takes a prospect with your pick. sign=False sends him to free agency instead of signing him."""
    _need_turn()
    rookie = next((r for r in draft.rookie_pool if r.player_id == player_id), None)
    if rookie is None:
        raise ApiError("That player isn't available.")
    if draft.take_for_user(rookie, sign) == "no_room":
        raise ApiError(f"Your roster is full ({MAX_ROSTER} players under contract). Release a player first, or send him to free agency.")
    _progress_draft()
    return draft_status()


def draft_auto():
    """Takes the best available prospect for your team and signs him."""
    _need_turn()
    best = draft.best_available(league.user_team)
    if best is None:
        draft.pass_for_user()
    elif draft.take_for_user(best, True) == "no_room":
        raise ApiError(f"Your roster is full ({MAX_ROSTER} players under contract). Release a player first.")
    _progress_draft()
    return draft_status()


def draft_pass():
    _need_turn()
    draft.pass_for_user()
    _progress_draft()
    return draft_status()


def release_player(player_id):
    """Releases one of your players with a contract. His salary stays on your cap as dead money."""
    game = _need_game()
    if game.calendar.phase not in ("Draft", "Free Agency"):
        raise ApiError("Players can only be released in the draft and free agency phases.")
    team = game.user_team
    player = next((p for p in team.roster if p.player_id == player_id and p.contract_years > 0), None)
    if player is None:
        raise ApiError("That player isn't on your roster under contract.")
    team.remove_player(player.player_id)
    game.free_agents.append(player)
    game.refresh_minutes(team)
    print(f"Released {player.player_first} {player.player_last}. His ${player.salary:,} stays on your cap as dead money.")
    return state()


# ---------------------------------------------------------------------------
# Contracts (re-signing your players)
# ---------------------------------------------------------------------------

def _contract_row(player):
    if player.asking_salary is None:
        player.set_asking_contract()
    return {"id": player.player_id, "name": f"{player.player_first} {player.player_last}", "position": player.position_label, "age": player.age,
            "ovr": player.overall, "potential": player.get_potential_grade(), "salary": player.salary, "years_left": player.contract_years,
            "ask_salary": player.asking_salary, "ask_years": player.asking_years, "motivation": motivation_text(player)}


def contracts():
    """Your players whose contracts have run out (they need a decision) and those in their last year."""
    game = _need_game()
    team = game.user_team
    key = lambda p: -p.overall
    return {"expired": [_contract_row(p) for p in sorted(game.expired_players(team), key=key)],
            "final_year": [_contract_row(p) for p in sorted(game.final_year_players(team), key=key)],
            "payroll": team.total_payroll(), "cap": team.salary_cap, "tax_line": RLui.TAX_LINE, "roster_count": team.roster_count(),
            "max_roster": MAX_ROSTER, "phase": game.calendar.phase}


def _expired_player(player_id):
    game = _need_game()
    player = next((p for p in game.expired_players(game.user_team) if p.player_id == player_id), None)
    if player is None:
        raise ApiError("That player's contract hasn't run out.")
    if player.asking_salary is None:
        player.set_asking_contract()
    return player


def contract_offer(player_id, salary, years):
    """Offers an expired player a new contract. He accepts or explains why not."""
    player = _expired_player(player_id)
    game, team = league, league.user_team
    if not isinstance(salary, (int, float)) or not isinstance(years, int) or salary < 500_000 or not 1 <= years <= 5:
        raise ApiError("That isn't a valid offer. Choose a salary of at least $0.5M and 1 to 5 years.")
    salary = int(salary)
    if not team.has_room():
        raise ApiError(f"Your roster is full ({MAX_ROSTER} players under contract). Release someone before re-signing him.")
    verdict = evaluate_offer(player, team, salary, player.asking_salary, re_signing=True)
    if not verdict["accepted"]:
        return {"signed": False, "reason": verdict["reason"]}
    game.resign_player(team, player, salary, years)
    game.refresh_minutes(team)
    return {"signed": True, "message": f"{player.player_first} {player.player_last} re-signed for ${salary:,} a year through {years} year(s)."}


def contract_ask(player_id):
    """The lowest salary he would re-sign for, or None if nothing would keep him."""
    player = _expired_player(player_id)
    return {"salary": min_acceptable_salary(player, league.user_team, player.asking_salary, re_signing=True)}


def contract_release(player_id):
    """Lets an expired player go to free agency."""
    player = _expired_player(player_id)
    league.release_expired(league.user_team, player)
    league.refresh_minutes(league.user_team)
    print(f"{player.player_first} {player.player_last} is now a free agent.")
    return contracts()


def open_free_agency():
    """Moves from the draft to the start of free agency. Every expired contract has to be decided first."""
    game = _need_game()
    if game.calendar.phase != "Draft":
        raise ApiError("It isn't the draft phase.")
    if not game.draft_done:
        raise ApiError("Hold the draft first.")
    try:
        while game.calendar.phase == "Draft":
            game.advance_day()
    except ContractsPending as problem:
        raise ApiError(str(problem))
    return state()


# ---------------------------------------------------------------------------
# Free agency
# ---------------------------------------------------------------------------

def free_agents():
    """Every free agent with what he is asking, and whether your team could fit that."""
    game = _need_game()
    team = game.user_team
    return {"players": [{"id": p.player_id, "name": f"{p.player_first} {p.player_last}", "position": p.position_label, "age": p.age, "ovr": p.overall,
                         "potential": p.get_potential_grade(), "pot_rank": _pot_rank(p), "archetype": p.archetype, "salary": p.salary, "years": p.contract_years,
                         "fits": team.can_sign(p)[0]} for p in sorted(game.free_agents, key=lambda p: -p.overall)],
            "payroll": team.total_payroll(), "cap": team.salary_cap, "cap_space": max(0, team.available_salary()),
            "roster_count": team.roster_count(), "max_roster": MAX_ROSTER, "min_roster": MIN_ROSTER}


def sign_free_agent(player_id, offer=None):
    """Tries to sign a free agent at his asking price, or at the higher salary he said he would take (offer, in dollars)."""
    game = _need_game()
    team = game.user_team
    player = next((p for p in game.free_agents if p.player_id == player_id), None)
    if player is None:
        raise ApiError("That player is no longer a free agent.")
    ask = player.salary
    price = ask if offer is None else int(offer)
    name = f"{player.player_first} {player.player_last}"
    try:
        player.salary = price
        fits, why = team.can_sign(player)
        if not fits:
            return {"signed": False, "reason": why, "would_sign_for": None}
        verdict = evaluate_offer(player, team, price, ask)
        if not verdict["accepted"]:
            player.salary = ask
            higher = min_acceptable_salary(player, team, ask)
            affordable = False
            if higher is not None:
                player.salary = higher
                affordable, why = team.can_sign(player)
            player.salary = ask
            return {"signed": False, "reason": verdict["reason"], "motivation": motivation_text(player), "would_sign_for": higher,
                    "affordable": affordable, "why": "" if affordable else why}
        if not team.add_player(player):
            return {"signed": False, "reason": "The contract could not be completed.", "would_sign_for": None}
    except Exception:
        player.salary = ask
        raise
    game.free_agents.remove(player)
    player.acquired_date = game.calendar.current_date
    game.refresh_minutes(team)
    return {"signed": True, "message": f"Signed {name} for ${player.salary:,} a year through {player.contract_years} year(s)."}


def fa_advance(days):
    """Runs free agency for some days (the CPU teams sign players each day), or to the end when days is 0.
    Stops early, with a notice, if you don't have enough players to start the season."""
    game = _need_game()
    if game.calendar.phase != "Free Agency":
        raise ApiError("Free agency isn't open.")
    previous_label = game.calendar.get_season_label()
    notice = None
    steps = 0
    while game.calendar.phase == "Free Agency" and (days == 0 or steps < days):
        game.cpu_free_agency_day()
        previous_label = game.calendar.get_season_label()
        try:
            game.advance_day()
        except RosterTooSmall as problem:
            notice = f"{problem} Sign free agents first."
            break
        steps += 1
        if game.offer_arrived is not None and game.stop_on_offers and game.calendar.phase == "Free Agency":
            notice = f"New trade offer from the {game.offer_arrived.team_a.team_name}! Free agency stopped on {game.calendar.current_date.strftime('%b %d')}."
            break
    if game.calendar.phase != "Free Agency":
        game.end_of_season(previous_label)
    result = state()
    result["notice"] = notice
    return result


# ---------------------------------------------------------------------------
# Trades
# ---------------------------------------------------------------------------

def _pick_key(pick):
    return f"{pick.year}-{pick.round}-{pick.original_team.team_id}"


def _pick_row(game, pick):
    return {"key": _pick_key(pick), "label": pick.label(), "year": pick.year, "round": pick.round, "value": round(RLpicks.pick_value(game, pick))}


def _tradeable_reason(game, player):
    """None when the player can be traded now, otherwise why not."""
    if player.contract_years <= 0:
        return "His contract has run out."
    today = game.calendar.current_date
    if player.last_traded_date and (today - player.last_traded_date).days < 45:
        return f"Traded recently ({45 - (today - player.last_traded_date).days} more days)."
    if player.acquired_date:
        days = (today - player.acquired_date).days
        if days < 60 and not (type(player).__name__ == "Rookie" and days == 0):
            return f"Signed recently ({60 - days} more days)."
    return None


def _asset_row(game, player):
    reason = _tradeable_reason(game, player)
    return {"id": player.player_id, "name": f"{player.player_first} {player.player_last}", "position": player.position_label, "age": player.age,
            "ovr": player.overall, "potential": player.get_potential_grade(), "archetype": player.archetype, "salary": player.salary,
            "years": player.contract_years, "value": round(calculate_trade_value(player), 1), "tradeable": reason is None, "reason": reason}


def _need_trading():
    game = _need_game()
    if not is_trading_open(game):
        raise ApiError(f"Trading is closed during the {game.calendar.phase} phase. It reopens at the next draft.")
    return game


def _side(game, team):
    game.ensure_draft_picks()
    return {"players": [_asset_row(game, p) for p in sorted(team.roster, key=lambda p: -p.overall)],
            "picks": [_pick_row(game, p) for p in RLpicks.picks_owned(game, team)]}


def trade_assets(team_id):
    """What you and another team could put in a trade."""
    game = _need_trading()
    other = _team(team_id)
    if other is game.user_team:
        raise ApiError("Pick another team.")
    team = game.user_team
    return {"you": _side(game, team), "them": _side(game, other),
            "team": {"id": other.team_id, "name": other.team_name, "tier": other.tier, "wins": other.wins, "losses": other.losses,
                     "payroll": other.total_payroll(), "cap_text": game.cap_status(other)},
            "your_roster": team.roster_count(), "your_payroll": team.total_payroll(),
            "needs": {"you": _depth_numbers(team.roster), "them": _depth_numbers(other.roster)}}


def _build_trade(team_id, give_players, give_picks, get_players, get_picks):
    game = _need_trading()
    other = _team(team_id)
    if other is game.user_team:
        raise ApiError("Pick another team.")
    team = game.user_team
    trade = Trade(game)
    trade.select_team(team, other)
    game.ensure_draft_picks()
    picks = {_pick_key(p): p for p in game.draft_picks}
    problems = []
    for pid in give_players:
        player = next((p for p in team.roster if p.player_id == pid), None)
        problems.append(trade.add_offered_player(player)[1] if player else "One of your players isn't on your roster.")
    for pid in get_players:
        player = next((p for p in other.roster if p.player_id == pid), None)
        problems.append(trade.add_requested_player(player)[1] if player else f"One of the players isn't on {other.team_name}.")
    for key in give_picks:
        problems.append(trade.add_offered_pick(picks[key])[1] if key in picks else "One of your picks no longer exists.")
    for key in get_picks:
        problems.append(trade.add_requested_pick(picks[key])[1] if key in picks else "One of the picks no longer exists.")
    errors = [m for m in problems if "added to" not in m]
    if errors:
        raise ApiError(errors[0])
    return game, team, other, trade


def trade_preview(team_id, give_players, give_picks, get_players, get_picks):
    """The totals the trade menu shows before you submit: value on each side and the roster and payroll afterwards."""
    game, team, other, trade = _build_trade(team_id, give_players, give_picks, get_players, get_picks)
    pick_offered, pick_requested = trade.pick_values()
    offered = sum(calculate_trade_value(p) for p in trade.assets_offered) + pick_offered
    requested = sum(calculate_trade_value(p) for p in trade.assets_requested) + pick_requested
    sent = sum(p.salary for p in trade.assets_offered)
    received = sum(p.salary for p in trade.assets_requested)
    sent_ids = {p.player_id for p in trade.assets_offered}
    got_ids = {p.player_id for p in trade.assets_requested}
    your_after = [p for p in team.roster if p.player_id not in sent_ids] + list(trade.assets_requested)
    their_after = [p for p in other.roster if p.player_id not in got_ids] + list(trade.assets_offered)
    return {"needs_after": {"you": _depth_numbers(your_after), "them": _depth_numbers(their_after)}, "offered": round(offered, 1), "requested": round(requested, 1), "empty": not (give_players or give_picks or get_players or get_picks),
            "your_roster_after": team.roster_count() - len(give_players) + len(get_players), "their_roster_after": other.roster_count() + len(give_players) - len(get_players),
            "your_payroll_after": team.total_payroll() - sent + received, "their_payroll_after": other.total_payroll() + sent - received,
            "salary_sent": sent, "salary_received": received}


def trade_submit(team_id, give_players, give_picks, get_players, get_picks):
    """Proposes the trade. The other team accepts (and the trade happens) or says why not."""
    game, team, other, trade = _build_trade(team_id, give_players, give_picks, get_players, get_picks)
    if not (give_players or give_picks or get_players or get_picks):
        raise ApiError("Choose something to trade first.")
    accepted, message = trade.evaluate_trade()
    if accepted:
        trade.execute_trade()
        print("Trade completed!")
    return {"accepted": accepted, "message": message}


def offers():
    """CPU trade offers waiting for your answer."""
    game = _need_trading()
    game.expire_offers()
    rows = []
    for index, offer in enumerate(game.pending_offers):
        send_value = sum(calculate_trade_value(p) for p in offer.offered) + sum(RLpicks.pick_value(game, p) for p in offer.picks_offered)
        want_value = sum(calculate_trade_value(p) for p in offer.requested) + sum(RLpicks.pick_value(game, p) for p in offer.picks_requested)
        rows.append({"index": index, "team": offer.team_a.team_name, "tier": offer.team_a.tier, "date": offer.date.strftime("%b %d, %Y"),
                     "they_send": {"players": [_asset_row(game, p) for p in offer.offered], "picks": [_pick_row(game, p) for p in offer.picks_offered]},
                     "they_want": {"players": [_asset_row(game, p) for p in offer.requested], "picks": [_pick_row(game, p) for p in offer.picks_requested]},
                     "send_value": round(send_value, 1), "want_value": round(want_value, 1)})
    return rows


def offer_respond(index, accept):
    """Accepts or declines an offer."""
    game = _need_trading()
    game.expire_offers()
    if not 0 <= index < len(game.pending_offers):
        raise ApiError("That offer is no longer available.")
    offer = game.pending_offers[index]
    if not accept:
        game.pending_offers.remove(offer)
        return {"completed": False, "message": "Offer declined."}
    trade = offer.to_trade(game)
    success, message = trade.evaluate_trade()
    if success:
        trade.execute_trade()
        print("Trade completed!")
    game.pending_offers.remove(offer)
    return {"completed": success, "message": message if not success else f"Trade completed with the {offer.team_a.team_name}."}


def trade_log():
    """The most recent trades in the league, newest first."""
    game = _need_game()
    return [{"date": date.strftime("%b %d, %Y"), "text": text} for date, text in reversed(game.trade_log[-25:])]


def picks(team_id=None):
    """The draft picks a team owns, and the ones it has traded away."""
    game = _need_game()
    team = _team(team_id) if team_id else game.user_team
    game.ensure_draft_picks()
    return {"team": team.team_name, "owned": [_pick_row(game, p) for p in RLpicks.picks_owned(game, team)],
            "traded_away": [{"label": f"{p.year} Round {p.round}", "owner": p.owner.team_name} for p in RLpicks.picks_traded_away(game, team)]}


# ---------------------------------------------------------------------------
# Stats, history, awards and money
# ---------------------------------------------------------------------------

def leaders():
    """The top ten in each stat per game. A player needs a third of the games played so far to count."""
    game = _need_game()
    cats = []
    for label, field in RLui.LEADER_CATEGORIES:
        rows = []
        for rank, (player, team) in enumerate(RLui.stat_leaders(game, field), start=1):
            st = player.season_stats
            rows.append({"rank": rank, "name": f"{player.player_first} {player.player_last}", "team": team.team_name, "value": round(st.per_game(field), 1),
                         "games": st.games, "user": team is game.user_team})
        cats.append({"label": label, "field": field, "rows": rows})
    return {"categories": cats}


def team_stats(team_id=None):
    """Per game averages for every player on a team."""
    game = _need_game()
    team = _team(team_id) if team_id else game.user_team
    rows = []
    for player in sorted(team.roster, key=lambda p: p.season_stats.per_game("pts"), reverse=True):
        st = player.season_stats
        row = {"name": f"{player.player_first[0]}. {player.player_last}", "position": player.position, "games": st.games}
        if st.games:
            row.update({"mpg": round(st.per_game("min"), 1), "ppg": round(st.per_game("pts"), 1), "rpg": round(st.per_game("reb"), 1),
                        "apg": round(st.per_game("ast"), 1), "spg": round(st.per_game("stl"), 1), "bpg": round(st.per_game("blk"), 1),
                        "tov": round(st.per_game("tov"), 1), "fg": round(st.pct("fgm", "fga") * 100, 1), "tp": round(st.pct("tpm", "tpa") * 100, 1),
                        "ft": round(st.pct("ftm", "fta") * 100, 1)})
        rows.append(row)
    return {"team": team.team_name, "rows": rows}


def award_race():
    """Who leads each regular season award right now."""
    game = _need_game()
    races = []
    for name in RLawards.AWARD_NAMES[:4]:
        top = RLawards.race(game, name)
        if top:
            races.append({"award": name, "rows": [{"rank": i, "name": f"{p.player_first} {p.player_last}", "team": t.team_name,
                                                   "line": RLawards.stat_text(p.season_stats), "user": t is game.user_team}
                                                  for i, (_, p, t) in enumerate(top, start=1)]})
    return {"races": races}


def payroll():
    """Every team's payroll against the cap and the luxury tax line."""
    game = _need_game()
    rows = []
    for team in sorted(game.teams, key=lambda t: t.total_payroll(), reverse=True):
        total = team.total_payroll()
        status = (f"Over the tax line by ${total - TAX_LINE:,}" if total > TAX_LINE else f"Over the cap by ${total - SALARY_CAP:,}" if total > SALARY_CAP
                  else f"Cap space ${SALARY_CAP - total:,}")
        rows.append({"team": team.team_name, "payroll": team.active_payroll(), "dead_cap": team.dead_cap, "total": total, "status": status,
                     "tax_paid": team.tax_paid, "user": team is game.user_team})
    return {"cap": SALARY_CAP, "tax_line": TAX_LINE, "tax_rate": TAX_RATE, "teams": rows,
            "history": [{"season": label, "team": name, "payroll": total, "tax": tax} for label, name, total, tax in reversed(game.tax_history[-15:])]}


def history():
    """One row per finished season, and how your own team did."""
    game = _need_game()
    mine = game.user_team.team_name
    seasons = []
    for index, r in enumerate(game.history):
        row = r["teams"].get(mine)
        seasons.append({"index": index, "season": r["season"], "champion": r["champion"], "runner_up": r["runner_up"], "finals": r["finals"],
                        "best_record": r["best_record"], "mvp": r["awards"].get("MVP", {}).get("name"), "finals_mvp": r["awards"].get("Finals MVP", {}).get("name"),
                        "yours": row})
    titles = sum(1 for r in game.history if r["champion"] == mine)
    return {"seasons": seasons, "titles": titles, "team": mine}


def season_detail(index):
    """Everything recorded about one finished season: awards, All-League teams, stat leaders."""
    game = _need_game()
    if not 0 <= index < len(game.history):
        raise ApiError("That season isn't on record.")
    record = game.history[index]
    return {"record": record, "award_names": RLawards.AWARD_NAMES, "all_league_names": RLawards.ALL_LEAGUE_NAMES}


def awards():
    """Winners of each award by season, and the players with the most awards of all time."""
    game = _need_game()
    winners = {name: [{"season": r["season"], **r["awards"][name]} for r in game.history if name in r["awards"]] for name in RLawards.AWARD_NAMES}
    counts = RLawards.award_counts(game.history)
    ranked = sorted(counts.items(), key=lambda item: (sum(item[1].values()), item[1].get("MVP", 0)), reverse=True)[:15]
    return {"names": RLawards.AWARD_NAMES, "winners": winners,
            "most": [{"name": name, "total": sum(a.values()), "detail": ", ".join(f"{c} {n}" for n, c in sorted(a.items(), key=lambda x: -x[1]))} for name, a in ranked]}


# ---------------------------------------------------------------------------
# Saving. The page keeps the bytes (as base64 text) in the browser's storage.
# ---------------------------------------------------------------------------

def export_save():
    game = _need_game()
    if draft is not None and not game.draft_done:
        raise ApiError("Finish the draft before saving. A draft in progress can't be saved.")
    return {"data": base64.b64encode(RLsave.dumps(game)).decode("ascii"), "summary": RLsave.describe(game)}


def import_save(data):
    global league, candidate, draft
    try:
        loaded = RLsave.loads(base64.b64decode(data))
    except (RLsave.SaveError, ValueError) as error:
        raise ApiError(str(error))
    loaded.stop_on_offers = STOP_ON_OFFERS
    league, candidate, draft = loaded, None, None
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

API = {fn.__name__: fn for fn in (sim_check, set_stop_on_offers, new_league, choose_team, state, teams, roster, standings, schedule, box_score, sim,
                                  quick_offseason, playoffs, sim_playoffs, finish_playoffs, draft_status, draft_start, draft_pick,
                                  draft_auto, draft_pass, release_player, contracts, contract_offer, contract_ask, contract_release,
                                  open_free_agency, free_agents, sign_free_agent, fa_advance, export_save, import_save, save_summary, series_games, series_box,
                                  depth_chart, league_players, trade_assets, trade_preview, trade_submit, offers, offer_respond, trade_log, picks,
                                  leaders, team_stats, award_race, payroll, history, season_detail, awards)}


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
