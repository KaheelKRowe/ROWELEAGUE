import random

from RLplayer import Rookie
from RLdata import player_first, player_last, position
from RLui import print_player_table

# Lottery: the teams that missed the playoffs get odds that fall from the worst record to the best of them.
# Odds are weights, 20 * LOTTERY_DECAY ** place, so with ten lottery teams the worst has about an 18% chance at the top pick.
LOTTERY_PICKS = 4
LOTTERY_DECAY = 0.82
PLAYOFF_TEAMS = 14

# What a CPU team looks for in a rookie, as (share for overall, share for potential). Teams that want to win now take
# the more ready player, rebuilding teams take upside.
DRAFT_WEIGHTS = {"Champion Favorite": (0.6, 0.4), "Contender": (0.6, 0.4), "Playoff Team": (0.5, 0.5),
                 "Retooling": (0.35, 0.65), "Rebuilding": (0.3, 0.7)}
NEED_BONUS = 4   # a rookie at a position the team is short of is worth this much more (a tiebreaker, not a reason to reach)


class Draft:
    def __init__(self, league):
        league.ensure_draft_picks()
        self.league = league
        self.rookie_pool = []
        self.draft_order = []   # the team that owns each pick, in order
        self.slots = []         # the DraftPick used for each pick, in order
        self.picks_made = []    # (pick number, team, rookie) for this draft only
        self.show_all = True    # False hides CPU picks until it is the user's turn
        self.pick_log = []      # CPU pick lines not shown yet
        self.generate_rookies()
        self.current_pick = 1
        self.total_picks = 0

    # Generates 75 rookies for the draft class
    def generate_rookies(self, num_rookies=75):
        for _ in range(num_rookies):
            rookie = Rookie(player_first, player_last, position)
            rookie.rookie_season = self.league.season + 1   # the draft is held after the season, so he plays next season
            self.rookie_pool.append(rookie)
            self.league.all_players.append(rookie)
        self.rookie_pool.sort(key=lambda p: p.overall, reverse=True)

    # Teams that missed the playoffs, worst record first. Falls back to the worst teams by record when no bracket exists.
    def lottery_teams(self, record_order):
        playoffs = self.league.playoffs
        if playoffs is not None and (playoffs.eastern_seeds or playoffs.western_seeds):
            made = set(t.team_id for t in playoffs.eastern_seeds + playoffs.western_seeds)
            missed = [t for t in record_order if t.team_id not in made]
        else:
            missed = record_order[:max(0, len(record_order) - PLAYOFF_TEAMS)]
        return missed if len(missed) >= 2 else record_order[:max(2, len(record_order) // 2)]

    # Sets the order of both rounds. Round 1: a lottery decides the top picks among the teams that missed the playoffs,
    # the rest of them follow by record, then the playoff teams by record. Round 2 is worst to best record.
    # Every pick goes to whoever owns it now, which may not be the team that earned it.
    def determine_draft_order(self):
        record_order = sorted(self.league.teams, key=lambda t: (t.win_pct, random.random()))   # worst first, ties broken at random
        lottery = self.lottery_teams(record_order)
        others = [t for t in record_order if t not in lottery]
        remaining = list(lottery)
        weights = [20 * LOTTERY_DECAY ** i for i in range(len(remaining))]
        winners = []
        for _ in range(min(LOTTERY_PICKS, len(remaining))):
            pick = random.choices(remaining, weights=weights, k=1)[0]
            index = remaining.index(pick)
            remaining.pop(index)
            weights.pop(index)
            winners.append(pick)
        round_one = winners + remaining + others
        self.lottery_winners = winners
        lookup = {(p.year, p.round, p.original_team.team_id): p for p in self.league.draft_picks}
        year = self.league.calendar.get_draft_year()
        self.slots = [lookup[(year, 1, t.team_id)] for t in round_one] + [lookup[(year, 2, t.team_id)] for t in record_order]
        self.draft_order = [pick.owner for pick in self.slots]
        self.total_picks = len(self.slots)

    # Calculates a rookie's salary based on where they were taken in the draft
    def get_rookie_salary(self):
        if self.current_pick <= 2:
            return 10_000_000
        elif self.current_pick <= 5:
            return random.randint(8_000_000, 9_000_000)
        elif self.current_pick <= 12:
            return random.randint(6_000_000, 8_000_000)
        elif self.current_pick <= 24:
            return random.randint(4_000_000, 6_000_000)
        elif self.current_pick <= 36:
            return random.randint(2_000_000, 4_000_000)
        else:
            return random.randint(1_000_000, 2_000_000)

    # Sends a rookie to free agency with a real contract (rookies are generated with salary 0 until a team signs them)
    def send_to_free_agency(self, rookie):
        if rookie in self.rookie_pool:
            self.rookie_pool.remove(rookie)
        rookie.salary = rookie.generate_contract()
        self.league.free_agents.append(rookie)

    # How much a team likes a rookie: overall and potential, weighted by what the team is trying to do, plus a small bonus for a position of need
    def draft_value(self, rookie, team, needs=None):
        weight_overall, weight_potential = DRAFT_WEIGHTS.get(team.tier, (0.5, 0.5))
        value = weight_overall * rookie.overall + weight_potential * rookie.potential
        if needs is None:
            needs = team.get_positional_needs()
        if rookie.position in needs:
            value += NEED_BONUS
        return value

    # The rookie a team would take right now
    def best_available(self, team):
        needs = team.get_positional_needs()
        return max(self.rookie_pool, key=lambda r: self.draft_value(r, team, needs), default=None)

    # Prints a CPU pick now, or keeps it for the recap
    def say(self, text):
        if self.show_all:
            print(text)
        else:
            self.pick_log.append(text)

    def pick_label(self):
        if self.current_pick > len(self.slots):
            return f"Pick {self.current_pick}"
        pick = self.slots[self.current_pick - 1]
        text = f"Pick {self.current_pick}"
        if pick.round == 2:
            text += " (round 2)"
        if pick.owner is not pick.original_team:
            text += f" (from {pick.original_team.team_name})"
        return text

    # Handles CPU picks. A team with no roster spot doesn't draft anybody; the next team gets the rookie.
    def cpu_pick(self, team):
        label = self.pick_label()
        best = self.best_available(team)
        if best is None or not team.has_room():
            self.say(f"{label}: {team.team_name} pass")
            self.current_pick += 1
            return
        best.salary = self.get_rookie_salary()
        team.add_player(best, exempt=True)
        self.rookie_pool.remove(best)
        best.drafted_by = team.team_name
        best.acquired_date = self.league.calendar.current_date
        self.league.refresh_minutes(team)
        self.picks_made.append((self.current_pick, team, best))
        self.say(f"{label}: {team.team_name} select {best.player_first} {best.player_last} | {best.position} | OVR: {best.overall} | Pot: {best.get_potential_grade()}")
        self.current_pick += 1

    # Displays every rookie in the draft, with sorting and a position filter
    def display_rookies(self):
        sorts = {'1': ("OVR", lambda p: -p.overall), '2': ("Salary", lambda p: -p.salary), '3': ("Age", lambda p: p.age), '4': ("Potential", lambda p: -p.potential)}
        positions = {'1': 'PG', '2': 'SG', '3': 'SF', '4': 'PF', '5': 'C'}
        self.rookie_pool.sort(key=sorts['1'][1])
        print_player_table(self.rookie_pool)
        while True:
            print("| 1. Sort by OVR | 2. Sort by Salary | 3. Sort by Age | 4. Sort by Potential | 5. Filter by Position | 6. Done")
            choice = input("Enter your choice: ")
            if choice in sorts:
                self.rookie_pool.sort(key=sorts[choice][1])
                print_player_table(self.rookie_pool)
            elif choice == '5':
                print("1. PG | 2. SG | 3. SF | 4. PF | 5. C")
                pos = positions.get(input("Enter position choice: "))
                if pos is None:
                    print("Invalid position choice. Please try again.")
                else:
                    self.rookie_pool.sort(key=sorts['1'][1])
                    print_player_table([p for p in self.rookie_pool if p.position == pos])
            elif choice == '6':
                return
            else:
                print("Invalid choice. Please enter a valid choice")

    # Tries to sign a drafted rookie for the user's team. If the roster is full, the user can release someone (their salary stays as dead cap).
    # Returns True once the rookie is signed, False if the user backs out.
    def user_sign_rookie(self, rookie):
        team = self.league.user_team
        while True:
            if team.add_player(rookie, exempt=True):
                return True
            if not team.has_room():
                signed = [p for p in team.roster if p.contract_years > 0]
                print("\nYour roster is full (15 players under contract).")
                print_player_table(signed)
                release_id = input("Enter a Player ID to release (their salary stays on your cap as dead cap), or 'x' to not sign: ")
                if release_id.lower() == 'x':
                    return False
                released = next((p for p in signed if p.player_id == release_id), None)
                if released is None:
                    print("Invalid Player ID.")
                    continue
                team.remove_player(released.player_id)
                self.league.free_agents.append(released)
                print(f"Released {released.player_first} {released.player_last}.")
            else:
                return False

    # Takes the rookie the user chose: signs him, or sends him to free agency when the user declines.
    # Returns True when the pick is used up, False when the user backs out and is still on the clock.
    def user_take(self, player, ask_to_sign=True):
        team = self.league.user_team
        player.salary = self.get_rookie_salary()
        print(f"\nSelected {player.player_first} {player.player_last} | {player.position} | OVR: {player.overall} | Pot: {player.get_potential_grade()} | Age: {player.age} | Salary: ${player.salary:,}")
        if ask_to_sign and input("Sign this player? (y/n): ").lower() != 'y':
            player.drafted_by = team.team_name
            self.send_to_free_agency(player)
            self.picks_made.append((self.current_pick, team, player))
            self.current_pick += 1
            return True
        if not self.user_sign_rookie(player):
            print("Rookie not signed. Your pick is still on the clock.")
            return False
        self.rookie_pool.remove(player)
        player.drafted_by = team.team_name
        player.acquired_date = self.league.calendar.current_date
        self.league.refresh_minutes(team)
        self.picks_made.append((self.current_pick, team, player))
        self.current_pick += 1
        print(f"\nSigned! {player.player_first} {player.player_last} | {player.position} | OVR: {player.overall} | Age: {player.age} | Salary: ${player.salary:,}")
        return True

    # Handles user draft picking
    def user_pick(self):
        if self.pick_log:
            print("\nPicks since your last turn:")
            for line in self.pick_log:
                print("  " + line)
            self.pick_log = []
        team = self.league.user_team
        picked = False
        while not picked:
            print(f"\n{self.pick_label()} | {team.team_name}")
            print("| 1. View Rookies | 2. Make Selection | 3. Pass (no pick made) | 4. Auto-pick Best Available")
            choice = input("Enter your choice: ")
            if choice == '1':
                self.display_rookies()
            elif choice == '2':
                while True:
                    rookie_choice = input("\nEnter a Player ID (or 'x' to go back): ")
                    if rookie_choice.lower() == 'x':
                        break
                    player = next((p for p in self.rookie_pool if p.player_id == rookie_choice), None)
                    if player is None:
                        print("Invalid Player ID.")
                        continue
                    picked = self.user_take(player)
                    break
            elif choice == '3':
                print(f"\n{self.pick_label()} passed.")
                self.current_pick += 1
                picked = True
            elif choice == '4':
                best = self.best_available(team)
                picked = self.user_take(best, ask_to_sign=False) if best else False
                if not best:
                    print("No rookies are left.")
                    self.current_pick += 1
                    picked = True
            else:
                print("Invalid choice. Please enter a valid choice")

    # ---- Step-by-step drafting. conduct_draft (terminal) and the web version both use these. ----

    # Sets the draft order. Call once, before any picks.
    def begin(self):
        self.determine_draft_order()

    @property
    def is_over(self):
        return self.current_pick > self.total_picks

    # The team whose turn it is, or None once every pick is made
    def team_on_clock(self):
        return None if self.is_over else self.draft_order[self.current_pick - 1]

    # Makes CPU picks until it is the user's turn or the draft ends
    def run_cpu_picks(self):
        user = self.league.user_team
        while not self.is_over and self.team_on_clock() is not user:
            self.cpu_pick(self.team_on_clock())

    # The user's pick without any questions asked: sign the rookie (sign=True) or send him to free agency (sign=False).
    # Returns "signed", "to_free_agency" or "no_room" (the pick stays on the clock; release a player and try again).
    def take_for_user(self, player, sign=True):
        team = self.league.user_team
        player.salary = self.get_rookie_salary()
        if sign and not team.add_player(player, exempt=True):
            return "no_room"
        player.drafted_by = team.team_name
        if sign:
            self.rookie_pool.remove(player)
            player.acquired_date = self.league.calendar.current_date
            self.league.refresh_minutes(team)
        else:
            self.send_to_free_agency(player)
        self.picks_made.append((self.current_pick, team, player))
        self.current_pick += 1
        return "signed" if sign else "to_free_agency"

    # Skips the user's pick
    def pass_for_user(self):
        self.current_pick += 1

    # Ends the draft: unsigned rookies go to free agency and this year's picks are used up.
    def finish(self):
        for line in self.pick_log:
            print(line)
        self.pick_log = []
        for rookie in list(self.rookie_pool):
            self.send_to_free_agency(rookie)
        year = self.league.calendar.get_draft_year()
        self.league.draft_picks = [p for p in self.league.draft_picks if p.year != year]   # this year's picks are used up
        print(f"\nDraft complete! {len(self.league.free_agents)} players available in free agency.")

    # Prints the draft results, team by team
    def print_results(self):
        print("\nDraft Results")
        for team in self.league.teams:
            rookies = [(n, r) for (n, t, r) in self.picks_made if t is team]
            if rookies:
                print(f"\n{team.team_name}")
                for n, r in rookies:
                    print(f"  Pick {n}: {r.player_first} {r.player_last} | {r.position} | OVR: {r.overall} | Pot: {r.get_potential_grade()} | Age: {r.age} | Salary: ${r.salary:,}")

    # Conducts the draft
    def conduct_draft(self):
        self.begin()
        user = self.league.user_team
        user_picks = [i + 1 for i, t in enumerate(self.draft_order) if t == user]
        print(f"\n{self.league.calendar.get_draft_year()} Draft")
        print("Lottery winners (top picks): " + ", ".join(f"{i}. {t.team_name}" for i, t in enumerate(self.slots_top(), start=1)))
        if user is not None:
            print(f"Your pick positions: {user_picks}")
            if user_picks and input("Show every pick as it happens? (y/n, n shows only your turn and a recap): ").lower() == 'n':
                self.show_all = False

        while not self.is_over:
            team = self.team_on_clock()
            if team == user:
                self.user_pick()
            else:
                self.cpu_pick(team)

        self.finish()
        self.print_results()

    # The teams that own the top picks
    def slots_top(self):
        return self.draft_order[:LOTTERY_PICKS]
