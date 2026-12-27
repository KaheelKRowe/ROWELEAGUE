"""Difficulty. It only decides which teams you may start a new game with, ranked by team overall. Nothing else changes."""

DIFFICULTIES = {"Easy": "choose any team", "Normal": "choose from the weakest half of the league", "Hard": "choose from the 3 weakest teams"}
HARD_POOL = 3


def starting_teams(teams, difficulty):
    """The teams a new game may start with at this difficulty, weakest first."""
    weakest_first = sorted(teams, key=lambda t: (t.get_average_overall(), t.team_id))
    if difficulty == "Normal":
        return weakest_first[:len(weakest_first) // 2]
    if difficulty == "Hard":
        return weakest_first[:HARD_POOL]
    return weakest_first
