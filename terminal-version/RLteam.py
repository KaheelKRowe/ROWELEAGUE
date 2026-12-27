# ---------------------------------------------------------------------------
# Salary cap rules (soft cap with a luxury tax)
#   - Below the cap, a team can sign anyone it has the room for.
#   - Over the cap, a team can still sign players who ask for a minimum-type contract, and its drafted rookies.
#   - Trades over the cap must match salaries (see RLtrades).
#   - A team whose payroll (plus dead cap) is over the tax line at the end of the regular season pays a tax.
# ---------------------------------------------------------------------------
SALARY_CAP = 140_000_000
TAX_LINE = 165_000_000
TAX_RATE = 1.5                  # dollars of tax for every dollar over the tax line
MIN_SALARY = 500_000
MIN_CONTRACT_MAX = 1_000_000    # players asking this much or less can be signed even when a team is over the cap
MAX_ROSTER = 15
MIN_ROSTER = 10                 # a team needs this many players to start the season


class RosterTooSmall(Exception):
    """Raised when the calendar would start the season while the user's team has fewer than MIN_ROSTER players."""

# Minutes
POSITIONS = ['PG', 'SG', 'SF', 'PF', 'C']
SLOT_MINUTES = 48               # minutes in a game at each position
MINUTES_FLOOR = 55              # players at or under this overall earn no minutes while better players are available
MINUTES_CAP = 38                # most minutes one player plays in a game
SECONDARY_PENALTY = 3           # rating penalty for playing a secondary position
OUT_OF_POSITION_PENALTY = 10    # rating penalty for filling a position he doesn't play

