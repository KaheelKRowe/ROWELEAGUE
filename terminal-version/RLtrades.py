import random
from RLpicks import pick_value
from RLteam import TAX_LINE, MIN_ROSTER

# ---------------------------------------------------------------------------
# Trading rules and tuning knobs
# ---------------------------------------------------------------------------

# Trading is open from the Draft through the regular season. It closes when the Trade Deadline phase begins
# and stays closed (through the Playoffs) until the next Draft.
TRADING_PHASES = ("Draft", "Free Agency", "Regular Season")

# CPU trade behavior (these are the numbers to adjust while tuning)
YOUNG_MAX_AGE = 25            # a "young asset" is this age or younger
VET_MIN_AGE = 28              # a "veteran" is this age or older
MIN_UPGRADE = 3               # a buyer only takes a veteran who is at least this much better than the young player it gives up
DAILY_TRADE_CHANCE = 0.05     # chance per day that a given seller shops a veteran
MAX_TRADES_PER_DAY = 1        # league-wide cap on CPU-to-CPU trades per day
TEAM_TRADE_SPACING_DAYS = 21  # a team sits out this many days after any trade
MAX_TRADES_PER_TEAM = 3       # CPU trades per team per season (resets at the new season)
DAILY_OFFER_CHANCE = 0.06     # chance per day that some CPU team sends the user an offer
MAX_PENDING_OFFERS = 3        # offers waiting on the user at once
TRADE_MATCH = 1.25            # a team over the cap can take back this share of the salary it sends out...
TRADE_MATCH_BUFFER = 100_000  # ...plus this much

# How much a team that receives a draft pick values it, by tier: rebuilding teams want picks, contenders would rather have players.
PICK_RECEIVER_FACTOR = {"Rebuilding": 1.2, "Retooling": 1.1, "Playoff Team": 1.0, "Contender": 0.9, "Champion Favorite": 0.8}
PICK_GIVER_PREMIUM = 1.1      # a CPU team asks a little extra for a pick of its own

PICK_DEAL_FIRST = 0.4         # chance that a CPU team tries a veteran-for-pick deal before a player swap

SELLER_POSTURES = ("Seller", "Seller-Reload")


# Salary rules for one team in a trade. Returns None if the team is fine, otherwise a short reason.
#  - Ending up under the cap: always fine.
#  - Ending up over the cap: incoming salary can be at most 125% of outgoing salary plus $100,000.
#  - Already over the tax line before the trade: can't take back more salary than it sends out.
#  - CPU teams won't go over the tax line by trading unless they are contenders.
def salary_problem(league, team, incoming, outgoing):
    before = team.total_payroll()
    after = before - outgoing + incoming
    if after <= team.salary_cap:
        return None
    if incoming > outgoing * TRADE_MATCH + TRADE_MATCH_BUFFER:
        return "is over the cap and must send out more salary (it can take back at most 125% of what it sends plus $100,000)."
    if before > TAX_LINE and incoming > outgoing:
        return "is over the luxury tax line and can't take back more salary than it sends out."
    if team is not league.user_team and after > TAX_LINE and before <= TAX_LINE and team.tier not in ("Champion Favorite", "Contender"):
        return "is not willing to go over the luxury tax line."
    return None


