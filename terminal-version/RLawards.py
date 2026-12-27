"""Season awards and league history.

Everything here works from the stats each player already has, so there is nothing to vote on:
  MVP         best all-round production, helped by how well his team did
  DPOY        steals, blocks, rebounds and defensive rating, helped by team defense
  ROY         best production among players in their first season
  Sixth Man   best production among bench players
  All-League  the 15 best by the MVP score, in three teams of five
  Finals MVP  best production on the champion across the Finals
A season's results are stored as plain data (strings, numbers, lists, dicts) in league.history, so they save and load
without any special handling, and a player who retires stays in the record.
"""

MIN_GAMES_SHARE = 0.7        # a player needs this share of his team's games to win an award
WIN_WEIGHT = 12              # MVP score: points added for each 1.000 of team win percentage above .500
BENCH_MINUTES = 15           # Sixth Man candidates play at least this many minutes a game

AWARD_NAMES = ["MVP", "Defensive Player of the Year", "Rookie of the Year", "Sixth Man of the Year", "Finals MVP"]
ALL_LEAGUE_NAMES = ["All-League 1st Team", "All-League 2nd Team", "All-League 3rd Team"]
LEADER_FIELDS = [("Points", "pts"), ("Rebounds", "reb"), ("Assists", "ast"), ("Steals", "stl"), ("Blocks", "blk")]
ROUND_RESULTS = {0: "Lost in the First Round", 1: "Lost in the Conference Semifinals", 2: "Lost in the Conference Finals", 3: "Lost in the Finals"}


def production(stats):
    """All-round production per game from a StatLine."""
    if not stats.games:
        return 0.0
    g = stats.games
    return (stats.pts + 1.2 * stats.reb + 1.5 * stats.ast + 2 * stats.stl + 2 * stats.blk - 1.5 * stats.tov
            - 0.6 * (stats.fga - stats.fgm) - 0.3 * (stats.fta - stats.ftm)) / g


def defense_score(player, stats):
    if not stats.games:
        return 0.0
    return 3.5 * stats.per_game("blk") + 3.5 * stats.per_game("stl") + 0.5 * stats.per_game("reb") + 0.2 * player.ratings.get("Defense", 50)


def stat_text(stats):
    return f"{stats.per_game('pts'):.1f} pts, {stats.per_game('reb'):.1f} reb, {stats.per_game('ast'):.1f} ast"


def entry(player, team, stats=None):
    """A player's line in the record: plain data only."""
    stats = stats or player.season_stats
    return {"id": player.player_id, "name": f"{player.player_first} {player.player_last}", "team": team.team_name,
            "pos": player.position_label, "age": player.age, "ovr": player.overall, "line": stat_text(stats)}


def eligible(league):
    """(player, team) for everyone on a team who has played enough of his team's games to qualify."""
    result = []
    for team in league.teams:
        team_games = team.wins + team.losses
        for player in team.roster:
            if team_games and player.season_stats.games >= MIN_GAMES_SHARE * team_games:
                result.append((player, team))
    return result


def mvp_score(player, team):
    return production(player.season_stats) + WIN_WEIGHT * (team.win_pct - 0.5)


def defense_with_team(league, player, team):
    games = team.wins + team.losses
    allowed = team.points_against / games if games else 0
    league_games = [(t.points_against / (t.wins + t.losses)) for t in league.teams if t.wins + t.losses]
    average = sum(league_games) / len(league_games) if league_games else allowed
    return defense_score(player, player.season_stats) + 0.3 * (average - allowed)


def race(league, award, count=5):
    """The leading candidates for a regular season award right now: [(score, player, team)] best first."""
    pool = eligible(league)
    if award == "MVP":
        scored = [(mvp_score(p, t), p, t) for p, t in pool]
    elif award == "Defensive Player of the Year":
        scored = [(defense_with_team(league, p, t), p, t) for p, t in pool]
    elif award == "Rookie of the Year":
        scored = [(mvp_score(p, t), p, t) for p, t in pool if p.rookie_season == league.season]
    elif award == "Sixth Man of the Year":
        scored = []
        for p, t in pool:
            by_minutes = sorted(t.roster, key=lambda x: x.season_stats.per_game("min"), reverse=True)
            if by_minutes.index(p) >= 5 and p.season_stats.per_game("min") >= BENCH_MINUTES:
                scored.append((production(p.season_stats), p, t))
    else:
        raise ValueError(award)
    scored.sort(key=lambda s: s[0], reverse=True)
    return scored[:count]


