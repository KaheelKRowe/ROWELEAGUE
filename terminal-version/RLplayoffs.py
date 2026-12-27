from RLgame import GameContext

ROUND_NAMES = ["First Round", "Conference Semifinals", "Conference Finals", "Finals"]


# One best-of-7 series. team1 is the higher seed.
class Series:
    def __init__(self, team1, team2, round_name, conference=None, best_of=7):
        self.team1 = team1
        self.team2 = team2
        self.round_name = round_name
        self.conference = conference
        self.wins_needed = best_of // 2 + 1
        self.wins1 = 0
        self.wins2 = 0
        self.winner = None
        self.boxes = []       # the box score of every game played so far, in order

    # The team with home court in the next game: the higher seed hosts games 1, 2, 5 and 7 (2-2-1-1-1)
    def home_team(self):
        return self.team1 if self.game_number() + 1 in (1, 2, 5, 7) else self.team2

    @property
    def is_complete(self):
        return self.winner is not None

    def involves(self, team):
        return team is self.team1 or team is self.team2

    def record_game(self, winner, box=None):
        if box is not None:
            self.boxes.append(box)
        if winner is self.team1:
            self.wins1 += 1
        else:
            self.wins2 += 1
        if self.wins1 == self.wins_needed:
            self.winner = self.team1
        elif self.wins2 == self.wins_needed:
            self.winner = self.team2

    def game_number(self):
        return self.wins1 + self.wins2

    # Series score from the point of view of the team that is ahead (or tied)
    def score_text(self):
        leader, trailer = (self.team1, self.team2) if self.wins1 >= self.wins2 else (self.team2, self.team1)
        high, low = max(self.wins1, self.wins2), min(self.wins1, self.wins2)
        if self.wins1 == self.wins2:
            return f"series tied {high}-{low}"
        if self.is_complete:
            return f"{leader.team_name} win the series {high}-{low}"
        return f"{leader.team_name} lead {high}-{low}"