class Trade:
    TIER_MULTIPLIERS = {
        "Rebuilding": 0.9,
        "Retooling": 1.0,
        "Playoff Team": 1.1,
        "Contender": 1.25,
        "Champion Favorite": 1.4
    }
    def __init__(self, league):
        self.league = league
        self.team_a = None
        self.team_b = None
        self.assets_offered = []
        self.assets_requested = []
        self.picks_offered = []      # draft picks team_a sends to team_b
        self.picks_requested = []    # draft picks team_b sends to team_a

    # Allows user to select which team they would like to trade with
    def select_team(self, team_a, team_b):
        self.team_a = team_a
        self.team_b = team_b

    # Checks if the offering team's player is eligible to be offered
    def add_offered_player(self, player):
        if player not in self.team_a.roster:
            return False, "Player is not on your roster"
        if not is_tradeable(player, self.league.calendar.current_date):
            return False, "Player is not eligible to be traded right now."
        if player in self.assets_offered:
            return False, "Player is already in the trade."
        self.assets_offered.append(player)
        return True, f"{player.player_first} {player.player_last} added to offer."

    # Checks if the other team's player is eligible to be requested
    def add_requested_player(self, player):
        if player not in self.team_b.roster:
            return False, "Player is not on their roster"
        if not is_tradeable(player, self.league.calendar.current_date):
            return False, "Player is not eligible to be traded right now."
        if player in self.assets_requested:
            return False, "Player is already in the trade."
        self.assets_requested.append(player)
        return True, f"{player.player_first} {player.player_last} added to request."

    # Picks can be traded by the team that owns them
    def add_offered_pick(self, pick):
        if pick.owner is not self.team_a or pick not in self.league.draft_picks:
            return False, "You don't own that pick."
        if pick in self.picks_offered:
            return False, "That pick is already in the trade."
        self.picks_offered.append(pick)
        return True, f"{pick.label()} pick added to offer."

    def add_requested_pick(self, pick):
        if pick.owner is not self.team_b or pick not in self.league.draft_picks:
            return False, "They don't own that pick."
        if pick in self.picks_requested:
            return False, "That pick is already in the trade."
        self.picks_requested.append(pick)
        return True, f"{pick.label()} pick added to request."

    # Trade value of the picks on each side
    def pick_values(self):
        factor = PICK_RECEIVER_FACTOR.get(self.team_b.tier, 1.0)
        offered = sum(pick_value(self.league, p) for p in self.picks_offered) * factor
        requested = sum(pick_value(self.league, p) for p in self.picks_requested) * PICK_GIVER_PREMIUM
        return offered, requested

    # How far the offer clears the receiving team's bar. Zero or more means the receiving team's value requirement is met.
    def value_margin(self):
        offered_value = sum(calculate_trade_value(p) for p in self.assets_offered)
        requested_value = sum(calculate_trade_value(p) for p in self.assets_requested)
        pick_offered, pick_requested = self.pick_values()
        offered_value += pick_offered
        requested_value += pick_requested
        multiplier = self.TIER_MULTIPLIERS.get(self.team_b.tier, 1.0)
        return offered_value - requested_value * multiplier

    # Checks if the trade is valid and meets all requirements
    def evaluate_trade(self):
        if not is_trading_open(self.league):
            return False, "Trading is closed. It reopens at the next Draft."

        # CPU teams won't give up their untouchable asset (their best young cornerstone) unless they are selling
        if self.team_b is not self.league.user_team:
            untouchable = get_untouchables(self.team_b)
            for p in self.assets_requested:
                if p in untouchable:
                    return False, f"{self.team_b.team_name} will not trade {p.player_first} {p.player_last}."

        # Checks if offer meets the receiving team's value requirements
        if self.value_margin() < 0:
            return False, f"{self.team_b.team_name} is not willing to accept this trade."

        # Salary rules: a team that ends up over the cap has to send out about as much salary as it takes back, and a team already over the tax line can't add salary.
        offered_salary_total = sum(p.salary for p in self.assets_offered)
        requested_salary_total = sum(p.salary for p in self.assets_requested)
        for team, incoming, outgoing in ((self.team_a, requested_salary_total, offered_salary_total),
                                         (self.team_b, offered_salary_total, requested_salary_total)):
            problem = salary_problem(self.league, team, incoming, outgoing)
            if problem:
                return False, f"{team.team_name} {problem}"

        # Checks if the trade would exceed the roster limit
        team_a_new_size = self.team_a.roster_count() - len(self.assets_offered) + len(self.assets_requested)
        team_b_new_size = self.team_b.roster_count() - len(self.assets_requested) + len(self.assets_offered)

        for team, new_size, old_size in ((self.team_a, team_a_new_size, self.team_a.roster_count()),
                                         (self.team_b, team_b_new_size, self.team_b.roster_count())):
            if new_size < MIN_ROSTER and new_size < old_size:
                return False, f"{team.team_name} would fall below the {MIN_ROSTER} player minimum."

        if team_a_new_size > 15:
            return False, f"{self.team_a.team_name} would exceed the roster limit."
        if team_b_new_size > 15:
            return False, f"{self.team_b.team_name} would exceed the roster limit."

        return True, f"{self.team_b.team_name} has accepted the trade."

    # Executes the trade once the evaluation is valid
    def execute_trade(self):
        current_date = self.league.calendar.current_date
        offered_text = ", ".join([describe_player(p) for p in self.assets_offered] + [f"{p.label()} pick" for p in self.picks_offered])
        requested_text = ", ".join([describe_player(p) for p in self.assets_requested] + [f"{p.label()} pick" for p in self.picks_requested])
        for pick in self.picks_offered:
            pick.owner = self.team_b
        for pick in self.picks_requested:
            pick.owner = self.team_a

        for player in self.assets_offered:
            self.team_a.roster.remove(player)
            self.team_a.payroll -= player.salary
            self.team_b.roster.append(player)
            self.team_b.payroll += player.salary
            player.last_traded_date = current_date

        for player in self.assets_requested:
            self.team_b.roster.remove(player)
            self.team_b.payroll -= player.salary
            self.team_a.roster.append(player)
            self.team_a.payroll += player.salary
            player.last_traded_date = current_date

        # Both teams are now "cooling off", which keeps CPU teams from trading every few days
        for team in (self.team_a, self.team_b):
            team.last_trade_date = current_date
            team.trade_count += 1

        self.league.trade_log.append(
            (current_date, f"{self.team_a.team_name} send {offered_text} to {self.team_b.team_name} for {requested_text}")
        )

        self.assets_offered.clear()
        self.assets_requested.clear()
        self.picks_offered.clear()
        self.picks_requested.clear()

        self.league.fill_cpu_rosters(teams=[self.team_a, self.team_b])   # a CPU team that gave up more players than it got signs free agents back up to 12
        self.league.refresh_minutes(self.team_a, self.team_b)


