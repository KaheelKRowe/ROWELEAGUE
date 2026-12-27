"""Draft picks. Every team owns a first and second round pick for each of the next three drafts.
A pick remembers which team it started with (original_team) and who owns it now (owner), so it can be traded.
This file imports nothing from the other game files, so any of them can use it.
"""
ROUNDS = (1, 2)
YEARS_AHEAD = 3           # the next draft plus this many minus one
WIN_PCT_GAMES = 60        # regular season length, used to decide how much a record says about a team's strength


class DraftPick:
    def __init__(self, year, round_number, original_team):
        self.year = year
        self.round = round_number
        self.original_team = original_team
        self.owner = original_team

    def label(self):
        text = f"{self.year} Round {self.round}"
        if self.owner is not self.original_team:
            text += f" (from {self.original_team.team_name})"
        return text


def first_open_year(league):
    """The next draft that hasn't been held yet."""
    year = league.calendar.get_draft_year()
    return year + 1 if league.draft_done else year


def ensure_picks(league):
    """Makes sure every team has picks for the next YEARS_AHEAD drafts. Safe to call at any time."""
    if not isinstance(league.draft_picks, list):
        league.draft_picks = list(league.draft_picks)
    start = first_open_year(league)
    have = {(p.year, p.round, p.original_team.team_id) for p in league.draft_picks}
    for year in range(start, start + YEARS_AHEAD):
        for round_number in ROUNDS:
            for team in league.teams:
                if (year, round_number, team.team_id) not in have:
                    league.draft_picks.append(DraftPick(year, round_number, team))


def picks_owned(league, team):
    return sorted((p for p in league.draft_picks if p.owner is team), key=lambda p: (p.year, p.round, p.original_team.team_name))


def picks_traded_away(league, team):
    return sorted((p for p in league.draft_picks if p.original_team is team and p.owner is not team), key=lambda p: (p.year, p.round))


def strength_position(league, team):
    """0.0 for the team expected to finish last, 1.0 for the team expected to finish first.
    Early in a season (and for future drafts) this goes by the team's players; as games are played the record counts more."""
    teams = league.teams
    if len(teams) < 2:
        return 0.5
    by_players = sorted(teams, key=lambda t: t.get_average_overall())
    games = team.wins + team.losses
    weight = min(1.0, games / (WIN_PCT_GAMES * 0.8))
    by_record = sorted(teams, key=lambda t: t.win_pct)
    rank_players = by_players.index(team) / (len(teams) - 1)
    rank_record = by_record.index(team) / (len(teams) - 1)
    return weight * rank_record + (1 - weight) * rank_players


def pick_value(league, pick):
    """What a pick is worth in the same units as a player's trade value. A top pick is worth about a good young player;
    the further away the draft, the less anyone can say where the pick will land, so everything drifts toward the middle."""
    years_away = max(0, pick.year - first_open_year(league))
    games = pick.original_team.wins + pick.original_team.losses
    if years_away == 0:
        certainty = 0.5 + 0.5 * min(1.0, games / (WIN_PCT_GAMES * 0.8))
    else:
        certainty = (0.45, 0.3)[min(years_away, 2) - 1]
    position = 0.5 + (strength_position(league, pick.original_team) - 0.5) * certainty   # 0 = worst team's pick, 1 = best
    if pick.round == 1:
        return 40 + 55 * (1 - position) ** 2
    return 12 + 14 * (1 - position)