# The playoffs, played one day at a time. All series in a round play a game each day, and the next round
# starts once every series in the round is finished.
class Playoffs:
    def __init__(self, league):
        self.league = league
        self.eastern_seeds = []
        self.western_seeds = []
        self.byes = {}        # conference -> the 1 seed that skips the first round
        self.rounds = []      # list of rounds, each a list of Series
        self.round_index = 0
        self.champion = None

    # Determines the seeding for the playoffs, division winners determine tiebreakers
    def determine_seeds(self):
        for conference in ["Eastern", "Western"]:
            conference_teams = [t for t in self.league.teams if t.conference == conference]

            division_winners = set()
            for division in ["Atlantic", "Central", "Southeast"] if conference == "Eastern" else ["Northwest", "Pacific", "Southwest"]:
                division_teams = [t for t in conference_teams if t.division == division]
                winner = max(division_teams, key=lambda t: t.win_pct)
                division_winners.add(winner.team_id)

            conference_teams.sort(key=lambda t: (
                t.win_pct,
                t.team_id in division_winners
            ), reverse=True)

            top_seven = conference_teams[:7]

            if conference == "Eastern":
                self.eastern_seeds = top_seven
            else:
                self.western_seeds = top_seven

    # Displays the playoff seeds
    def display_seeds(self):
        for conference in ["Eastern", "Western"]:
            print(f"\n{conference} Conference")
            print("=" * 50)

            seeds = self.eastern_seeds if conference == "Eastern" else self.western_seeds
            for i, team in enumerate(seeds, start=1):
                pct = team.win_pct
                print(f" #{i} {team.team_name:<20} {team.wins:<5} {team.losses:<5} {pct:.3f}")

    # Sets up the first round. The 1 seed in each conference gets a bye.
    def start(self):
        self.determine_seeds()
        first_round = []
        for conference, seeds in [("Eastern", self.eastern_seeds), ("Western", self.western_seeds)]:
            self.byes[conference] = seeds[0]
            for high, low in [(1, 6), (2, 5), (3, 4)]:   # 2 v 7, 3 v 6, 4 v 5
                first_round.append(Series(seeds[high], seeds[low], ROUND_NAMES[0], conference))
        self.rounds = [first_round]
        self.round_index = 0
        print(f"\n=== {ROUND_NAMES[0]} ===")

    # Where a team was seeded in its conference (1 is best)
    def seed_of(self, team):
        seeds = self.eastern_seeds if team.conference == "Eastern" else self.western_seeds
        return seeds.index(team) + 1

    # Builds the next round once every series in the current one is finished
    def build_next_round(self):
        finished = self.rounds[self.round_index]
        next_index = self.round_index + 1
        name = ROUND_NAMES[next_index]
        next_round = []

        if next_index == 1:
            for conference in ["Eastern", "Western"]:
                winners = [s.winner for s in finished if s.conference == conference]
                # first round order is 2v7, 3v6, 4v5: the 1 seed faces the 4v5 winner, 2v7 winner faces 3v6 winner
                for a, b in [(self.byes[conference], winners[2]), (winners[0], winners[1])]:
                    high, low = sorted([a, b], key=self.seed_of)
                    next_round.append(Series(high, low, name, conference))
        elif next_index == 2:
            for conference in ["Eastern", "Western"]:
                winners = [s.winner for s in finished if s.conference == conference]
                high, low = sorted(winners, key=self.seed_of)
                next_round.append(Series(high, low, name, conference))
        else:
            east, west = finished[0].winner, finished[1].winner
            high, low = sorted([east, west], key=lambda t: t.win_pct, reverse=True)
            next_round.append(Series(high, low, name))

        self.rounds.append(next_round)
        self.round_index = next_index
        print(f"\n=== {name} ===")

    @property
    def is_complete(self):
        return self.champion is not None

    @property
    def current_round_name(self):
        return ROUND_NAMES[self.round_index]

    # The series the given team is still playing in, if any
    def series_for(self, team):
        if team is None or not self.rounds:
            return None
        for series in self.rounds[self.round_index]:
            if series.involves(team):
                return series
        return None

    # Plays one game in every unfinished series of the current round.
    # show: "all" prints every game, "user" prints only the user's team's games, "none" prints only finished series.
    def play_day(self, show="user"):
        if self.is_complete or not self.rounds:
            return
        user = self.league.user_team
        date_text = self.league.calendar.current_date.strftime('%b %d')
        ctx = GameContext(self.league.teams)

        for series in self.rounds[self.round_index]:
            if series.is_complete:
                continue
            home = series.home_team()
            away = series.team2 if home is series.team1 else series.team1
            box = self.league.play_game(home, away, ctx, playoff=True)
            winner = box.winner
            series.record_game(winner, box)
            if show == "all" or (show == "user" and user is not None and series.involves(user)):
                print(f"{date_text} | {series.round_name} | {series.team1.team_name} vs {series.team2.team_name} | "
                      f"Game {series.game_number()}: {winner.team_name} win {box.score_text()} | {series.score_text()}")
            if series.is_complete and show != "silent":
                loser = series.team2 if series.winner is series.team1 else series.team1
                print(f"   {series.winner.team_name} beat {loser.team_name} {max(series.wins1, series.wins2)}-{min(series.wins1, series.wins2)}")

        if all(s.is_complete for s in self.rounds[self.round_index]):
            if self.round_index == len(ROUND_NAMES) - 1:
                self.champion = self.rounds[self.round_index][0].winner
                label = self.league.calendar.get_season_label()
                self.league.champions.append(f"{self.champion.team_name} ({label})")
                print(f"\nThe {self.champion.team_name} are the champions of the {label} season!")
                self.league.record_season_awards(self)
            else:
                self.build_next_round()

    # Prints every round played so far with series scores
    def display_bracket(self):
        if not self.rounds:
            print("\nThe playoffs have not started.")
            return
        for round_series in self.rounds:
            print(f"\n{round_series[0].round_name}")
            print("-" * 50)
            for s in round_series:
                status = s.score_text() if (s.wins1 or s.wins2) else "not started"
                print(f"  ({self.seed_of(s.team1) if s.conference else '-'}) {s.team1.team_name} vs ({self.seed_of(s.team2) if s.conference else '-'}) {s.team2.team_name} | {status}")
        if self.champion:
            print(f"\nChampion: {self.champion.team_name}")
