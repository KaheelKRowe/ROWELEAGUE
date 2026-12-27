import random
from datetime import timedelta

# Games each team plays against each opponent (4 x 3 division rivals + 3 x 8 conference + 2 x 12 other conference = 60)
GAMES_VS_DIVISION_RIVAL = 4
GAMES_VS_CONFERENCE_OPPONENT = 3
GAMES_VS_OTHER_CONFERENCE = 2
MAX_GAMES_PER_DAY = 12   # 24 teams, so at most 12 games a day


# One scheduled regular season game
class Game:
    def __init__(self, date, home, away):
        self.date = date
        self.home = home
        self.away = away
        self.winner = None
        self.box = None      # the BoxScore once the game has been played

    def involves(self, team):
        return team is self.home or team is self.away

    def opponent_of(self, team):
        return self.away if team is self.home else self.home


# Creates every game that has to be played, as (home, away) pairs. Home court alternates between a pair of teams.
def build_matchups(teams):
    matchups = []
    for i, team_a in enumerate(teams):
        for team_b in teams[i + 1:]:
            if team_a.division == team_b.division:
                count = GAMES_VS_DIVISION_RIVAL
            elif team_a.conference == team_b.conference:
                count = GAMES_VS_CONFERENCE_OPPONENT
            else:
                count = GAMES_VS_OTHER_CONFERENCE
            a_hosts_first = random.random() < 0.5
            for n in range(count):
                if (n % 2 == 0) == a_hosts_first:
                    matchups.append((team_a, team_b))
                else:
                    matchups.append((team_b, team_a))
    return matchups


# One attempt at spreading the games over the days. Returns None if a team ran out of days.
def _try_build(teams, days):
    remaining = build_matchups(teams)
    random.shuffle(remaining)
    games_left = {team.team_id: 0 for team in teams}
    for home, away in remaining:
        games_left[home.team_id] += 1
        games_left[away.team_id] += 1

    schedule = {}
    for index, day in enumerate(days):
        if not remaining:
            break
        days_left = len(days) - index
        target = max(1, min(MAX_GAMES_PER_DAY, round(len(remaining) / days_left) + random.randint(-1, 1)))

        # Teams that have as many games left as days left must play today. After that, teams with the most games
        # left go first, which keeps every team's pace even.
        def priority(game):
            home, away = game
            urgent = games_left[home.team_id] >= days_left or games_left[away.team_id] >= days_left
            return (not urgent, -(games_left[home.team_id] + games_left[away.team_id]) + random.random() * 2)

        remaining.sort(key=priority)
        busy = set()
        today = []
        leftover = []
        for home, away in remaining:
            if len(today) < target and home.team_id not in busy and away.team_id not in busy:
                busy.update((home.team_id, away.team_id))
                games_left[home.team_id] -= 1
                games_left[away.team_id] -= 1
                today.append(Game(day, home, away))
            else:
                leftover.append((home, away))
        remaining = leftover
        if today:
            schedule[day] = today

    return None if remaining else schedule


# Builds the regular season schedule: {date: [Game, ...]} from start_date to end_date, inclusive.
def build_schedule(teams, start_date, end_date, max_attempts=50):
    days = [start_date + timedelta(days=n) for n in range((end_date - start_date).days + 1)]
    for _ in range(max_attempts):
        schedule = _try_build(teams, days)
        if schedule is not None:
            return schedule
    raise RuntimeError("Could not build a regular season schedule.")