def finals_mvp(champion, finals):
    """The champion's best player across the Finals, from the box scores of those games."""
    from RLstats import StatLine
    totals = {}
    for box in finals.boxes:
        for player, line in box.lines.get(champion.team_id, []):
            totals.setdefault(player.player_id, (player, StatLine()))[1].add_game(line)
    candidates = [(production(st), p, st) for p, st in totals.values() if st.games >= max(1, len(finals.boxes) // 2)]
    if not candidates:
        return None
    _, player, stats = max(candidates, key=lambda c: c[0])
    return entry(player, champion, stats)


def playoff_result(playoffs, team):
    if playoffs.champion is team:
        return "Champions"
    last = None
    for index, series_list in enumerate(playoffs.rounds):
        if any(s.involves(team) for s in series_list):
            last = index
    return ROUND_RESULTS.get(last, "Missed the playoffs")


def build_season(league, playoffs):
    """The record of the season that just finished: results, awards, All-League teams and stat leaders."""
    champion = playoffs.champion
    finals = playoffs.rounds[-1][0]
    runner_up = finals.team2 if finals.winner is finals.team1 else finals.team1
    awards = {}
    for name in AWARD_NAMES[:4]:
        top = race(league, name, 1)
        if top:
            _, player, team = top[0]
            awards[name] = entry(player, team)
    fmvp = finals_mvp(champion, finals)
    if fmvp:
        awards["Finals MVP"] = fmvp

    ranked = sorted(eligible(league), key=lambda pt: mvp_score(*pt), reverse=True)[:15]
    all_league = [[entry(p, t) for p, t in ranked[i:i + 5]] for i in range(0, len(ranked), 5)]

    leaders = {}
    pool = eligible(league)
    for label, field in LEADER_FIELDS:
        if pool:
            player, team = max(pool, key=lambda pt: pt[0].season_stats.per_game(field))
            leaders[label] = dict(entry(player, team), value=round(player.season_stats.per_game(field), 1))

    best = max(league.teams, key=lambda t: t.win_pct)
    teams = {t.team_name: {"record": f"{t.wins}-{t.losses}", "result": playoff_result(playoffs, t)} for t in league.teams}
    return {"season": league.calendar.get_season_label(), "champion": champion.team_name, "runner_up": runner_up.team_name,
            "finals": f"{max(finals.wins1, finals.wins2)}-{min(finals.wins1, finals.wins2)}",
            "best_record": [best.team_name, f"{best.wins}-{best.losses}"],
            "awards": awards, "all_league": all_league, "leaders": leaders, "teams": teams}


def tag_players(league, record):
    """Adds each award to the winner's own list, e.g. '26-27 MVP'."""
    by_id = {p.player_id: p for p in league.all_players}
    label = record["season"]
    winners = [(name, e) for name, e in record["awards"].items()]
    for number, team_list in enumerate(record["all_league"]):
        winners += [(ALL_LEAGUE_NAMES[number], e) for e in team_list]
    for name, e in winners:
        player = by_id.get(e["id"])
        if player is not None:
            player.awards = list(player.awards) + [f"{label} {name}"]


def record_season(league, playoffs):
    """Called once, when the playoffs end. Builds the record, keeps it, and returns it."""
    record = build_season(league, playoffs)
    league.history = list(league.history) + [record]   # a list even for saves made before history existed
    tag_players(league, record)
    return record


def award_counts(history):
    """{player name: {award name: count}} across every season on record."""
    counts = {}
    for record in history:
        winners = list(record["awards"].items())
        for number, team_list in enumerate(record["all_league"]):
            winners += [(ALL_LEAGUE_NAMES[number], e) for e in team_list]
        for name, e in winners:
            counts.setdefault(e["name"], {})
            counts[e["name"]][name] = counts[e["name"]].get(name, 0) + 1
    return counts