# A CPU trade proposal waiting on the user. It stays valid until a player in it moves in another
# transaction, or the Trade Deadline phase begins.
class TradeOffer:
    picks_offered = ()      # class defaults so offers saved before picks could be traded still load
    picks_requested = ()

    def __init__(self, trade, date):
        self.team_a = trade.team_a            # the CPU team making the offer
        self.team_b = trade.team_b            # the user's team
        self.offered = list(trade.assets_offered)      # players the CPU gives
        self.requested = list(trade.assets_requested)  # players the CPU wants from the user
        self.picks_offered = list(trade.picks_offered)      # draft picks the CPU gives
        self.picks_requested = list(trade.picks_requested)  # draft picks the CPU wants from the user
        self.date = date

    def is_valid(self, league):
        if not is_trading_open(league):
            return False
        players = self.offered + self.requested
        return (all(p in self.team_a.roster for p in self.offered)
                and all(p in self.team_b.roster for p in self.requested)
                and all(p.contract_years > 0 for p in players)   # a player whose contract has run out can't be traded
                and all(p in league.draft_picks and p.owner is self.team_a for p in self.picks_offered)
                and all(p in league.draft_picks and p.owner is self.team_b for p in self.picks_requested))

    def to_trade(self, league):
        trade = Trade(league)
        trade.select_team(self.team_a, self.team_b)
        trade.assets_offered = list(self.offered)
        trade.assets_requested = list(self.requested)
        trade.picks_offered = list(self.picks_offered)
        trade.picks_requested = list(self.picks_requested)
        return trade


# Short one-line description of a player, used in the trade log and offers
def describe_player(player):
    return f"{player.player_first} {player.player_last} ({player.position}, {player.overall} OVR, age {player.age})"

# Returns True while trades can happen
def is_trading_open(league):
    return league.calendar.phase in TRADING_PHASES

# Assigns expected salary based on contract value
def get_expected_salary(contract_value):
    if contract_value >= 90:
        return 35_000_000
    elif contract_value >= 80:
        return 17_500_000
    elif contract_value >= 70:
        return 7_500_000
    elif contract_value >= 60:
        return 3_000_000
    else:
        return 750_000

# Calculates trade value based on overall, potential for young players, age, and salary
# Stars are worth far more than their rating alone says: a 95 is not just a bit better than a 85, he is the kind of
# player a team builds around. Above STAR_START the value climbs with the square of the gap, so one superstar
# costs several good assets. Young players count by where they are expected to end up (halfway to their potential).
STAR_START = 78
STAR_WEIGHT = 0.35

def star_premium(player):
    outlook = (player.overall + player.potential) / 2 if player.age <= 25 else player.overall
    return max(0, outlook - STAR_START) ** 2 * STAR_WEIGHT

def calculate_trade_value(player):
    value = player.overall + star_premium(player)

    if player.age <= 25:
        value += player.potential * 0.4
    elif player.age <= 32:
        value += 10
    else:
        years_past_prime = player.age - 32
        value -= (years_past_prime ** 2) * 1

    expected = get_expected_salary(player.contract_value)
    if player.salary < expected:
        value += 10
    elif player.salary > expected:
        value -= 10

    if player.contract_years >= 4 and player.salary < expected:
        value += 10
    elif player.contract_years >= 4 and player.salary > expected:
        value -= 10

    return value

