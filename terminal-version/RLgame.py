import random

from RLstats import StatLine

RATING_KEYS = ["Shooting", "Defense", "Passing", "Rebounding", "Athleticism"]
TEAM_MINUTES = 240            # 5 positions x 48 minutes
REPLACEMENT_RATING = 45       # rating used for any minutes a team can't fill (no player at a position)

# ---------------------------------------------------------------------------
# Tuning constants. Ratings are compared to the league average, so the game stays balanced as the league changes.
# ---------------------------------------------------------------------------
PACE_MEAN = 98                # possessions per team per game
PACE_SD = 4.0
SENSITIVITY = 0.40            # how much of a team's rating edge over the league average shows up in the game
FORM_SD = 0.010               # nightly hot/cold shooting for a whole team
LUCK = 0.60                   # 1 = pure coin-flip shooting, lower = results stay closer to what the ratings say
HOME_BOOST = 0.006            # added to every shot percentage for the home team

TOV_BASE = 0.135              # share of possessions that end in a turnover
TOV_PASS = 0.0015             # better passing lowers it
TOV_DEF = 0.0015              # better opposing defense raises it
TOV_NOISE = 0.012

FTA_BASE = 22                 # free throw attempts per game
FTA_ATH = 0.30                # athletic teams get to the line more
FTA_DEF = 0.15
FTA_SD = 4.0

P2_BASE = 0.515               # two point percentage for an average shooter
P3_BASE = 0.36                # three point percentage for an average shooter
P2_SHOOT = 0.0030
P2_ATH = 0.0030
P3_SHOOT = 0.0035
FT_BASE = 0.77
FT_SHOOT = 0.004
DEF_2PT = 0.0050              # how much opposing defense lowers two point percentage, per rating point
DEF_3PT = 0.0035

THREE_BASE = 0.42             # share of shots that are threes for an average shooter
THREE_SHOOT = 0.008
POSITION_THREE = {"PG": 0.06, "SG": 0.09, "SF": 0.03, "PF": -0.04, "C": -0.20}
POSITION_TWO = {"PG": -0.015, "SG": -0.010, "SF": 0.0, "PF": 0.015, "C": 0.040}

ORB_BASE = 0.23               # share of misses a team rebounds on offense
ORB_REB = 0.004
PUTBACK_BONUS = 0.04

AST_BASE = 0.58               # share of made baskets that are assisted
AST_PASS = 0.004
STL_BASE = 0.52               # share of turnovers that are steals
STL_DEF = 0.004
BLK_BASE = 0.10               # share of misses that are blocked
BLK_DEF = 0.0025


def clip(value, low, high):
    return max(low, min(high, value))

# Number of successes in n tries with probability p each
def binomial(n, p):
    if n <= 0:
        return 0
    return sum(1 for _ in range(n) if random.random() < p)

# Like binomial, but pulls the result toward its expected value so one game isn't decided by shooting luck alone
def steady_binomial(n, p):
    if n <= 0:
        return 0
    value = n * p + LUCK * (binomial(n, p) - n * p)
    return int(clip(round(value), 0, n))

# Splits n events among players in proportion to their weights
def weighted_counts(n, weights):
    counts = [0] * len(weights)
    if n <= 0 or sum(weights) <= 0:
        return counts
    for index in random.choices(range(len(weights)), weights=weights, k=n):
        counts[index] += 1
    return counts


# A team's ratings, averaged by minutes played. Minutes nobody fills count at replacement level.
def team_factors(team):
    totals = dict.fromkeys(RATING_KEYS, 0.0)
    minutes = 0
    for player in team.roster:
        if player.minutes > 0:
            minutes += player.minutes
            for key in RATING_KEYS:
                totals[key] += player.minutes * player.ratings[key]
    missing = max(0, TEAM_MINUTES - minutes)
    return {key: (totals[key] + missing * REPLACEMENT_RATING) / TEAM_MINUTES for key in RATING_KEYS}


# Every team's ratings plus the league average, worked out once per day of games
class GameContext:
    def __init__(self, teams):
        raw = {team.team_id: team_factors(team) for team in teams}
        count = max(1, len(teams))
        self.ref = {key: sum(f[key] for f in raw.values()) / count for key in RATING_KEYS}
        self.factors = {tid: self.shrink(f) for tid, f in raw.items()}

    # Pulls a team's ratings part of the way back to the league average, so a rating edge doesn't decide every game
    def shrink(self, factors):
        return {key: self.ref[key] + SENSITIVITY * (factors[key] - self.ref[key]) for key in RATING_KEYS}

    def factors_for(self, team):
        if team.team_id not in self.factors:
            self.factors[team.team_id] = self.shrink(team_factors(team))
        return self.factors[team.team_id]


