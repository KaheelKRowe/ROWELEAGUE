STAT_FIELDS = ["min", "pts", "reb", "ast", "stl", "blk", "tov", "fgm", "fga", "tpm", "tpa", "ftm", "fta"]


# A set of counting stats. One game's line for a player, or a player's totals over many games.
class StatLine:
    __slots__ = ("games",) + tuple(STAT_FIELDS)

    def __init__(self):
        self.games = 0
        for field in STAT_FIELDS:
            setattr(self, field, 0)

    # Adds one game's line to these totals
    def add_game(self, line):
        self.games += 1
        for field in STAT_FIELDS:
            setattr(self, field, getattr(self, field) + getattr(line, field))

    # Per game average of a stat, e.g. per_game("pts")
    def per_game(self, field):
        return getattr(self, field) / self.games if self.games else 0.0

    # Shooting percentage from a made and attempted stat, e.g. pct("fgm", "fga")
    def pct(self, made, attempted):
        att = getattr(self, attempted)
        return getattr(self, made) / att if att else 0.0

    def copy(self):
        clone = StatLine()
        clone.games = self.games
        for field in STAT_FIELDS:
            setattr(clone, field, getattr(self, field))
        return clone