# What a freshly generated league looks like: average team OVR and the spread between teams (standard deviation).
# The tier thresholds were tuned around these values.
LEAGUE_START_AVG_OVR = 77.6
LEAGUE_START_OVR_SD = 4.5
MIN_OVR_SD = 2.5   # floor so a very tight league doesn't blow tiny gaps up into huge ones

# Returns (average, standard deviation) of team OVR across the league
def get_league_ovr_stats(league):
    overalls = [t.get_average_overall() for t in league.teams]
    mean = sum(overalls) / len(overalls)
    sd = (sum((o - mean) ** 2 for o in overalls) / len(overalls)) ** 0.5
    return mean, sd

# A team's OVR measured against the rest of the league, expressed on the league-start scale.
# As development makes the whole league better, and the gaps between teams shrink or grow, tiers still mean
# "this far above or below the league average" instead of drifting with the raw numbers.
def get_relative_overall(team, league_stats=None):
    avg_ovr = team.get_average_overall()
    if league_stats is None:
        return avg_ovr
    mean, sd = league_stats
    z = (avg_ovr - mean) / max(sd, MIN_OVR_SD)
    return LEAGUE_START_AVG_OVR + z * LEAGUE_START_OVR_SD

# Calculates the preseason score for a team
def calculate_preseason_score(team, league_stats=None):
    avg_ovr = get_relative_overall(team, league_stats)
    normalized_ovr = (avg_ovr - 65) / 30
    return normalized_ovr

# Calculates the deadline score for a team
def calculate_deadline_score(team, league_stats=None):
    win_pct = team.win_pct if (team.wins + team.losses) > 0 else 0.5
    avg_ovr = get_relative_overall(team, league_stats)
    normalized_ovr = (avg_ovr - 70) / 30
    score = (win_pct * 0.6) + (normalized_ovr * 0.4)
    return score

# Determines the tier of a team (pass league_stats from get_league_ovr_stats to rate the team against the league)
def get_team_tier(team, phase="deadline", league_stats=None):
    if phase == "preseason":
        score = calculate_preseason_score(team, league_stats)
    else:
        score = calculate_deadline_score(team, league_stats)

    if score >= 0.8:
        return "Champion Favorite"
    elif score >= 0.64:
        return "Contender"
    elif score >= 0.45:
        return "Playoff Team"
    elif score >= 0.3:
        return "Retooling"
    else:
        return "Rebuilding"

# Assigns tiers to all teams, then sets each team's trade posture from its new tier.
# Posture is held until the next evaluation (new season or trade deadline), so a team that buys veterans
# doesn't turn around and start selling them just because its core got older.
def assign_all_tiers(league, phase="deadline"):
    league_stats = get_league_ovr_stats(league)
    for team in league.teams:
        team.tier = get_team_tier(team, phase, league_stats)
    for team in league.teams:
        team.posture = get_team_posture(team)

# Checks if a player is tradeable
def is_tradeable(player, current_date):
    from RLplayer import Rookie

    # A player whose contract has run out is no longer under contract, so he can't be traded
    if player.contract_years <= 0:
        return False

    # Recently Traded players cannot be traded for 45 days
    if player.last_traded_date:
        days_since_trade = (current_date - player.last_traded_date).days
        if days_since_trade < 45:
            return False

    # Newly signed players cant be traded for 60 days unless its a rookie being traded on draft day
    if player.acquired_date:
        days_since_acquired = (current_date - player.acquired_date).days

        if isinstance(player, Rookie) and days_since_acquired == 0:
            return True

        if days_since_acquired < 60:
            return False

    return True


# ---------------------------------------------------------------------------
# CPU trade logic
# ---------------------------------------------------------------------------

