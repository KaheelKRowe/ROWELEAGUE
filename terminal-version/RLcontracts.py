"""Would a player sign here? Used for re-signing your own players and for signing free agents.

A player scores an offer from four things, in points. He signs if the total is 0 or more:
  - Winning:      how good the team is (veterans care about this more, young players less)
  - Role:         whether he would start at his position (young players care about this more)
  - Money:        the salary offered compared to what he asks (+/- 25 points at most)
  - Loyalty:      a small bonus when he is re-signing with his own team
Each player has a motivation (Winning, Playing Time, Money or Balanced). It makes the thing he cares about count
about twice as much as the other two.
The score doesn't use any randomness, so the "he would sign for at least..." counter-offer is always honest.
"""
import random

class ContractsPending(Exception):
    """Raised when the calendar would move into free agency while the user still has players whose contracts have run out."""


MOTIVATIONS = ["Winning", "Playing Time", "Money", "Balanced"]

TIER_APPEAL = {"Champion Favorite": 24, "Contender": 15, "Playoff Team": 5, "Retooling": -6, "Rebuilding": -16}
STARTER_BONUS = 14           # he would be the best player at his position on the team
SECOND_OPTION_BONUS = 3      # one player at his position is better
BENCH_PENALTY = -12          # two or more are better
LOYALTY_BONUS = 6            # re-signing with the team he plays for
MONEY_POINTS_PER_100_PERCENT = 50   # 10% more than he asks = +5 points
MONEY_LIMIT = 25             # money can add or take away at most this many points
MIN_ASK_RATIO = 0.75         # nobody takes less than 75% of what he asks
MAX_ASK_RATIO = 1.5          # ...and nobody can be talked round with more than 150%


def random_motivation():
    return random.choice(MOTIVATIONS)


def _scale(motivation, factor):
    """How much a factor counts for a player with this motivation."""
    focus = {"Winning": "winning", "Playing Time": "role", "Money": "money"}.get(motivation)
    if focus is None:
        return 1.0
    return 1.7 if focus == factor else 0.8


def winning_points(player, team):
    base = TIER_APPEAL.get(team.tier, 0)
    age_scale = 1.4 if player.age >= 30 else 0.6 if player.age <= 24 else 1.0
    return base * age_scale * _scale(player.motivation, "winning")


def role_points(player, team):
    better = sum(1 for p in team.roster if p is not player and p.position == player.position and p.overall > player.overall)
    base = STARTER_BONUS if better == 0 else SECOND_OPTION_BONUS if better == 1 else BENCH_PENALTY
    age_scale = 1.3 if player.age <= 25 else 0.8 if player.age >= 31 else 1.0
    return base * age_scale * _scale(player.motivation, "role")


def money_points(player, salary, ask):
    ratio = salary / ask if ask else 1.0
    points = max(-MONEY_LIMIT, min(MONEY_LIMIT, (ratio - 1) * MONEY_POINTS_PER_100_PERCENT))
    return points * _scale(player.motivation, "money")


def evaluate_offer(player, team, salary, ask, re_signing=False):
    """Scores an offer. Returns {"accepted": bool, "total": float, "factors": [(label, points)], "reason": str}."""
    factors = [
        ("Chance to win", winning_points(player, team)),
        ("Role on the team", role_points(player, team)),
        ("Salary offer", money_points(player, salary, ask)),
    ]
    if re_signing:
        factors.append(("Comfort with his team", LOYALTY_BONUS))
    total = sum(points for _, points in factors)
    ratio = salary / ask if ask else 1.0
    accepted = total >= 0 and ratio >= MIN_ASK_RATIO
    return {"accepted": accepted, "total": total, "factors": factors, "reason": "" if accepted else explain_refusal(player, factors, ratio)}


def explain_refusal(player, factors, ratio):
    if ratio < MIN_ASK_RATIO:
        return "That's well below what he is asking for."
    worst_label, worst = min(factors, key=lambda f: f[1])
    reasons = {
        "Chance to win": "He doesn't see this team as a winner.",
        "Role on the team": "He doesn't see a big enough role for himself here.",
        "Salary offer": "He wants more money.",
        "Comfort with his team": "He isn't comfortable here.",
    }
    return reasons.get(worst_label, "He isn't interested.")


def min_acceptable_salary(player, team, ask, re_signing=False):
    """The lowest salary he would sign for, or None if no salary up to 150% of his ask would be enough."""
    other = sum(points for label, points in evaluate_offer(player, team, ask, ask, re_signing)["factors"] if label != "Salary offer")
    scale = _scale(player.motivation, "money")
    # money points needed: -other, spread over a per-ratio rate of MONEY_POINTS_PER_100_PERCENT * scale (limited to +/- MONEY_LIMIT * scale)
    needed = -other
    if needed > MONEY_LIMIT * scale:
        return None
    ratio = max(MIN_ASK_RATIO, 1 + needed / (MONEY_POINTS_PER_100_PERCENT * scale))
    if ratio > MAX_ASK_RATIO:
        return None
    salary = int(ask * ratio)
    # round up to the next $10,000 so the number we quote really is enough
    salary = -(-salary // 10_000) * 10_000
    return salary if evaluate_offer(player, team, salary, ask, re_signing)["accepted"] else salary + 10_000


def motivation_text(player):
    return {"Winning": "wants to play for a winner", "Playing Time": "wants a big role",
            "Money": "cares most about the money", "Balanced": "cares about winning, role and money about equally"}[player.motivation]
