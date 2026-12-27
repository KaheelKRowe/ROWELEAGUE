import random
from datetime import timedelta

from RLplayer import Player
from RLdata import player_first, player_last, position, conferences, ROSTER_BLUEPRINTS
from RLteam import Team, TAX_LINE, TAX_RATE, MIN_ROSTER, RosterTooSmall
from RLcalendar import Calendar
from RLdraft import Draft
from RLplayoffs import Playoffs, ROUND_NAMES
from RLschedule import build_schedule
from RLgame import GameContext, simulate_game
from RLstats import StatLine
import RLawards
from RLdifficulty import starting_teams
import RLpicks
from RLcontracts import evaluate_offer, min_acceptable_salary, ContractsPending, MAX_ASK_RATIO
from RLtrades import (assign_all_tiers, is_trading_open, find_cpu_trade, can_cpu_trade, TradeOffer,
                      SELLER_POSTURES, DAILY_TRADE_CHANCE, MAX_TRADES_PER_DAY, DAILY_OFFER_CHANCE, MAX_PENDING_OFFERS)

# Free agents nobody wants retire so the pool doesn't grow forever (see League.retire_unwanted_free_agents)
FA_RETIRE_AGE = 33            # 33 or older and rated below FA_KEEP_OVR retires
FA_KEEP_OVR = 65              # rated this high or better, a player is never retired for waiting
FA_UNSIGNED_SEASONS = 3       # unsigned this many rollovers in a row retires (young players with real potential excepted)
FA_YOUNG_AGE, FA_YOUNG_POTENTIAL = 24, 70

CPU_RAISE_LIMIT = 1.2    # a CPU team will pay a free agent up to 20% over his ask