# Decides what a CPU team is trying to do right now, from its tier and the shape of its roster.
#   Buyer          - contender (or playoff team) with a prime-age core, spends young assets to add veterans
#   Seller         - retooling/rebuilding team, moves veterans for young assets
#   Seller-Reload  - contender/playoff team with an aging core and no pipeline, sells to restock
#   Holder         - stands pat
def get_team_posture(team):
    if not team.roster or team.tier is None:
        return "Holder"

    top_players = sorted(team.roster, key=lambda p: p.overall, reverse=True)[:5]
    core_age = sum(p.age for p in top_players) / len(top_players)
    young_talent = [p for p in team.roster if p.age <= 24 and p.potential >= 75]
    pipeline_strength = len(young_talent)

    if team.tier in ("Contender", "Champion Favorite"):
        if core_age <= 31:
            return "Buyer"
        return "Seller-Reload" if pipeline_strength < 2 else "Holder"
    elif team.tier == "Playoff Team":
        if core_age >= 30 and pipeline_strength < 2:
            return "Seller-Reload"
        if core_age < 30:
            return "Buyer"
        return "Holder"
    else:  # Retooling, Rebuilding
        return "Seller"

# A team's untouchable asset is its best young cornerstone: young with high potential, highest trade value.
# Teams that are selling will move anyone, so they have none.
def get_untouchables(team):
    if team.posture in SELLER_POSTURES:
        return []
    cornerstones = [p for p in team.roster if p.age <= YOUNG_MAX_AGE and p.potential >= 75]
    if not cornerstones:
        return []
    return [max(cornerstones, key=calculate_trade_value)]

# A team's top players by overall. A buyer won't give these up.
def get_core_players(team, count=3):
    return sorted(team.roster, key=lambda p: p.overall, reverse=True)[:count]

# True if the team would still have someone at the position after giving one player away and getting another
def keeps_position(team, giving, getting):
    remaining = sum(1 for p in team.roster if p.position == giving.position and p is not giving)
    if getting.position == giving.position:
        remaining += 1
    return remaining >= 1

# Whether a CPU team is allowed to make another trade right now
def can_cpu_trade(team, today):
    if team.trade_count >= MAX_TRADES_PER_TEAM:
        return False
    if team.last_trade_date is not None and (today - team.last_trade_date).days < TEAM_TRADE_SPACING_DAYS:
        return False
    return True

# A CPU team that is rebuilding keeps its own first round picks; every other pick of its can be part of a trade it proposes.
def cpu_will_trade_pick(team, league, pick):
    if team is league.user_team:
        return True
    return not (pick.round == 1 and team.tier == "Rebuilding")

# Draft picks a team could put into a trade it proposes
def tradeable_picks(league, team):
    return [p for p in league.draft_picks if p.owner is team and cpu_will_trade_pick(team, league, p)]

# A team needs at least this many players left after a trade it proposes
MIN_ROSTER_AFTER_TRADE = 11   # a CPU team signs a free agent to get back to 12

# The young and veteran players a trade between these two teams can be built from (see find_one_for_one)
def trade_candidates(league, team_a, team_b, a_gives):
    today = league.calendar.current_date
    if a_gives == "young":
        young_side, vet_side = team_a, team_b
    else:
        young_side, vet_side = team_b, team_a

    young_cands = [p for p in young_side.roster if p.age <= YOUNG_MAX_AGE and is_tradeable(p, today)]
    vet_cands = [p for p in vet_side.roster if p.age >= VET_MIN_AGE and is_tradeable(p, today)]
    vet_cands = sorted(vet_cands, key=lambda p: p.overall, reverse=True)[:6]

    if young_side is not league.user_team:
        protected = get_untouchables(young_side) + get_core_players(young_side)
        young_cands = [p for p in young_cands if p not in protected]
        # the team getting the veteran wants someone who would crack its top 5
        ovrs = sorted((p.overall for p in young_side.roster), reverse=True)
        floor = ovrs[4] if len(ovrs) >= 5 else 0
        vet_cands = [p for p in vet_cands if p.overall >= floor]
    return young_side, vet_side, young_cands, vet_cands