# The finished game: final score and every player's stat line
class BoxScore:
    def __init__(self, home, away):
        self.home = home
        self.away = away
        self.home_score = 0
        self.away_score = 0
        self.overtimes = 0
        self.lines = {home.team_id: [], away.team_id: []}   # team_id -> [(player, StatLine)]

    @property
    def winner(self):
        return self.home if self.home_score > self.away_score else self.away

    @property
    def loser(self):
        return self.away if self.winner is self.home else self.home

    def score_text(self):
        high, low = max(self.home_score, self.away_score), min(self.home_score, self.away_score)
        return f"{high}-{low}" + (f" ({self.overtimes}OT)" if self.overtimes > 1 else " (OT)" if self.overtimes == 1 else "")


# One team's side of a game: who plays tonight and the weights used to hand out shots, rebounds, assists and so on
class Side:
    def __init__(self, team, ctx, is_home):
        self.team = team
        self.is_home = is_home
        self.factors = ctx.factors_for(team)
        ref = ctx.ref

        players = [p for p in team.roster if p.minutes > 0]
        base_minutes = {p: p.minutes for p in players}
        if not players:   # a roster with no minutes assigned: share the minutes evenly
            players = list(team.roster)
            base_minutes = {p: TEAM_MINUTES / len(players) for p in players}

        # Tonight's minutes: the assigned minutes with a little nightly variation, still adding up to the same total per position
        minutes = dict(base_minutes)
        for pos in {p.position for p in players}:
            group = [p for p in players if p.position == pos]
            noisy = {p: max(0.0, base_minutes[p] + random.gauss(0, 1.5)) for p in group}
            total_noisy = sum(noisy.values())
            if total_noisy > 0:
                scale = sum(base_minutes[p] for p in group) / total_noisy
                for p in group:
                    minutes[p] = noisy[p] * scale
        self.players = players
        self.mins = [minutes[p] for p in players]
        self.lines = []
        for _ in players:
            line = StatLine()
            line.games = 1
            self.lines.append(line)

        shoot = [p.ratings["Shooting"] for p in players]
        defense = [p.ratings["Defense"] for p in players]
        passing = [p.ratings["Passing"] for p in players]
        rebound = [p.ratings["Rebounding"] for p in players]
        athletic = [p.ratings["Athleticism"] for p in players]

        use = [max(1.0, (0.5 * shoot[i] + 0.15 * passing[i] + 0.35 * athletic[i]) - 40) ** 1.5 for i in range(len(players))]
        m = self.mins
        n = range(len(players))
        self.w_shot = [m[i] * use[i] for i in n]
        self.w_ft = [m[i] * use[i] * (0.7 + 0.006 * athletic[i]) for i in n]
        self.w_reb = [m[i] * max(1.0, rebound[i] - 35) ** 2 for i in n]
        self.w_ast = [m[i] * max(1.0, passing[i] - 35) ** 2 for i in n]
        self.w_stl = [m[i] * max(1.0, defense[i] - 35) * max(1.0, athletic[i] - 35) for i in n]
        self.w_blk = [m[i] * max(1.0, defense[i] - 35) * max(1.0, rebound[i] - 35) for i in n]
        self.w_tov = [m[i] * use[i] ** 0.5 * (110 - passing[i]) for i in n]

        self.share3 = [clip(THREE_BASE + THREE_SHOOT * (shoot[i] - ref["Shooting"]) + POSITION_THREE[players[i].position], 0.02, 0.75) for i in n]
        self.p3 = [P3_BASE + P3_SHOOT * (shoot[i] - ref["Shooting"]) for i in n]
        self.p2 = [P2_BASE + P2_SHOOT * (shoot[i] - ref["Shooting"]) + P2_ATH * (athletic[i] - ref["Athleticism"]) + POSITION_TWO[players[i].position] for i in n]
        self.pft = [clip(FT_BASE + FT_SHOOT * (shoot[i] - ref["Shooting"]), 0.45, 0.93) for i in n]

        # scratch values for the current period
        self.turnovers = 0
        self.misses = 0
        self.start_fgm = []

    def points(self):
        return sum(line.pts for line in self.lines)