class League:
    difficulty = "Easy"  # a class default so saves made before difficulty existed still load
    draft_done = False   # a class default so saves made before this existed still load
    history = ()         # ...same for the season-by-season record (see RLawards)
    draft_picks = ()     # ...and for the draft picks (see RLpicks)
    offer_arrived = None # the trade offer that arrived on the day that just passed, if any
    stop_on_offers = True  # a simulation stops on the day a trade offer arrives (tests and automatic runs turn this off)

    def __init__(self):
        self.teams = []
        self.free_agents = []
        self.calendar = Calendar()
        self.all_players = []
        self.generate_teams()
        self.distribute_players()
        self.generate_free_agents()
        for team in self.teams:
            team.assign_minutes()
        assign_all_tiers(self, "preseason")
        self.user_team = None
        self.season = 1
        self.champions = []
        self.history = []          # one record per finished season: champion, awards, All-League teams, leaders (see RLawards)
        self.trade_log = []        # (date, text) for every completed trade
        self.tax_history = []      # (season label, team name, total payroll, tax paid) for every team that paid luxury tax
        self.pending_offers = []   # CPU trade offers waiting on the user
        self.draft_done = False    # set once this season's draft has been run
        self.draft_picks = []      # every team's picks for the next few drafts (see RLpicks)
        RLpicks.ensure_picks(self)
        self.playoffs = None       # created on the first day of the Playoffs phase
        self.schedule = self.build_season_schedule()
    
    # Takes a list of team names and creates Team objects aswell as adding teams to their respective conferences
    def generate_teams(self):
        for conference, divisions in conferences.items():
            for division, teams in divisions.items():
                for team_name in teams:
                    team = Team(team_name, conference, division)
                    self.teams.append(team)
    
    # Creates a list of Player objects and adds them to the free agents pool and all players list
    def generate_free_agents(self, num_players=122):
        for _ in range(num_players):
            target_overall = random.randint(50, 75)
            
            # higher overall correlates with older age
            if target_overall >= 72:
                age = random.randint(29, 35)
            elif target_overall >= 63:
                age = random.randint(24, 30)
            else:
                age = random.randint(20, 26)
            
            player = Player(player_first, player_last, position, target_overall=target_overall, age=age)
            
            self.free_agents.append(player)
            self.all_players.append(player)
    
    def get_age_for_tier(self, tier):
        if tier == "elite":
            return random.randint(26, 32)  # prime years, matches your develop() prime window
        elif tier == "starter":
            return random.randint(22, 33)
        else:  # role
            return random.randint(19, 35)  # widest range — could be a raw prospect or a vet

    def build_roster_from_blueprint(self, blueprint, player_first, player_last):
        all_positions = ['PG', 'SG', 'SF', 'PF', 'C']
        
        elite_slots = [slot for slot in blueprint if slot[0] == "elite"]
        starter_slots = [slot for slot in blueprint if slot[0] == "starter"]
        role_slots = [slot for slot in blueprint if slot[0] == "role"]
        
        roster = []
        position_counts = {pos: 0 for pos in all_positions}
        MAX_TOP_TIER_PER_POSITION = 2  # combined elite + starter cap per position
        
        # Elite slots — guaranteed unique positions (never repeats within elite itself)
        available_positions = all_positions.copy()
        random.shuffle(available_positions)
        for i, (tier, low, high) in enumerate(elite_slots):
            pos = available_positions[i]
            target_overall = random.randint(low, high)
            age = self.get_age_for_tier(tier)
            player = Player(player_first, player_last, [pos], target_overall=target_overall, age=age)
            roster.append(player)
            position_counts[pos] += 1
        
        # Starter slots — respect the combined top-tier cap, spread as evenly as possible
        for (tier, low, high) in starter_slots:
            eligible = [pos for pos in all_positions if position_counts[pos] < MAX_TOP_TIER_PER_POSITION]
            if not eligible:
                eligible = all_positions  # fallback if somehow everything's capped
            min_count = min(position_counts[pos] for pos in eligible)
            candidates = [pos for pos in eligible if position_counts[pos] == min_count]
            pos = random.choice(candidates)
            
            target_overall = random.randint(low, high)
            age = self.get_age_for_tier(tier)
            player = Player(player_first, player_last, [pos], target_overall=target_overall, age=age)
            roster.append(player)
            position_counts[pos] += 1
        
        # Role slots — freely shuffled, no cap needed (depth is fine here)
        role_positions = (all_positions * ((len(role_slots) // len(all_positions)) + 1))[:len(role_slots)]
        random.shuffle(role_positions)
        for (tier, low, high), pos in zip(role_slots, role_positions):
            target_overall = random.randint(low, high)
            age = self.get_age_for_tier(tier)
            player = Player(player_first, player_last, [pos], target_overall=target_overall, age=age)
            roster.append(player)
        
        return roster
    
    # Distributes players to teams based on their contract value, with higher value players being distributed first to create a more balanced league. If a team cannot afford a player or has no roster spots, the player is returned to the free agents pool.
    def distribute_players(self):
        blueprint_list = (
            ["Rebuilding"] * 6 +
            ["Retooling"] * 8 +
            ["Playoff Team"] * 6 +
            ["Contender"] * 4
        )
        random.shuffle(blueprint_list)
        random.shuffle(self.teams)
        
        for team, tier_name in zip(self.teams, blueprint_list):
            blueprint = ROSTER_BLUEPRINTS[tier_name]
            roster_players = self.build_roster_from_blueprint(blueprint, player_first, player_last)
            for player in roster_players:
                team.add_player(player)
                self.all_players.append(player)
        
        # Safety net — guarantee every team reaches 12 players
        for team in self.teams:
            while len(team.roster) < 12:
                position_counts = {pos: sum(1 for p in team.roster if p.position == pos) for pos in ['PG', 'SG', 'SF', 'PF', 'C']}
                min_count = min(position_counts.values())
                eligible_positions = [pos for pos, count in position_counts.items() if count == min_count]
                chosen_position = random.choice(eligible_positions)
                
                target_overall = random.randint(45, 55)
                age = random.randint(20, 34)
                filler = Player(player_first, player_last, [chosen_position], target_overall=target_overall, age=age)
                if team.add_player(filler):
                    self.all_players.append(filler)
                else:
                    break

    # " | 18.2 PPG 5.1 RPG 3.0 APG" for a player who has played this season, otherwise nothing
    def stat_summary(self, player):
        st = player.season_stats
        if st.games == 0:
            return ""
        return f" | {st.per_game('pts'):.1f} PPG {st.per_game('reb'):.1f} RPG {st.per_game('ast'):.1f} APG"

    # "Cap Space: $X" when under the cap, otherwise how far over the cap the team is and whether it is over the tax line
    def cap_status(self, team):
        room = team.available_salary()
        if room >= 0:
            return f"Cap Space: ${room:,}"
        text = f"Over the cap by ${-room:,}"
        if team.total_payroll() > TAX_LINE:
            text += f" | OVER THE TAX LINE by ${team.total_payroll() - TAX_LINE:,}"
        return text

    # Display the roster of a team based on user input, allowing them to select a team by either name or ID. If the team is found, their roster is displayed along with payroll and cap space information. If not found, an error message is shown.
    def get_team_roster(self, team_name):
        for team in self.teams:
            if team.team_name == team_name or team.team_id == team_name:
                print(f"\n{team.team_id} | {team.team_name} | {team.conference} | {team.division} | Team OVR: {team.get_average_overall():.2f} | Payroll: ${team.active_payroll():,} | Dead Cap: ${team.dead_cap:,} | " + self.cap_status(team))
                print("-" * 60)
                for player in team.roster:
                    print(f"{player.player_id} | {player.player_first} {player.player_last} | {player.position_label} | Age: {player.age} | OVR: {player.overall} | {player.archetype} | Pot: {player.get_potential_grade()} | Salary: ${player.salary:,} | Years: {player.contract_years} | MIN: {player.minutes}" + self.stat_summary(player))
                return
        print(f"Team '{team_name}' not found.")
    
    # Plays one game and returns its BoxScore. The team with more points wins. Every player's stat line is added to
    # his season totals, and in the regular season the teams' records and points are updated too.
    # ctx holds the league-wide rating averages; pass one in when playing a whole day of games to avoid rebuilding it.
    def play_game(self, home, away, ctx=None, playoff=False):
        if ctx is None:
            ctx = GameContext(self.teams)
        box = simulate_game(home, away, ctx)
        for lines in box.lines.values():
            for player, line in lines:
                (player.playoff_stats if playoff else player.season_stats).add_game(line)
        if not playoff:
            box.winner.wins += 1
            box.loser.losses += 1
            home.points_for += box.home_score
            home.points_against += box.away_score
            away.points_for += box.away_score
            away.points_against += box.home_score
        return box

    # Builds the 60 game schedule for the current season: it starts on the first day of the season and ends the day before the playoffs.
    def build_season_schedule(self):
        start = self.calendar.current_date
        end = self.calendar.playoffs_start - timedelta(days=1)
        return build_schedule(self.teams, start, end)

    # Plays whatever is scheduled today: regular season games, or one day of the playoffs.
    # Returns the regular season games played. show controls playoff printing ("all", "user", "none", "silent").
    def play_games_today(self, show="user"):
        phase = self.calendar.phase
        played = []
        if phase in ("Regular Season", "Trade Deadline"):
            todays = [g for g in self.schedule.get(self.calendar.current_date, []) if g.winner is None]
            ctx = GameContext(self.teams) if todays else None
            for game in todays:
                game.box = self.play_game(game.home, game.away, ctx)
                game.winner = game.box.winner
                played.append(game)
        elif phase == "Playoffs":
            if self.playoffs is None:
                self.start_playoffs()
            self.playoffs.play_day(show)
        return played

    # The games a team has on the schedule, in date order
    def get_team_schedule(self, team):
        games = [g for day in sorted(self.schedule) for g in self.schedule[day] if g.involves(team)]
        return games

    # Days until the day that closes trading (the phase changes to Trade Deadline when the date reaches it).
    # None once the deadline has passed. 1 means today is the last day to make trades.
    def days_to_deadline(self):
        if self.calendar.phase != "Regular Season":
            return None
        return (self.calendar.trade_deadline - self.calendar.current_date).days

    # Whether a simulation of this length would carry the game past the trade deadline.
    def sim_crosses_deadline(self, mode):
        days = self.days_to_deadline()
        if days is None or mode not in ("game", "week", "month"):
            return False
        if mode != "game":
            return {"week": 7, "month": 30}[mode] >= days
        upcoming = [g.date for g in self.get_team_schedule(self.user_team) if g.winner is None] if self.user_team else []
        if not upcoming:
            return True   # no game to stop at: the simulation runs on past the deadline
        return (min(upcoming) - self.calendar.current_date).days + 1 >= days

    # Simulates part of the regular season. mode: "game" (until the user's team plays), "week", "month" (30 days),
    # "deadline" (to the last day before the trade deadline, so there is still time to trade), "season" (the rest of the regular season).
    def sim_regular_season(self, mode="season"):
        if self.calendar.phase not in ("Regular Season", "Trade Deadline"):
            print(f"\nThe regular season is over. Current phase: {self.calendar.phase}")
            return
        if mode == "deadline" and self.calendar.phase != "Regular Season":
            print("\nThe trade deadline has already passed.")
            return
        if mode == "deadline" and self.days_to_deadline() <= 1:
            print("\nIt is already the last day before the trade deadline. The next day passes it.")
            return

        user = self.user_team
        day_limits = {"week": 7, "month": 30}
        trades_before = len(self.trade_log)
        phase_at_start = self.calendar.phase
        days = 0
        user_games = []

        while self.calendar.phase in ("Regular Season", "Trade Deadline"):
            if mode == "deadline" and (self.calendar.phase != "Regular Season" or self.days_to_deadline() <= 1):
                break
            played = self.advance_day()
            days += 1
            if user:
                user_games += [g for g in played if g.involves(user)]
            if self.stop_on_offers and self.offer_arrived is not None and user is not None:
                print(f"\nNew trade offer from the {self.offer_arrived.team_a.team_name}! Simulation stopped (Trades > View Offers).")
                break
            if mode == "game" and (user_games or user is None):
                break
            if mode in day_limits and days >= day_limits[mode]:
                break

        # report
        print(f"\n{self.calendar.current_date.strftime('%B %d, %Y')} | {self.calendar.phase} | simulated {days} day{'s' if days != 1 else ''}")
        if user and user_games:
            if len(user_games) <= 8:
                for g in user_games:
                    opponent = g.opponent_of(user)
                    result = "W" if g.winner is user else "L"
                    where = "vs" if g.home is user else "@"
                    print(f"  {g.date.strftime('%b %d')} | {result} {where} {opponent.team_name}")
            wins = sum(1 for g in user_games if g.winner is user)
            print(f"  Your team went {wins}-{len(user_games) - wins} in that stretch. Record: {user.wins}-{user.losses}")
        elif user and user_games == []:
            print(f"  Your team did not play. Record: {user.wins}-{user.losses}")
        new_trades = len(self.trade_log) - trades_before
        if new_trades:
            print(f"  {new_trades} trade{'s' if new_trades != 1 else ''} happened around the league (View > Trade Log).")
        if self.pending_offers:
            print(f"  You have {len(self.pending_offers)} trade offer{'s' if len(self.pending_offers) != 1 else ''} waiting.")
        if mode == "deadline" and self.calendar.phase == "Regular Season" and self.days_to_deadline() <= 1:
            print("  This is the last day before the trade deadline. Make your trades now: the next day closes trading until the next Draft.")
        if phase_at_start == "Regular Season" and self.calendar.phase == "Trade Deadline":
            print("  The trade deadline has passed. Trading is closed until the next Draft.")
        if self.calendar.phase == "Playoffs":
            print("  The regular season is over. The playoffs are ready to begin.")

    # Kept for older callers: plays out the rest of the regular season.
    def simulate_season(self):
        self.sim_regular_season("season")

    # Displays the standings for each conference and division.
    def display_standings(self):
        for conference in ["Eastern", "Western"]:
            print(f"\n{conference} Conference")
            print("=" * 50)
            
            for division in ["Atlantic", "Central", "Southeast"] if conference == "Eastern" else ["Northwest", "Pacific", "Southwest"]:
                print(f"\n  {division} Division")
                print("  " + "-" * 45)
                print(f"  {'Team':<20} {'W':<5} {'L':<5} {'PCT':<8} {'DIFF':<6}")
                
                division_teams = [t for t in self.teams if t.conference == conference and t.division == division]
                division_teams.sort(key=lambda t: t.win_pct, reverse=True)
                
                for team in division_teams:
                    pct = team.win_pct
                    games = team.wins + team.losses
                    diff = (team.points_for - team.points_against) / games if games else 0
                    print(f"  {team.team_name:<20} {team.wins:<5} {team.losses:<5} {pct:<8.3f} {diff:>+5.1f}")

    # End of season actions, handles removing retiring players and players whose contracts have expired, resetting team records and dead cap, and re-evaluating team tiers for the new season.
    def end_of_season(self, season_label=None):
        if season_label is None:
            season_label = self.calendar.get_season_label()
        self.calendar.display_date()
        print(f"\nSeason {season_label} has ended.")

        self.season += 1
        self.draft_done = False   # the new season's draft hasn't been held
        self.ensure_draft_picks()

        # Keep each player's stats for the season that just ended, then start fresh
        for player in self.all_players:
            if player.season_stats.games or player.playoff_stats.games:
                player.season_history.append((season_label, player.season_stats, player.playoff_stats))
            player.season_stats = StatLine()
            player.playoff_stats = StatLine()

        for team in self.teams:
            team.wins = 0
            team.losses = 0
            team.points_for = 0
            team.points_against = 0
            team.tax_paid = 0
            team.dead_cap = 0
            team.trade_count = 0
            team.last_trade_date = None

        # Only players currently on a team can have a contract expire. Free agents already sit in the pool.
        on_a_team = {p.player_id for team in self.teams for p in team.roster}

        to_retire = []
        to_free_agency = []

        for player in self.all_players:
            player.develop()
            if player.age >= 40:
                to_retire.append(player)
            elif player.contract_years <= 0 and player.player_id in on_a_team:
                to_free_agency.append(player)

        # Retirements and expired contracts leave the roster without dead cap, since nothing is owed.
        for player in to_retire:
            self.all_players.remove(player)
            if player in self.free_agents:
                self.free_agents.remove(player)
            for team in self.teams:
                team.remove_player(player.player_id, charge_dead_cap=False)
        
        for player in to_free_agency:
            self.free_agents.append(player)
            for team in self.teams:
                team.remove_player(player.player_id, charge_dead_cap=False)

        # Free agents come back on a fresh contract so they don't carry a used-up one onto their next team.
        for player in self.free_agents:
            if player.contract_years <= 0:
                player.salary = player.generate_contract()
                player.contract_years = player.generate_contract_years()

        # Players who signed with a team start their count over; everyone who sat in the pool through the whole season adds one.
        just_added = {p.player_id for p in to_free_agency}
        for player in self.all_players:
            if player.player_id in on_a_team:
                player.seasons_unsigned = 0
        for player in self.free_agents:
            if player.player_id not in just_added:
                player.seasons_unsigned += 1
        self.retire_unwanted_free_agents()

        # Teams that lost players to expired contracts sign replacements before the season starts.
        self.fill_cpu_rosters()

        # A new season starts: players have aged, so refresh minutes and re-evaluate tiers from team overall.
        self.refresh_minutes(*self.teams)
        assign_all_tiers(self, "preseason")

        # ...and it gets a fresh schedule and playoff bracket
        self.playoffs = None
        self.schedule = self.build_season_schedule()

    # Free agents nobody wants retire: anyone 27 or older rated under 50, veterans (33+) rated under 65, and anyone who has gone
    # unsigned for FA_UNSIGNED_SEASONS rollovers in a row, unless he is rated 65+ or is a young player with real potential.
    def should_retire_unsigned(self, player):
        if player.age >= 27 and player.overall < 50:
            return True
        if player.age >= FA_RETIRE_AGE and player.overall < FA_KEEP_OVR:
            return True
        if player.seasons_unsigned >= FA_UNSIGNED_SEASONS and player.overall < FA_KEEP_OVR:
            return not (player.age <= FA_YOUNG_AGE and player.potential >= FA_YOUNG_POTENTIAL)
        return False

    def retire_unwanted_free_agents(self):
        for player in [p for p in self.free_agents if self.should_retire_unsigned(p)]:
            self.free_agents.remove(player)
            self.all_players.remove(player)

    # Handles the logic for the cpu free agency signing, including the positonal need based signing, and upgrading.    
    def cpu_free_agency_day(self):
        for team in self.teams:
            if team != self.user_team:
                needs = team.get_positional_needs()
                    
                if needs:
                    # need based signing
                    for pos in needs:
                        best, price = None, None
                        for player in self.free_agents:
                            if player.position == pos and (best is None or player.overall > best.overall):
                                offer = self.cpu_signing_price(team, player)
                                if offer is not None:
                                    best, price = player, offer
                        if best and self.cpu_sign(team, best, price):
                            print(f"{team.team_name} signed {best.player_first} {best.player_last} | {best.position} | OVR: {best.overall}")
                else:
                    # upgrade check
                    for pos in ['PG', 'SG', 'SF', 'PF', 'C']:
                        roster_at_pos = [p for p in team.roster if p.position == pos]
                        if not roster_at_pos:
                            continue
                        weakest = min(roster_at_pos, key=lambda p: p.overall)
                        best, price = None, None
                        for player in self.free_agents:
                            if player.position == pos and player.overall > weakest.overall + 3 and (best is None or player.overall > best.overall):
                                offer = self.cpu_signing_price(team, player)
                                if offer is not None:
                                    best, price = player, offer
                        if best:
                            team.remove_player(weakest.player_id)
                            self.free_agents.append(weakest)
                            self.cpu_sign(team, best, price)
                            self.refresh_minutes(team)
                            print(f"{team.team_name} signed {best.player_first} {best.player_last} and released {weakest.player_first} {weakest.player_last}")
    
    # The teams a new game may start with at this difficulty, weakest first
    def starting_teams(self, difficulty):
        return starting_teams(self.teams, difficulty)

    # Makes sure every team has its picks for the next few drafts
    def ensure_draft_picks(self):
        RLpicks.ensure_picks(self)

    # ---- History ----
    # Keeps the season's record (see RLawards) and announces the awards. Called when the playoffs end.
    def record_season_awards(self, playoffs):
        record = RLawards.record_season(self, playoffs)
        print("\nSeason awards")
        for name, e in record["awards"].items():
            print(f"  {name}: {e['name']} ({e['team']}, {e['pos']}) | {e['line']}")
        return record

    # ---- Contracts ----
    # contract_years is the number of seasons left, counting the one being played. When the season ends (the Draft phase begins)
    # every player on a team loses a year, and anyone left at zero has an expired contract that must be decided.
    def tick_contracts(self):
        for team in self.teams:
            for player in team.roster:
                player.contract_years -= 1
        self.draft_done = False

    # Players on a team whose contract has run out
    def expired_players(self, team):
        return [p for p in team.roster if p.contract_years <= 0]

    # Players in the last year of their contract (they expire when this season ends)
    def final_year_players(self, team):
        return [p for p in team.roster if p.contract_years == 1]

    # Re-signs an expired player for the given contract. Teams can go over the cap to re-sign their own players,
    # so only the roster payroll changes; the luxury tax is still assessed when the playoffs begin.
    def resign_player(self, team, player, salary, years):
        if player.contract_years > 0 or not team.has_room():
            return False
        team.payroll += salary - player.salary
        player.salary = salary
        player.contract_years = years
        player.asking_salary = None
        player.asking_years = None
        return True

    # Lets an expired player go. He joins the free agent pool asking for his new contract. Nothing is owed, so no dead cap.
    def release_expired(self, team, player):
        if player.asking_salary is None:
            player.set_asking_contract()
        team.remove_player(player.player_id, charge_dead_cap=False)
        player.salary = player.asking_salary
        player.contract_years = player.asking_years
        player.asking_salary = None
        player.asking_years = None
        player.acquired_date = self.calendar.current_date
        self.free_agents.append(player)

    # Would this CPU team keep this expired player? Players near the top of the roster usually stay, and a player who isn't
    # willing to stay at a fair price (see RLcontracts) or who would push a team that isn't a contender over the tax line leaves.
    def cpu_wants_to_keep(self, team, player):
        by_ovr = sorted(team.roster, key=lambda p: p.overall, reverse=True)
        rank = by_ovr.index(player)
        chance = 0.9 if rank < 5 else 0.7 if rank < 9 else 0.15
        if player.age <= 24 and player.potential >= 75:
            chance = max(chance, 0.8)
        if player.age >= 35:
            chance *= 0.6
        if not team.has_room() or random.random() > chance:
            return False, None
        salary, years = player.ask_terms()
        verdict = evaluate_offer(player, team, salary, salary, re_signing=True)
        if not verdict["accepted"]:
            # he'll stay for a raise of up to 20%
            raise_to = min_acceptable_salary(player, team, salary, re_signing=True)
            if raise_to is None or raise_to > salary * 1.2:
                return False, None
            salary = raise_to
        payroll_after = team.total_payroll() + salary   # his old salary no longer counts
        if payroll_after > TAX_LINE and team.tier not in ("Champion Favorite", "Contender"):
            return False, None
        return True, salary

    # CPU teams decide on their expired players as free agency opens
    def process_cpu_contracts(self):
        for team in self.teams:
            if team is self.user_team:
                continue
            for player in sorted(self.expired_players(team), key=lambda p: p.overall, reverse=True):   # best players first
                player.set_asking_contract()
                keep, salary = self.cpu_wants_to_keep(team, player)
                if keep:
                    self.resign_player(team, player, salary, player.asking_years)
                else:
                    self.release_expired(team, player)
        self.refresh_minutes(*self.teams)

    # Re-signs every expired player on the user's team at his asking price, or lets him go if that isn't possible.
    # The game never calls this; it's here for tests and for a future web version that wants a quick option.
    def auto_resolve_user_contracts(self):
        team = self.user_team
        for player in self.expired_players(team):
            player.set_asking_contract()
            salary, years = player.asking_salary, player.asking_years
            if team.has_room() and evaluate_offer(player, team, salary, salary, re_signing=True)["accepted"]:
                self.resign_player(team, player, salary, years)
            else:
                self.release_expired(team, player)
        self.refresh_minutes(team)

    # Signs the best free agents the user's team can fit until it has MIN_ROSTER players.
    # The game never calls this; it's here for tests and for a future web version that wants a quick option.
    def auto_fill_user_roster(self):
        team = self.user_team
        while team.roster_count() < MIN_ROSTER:
            options = [p for p in self.free_agents if team.can_sign(p)[0]]
            if not options:
                break
            best = max(options, key=lambda p: p.overall)
            team.add_player(best)
            self.free_agents.remove(best)
            best.acquired_date = self.calendar.current_date
        self.refresh_minutes(team)

    # Can this CPU team sign this free agent under the cap rules? (Cap space, or a minimum-type contract.)
    def can_afford(self, team, player):
        return team.can_sign(player)[0]

    # Free agents turn down CPU teams the same way they turn down the user: the player scores the team (winning, role, money).
    # A CPU team will pay up to `raise_limit` times his ask to win him. Returns the salary he would sign for, or None if he
    # won't sign or the team can't fit that salary.
    def cpu_signing_price(self, team, player, raise_limit=CPU_RAISE_LIMIT):
        ask = player.salary
        if evaluate_offer(player, team, ask, ask)["accepted"]:
            price = ask
        else:
            price = min_acceptable_salary(player, team, ask)
            if price is None or price > ask * raise_limit:
                return None
        player.salary = price
        try:
            fits = team.can_sign(player)[0]
        finally:
            player.salary = ask
        return price if fits else None

    def cpu_sign(self, team, player, price):
        ask = player.salary
        player.salary = price
        if not team.add_player(player):
            player.salary = ask
            return False
        self.free_agents.remove(player)
        player.acquired_date = self.calendar.current_date
        return True

    # At the end of the regular season, every team whose payroll (plus dead cap) is over the tax line pays tax on the excess.
    def assess_luxury_tax(self):
        label = self.calendar.get_season_label()
        for team in self.teams:
            over = team.total_payroll() - TAX_LINE
            team.tax_paid = int(over * TAX_RATE) if over > 0 else 0
            if team.tax_paid:
                self.tax_history.append((label, team.team_name, team.total_payroll(), team.tax_paid))

    # Every CPU team signs the best free agents it can afford until it has at least `minimum` players, taking positions with fewer than two players first.
    def fill_cpu_rosters(self, minimum=12, teams=None):
        for team in (self.teams if teams is None else teams):
            if team is self.user_team:
                continue
            while len(team.roster) < minimum:
                # players who will sign for a normal raise first; a team that is short of players pays more if it has to
                prices = {}
                for limit in (CPU_RAISE_LIMIT, MAX_ASK_RATIO):
                    for p in self.free_agents:
                        price = self.cpu_signing_price(team, p, limit)
                        if price is not None:
                            prices[p] = price
                    if prices:
                        break
                if not prices:
                    break
                needs = team.get_positional_needs()
                pool = [p for p in prices if p.position in needs] or list(prices)
                best = max(pool, key=lambda p: p.overall)
                if not self.cpu_sign(team, best, prices[best]):
                    break
            self.refresh_minutes(team)

    # Runs the draft for the league
    def run_draft(self):
        draft = Draft(self)
        draft.conduct_draft()
        self.draft_done = True
        self.ensure_draft_picks()
    
    # Creates the playoff bracket from the final standings
    def start_playoffs(self):
        self.playoffs = Playoffs(self)
        self.playoffs.start()
        return self.playoffs

    # Simulates part of the playoffs. mode: "game" (one day of games), "round" (until the current round ends),
    # "finals" (until the Finals begin), "all" (the whole playoffs).
    def sim_playoffs(self, mode="all"):
        if self.calendar.phase != "Playoffs":
            print(f"\nThe playoffs are not currently open. Current phase: {self.calendar.phase}")
            return
        if self.playoffs is None:
            self.start_playoffs()
        playoffs = self.playoffs
        if playoffs.is_complete:
            print("\nThe playoffs are over.")
            return

        starting_round = playoffs.round_index
        show = "all" if mode == "game" else "user"
        while not playoffs.is_complete:
            self.advance_day(show=show)
            if mode == "game":
                break
            if mode == "round" and playoffs.round_index != starting_round:
                break
            if mode == "finals" and playoffs.round_index == len(ROUND_NAMES) - 1:
                break

    def refresh_minutes(self, *teams):
            for team in teams:
                team.assign_minutes()

    # Moves the game forward one day. This is the one place days pass, so everything that happens daily happens here:
    # CPU trading, the day's games, and the tier evaluation when the trade deadline arrives.
    # Returns the regular season games played that day.
    def advance_day(self, user_offers=True, show="none"):
        self.expire_offers()
        self.offer_arrived = None
        if is_trading_open(self):
            self.cpu_to_cpu_trades()
            if user_offers:
                self.offer_arrived = self.generate_user_offer()
        played = self.play_games_today(show)
        phase_before = self.calendar.phase
        if phase_before == "Draft" and self.user_team is not None and self.expired_players(self.user_team):
            # Blocked only on the day that would open free agency. Nothing else happens on these days, so nothing is skipped.
            if self.calendar.current_date + timedelta(days=1) >= self.calendar.free_agency_start:
                raise ContractsPending("Decide on your players whose contracts have run out first.")
        if phase_before == "Free Agency" and self.user_team is not None and self.user_team.roster_count() < MIN_ROSTER:
            # Blocked only on the day that would start the season, so the user can still sign players until then.
            if self.calendar.current_date + timedelta(days=1) >= self.calendar.season_end:
                raise RosterTooSmall(f"You need at least {MIN_ROSTER} players before the season starts. You have {self.user_team.roster_count()}.")
        self.calendar.advance_day()
        if phase_before == "Playoffs" and self.calendar.phase == "Draft":
            self.tick_contracts()
        if phase_before == "Draft" and self.calendar.phase == "Free Agency":
            self.process_cpu_contracts()
        if phase_before == "Regular Season" and self.calendar.phase == "Trade Deadline":
            assign_all_tiers(self, "deadline")
        if phase_before != "Playoffs" and self.calendar.phase == "Playoffs":
            self.assess_luxury_tax()
        self.expire_offers()
        return played

    # CPU teams that are selling shop a veteran to buying teams. At most MAX_TRADES_PER_DAY trades happen per day,
    # and every team is limited by a cooldown and a per-season trade count so rosters don't churn.
    def cpu_to_cpu_trades(self):
        if not is_trading_open(self):
            return []
        today = self.calendar.current_date
        completed = []

        sellers = [t for t in self.teams if t is not self.user_team and can_cpu_trade(t, today)
                   and t.posture in SELLER_POSTURES]
        buyers = [t for t in self.teams if t is not self.user_team and can_cpu_trade(t, today)
                  and t.posture == "Buyer"]
        random.shuffle(sellers)

        for seller in sellers:
            if len(completed) >= MAX_TRADES_PER_DAY:
                break
            if random.random() > DAILY_TRADE_CHANCE or not can_cpu_trade(seller, today):
                continue
            random.shuffle(buyers)
            for buyer in buyers:
                if buyer is seller or not can_cpu_trade(buyer, today):
                    continue
                trade = find_cpu_trade(self, buyer, seller, "young")
                if trade is None:
                    continue
                ok, _ = trade.evaluate_trade()
                if ok:
                    trade.execute_trade()   # recorded in the trade log, not printed
                    completed.append(trade)
                    break
        return completed

    # Now and then a CPU team sends the user a proposal. Buyers offer a young player for one of the user's veterans;
    # sellers offer a veteran for one of the user's young players. The CPU has to meet the user's tier expectation.
    def generate_user_offer(self):
        user = self.user_team
        if user is None or not user.roster or random.random() > DAILY_OFFER_CHANCE:
            return None
        if len(self.pending_offers) >= MAX_PENDING_OFFERS:
            return None
        today = self.calendar.current_date
        tied_up = [p for offer in self.pending_offers for p in offer.offered + offer.requested + list(offer.picks_offered) + list(offer.picks_requested)]

        cpus = [t for t in self.teams if t is not user and can_cpu_trade(t, today)]
        random.shuffle(cpus)
        for cpu in cpus:
            posture = cpu.posture
            if posture == "Buyer":
                trade = find_cpu_trade(self, cpu, user, "young")
            elif posture in SELLER_POSTURES:
                trade = find_cpu_trade(self, cpu, user, "vet")
            else:
                continue
            if trade is None or any(p in tied_up for p in trade.assets_offered + trade.assets_requested + trade.picks_offered + trade.picks_requested):
                continue
            offer = TradeOffer(trade, today)
            self.pending_offers.append(offer)
            return offer
        return None

    # Drops offers that are no longer valid: a player in them moved, or trading closed.
    def expire_offers(self):
        self.pending_offers = [o for o in self.pending_offers if o.is_valid(self)]