# Looks for a 1-for-1 trade between two teams. team_a is the offering team, team_b is the one being asked.
#   a_gives == "young": team_a is buying. It pays with a young player and gets a veteran.
#   a_gives == "vet":   team_a is selling. It sends a veteran and gets a young player.
# Only CPU teams are protected by the untouchable/core rules; the user decides for themselves.
# With sweeten=True, a pair that is a little short on value can be made to work by team_a adding one of its draft picks.
# Returns an unexecuted Trade that passes evaluate_trade, or None.
def find_one_for_one(league, team_a, team_b, a_gives, sweeten=False):
    young_side, vet_side, young_cands, vet_cands = trade_candidates(league, team_a, team_b, a_gives)
    sweeteners = sorted(tradeable_picks(league, team_a), key=lambda p: pick_value(league, p)) if sweeten else []

    probe = Trade(league)
    probe.select_team(team_a, team_b)
    best = None
    for vet in vet_cands:
        for young in young_cands:
            if vet.overall < young.overall + MIN_UPGRADE:
                continue
            if not keeps_position(young_side, young, vet) or not keeps_position(vet_side, vet, young):
                continue
            if a_gives == "young":
                probe.assets_offered, probe.assets_requested = [young], [vet]
            else:
                probe.assets_offered, probe.assets_requested = [vet], [young]
            probe.picks_offered = []
            ok, _ = probe.evaluate_trade()
            if not ok and sweeten and probe.value_margin() < 0:
                for pick in sweeteners:   # cheapest pick first
                    probe.picks_offered = [pick]
                    ok, _ = probe.evaluate_trade()
                    if ok:
                        break
            if not ok:
                continue
            margin = probe.value_margin()
            if best is None or margin < best[0]:   # the smallest overpay that still works
                best = (margin, list(probe.assets_offered), list(probe.assets_requested), list(probe.picks_offered))

    if best is None:
        return None
    trade = Trade(league)
    trade.select_team(team_a, team_b)
    trade.assets_offered = best[1]
    trade.assets_requested = best[2]
    trade.picks_offered = best[3]
    return trade

# A veteran for a draft pick, with no player coming back.
#   a_gives == "young": team_a is buying. It offers one of its picks for a veteran of team_b.
#   a_gives == "vet":   team_a is selling. It sends a veteran and asks for one of team_b's picks.
# Returns an unexecuted Trade that passes evaluate_trade (the smallest overpay), or None.
def find_vet_for_pick(league, team_a, team_b, a_gives):
    today = league.calendar.current_date
    buyer, seller = (team_a, team_b) if a_gives == "young" else (team_b, team_a)
    vets = [p for p in seller.roster if p.age >= VET_MIN_AGE and is_tradeable(p, today)]
    vets = sorted(vets, key=lambda p: p.overall, reverse=True)[:6]
    # the veteran has to be good enough to matter to the team getting him: top 5 for a CPU team, top 8 for the user
    depth = 7 if buyer is league.user_team else 4
    ovrs = sorted((p.overall for p in buyer.roster), reverse=True)
    floor = ovrs[depth] if len(ovrs) > depth else 0
    vets = [p for p in vets if p.overall >= floor]
    vets = [p for p in vets if sum(1 for q in seller.roster if q.position == p.position and q is not p) >= 1]
    if seller.roster_count() - 1 < MIN_ROSTER_AFTER_TRADE:
        return None
    giver = team_a if a_gives == "young" else team_b
    picks = tradeable_picks(league, giver)

    probe = Trade(league)
    probe.select_team(team_a, team_b)
    best = None
    for vet in vets:
        for pick in picks:
            if a_gives == "young":
                probe.assets_offered, probe.assets_requested = [], [vet]
                probe.picks_offered, probe.picks_requested = [pick], []
            else:
                probe.assets_offered, probe.assets_requested = [vet], []
                probe.picks_offered, probe.picks_requested = [], [pick]
            ok, _ = probe.evaluate_trade()
            if not ok:
                continue
            margin = probe.value_margin()
            if best is None or margin < best[0]:
                best = (margin, list(probe.assets_offered), list(probe.assets_requested), list(probe.picks_offered), list(probe.picks_requested))
    if best is None:
        return None
    trade = Trade(league)
    trade.select_team(team_a, team_b)
    trade.assets_offered, trade.assets_requested = best[1], best[2]
    trade.picks_offered, trade.picks_requested = best[3], best[4]
    return trade

# What CPU teams use to build a trade: about half the time a veteran-for-pick deal is tried first, then a plain
# player swap, then a swap with a pick added to close a small value gap.
def find_cpu_trade(league, team_a, team_b, a_gives):
    attempts = [lambda: find_one_for_one(league, team_a, team_b, a_gives),
                lambda: find_one_for_one(league, team_a, team_b, a_gives, sweeten=True)]
    pick_deal = lambda: find_vet_for_pick(league, team_a, team_b, a_gives)
    if random.random() < PICK_DEAL_FIRST:
        attempts.insert(0, pick_deal)
    else:
        attempts.insert(1, pick_deal)
    for attempt in attempts:
        trade = attempt()
        if trade is not None:
            return trade
    return None