# Shots, free throws and turnovers for one team over a stretch of `pace` possessions
def _shooting(team_side, other, ref, pace, scale):
    f, of = team_side.factors, other.factors
    defense_gap = of["Defense"] - ref["Defense"]
    pace_ratio = pace / PACE_MEAN

    tov_rate = clip(TOV_BASE - TOV_PASS * (f["Passing"] - ref["Passing"]) + TOV_DEF * defense_gap + random.gauss(0, TOV_NOISE), 0.06, 0.24)
    team_side.turnovers = binomial(pace, tov_rate)

    fta_mean = (FTA_BASE + FTA_ATH * (f["Athleticism"] - ref["Athleticism"]) - FTA_DEF * defense_gap) * pace_ratio
    fta_total = max(0, round(random.gauss(fta_mean, FTA_SD * pace_ratio ** 0.5)))
    fga_total = max(0, pace - team_side.turnovers - round(fta_total / 2.2))

    fga_counts = weighted_counts(fga_total, team_side.w_shot)
    fta_counts = weighted_counts(fta_total, team_side.w_ft)
    home_bonus = (HOME_BOOST if team_side.is_home else 0.0) + random.gauss(0, FORM_SD)

    misses = 0
    for i, line in enumerate(team_side.lines):
        fga = fga_counts[i]
        tpa = binomial(fga, team_side.share3[i])
        two_a = fga - tpa
        p3 = clip(team_side.p3[i] - DEF_3PT * defense_gap + home_bonus, 0.15, 0.60)
        p2 = clip(team_side.p2[i] - DEF_2PT * defense_gap + home_bonus, 0.30, 0.78)
        tpm = steady_binomial(tpa, p3)
        two_m = steady_binomial(two_a, p2)
        ftm = steady_binomial(fta_counts[i], team_side.pft[i])

        line.min += team_side.mins[i] * scale
        line.fga += fga
        line.fgm += tpm + two_m
        line.tpa += tpa
        line.tpm += tpm
        line.fta += fta_counts[i]
        line.ftm += ftm
        line.pts += 2 * two_m + 3 * tpm + ftm
        misses += fga - tpm - two_m
    team_side.misses = misses


# Rebounds, putbacks, turnovers, steals, blocks and assists once both teams' shooting is known
def _everything_else(side, other, ref):
    # offensive rebounds and putbacks by `side`; the rest of its misses are rebounded by `other`
    orb_pct = clip(ORB_BASE + ORB_REB * (side.factors["Rebounding"] - ref["Rebounding"])
                   - ORB_REB * (other.factors["Rebounding"] - ref["Rebounding"]), 0.08, 0.40)
    oreb = binomial(side.misses, orb_pct)
    putback_misses = 0
    for i, count in enumerate(weighted_counts(oreb, side.w_reb)):
        if count:
            line = side.lines[i]
            made = binomial(count, clip(side.p2[i] + PUTBACK_BONUS, 0.3, 0.8))
            line.reb += count
            line.fga += count
            line.fgm += made
            line.pts += 2 * made
            putback_misses += count - made
    defensive_rebounds = side.misses - oreb + putback_misses
    for i, count in enumerate(weighted_counts(defensive_rebounds, other.w_reb)):
        other.lines[i].reb += count

    # blocks and steals by `other`, turnovers by `side`
    defense_gap = other.factors["Defense"] - ref["Defense"]
    blocks = binomial(side.misses, clip(BLK_BASE + BLK_DEF * defense_gap, 0.03, 0.20))
    for i, count in enumerate(weighted_counts(blocks, other.w_blk)):
        other.lines[i].blk += count
    steals = binomial(side.turnovers, clip(STL_BASE + STL_DEF * defense_gap, 0.30, 0.70))
    for i, count in enumerate(weighted_counts(steals, other.w_stl)):
        other.lines[i].stl += count
    for i, count in enumerate(weighted_counts(side.turnovers, side.w_tov)):
        side.lines[i].tov += count

    # assists on this period's made baskets (a player can't assist his own basket)
    made_by = [line.fgm - start for line, start in zip(side.lines, side.start_fgm)]
    made_total = sum(made_by)
    ast_total = binomial(made_total, clip(AST_BASE + AST_PASS * (side.factors["Passing"] - ref["Passing"]), 0.40, 0.78))
    for i, count in enumerate(weighted_counts(ast_total, side.w_ast)):
        side.lines[i].ast += min(count, made_total - made_by[i])


# Plays one stretch of the game (regulation, or an overtime period) for both teams
def _play_period(home, away, ref, pace, scale):
    for side in (home, away):
        side.start_fgm = [line.fgm for line in side.lines]   # so assists are worked out per period
    _shooting(home, away, ref, pace, scale)
    _shooting(away, home, ref, pace, scale)
    _everything_else(home, away, ref)
    _everything_else(away, home, ref)


# Simulates a full game between two teams and returns the BoxScore. The team with more points wins.
def simulate_game(home, away, ctx):
    ref = ctx.ref
    home_side = Side(home, ctx, True)
    away_side = Side(away, ctx, False)
    pace = max(85, round(random.gauss(PACE_MEAN, PACE_SD)))

    _play_period(home_side, away_side, ref, pace, 1.0)
    overtimes = 0
    while home_side.points() == away_side.points():
        overtimes += 1
        if overtimes > 6:   # extremely unlikely; settle it with a free throw
            side = random.choice([home_side, away_side])
            line = side.lines[max(range(len(side.lines)), key=lambda i: side.w_shot[i])]
            line.pts += 1
            line.ftm += 1
            line.fta += 1
            break
        _play_period(home_side, away_side, ref, max(8, round(pace * 5 / 48)), 5 / 48)

    box = BoxScore(home, away)
    box.home_score = home_side.points()
    box.away_score = away_side.points()
    box.overtimes = min(overtimes, 6)
    for side in (home_side, away_side):
        box.lines[side.team.team_id] = [(p, line) for p, line in zip(side.players, side.lines) if line.min > 0]
    return box
