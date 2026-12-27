import random

RATING_NAMES = ["Shooting", "Defense", "Passing", "Rebounding", "Athleticism"]

# How much each rating grows or declines compared to the others, before an archetype changes it.
# Skills (shooting, passing) keep improving and hold up with age, athleticism peaks early and fades first.
GROWTH_BASE = {"Shooting": 1.3, "Passing": 1.2, "Defense": 1.0, "Rebounding": 1.0, "Athleticism": 0.6}
DECLINE_BASE = {"Shooting": 0.5, "Passing": 0.4, "Defense": 1.1, "Rebounding": 1.0, "Athleticism": 1.8}

# Each archetype has:
#   "secondary" - positions the archetype can also play (a player gets one of these about half the time)
#   "shape"   - rating points added to or taken from the position's usual profile when the player is created
#   "growth"  - multiplies how fast a rating grows (default 1.0)
#   "decline" - multiplies how fast a rating declines with age (default 1.0)
ARCHETYPES = {
    "PG": {
        "Floor General": {
            "secondary": ["SG"],
            "shape": {"Passing": 10, "Shooting": -2, "Defense": -2, "Rebounding": -2, "Athleticism": -4},
            "growth": {"Passing": 1.4},
            "decline": {"Passing": 0.3, "Athleticism": 1.3},
        },
        "Scoring Guard": {
            "secondary": ["SG"],
            "shape": {"Shooting": 10, "Athleticism": 4, "Passing": -8, "Defense": -4},
            "growth": {"Shooting": 1.3},
            "decline": {"Athleticism": 1.5},
        },
        "Two-Way Guard": {
            "secondary": ["SG", "SF"],
            "shape": {"Defense": 10, "Athleticism": 6, "Shooting": -6, "Passing": -2},
            "growth": {"Defense": 1.2},
            "decline": {"Athleticism": 1.6, "Defense": 1.2},
        },
    },
    "SG": {
        "Sharpshooter": {
            "secondary": ["SF", "PG"],
            "shape": {"Shooting": 12, "Athleticism": -6, "Defense": -4, "Rebounding": -2},
            "growth": {"Shooting": 1.4},
            "decline": {"Shooting": 0.3},
        },
        "Slasher": {
            "secondary": ["SF"],
            "shape": {"Athleticism": 12, "Shooting": -6, "Rebounding": 2},
            "growth": {"Athleticism": 1.3},
            "decline": {"Athleticism": 2.0},
        },
        "3-and-D": {
            "secondary": ["SF", "PG"],
            "shape": {"Defense": 10, "Shooting": 4, "Passing": -8},
            "growth": {"Defense": 1.2},
            "decline": {"Defense": 1.3, "Athleticism": 1.3},
        },
    },
    "SF": {
        "Wing Scorer": {
            "secondary": ["SG", "PF"],
            "shape": {"Shooting": 8, "Athleticism": 4, "Defense": -6, "Rebounding": -4},
            "growth": {"Shooting": 1.3},
            "decline": {"Athleticism": 1.5},
        },
        "Two-Way Wing": {
            "secondary": ["SG", "PF"],
            "shape": {"Defense": 8, "Athleticism": 4, "Shooting": -4, "Passing": -4},
            "growth": {"Defense": 1.2},
            "decline": {"Athleticism": 1.5, "Defense": 1.2},
        },
        "Point Forward": {
            "secondary": ["PG", "PF"],
            "shape": {"Passing": 10, "Rebounding": 2, "Defense": -4, "Athleticism": -4, "Shooting": -2},
            "growth": {"Passing": 1.4},
            "decline": {"Passing": 0.3},
        },
    },
    "PF": {
        "Stretch Four": {
            "secondary": ["SF", "C"],
            "shape": {"Shooting": 14, "Defense": -6, "Rebounding": -6},
            "growth": {"Shooting": 1.4},
            "decline": {"Shooting": 0.3},
        },
        "Glass Cleaner": {
            "secondary": ["C"],
            "shape": {"Rebounding": 10, "Defense": 2, "Shooting": -8, "Passing": -2},
            "growth": {"Rebounding": 1.3},
            "decline": {"Rebounding": 0.8, "Athleticism": 1.4},
        },
        "Athletic Forward": {
            "secondary": ["SF", "C"],
            "shape": {"Athleticism": 12, "Defense": 2, "Shooting": -6, "Passing": -4},
            "growth": {"Athleticism": 1.2},
            "decline": {"Athleticism": 2.0},
        },
    },
    "C": {
        "Rim Protector": {
            "secondary": ["PF"],
            "shape": {"Defense": 10, "Athleticism": 2, "Shooting": -4, "Passing": -6},
            "growth": {"Defense": 1.3},
            "decline": {"Athleticism": 1.6},
        },
        "Board Man": {
            "secondary": ["PF"],
            "shape": {"Rebounding": 10, "Defense": -2, "Athleticism": 2, "Passing": -4, "Shooting": -4},
            "growth": {"Rebounding": 1.3},
            "decline": {"Rebounding": 0.8, "Athleticism": 1.5},
        },
        "Skilled Big": {
            "secondary": ["PF"],
            "shape": {"Shooting": 10, "Passing": 8, "Defense": -10, "Rebounding": -6, "Athleticism": -2},
            "growth": {"Shooting": 1.3, "Passing": 1.3},
            "decline": {"Shooting": 0.3, "Passing": 0.3},
        },
    },
}


# Picks an archetype name for a position (all equally likely)
def random_archetype(position):
    return random.choice(list(ARCHETYPES[position]))


# Rating points an archetype adds to or takes from each rating when a player is created
def archetype_shape(position, archetype):
    shape = dict.fromkeys(RATING_NAMES, 0)
    shape.update(ARCHETYPES[position][archetype]["shape"])
    return shape


# How fast each rating moves when a player's overall goes up (direction > 0) or down (direction < 0)
def development_multipliers(position, archetype, direction):
    base = GROWTH_BASE if direction > 0 else DECLINE_BASE
    extra = ARCHETYPES[position][archetype]["growth" if direction > 0 else "decline"]
    return {name: base[name] * extra.get(name, 1.0) for name in RATING_NAMES}


SECONDARY_CHANCE = 0.55   # share of players who have a secondary position

# A player's secondary position (or None): drawn from his archetype's list, never the same as his primary position
def random_secondary(position, archetype):
    if random.random() > SECONDARY_CHANCE:
        return None
    options = [p for p in ARCHETYPES[position][archetype]["secondary"] if p != position]
    return random.choice(options) if options else None