class Team:
    id_counter = 0
    def __init__(self, team_name, conference, division):
        Team.id_counter += 1
        self.team_id = f"T{Team.id_counter:03d}"
        self.team_name = team_name
        self.conference = conference
        self.division = division
        self.roster = []
        self.salary_cap = SALARY_CAP
        self.payroll = 0
        self.dead_cap = 0
        self.wins = 0
        self.losses = 0
        self.tax_paid = 0              # luxury tax paid for the season that just ended its regular season
        self.points_for = 0
        self.points_against = 0
        self.tier = None
        self.posture = "Holder"      # what the team is trying to do in trades; set with the tier and held until the next evaluation
        self.last_trade_date = None   # date of this team's last CPU trade (used to space trades out)
        self.trade_count = 0          # CPU trades this cycle, reset each new season
    
    # Share of games won this season (0 before any game has been played)
    @property
    def win_pct(self):
        games = self.wins + self.losses
        return self.wins / games if games else 0.0

    # Total money counted against the cap and the tax line: salaries plus dead cap
    def active_payroll(self):
        """Salaries that count against the cap. A player whose contract has run out stops counting until he re-signs."""
        return self.payroll - sum(p.salary for p in self.roster if p.contract_years <= 0)

    def total_payroll(self):
        return self.active_payroll() + self.dead_cap

    # Players who count toward the 15-man roster limit. A player whose contract has run out doesn't count: he is either
    # re-signed (and then counts) or leaves.
    def roster_count(self):
        return sum(1 for p in self.roster if p.contract_years > 0)

    def has_room(self):
        return self.roster_count() < MAX_ROSTER

    # Can this team sign this player right now? Returns (True, "") or (False, reason).
    # exempt=True is for drafted rookies, who don't need cap room.
    def can_sign(self, player, exempt=False):
        if not self.has_room():
            return False, f"The roster is full ({MAX_ROSTER} players)."
        if exempt:
            return True, ""
        if self.total_payroll() + player.salary <= self.salary_cap:
            return True, ""
        if player.salary <= MIN_CONTRACT_MAX:
            return True, ""   # minimum contract exception: allowed even over the cap
        return False, (f"Not enough cap space. Over the cap, a team can only sign players asking ${MIN_CONTRACT_MAX:,} or less "
                       f"(this player asks ${player.salary:,}; cap space is ${max(0, self.available_salary()):,}).")

    # add player to the team if the roster limit and the cap rules (see can_sign) allow it
    def add_player(self, player, exempt=False):
        if not self.can_sign(player, exempt)[0]:
            return False
        self.roster.append(player)
        self.payroll += player.salary
        return True

    # remove player from team and adjust payroll. A release charges the player's salary as dead cap;
    # retirements and expired contracts pass charge_dead_cap=False because nothing is owed.
    def remove_player(self, player_id, charge_dead_cap=True):
        for player in self.roster:
            if player.player_id == player_id:
                self.roster.remove(player)
                self.payroll -= player.salary
                if charge_dead_cap:
                    self.dead_cap += player.salary
                return True
        return False
    
    # Room under the salary cap. Negative when the team is over the cap.
    def available_salary(self):
        return self.salary_cap - self.total_payroll()
    
    # calculate average team overall
    def get_average_overall(self):
        if not self.roster:
            return 0
        
        total_minutes = sum(player.minutes for player in self.roster)
        if total_minutes == 0:
            depth_score = sum(player.overall for player in self.roster) / len(self.roster)
        else:
            weighted_sum = sum(player.overall * player.minutes for player in self.roster)
            depth_score = weighted_sum / total_minutes
        
        top_players = sorted(self.roster, key=lambda p: p.overall, reverse=True)[:3]
        peak_score = sum(p.overall for p in top_players) / len(top_players)
        
        return (peak_score * 0.6) + (depth_score * 0.4)
    
    # How many players a team has at a position: a primary position counts 1, a secondary position counts half
    def depth_at(self, pos):
        return Team.depth_of(self.roster, pos)

    # The same count for any list of players, so a trade can be checked before it happens
    @staticmethod
    def depth_of(players, pos):
        return sum(1.0 if p.position == pos else 0.5 for p in players if p.position == pos or p.secondary_position == pos)

    # Determines the positional needs for a team: positions where it has less than two players' worth of depth
    def get_positional_needs(self):
        return [pos for pos in POSITIONS if self.depth_at(pos) < 2]

    # The depth chart: for each position, who plays there and how many of the 48 minutes they get, best first.
    # Uses the same minutes split as assign_minutes, so what is shown is what the simulation uses. Nothing is changed.
    # Each entry is (player, minutes at the position, his rating there, whether it is his own position).
    def depth_chart(self):
        alloc = self._allocate_minutes()
        chart = {}
        for pos in POSITIONS:
            entries = [(p, minutes, p.overall if p.position == pos else p.overall_at(pos), p.position == pos)
                       for p, minutes in alloc[pos].items() if minutes >= 0.5]
            entries.sort(key=lambda e: (-e[1], -e[2]))
            chart[pos] = entries
        return chart

    # Splits the game's minutes (48 at each of the five positions) between the players.
    #  1. Each position's 48 minutes go to the players who play it, by how good they are there. A secondary position counts for less
    #     (a small rating penalty, and the primary players get priority).
    #  2. Nobody plays more than MINUTES_CAP minutes in total. Minutes taken off a player go to the others at that position.
    #  3. If a position still has minutes nobody can take (nobody plays it), the best available players from anywhere fill in, with a bigger penalty.
    def assign_minutes(self):
        players = list(self.roster)
        if not players:
            return
        alloc = self._allocate_minutes()
        for p in players:
            p.minutes = round(sum(alloc[pos].get(p, 0.0) for pos in POSITIONS))

    # The split described above, as {position: {player: minutes}}. It doesn't change any player.
    def _allocate_minutes(self):
        players = list(self.roster)
        alloc = {pos: {} for pos in POSITIONS}   # position -> {player: minutes}
        if not players:
            return alloc

        def weight(player, pos):
            if player.position == pos:
                return max(0.0, player.overall - MINUTES_FLOOR)
            return 0.5 * max(0.0, player.overall_at(pos) - SECONDARY_PENALTY - MINUTES_FLOOR)

        for pos in POSITIONS:
            eligible = [p for p in players if p.position == pos or p.secondary_position == pos]
            weights = {p: weight(p, pos) for p in eligible}
            total = sum(weights.values())
            if not eligible:
                continue
            if total == 0:
                weights = {p: 1.0 for p in eligible}
                total = float(len(eligible))
            for p in eligible:
                alloc[pos][p] = SLOT_MINUTES * weights[p] / total

        totals = lambda p: sum(alloc[pos].get(p, 0.0) for pos in POSITIONS)
        for _ in range(6):   # enforce the per-player cap, handing the extra minutes to teammates at that position
            changed = False
            for p in players:
                over = totals(p) - MINUTES_CAP
                if over <= 1e-9:
                    continue
                changed = True
                held = {pos: alloc[pos][p] for pos in POSITIONS if p in alloc[pos]}
                total_held = sum(held.values())
                for pos, minutes in held.items():
                    cut = over * minutes / total_held
                    alloc[pos][p] -= cut
                    others = [q for q in alloc[pos] if q is not p and totals(q) < MINUTES_CAP - 1e-9]
                    room = sum(MINUTES_CAP - totals(q) for q in others)
                    for q in others:
                        alloc[pos][q] += min(cut * (MINUTES_CAP - totals(q)) / room if room else 0, MINUTES_CAP - totals(q))
            if not changed:
                break

        for pos in POSITIONS:   # step 3: minutes at a position that nobody could take
            missing = SLOT_MINUTES - sum(alloc[pos].values())
            if missing > 0.5:
                free = [p for p in players if totals(p) < MINUTES_CAP - 1e-9]
                weights = {p: max(0.0, p.overall_at(pos) - OUT_OF_POSITION_PENALTY - MINUTES_FLOOR) + 0.1 for p in free}
                for _ in range(4):
                    total = sum(weights[p] for p in free) or 1.0
                    for p in free:
                        take = min(missing * weights[p] / total, MINUTES_CAP - totals(p))
                        alloc[pos][p] = alloc[pos].get(p, 0.0) + take
                    missing = SLOT_MINUTES - sum(alloc[pos].values())
                    free = [p for p in free if totals(p) < MINUTES_CAP - 1e-9]
                    if missing < 0.5 or not free:
                        break

        return alloc
