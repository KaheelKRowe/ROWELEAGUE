import random
from RLstats import StatLine
from RLcontracts import random_motivation
from RLarchetypes import random_archetype, random_secondary, archetype_shape, development_multipliers


class Player:
    id_counter = 0
    # class defaults so saves made before contracts had asking prices and motivations still load
    motivation = "Balanced"
    asking_salary = None
    asking_years = None
    awards = ()          # e.g. "26-27 MVP"; a tuple until the first award so old saves load
    seasons_unsigned = 0 # season rollovers spent in the free agent pool without a team (old saves start at 0)
    rookie_season = None # the season number of his first year in the league (set by the draft)
    
    POSITION_WEIGHTS = {
        'PG': {'Shooting': 0.3, 'Defense': 0.2, 'Passing': 0.3, 'Rebounding': 0.1, 'Athleticism': 0.1},
        'SG': {'Shooting': 0.35, 'Defense': 0.2, 'Passing': 0.15, 'Rebounding': 0.1, 'Athleticism': 0.2},
        'SF': {'Shooting': 0.25, 'Defense': 0.25, 'Passing': 0.2, 'Rebounding': 0.15, 'Athleticism': 0.15},
        'PF': {'Shooting': 0.2, 'Defense': 0.3, 'Passing': 0.2, 'Rebounding': 0.2, 'Athleticism': 0.1},
        'C': {'Shooting': 0.1, 'Defense': 0.4, 'Passing': 0.1, 'Rebounding': 0.3, 'Athleticism': 0.1}
    }
    def __init__(self, first_names, last_names, positions, target_overall=None, age=None):
        Player.id_counter += 1
        self.player_id = f"P{Player.id_counter:03d}"
        self.player_first = random.choice(first_names)
        self.player_last = random.choice(last_names)
        self.position = random.choice(positions)
        self.age = age if age is not None else random.randint(19, 35)
        self.archetype = random_archetype(self.position)
        self.secondary_position = random_secondary(self.position, self.archetype)   # a second position he can fill, or None
        self.target_overall = target_overall if target_overall is not None else self.generate_target_overall()
        self.ratings = self.generate_ratings_for_overall(self.target_overall)
        self.potential = self.calculate_potential()
        self.overall = self.calculate_overall()
        self.contract_value = self.generate_value()
        self.salary = self.generate_contract()
        self.contract_years = self.generate_contract_years()
        self.acquired_date = None
        self.last_traded_date = None
        self.minutes = 0
        self.motivation = random_motivation()   # what he cares about most when choosing where to sign
        self.asking_salary = None               # what he asks for once his contract has run out
        self.asking_years = None
        self.season_stats = StatLine()     # regular season totals this season
        self.playoff_stats = StatLine()    # playoff totals this season
        self.season_history = []           # (season label, regular season StatLine, playoff StatLine) for past seasons


    # Potential is how high a player can grow. Young players have room above their current overall, the younger the more room.
    # Players 27 and older are done growing, so their potential is just a rough number below their overall.
    def calculate_potential(self):
        base = self.target_overall
        # players who are already stars have less room left to grow
        squeeze = min(1.0, (99 - base) / 25)
        if self.age <= 20:
            room = random.randint(8, 25)
        elif self.age <= 22:
            room = random.randint(5, 18)
        elif self.age <= 24:
            room = random.randint(2, 10)
        elif self.age <= 26:
            room = random.randint(0, 5)
        elif self.age <= 29:
            return random.randint(60, 85)
        else: # 30+
            return random.randint(40, 70)
        return min(99, base + round(room * squeeze))

    # Once game is started will generate a target overall so league talent is spread realisticly
    def generate_target_overall(self):
        if self.age < 25:
            overall_tiers = [
                (70, 75),
                (60, 69),
                (50, 59)
            ]
            weights = [65, 30, 5]
        elif self.age <= 32:   
            overall_tiers = [
                (90, 99),   # Superstar
                (80, 89),   # All-Star
                (70, 79),   # Role Player
                (60, 69),   # Bench
                (50, 59),   # Reserves
            ]
            weights = [7, 12, 65, 10, 6]
        else:
            overall_tiers = [
                (80, 85),
                (70, 79),
                (60, 69),
                (50, 59)
            ]
            weights = [8, 75, 10, 7]

        tier = random.choices(overall_tiers, weights=weights, k=1)[0]
        return random.randint(tier[0], tier[1])

    # Ratings follow the position and archetype: the position sets the usual shape, the archetype pushes some ratings up and others down,
    # a little noise makes every player different, and then everything is shifted so the overall comes out at exactly the target.
    def generate_ratings_for_overall(self, target_overall):
        weights = Player.POSITION_WEIGHTS[self.position]
        shape = archetype_shape(self.position, self.archetype)
        ratings = {}
        for stat, weight in weights.items():
            position_bias = (weight - 0.2) * 40
            ratings[stat] = target_overall + position_bias + shape[stat] + random.randint(-5, 5)
        return self.fit_to_overall(ratings, target_overall)

    # Shifts all ratings by the same amount, then nudges single ratings by 1, until the position's overall formula gives exactly `target`.
    def fit_to_overall(self, ratings, target):
        weights = Player.POSITION_WEIGHTS[self.position]
        ratings = {stat: max(30, min(99, round(value))) for stat, value in ratings.items()}
        for _ in range(6):   # shift everything together (clamping at 30 and 99 can need a few rounds)
            current = sum(ratings[s] * w for s, w in weights.items())
            shift = round(target - current)
            if shift == 0:
                break
            ratings = {s: max(30, min(99, v + shift)) for s, v in ratings.items()}
        by_weight = sorted(weights, key=lambda s: weights[s], reverse=True)
        for _ in range(40):  # fine tuning: one point at a time on the most important rating that has room
            current = int(sum(ratings[s] * w for s, w in weights.items()))
            if current == target:
                break
            if current < target:
                room = [s for s in by_weight if ratings[s] < 99]
                if not room:
                    break
                ratings[room[0]] += 1
            else:
                room = [s for s in by_weight if ratings[s] > 30]
                if not room:
                    break
                ratings[room[0]] -= 1
        return ratings

    # "PG" or "PG/SG" when he has a secondary position
    @property
    def position_label(self):
        return f"{self.position}/{self.secondary_position}" if self.secondary_position else self.position

    # What his overall would be if he played the given position, using that position's rating weights
    def overall_at(self, position):
        weights = Player.POSITION_WEIGHTS[position]
        return int(sum(self.ratings[stat] * weight for stat, weight in weights.items()))

    # overall is calculated based on ratings, with different weights for each position to reflect their unique skill sets
    def calculate_overall(self):
        weights = Player.POSITION_WEIGHTS[self.position]
        overall = sum(self.ratings[stat] * weight for stat, weight in weights.items())
        return int(overall)
    
    # give players a potential grade based on their current potential rating
    def get_potential_grade(self):
        if self.potential >= 90:
            return 'S'
        elif self.potential >= 80:
            return 'A'
        elif self.potential >= 70:
            return 'B'
        elif self.potential >= 60:
            return 'C'
        else:
            return 'D'

    # generate contract value based on overall and potential   
    def generate_value(self):
        return int((self.overall * 0.65) + (self.potential * 0.35))

    # The salary range for a player's value
    def contract_band(self):
        if self.contract_value >= 90:
            return 30_000_000, 40_000_000
        elif self.contract_value >= 80:
            return 10_000_000, 25_000_000
        elif self.contract_value >= 70:
            return 5_000_000, 10_000_000
        elif self.contract_value >= 60:
            return 1_000_000, 5_000_000
        return 500_000, 1_000_000

    # generate contract
    def generate_contract(self):
        return random.randint(*self.contract_band())

    # generate contract years
    def generate_contract_years(self):
        if self.contract_value >= 90:
            return random.randint(4, 5)
        elif self.contract_value >= 80:
            return random.randint(3, 5)
        elif self.contract_value >= 70:
            return random.randint(2, 4)
        elif self.contract_value >= 60:
            return random.randint(1, 3)
        else:
            return random.randint(1, 2)

    # Works out what he will ask for when his contract has run out (done once, so the ask doesn't change between looks)
    def set_asking_contract(self):
        self.asking_salary = self.generate_contract()
        self.asking_years = self.generate_contract_years()

    # (salary, years) he wants right now: his new ask if his contract has run out, otherwise what he is signed for / asking as a free agent
    def ask_terms(self):
        if self.asking_salary is not None:
            return self.asking_salary, self.asking_years
        return self.salary, self.contract_years

    # handles player progression and regression. Young players grow toward their potential, players in their late 20s hold steady,
    # and from about 30 players decline faster each year. The overall change is then spread over the ratings by the player's archetype.
    def develop(self):
        self.age += 1
        if self.age <= 25:
            gap = self.potential - self.overall
            # close roughly 40% of the gap to potential each year, with some randomness
            change = round(gap * 0.4 + random.gauss(0, 1.0))
            change = max(-1, min(change, max(gap, 0)))
        elif self.age <= 29:
            change = random.choice([-1, 0, 0, 0, 1])
        elif self.age <= 31:
            change = -random.randint(0, 2)
        elif self.age <= 34:
            change = -random.randint(1, 3)
        elif self.age == 35:
            change = -random.randint(2, 4)
        elif self.age == 36:
            change = -random.randint(2, 5)
        elif self.age == 37:
            change = -random.randint(3, 6)
        elif self.age == 38:
            change = -random.randint(3, 7)
        elif self.age == 39:
            change = -random.randint(4, 8)
        else: # 40+ (must retire once that season ends)
            change = -random.randint(5, 10)
        self.apply_overall_change(change)
        self.contract_value = self.generate_value()

    # Applies a progression/regression change to overall. Growth stops at the player's potential (a player already above it just stops growing)
    # and nobody goes past 99. The change is split over the ratings by the archetype (athleticism fades first, skills hold up),
    # so the ratings and the overall stay in sync.
    def apply_overall_change(self, change):
        old = self.overall
        new = old + change
        if change > 0:
            new = min(new, max(old, self.potential))
        new = max(30, min(99, new))
        delta = new - old
        if delta == 0:
            return
        weights = Player.POSITION_WEIGHTS[self.position]
        speed = development_multipliers(self.position, self.archetype, delta)
        scale = delta / sum(weights[s] * speed[s] for s in weights)
        ratings = {s: self.ratings[s] + scale * speed[s] for s in weights}
        self.ratings = self.fit_to_overall(ratings, new)
        self.overall = self.calculate_overall()

# Rookie class
class Rookie(Player):
    def __init__(self, first_names, last_names, positions):
        super().__init__(first_names, last_names, positions)
        self.age = random.randint(18, 22)
        self.potential = self.calculate_potential()
        # a rookie's starting overall follows his potential: the best prospects are already good, the weakest are far from NBA level
        self.target_overall = max(40, min(75, round(0.45 * self.potential + 27 + random.gauss(0, 3))))
        self.ratings = self.generate_ratings_for_overall(self.target_overall)
        self.overall = self.calculate_overall()
        self.contract_value = self.generate_value()
        self.salary = 0
        self.contract_years = 3

    # generates potential for rookies based on rarity
    def calculate_potential(self):
        potential_tiers = [
        (90, 99),   # S
        (80, 89),   # A
        (70, 79),   # B
        (60, 69),   # C
        (50, 59)    # D
        ]
        weights = [1, 4, 20, 37, 38]  # percentages adding to 100

        tier = random.choices(potential_tiers, weights=weights, k=1)[0]
        return random.randint(tier[0], tier[1])
