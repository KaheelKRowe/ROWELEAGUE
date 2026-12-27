"""Unit tests for Rowe League.

Run from the project folder with:   python -m unittest RLtesting -v
Every test seeds the random number generator, so a failure can be repeated.
"""
import contextlib
import io
import json
import os
import random
import tempfile
import unittest
from collections import Counter
from datetime import date, timedelta
from unittest import mock

import RLsave
import RLawards
import RLpicks
import RLcontracts
import RLui
import RLtrades as T
from RLdata import player_first, player_last, position as POSITION_POOL
from RLgame import GameContext, simulate_game
from RLdraft import Draft
from RLleague import League, ContractsPending
from RLplayer import Player, Rookie
from RLschedule import build_schedule
from RLstats import StatLine
from RLteam import (MAX_ROSTER, MIN_ROSTER, RosterTooSmall, MIN_CONTRACT_MAX, MINUTES_CAP, SALARY_CAP, TAX_LINE, TAX_RATE, Team)

PRINT_POSITIONS = ["PG", "SG", "SF", "PF", "C"]


def quiet(func, *args, **kwargs):
    """Runs func with its printing hidden."""
    with contextlib.redirect_stdout(io.StringIO()):
        return func(*args, **kwargs)


def make_player(position="SF", overall=70, age=27, salary=None):
    player = Player(player_first, player_last, [position], target_overall=overall, age=age)
    if salary is not None:
        player.salary = salary
    return player


def make_league(seed=1, user_team=True):
    """A new league. Input prompts are answered with '1'."""
    random.seed(seed)
    with mock.patch("builtins.input", return_value="1"):
        league = quiet(League)
    league.user_team = league.teams[0] if user_team else None
    league.stop_on_offers = False   # tests that sim whole seasons shouldn't be interrupted by offers
    return league


def finish_offseason(league):
    """From the end of the playoffs to the start of the next season (the CPU runs the draft and free agency)."""
    user = league.user_team
    league.user_team = None
    while league.calendar.phase == "Playoffs":
        quiet(league.advance_day)
    quiet(league.run_draft)
    while league.calendar.phase == "Draft":
        quiet(league.advance_day)
    label = None
    while league.calendar.phase == "Free Agency":
        quiet(league.cpu_free_agency_day)
        label = league.calendar.get_season_label()
        quiet(league.advance_day)
    quiet(league.end_of_season, label)
    league.user_team = user


class PlayerTests(unittest.TestCase):
    def setUp(self):
        random.seed(10)

    def test_overall_matches_target_for_every_position(self):
        for pos in PRINT_POSITIONS:
            for target in (50, 65, 80, 95):
                player = make_player(pos, target, age=random.randint(19, 35))
                self.assertEqual(player.overall, target, f"{pos} target {target}")
                self.assertTrue(all(30 <= v <= 99 for v in player.ratings.values()))

    def test_archetype_belongs_to_position_and_secondary_is_different(self):
        from RLarchetypes import ARCHETYPES
        for _ in range(300):
            player = make_player(random.choice(PRINT_POSITIONS), random.randint(55, 90))
            self.assertIn(player.archetype, ARCHETYPES[player.position])
            self.assertNotEqual(player.secondary_position, player.position)

    def test_archetype_shapes_ratings(self):
        def average(pos, arch, rating):
            values = []
            while len(values) < 60:
                p = make_player(pos, 80)
                if p.archetype == arch:
                    values.append(p.ratings[rating])
            return sum(values) / len(values)
        self.assertGreater(average("PG", "Floor General", "Passing"), average("PG", "Scoring Guard", "Passing") + 10)
        self.assertGreater(average("SG", "Sharpshooter", "Shooting"), average("SG", "Slasher", "Shooting") + 10)
        self.assertGreater(average("C", "Rim Protector", "Defense"), average("C", "Skilled Big", "Defense") + 10)

    def test_position_label_and_overall_at(self):
        player = make_player("PG", 80)
        player.secondary_position = "SG"
        self.assertEqual(player.position_label, "PG/SG")
        player.secondary_position = None
        self.assertEqual(player.position_label, "PG")
        self.assertEqual(player.overall_at("PG"), player.overall)

    def test_development_never_leaves_the_rating_range(self):
        for _ in range(60):
            player = make_player(random.choice(PRINT_POSITIONS), random.randint(60, 98), age=random.randint(19, 30))
            for _ in range(14):
                player.develop()
                self.assertTrue(30 <= player.overall <= 99)
                self.assertTrue(all(30 <= v <= 99 for v in player.ratings.values()))
                self.assertEqual(player.overall, player.calculate_overall())

    def test_young_players_stop_growing_at_potential(self):
        player = make_player("SG", 60, age=19)
        player.potential = 72
        for _ in range(8):
            player.develop()
            if player.age <= 25:
                self.assertLessEqual(player.overall, 72)

    def test_old_players_decline(self):
        player = make_player("SG", 85, age=34)
        before = player.overall
        for _ in range(4):
            player.develop()
        self.assertLess(player.overall, before - 5)

    def test_athleticism_fades_before_shooting_for_a_slasher(self):
        while True:
            player = make_player("SG", 85, age=30)
            if player.archetype == "Slasher":
                break
        ath, shoot = player.ratings["Athleticism"], player.ratings["Shooting"]
        for _ in range(5):
            player.develop()
        self.assertGreater(ath - player.ratings["Athleticism"], shoot - player.ratings["Shooting"])

    def test_rookies_start_well_below_their_potential(self):
        rookies = [Rookie(player_first, player_last, POSITION_POOL) for _ in range(300)]
        self.assertTrue(all(18 <= r.age <= 22 and r.overall <= 75 for r in rookies))
        average_overall = sum(r.overall for r in rookies) / len(rookies)
        average_potential = sum(r.potential for r in rookies) / len(rookies)
        self.assertLess(average_overall, average_potential - 5)


class TeamTests(unittest.TestCase):
    def setUp(self):
        random.seed(11)
        self.team = Team("Test Team", "Eastern", "Atlantic")

    def fill(self, count, salary=1_000_000):
        for _ in range(count):
            self.assertTrue(self.team.add_player(make_player(random.choice(PRINT_POSITIONS), 65, salary=salary)))

    def test_win_pct(self):
        self.assertEqual(self.team.win_pct, 0.0)
        self.team.wins, self.team.losses = 3, 1
        self.assertAlmostEqual(self.team.win_pct, 0.75)

    def test_add_and_remove_track_payroll_and_dead_cap(self):
        player = make_player(salary=5_000_000)
        self.team.add_player(player)
        self.assertEqual(self.team.payroll, 5_000_000)
        self.team.remove_player(player.player_id)
        self.assertEqual((self.team.payroll, self.team.dead_cap), (0, 5_000_000))
        other = make_player(salary=3_000_000)
        self.team.add_player(other)
        self.team.remove_player(other.player_id, charge_dead_cap=False)
        self.assertEqual(self.team.dead_cap, 5_000_000)

    def test_signing_with_cap_space(self):
        self.assertTrue(self.team.can_sign(make_player(salary=SALARY_CAP))[0])
        self.assertFalse(self.team.can_sign(make_player(salary=SALARY_CAP + 1_000_000))[0])

    def test_over_the_cap_only_minimum_contracts(self):
        self.team.payroll = SALARY_CAP + 1_000_000
        ok, reason = self.team.can_sign(make_player(salary=5_000_000))
        self.assertFalse(ok)
        self.assertIn("cap space", reason)
        self.assertTrue(self.team.can_sign(make_player(salary=MIN_CONTRACT_MAX))[0])

    def test_dead_cap_counts_against_cap_space(self):
        self.team.dead_cap = SALARY_CAP - 1_000_000
        self.assertFalse(self.team.can_sign(make_player(salary=2_000_000))[0])

    def test_rookies_are_exempt_from_the_cap_but_not_the_roster_limit(self):
        self.team.payroll = SALARY_CAP + 5_000_000
        self.assertTrue(self.team.can_sign(make_player(salary=9_000_000), exempt=True)[0])
        self.team.payroll = 0
        self.fill(MAX_ROSTER)
        self.assertFalse(self.team.can_sign(make_player(salary=500_000), exempt=True)[0])

    def test_positional_needs_count_secondary_positions_as_half(self):
        for pos in PRINT_POSITIONS:
            for _ in range(2):
                self.team.add_player(make_player(pos, 65, salary=500_000))
        for p in self.team.roster:
            p.secondary_position = None
        self.assertEqual(self.team.get_positional_needs(), [])
        guard = next(p for p in self.team.roster if p.position == "PG")
        self.team.remove_player(guard.player_id)                     # one PG left
        self.assertEqual(self.team.get_positional_needs(), ["PG"])
        wing = next(p for p in self.team.roster if p.position == "SG")
        wing.secondary_position = "PG"                               # an SG who can also play PG counts as half a PG
        self.assertEqual(self.team.depth_at("PG"), 1.5)
        self.assertEqual(self.team.get_positional_needs(), ["PG"])
        other = next(p for p in self.team.roster if p.position == "SF")
        other.secondary_position = "PG"
        self.assertEqual(self.team.depth_at("PG"), 2.0)
        self.assertEqual(self.team.get_positional_needs(), [])

    def test_depth_chart_matches_the_minutes_the_simulation_uses(self):
        for pos in PRINT_POSITIONS:
            for ovr in (75, 65, 58):
                self.team.add_player(make_player(pos, ovr, salary=500_000))
        self.team.assign_minutes()
        chart = self.team.depth_chart()
        self.assertEqual(list(chart), PRINT_POSITIONS)
        per_player = {}
        for pos, entries in chart.items():
            self.assertEqual(entries[0][0].overall, 75)              # the best player at the position is the starter
            self.assertEqual(entries, sorted(entries, key=lambda e: (-e[1], -e[2])))
            for player, minutes, rating, own in entries:
                per_player[player] = per_player.get(player, 0) + minutes
        for p in self.team.roster:
            self.assertAlmostEqual(per_player.get(p, 0), p.minutes, delta=1.5)

    def test_depth_chart_does_not_change_anything(self):
        for pos in PRINT_POSITIONS:
            self.team.add_player(make_player(pos, 70, salary=500_000))
        self.team.assign_minutes()
        before = [p.minutes for p in self.team.roster]
        self.team.depth_chart()
        self.assertEqual(before, [p.minutes for p in self.team.roster])

    def test_depth_of_works_on_any_list_of_players(self):
        players = [make_player("PG", 60), make_player("SG", 60)]
        players[1].secondary_position = "PG"
        self.assertEqual(Team.depth_of(players, "PG"), 1.5)
        self.assertEqual(Team.depth_of([], "PG"), 0)

    def test_minutes_add_up_and_respect_the_cap(self):
        for pos in PRINT_POSITIONS * 2:
            self.team.add_player(make_player(pos, random.randint(55, 90), salary=500_000))
        self.team.assign_minutes()
        total = sum(p.minutes for p in self.team.roster)
        self.assertTrue(238 <= total <= 242, total)
        self.assertTrue(all(0 <= p.minutes <= MINUTES_CAP for p in self.team.roster))

    def test_minutes_are_still_handed_out_when_a_position_is_empty(self):
        for pos in ["SG", "SF", "PF", "C"] * 3:
            self.team.add_player(make_player(pos, 70, salary=500_000))
        self.team.assign_minutes()
        self.assertTrue(238 <= sum(p.minutes for p in self.team.roster) <= 242)
        self.assertTrue(all(p.minutes <= MINUTES_CAP for p in self.team.roster))

    def test_better_players_get_more_minutes_at_the_same_position(self):
        star, scrub = make_player("PG", 90, salary=500_000), make_player("PG", 62, salary=500_000)
        for p in (star, scrub):
            p.secondary_position = None
            self.team.add_player(p)
        for pos in ["SG", "SF", "PF", "C"] * 2:
            self.team.add_player(make_player(pos, 70, salary=500_000))
        self.team.assign_minutes()
        self.assertGreater(star.minutes, scrub.minutes)


class TradeRuleTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(2)
        self.user = self.league.user_team
        self.cpu = self.league.teams[1]
        self.league.calendar.phase = "Regular Season"

    def test_trading_window(self):
        for phase, expected in (("Draft", True), ("Free Agency", True), ("Regular Season", True),
                                ("Trade Deadline", False), ("Playoffs", False)):
            self.league.calendar.phase = phase
            self.assertEqual(T.is_trading_open(self.league), expected, phase)

    def test_closed_window_blocks_every_trade(self):
        self.league.calendar.phase = "Playoffs"
        trade = T.Trade(self.league)
        trade.select_team(self.user, self.cpu)
        trade.assets_offered, trade.assets_requested = [self.user.roster[0]], [self.cpu.roster[0]]
        ok, message = trade.evaluate_trade()
        self.assertFalse(ok)
        self.assertIn("closed", message)

    def test_salary_matching_over_the_cap(self):
        team = self.league.teams[3]
        team.dead_cap = 0
        team.payroll = SALARY_CAP + 10_000_000
        self.assertIsNone(T.salary_problem(self.league, team, 10_000_000, 10_000_000))
        self.assertIsNone(T.salary_problem(self.league, team, 12_600_000, 10_000_000))   # 125% plus $100,000
        self.assertIsNotNone(T.salary_problem(self.league, team, 12_700_000, 10_000_000))

    def test_any_trade_that_ends_under_the_cap_is_fine(self):
        team = self.league.teams[3]
        team.dead_cap, team.payroll = 0, SALARY_CAP - 20_000_000
        self.assertIsNone(T.salary_problem(self.league, team, 15_000_000, 0))
        self.assertIsNotNone(T.salary_problem(self.league, team, 30_000_000, 0))

    def test_taxpayers_cannot_add_salary(self):
        team = self.league.teams[3]
        team.dead_cap, team.payroll = 0, TAX_LINE + 2_000_000
        self.assertIsNone(T.salary_problem(self.league, team, 5_000_000, 5_000_000))
        self.assertIn("tax line", T.salary_problem(self.league, team, 5_100_000, 5_000_000))

    def test_cpu_avoids_the_tax_line_unless_contending(self):
        team = self.league.teams[4]
        team.dead_cap, team.payroll = 0, TAX_LINE - 100_000
        team.tier = "Rebuilding"
        self.assertIn("luxury tax", T.salary_problem(self.league, team, 5_000_000, 4_500_000))
        team.tier = "Contender"
        self.assertIsNone(T.salary_problem(self.league, team, 5_000_000, 4_500_000))
        self.user.dead_cap, self.user.payroll = 0, TAX_LINE - 100_000
        self.assertIsNone(T.salary_problem(self.league, self.user, 5_000_000, 4_500_000))   # the user may choose to pay tax

    def test_cpu_will_not_trade_its_untouchable(self):
        target = next(t for t in self.league.teams if t is not self.user and t.posture not in T.SELLER_POSTURES and T.get_untouchables(t))
        cornerstone = T.get_untouchables(target)[0]
        trade = T.Trade(self.league)
        trade.select_team(self.user, target)
        trade.assets_requested = [cornerstone]
        trade.assets_offered = sorted(self.user.roster, key=T.calculate_trade_value, reverse=True)[:3]
        ok, message = trade.evaluate_trade()
        self.assertFalse(ok)
        self.assertIn("will not trade", message)

    def test_sellers_have_no_untouchables(self):
        seller = next(t for t in self.league.teams if t.posture in T.SELLER_POSTURES)
        self.assertEqual(T.get_untouchables(seller), [])

    def test_roster_limit_blocks_trade(self):
        trade = T.Trade(self.league)
        trade.select_team(self.user, self.cpu)
        while len(self.cpu.roster) < MAX_ROSTER:
            extra = make_player("SF", 50, salary=500_000)
            extra.acquired_date = None
            self.cpu.roster.append(extra)
            self.cpu.payroll += extra.salary
        trade.assets_offered = self.user.roster[:2]
        trade.assets_requested = [self.cpu.roster[0]]
        with mock.patch.object(T.Trade, "value_margin", return_value=100):
            ok, message = trade.evaluate_trade()
        self.assertFalse(ok)
        self.assertIn("roster limit", message)

    def test_execute_trade_swaps_players_and_payroll(self):
        give, get = self.user.roster[0], self.cpu.roster[0]
        user_payroll, cpu_payroll = self.user.payroll, self.cpu.payroll
        trade = T.Trade(self.league)
        trade.select_team(self.user, self.cpu)
        trade.assets_offered, trade.assets_requested = [give], [get]
        quiet(trade.execute_trade)
        self.assertIn(give, self.cpu.roster)
        self.assertIn(get, self.user.roster)
        self.assertEqual(self.user.payroll, user_payroll - give.salary + get.salary)
        self.assertEqual(self.cpu.payroll, cpu_payroll - get.salary + give.salary)
        self.assertEqual(len(self.league.trade_log), 1)
        self.assertEqual(give.last_traded_date, self.league.calendar.current_date)

    def test_cooldowns(self):
        today = date(2026, 11, 1)
        player = make_player()
        self.assertTrue(T.is_tradeable(player, today))
        player.acquired_date = today - timedelta(days=30)
        self.assertFalse(T.is_tradeable(player, today))
        player.acquired_date = today - timedelta(days=61)
        self.assertTrue(T.is_tradeable(player, today))
        player.last_traded_date = today - timedelta(days=10)
        self.assertFalse(T.is_tradeable(player, today))

    def test_rookie_can_be_traded_on_draft_day(self):
        rookie = Rookie(player_first, player_last, POSITION_POOL)
        today = date(2027, 5, 15)
        rookie.acquired_date = today
        self.assertTrue(T.is_tradeable(rookie, today))
        rookie.acquired_date = today - timedelta(days=5)
        self.assertFalse(T.is_tradeable(rookie, today))


class TierTests(unittest.TestCase):
    def test_every_team_gets_a_tier_and_posture(self):
        league = make_league(3)
        quiet(T.assign_all_tiers, league, "preseason")
        tiers = {"Champion Favorite", "Contender", "Playoff Team", "Retooling", "Rebuilding"}
        postures = {"Buyer", "Seller", "Seller-Reload", "Holder"}
        for team in league.teams:
            self.assertIn(team.tier, tiers)
            self.assertIn(team.posture, postures)

    def test_better_teams_get_better_tiers(self):
        league = make_league(3)
        order = ["Rebuilding", "Retooling", "Playoff Team", "Contender", "Champion Favorite"]
        ranked = sorted(league.teams, key=lambda t: t.get_average_overall())
        tiers = [order.index(T.get_team_tier(t, "preseason", T.get_league_ovr_stats(league))) for t in ranked]
        self.assertEqual(tiers, sorted(tiers))

    def test_relative_overall_is_centered_on_the_league(self):
        league = make_league(3)
        stats = T.get_league_ovr_stats(league)
        values = [T.get_relative_overall(t, stats) for t in league.teams]
        self.assertAlmostEqual(sum(values) / len(values), T.LEAGUE_START_AVG_OVR, delta=0.5)


class ScheduleTests(unittest.TestCase):
    def test_schedule_shape(self):
        league = make_league(4)
        schedule = league.schedule
        games = [g for day in schedule.values() for g in day]
        self.assertEqual(len(games), 720)
        per_team = Counter()
        pairs = Counter()
        for g in games:
            per_team[g.home.team_id] += 1
            per_team[g.away.team_id] += 1
            pairs[frozenset((g.home.team_id, g.away.team_id))] += 1
        self.assertTrue(all(count == 60 for count in per_team.values()))
        by_id = {t.team_id: t for t in league.teams}
        for pair, count in pairs.items():
            a, b = (by_id[i] for i in pair)
            if a.division == b.division:
                self.assertEqual(count, 4)
            elif a.conference == b.conference:
                self.assertEqual(count, 3)
            else:
                self.assertEqual(count, 2)

    def test_nobody_plays_twice_in_a_day_and_dates_fit_the_season(self):
        league = make_league(4)
        start = league.calendar.current_date
        end = league.calendar.playoffs_start - timedelta(days=1)
        for day, games in league.schedule.items():
            self.assertTrue(start <= day <= end)
            self.assertLessEqual(len(games), 12)
            teams = [t.team_id for g in games for t in (g.home, g.away)]
            self.assertEqual(len(teams), len(set(teams)))
        self.assertEqual(max(league.schedule), end)

    def test_build_schedule_is_reproducible_with_a_seed(self):
        league = make_league(4)
        start = league.calendar.current_date
        end = league.calendar.playoffs_start - timedelta(days=1)
        random.seed(99)
        first = build_schedule(league.teams, start, end)
        random.seed(99)
        second = build_schedule(league.teams, start, end)
        self.assertEqual({d: [(g.home.team_id, g.away.team_id) for g in gs] for d, gs in first.items()},
                         {d: [(g.home.team_id, g.away.team_id) for g in gs] for d, gs in second.items()})


class GameTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(5)
        self.ctx = GameContext(self.league.teams)

    def test_box_score_is_internally_consistent(self):
        random.seed(1)
        for _ in range(80):
            home, away = random.sample(self.league.teams, 2)
            box = simulate_game(home, away, self.ctx)
            self.assertNotEqual(box.home_score, box.away_score)
            for team, score in ((home, box.home_score), (away, box.away_score)):
                lines = [line for _, line in box.lines[team.team_id]]
                self.assertEqual(sum(l.pts for l in lines), score)
                self.assertLessEqual(sum(l.ast for l in lines), sum(l.fgm for l in lines))
                for l in lines:
                    self.assertEqual(l.pts, 2 * (l.fgm - l.tpm) + 3 * l.tpm + l.ftm)
                    self.assertTrue(0 <= l.tpm <= l.tpa <= l.fga)
                    self.assertTrue(l.fgm <= l.fga and l.ftm <= l.fta)
                    self.assertTrue(min(l.min, l.reb, l.ast, l.stl, l.blk, l.tov) >= 0)

    def test_scoring_is_realistic(self):
        random.seed(2)
        scores = []
        for _ in range(150):
            home, away = random.sample(self.league.teams, 2)
            box = simulate_game(home, away, self.ctx)
            scores += [box.home_score, box.away_score]
        average = sum(scores) / len(scores)
        self.assertTrue(100 <= average <= 122, average)
        self.assertTrue(min(scores) > 60 and max(scores) < 170)

    def test_the_stronger_team_usually_wins(self):
        ranked = sorted(self.league.teams, key=lambda t: t.get_average_overall())
        weak, strong = ranked[0], ranked[-1]
        random.seed(3)
        wins = sum(simulate_game(strong, weak, self.ctx).winner is strong for _ in range(200))
        self.assertGreater(wins, 150)
        # ...but upsets happen
        self.assertLess(wins, 200)

    def test_play_game_updates_records_and_player_stats(self):
        home, away = self.league.teams[2], self.league.teams[3]
        box = self.league.play_game(home, away, self.ctx)
        self.assertEqual((box.winner.wins, box.loser.losses), (1, 1))
        self.assertEqual(home.points_for, box.home_score)
        self.assertEqual(away.points_against, box.home_score)
        played = [p for p, _ in box.lines[home.team_id]]
        self.assertTrue(all(p.season_stats.games == 1 for p in played))

    def test_playoff_games_leave_the_regular_season_alone(self):
        home, away = self.league.teams[2], self.league.teams[3]
        box = self.league.play_game(home, away, self.ctx, playoff=True)
        self.assertEqual((home.wins, home.losses, away.wins, away.losses), (0, 0, 0, 0))
        player = box.lines[home.team_id][0][0]
        self.assertEqual((player.season_stats.games, player.playoff_stats.games), (0, 1))

    def test_stat_line_math(self):
        total = StatLine()
        for pts, fgm, fga in ((20, 8, 16), (10, 4, 10)):
            line = StatLine()
            line.pts, line.fgm, line.fga = pts, fgm, fga
            total.add_game(line)
        self.assertEqual(total.games, 2)
        self.assertAlmostEqual(total.per_game("pts"), 15.0)
        self.assertAlmostEqual(total.pct("fgm", "fga"), 12 / 26)
        self.assertEqual(StatLine().per_game("pts"), 0.0)


class SeasonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        league = make_league(6)
        quiet(league.sim_regular_season, "season")
        cls.league = league

    def test_regular_season_results(self):
        league = self.league
        self.assertEqual(league.calendar.phase, "Playoffs")
        for team in league.teams:
            self.assertEqual(team.wins + team.losses, 60)
        self.assertEqual(sum(t.wins for t in league.teams), 720)
        self.assertEqual(sum(t.points_for for t in league.teams), sum(t.points_against for t in league.teams))
        for day in league.schedule.values():
            for game in day:
                self.assertIs(game.winner, game.box.winner)

    def test_player_totals_match_box_scores(self):
        totals = Counter()
        for day in self.league.schedule.values():
            for game in day:
                for lines in game.box.lines.values():
                    for player, line in lines:
                        totals[player.player_id] += line.pts
        for player in self.league.all_players:
            self.assertEqual(player.season_stats.pts, totals.get(player.player_id, 0))

    def test_rosters_stay_legal_all_season(self):
        seen = Counter()
        for team in self.league.teams:
            self.assertLessEqual(len(team.roster), MAX_ROSTER)
            self.assertEqual(team.payroll, sum(p.salary for p in team.roster))
            for p in team.roster:
                seen[p.player_id] += 1
        for p in self.league.free_agents:
            seen[p.player_id] += 1
        self.assertTrue(all(count == 1 for count in seen.values()))


class PlayoffTests(unittest.TestCase):
    def test_bracket_champion_and_home_court(self):
        league = make_league(7)
        quiet(league.sim_regular_season, "season")
        quiet(league.start_playoffs)
        playoffs = league.playoffs
        first_round = playoffs.rounds[0]
        self.assertEqual(len(first_round), 6)
        byes = set(playoffs.byes.values())
        self.assertEqual(len(byes), 2)
        for series in first_round:
            self.assertNotIn(series.team1, byes)
            self.assertNotIn(series.team2, byes)
        quiet(league.sim_playoffs, "all")
        self.assertEqual([len(r) for r in playoffs.rounds], [6, 4, 2, 1])
        self.assertIsNotNone(playoffs.champion)
        self.assertEqual(len(league.champions), 1)
        finals = playoffs.rounds[-1][0]
        self.assertEqual(len(finals.boxes), finals.wins1 + finals.wins2)
        expected = [True, True, False, False, True, False, True][:len(finals.boxes)]
        self.assertEqual([box.home is finals.team1 for box in finals.boxes], expected)
        for series in (s for rnd in playoffs.rounds for s in rnd):
            self.assertEqual(max(series.wins1, series.wins2), 4)

    def test_playoffs_do_not_change_regular_season_records(self):
        league = make_league(7)
        quiet(league.sim_regular_season, "season")
        before = {t.team_id: (t.wins, t.losses) for t in league.teams}
        quiet(league.start_playoffs)
        quiet(league.sim_playoffs, "all")
        self.assertEqual(before, {t.team_id: (t.wins, t.losses) for t in league.teams})


class LuxuryTaxTests(unittest.TestCase):
    def test_tax_is_charged_once_when_the_playoffs_begin(self):
        league = make_league(8)
        heavy = league.teams[5]
        heavy.payroll, heavy.dead_cap = TAX_LINE + 10_000_000, 2_000_000
        with mock.patch("RLleague.DAILY_TRADE_CHANCE", 0), mock.patch("RLleague.DAILY_OFFER_CHANCE", 0):
            quiet(league.sim_regular_season, "season")
        self.assertEqual(heavy.tax_paid, int(12_000_000 * TAX_RATE))
        self.assertTrue(all(t.tax_paid == 0 for t in league.teams if t is not heavy))
        entries = len(league.tax_history)
        quiet(league.advance_day)
        self.assertEqual(len(league.tax_history), entries)

    def test_nobody_pays_at_or_under_the_line(self):
        league = make_league(8)
        for team in league.teams:
            team.dead_cap = 0
            team.payroll = TAX_LINE
        quiet(league.assess_luxury_tax)
        self.assertTrue(all(t.tax_paid == 0 for t in league.teams))
        self.assertEqual(league.tax_history, [])


class OffseasonTests(unittest.TestCase):
    def test_a_full_offseason_keeps_the_league_healthy(self):
        league = make_league(9)
        for season in range(3):
            quiet(league.sim_regular_season, "season")
            quiet(league.start_playoffs)
            quiet(league.sim_playoffs, "all")
            finish_offseason(league)
            for team in league.teams:
                if team is not league.user_team:
                    self.assertGreaterEqual(len(team.roster), 12, f"season {season + 1}: {team.team_name}")
                self.assertLessEqual(len(team.roster), MAX_ROSTER)
                self.assertEqual(team.payroll, sum(p.salary for p in team.roster))
                self.assertEqual(team.dead_cap, 0)
                self.assertEqual((team.wins, team.losses, team.tax_paid), (0, 0, 0))
            seen = Counter(p.player_id for t in league.teams for p in t.roster)
            seen.update(p.player_id for p in league.free_agents)
            self.assertTrue(all(count == 1 for count in seen.values()))
            self.assertTrue(all(30 <= p.overall <= 99 for p in league.all_players))
            self.assertTrue(all(p.age < 40 for p in league.all_players))
        self.assertEqual(len(league.champions), 3)

    def test_stats_are_archived_and_reset(self):
        league = make_league(9)
        quiet(league.sim_regular_season, "season")
        quiet(league.start_playoffs)
        quiet(league.sim_playoffs, "all")
        label = league.calendar.get_season_label()
        finish_offseason(league)
        self.assertTrue(all(p.season_stats.games == 0 for p in league.all_players))
        archived = [p for p in league.all_players if p.season_history]
        self.assertGreater(len(archived), 200)
        self.assertEqual(archived[0].season_history[0][0], label)
        self.assertGreater(archived[0].season_history[0][1].games, 0)

    def test_new_season_gets_a_new_schedule(self):
        league = make_league(9)
        quiet(league.sim_regular_season, "season")
        quiet(league.start_playoffs)
        quiet(league.sim_playoffs, "all")
        finish_offseason(league)
        self.assertEqual(sum(len(day) for day in league.schedule.values()), 720)
        self.assertTrue(all(g.winner is None for day in league.schedule.values() for g in day))
        self.assertEqual(min(league.schedule), league.calendar.current_date)

    def test_the_league_average_stays_stable(self):
        league = make_league(12)
        start = sum(t.get_average_overall() for t in league.teams) / len(league.teams)
        for _ in range(5):
            quiet(league.sim_regular_season, "season")
            quiet(league.start_playoffs)
            quiet(league.sim_playoffs, "all")
            finish_offseason(league)
        end = sum(t.get_average_overall() for t in league.teams) / len(league.teams)
        self.assertLess(abs(end - start), 3.5, (start, end))


class DraftTests(unittest.TestCase):
    def test_cpu_draft_signs_rookies_and_sends_the_rest_to_free_agency(self):
        league = make_league(13, user_team=False)
        quiet(league.sim_regular_season, "season")
        quiet(league.start_playoffs)
        quiet(league.sim_playoffs, "all")
        while league.calendar.phase == "Playoffs":
            quiet(league.advance_day)
        before = len(league.all_players)
        quiet(league.run_draft)
        self.assertGreater(len(league.all_players), before)
        for team in league.teams:
            self.assertLessEqual(team.roster_count(), MAX_ROSTER)   # players whose contracts ran out don't take a spot
            self.assertEqual(team.payroll, sum(p.salary for p in team.roster))
        rookies = [p for t in league.teams for p in t.roster if isinstance(p, Rookie)]
        self.assertGreater(len(rookies), 20)
        self.assertTrue(all(p.salary > 0 for p in rookies))


class SaveLoadTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()
        self.league = make_league(14)
        quiet(self.league.sim_regular_season, "month")

    def roundtrip(self, league=None):
        path = RLsave.save_game(league or self.league, RLsave.save_path("slot", self.folder))
        return RLsave.load_game(path), path

    def test_loaded_league_is_identical(self):
        loaded, _ = self.roundtrip()
        self.assertEqual(json.dumps(RLsave.encode(self.league), sort_keys=True), json.dumps(RLsave.encode(loaded), sort_keys=True))
        self.assertEqual(loaded.calendar.current_date, self.league.calendar.current_date)
        self.assertEqual(loaded.user_team.team_name, self.league.user_team.team_name)

    def test_shared_objects_stay_shared(self):
        loaded, _ = self.roundtrip()
        everyone = {id(p) for p in loaded.all_players}
        self.assertTrue(all(id(p) in everyone for t in loaded.teams for p in t.roster))
        self.assertIn(loaded.user_team, loaded.teams)
        game = next(g for day in loaded.schedule.values() for g in day if g.box)
        self.assertIs(game.box.home, game.home)
        self.assertIn(game.box.lines[game.home.team_id][0][0], loaded.all_players)

    def test_the_game_plays_on_the_same_after_loading(self):
        loaded, _ = self.roundtrip()
        results = []
        for league in (self.league, loaded):
            random.seed(77)
            quiet(league.sim_regular_season, "season")
            results.append(([(t.team_name, t.wins) for t in league.teams], len(league.trade_log)))
        self.assertEqual(results[0], results[1])

    def test_player_ids_stay_unique_when_a_save_is_loaded_in_a_new_session(self):
        _, path = self.roundtrip()
        Player.id_counter = 0   # a fresh run of the program
        loaded = RLsave.load_game(path)
        new_player = make_player()
        self.assertNotIn(new_player.player_id, {p.player_id for p in loaded.all_players})

    def test_saves_are_listed_with_a_summary(self):
        self.roundtrip()
        saves = RLsave.list_saves(self.folder)
        self.assertEqual(len(saves), 1)
        name, _, summary = saves[0]
        self.assertEqual((name, summary["team"], summary["phase"]), ("slot", self.league.user_team.team_name, self.league.calendar.phase))

    def test_bad_files_are_refused(self):
        junk = os.path.join(self.folder, "junk.rlsave")
        with open(junk, "wb") as handle:
            handle.write(b"this is not a save")
        with self.assertRaises(RLsave.SaveError):
            RLsave.load_game(junk)
        with self.assertRaises(RLsave.SaveError):
            RLsave.load_game(os.path.join(self.folder, "missing.rlsave"))

    def test_a_save_cannot_create_other_kinds_of_objects(self):
        data = RLsave.encode(self.league)
        data["objects"]["1"]["class"] = "Popen"
        with self.assertRaises(RLsave.SaveError):
            RLsave.decode(data)

    def test_save_names_are_made_safe(self):
        for name in ("my game!!/../x", "a/b\\c", "..", "C:\\evil"):
            try:
                path = RLsave.save_path(name, self.folder)
            except RLsave.SaveError:
                continue
            self.assertEqual(os.path.dirname(path), self.folder, name)
            self.assertTrue(path.endswith(RLsave.SAVE_EXTENSION))
        with self.assertRaises(RLsave.SaveError):
            RLsave.save_path("   !!!  ", self.folder)

    def test_saves_can_be_renamed_and_deleted(self):
        loaded, path = self.roundtrip()
        other = RLsave.save_path("other save", self.folder)
        RLsave.save_game(self.league, other)
        new_path = RLsave.rename_save(path, "Better Name!")
        self.assertEqual(os.path.basename(new_path), "Better Name" + RLsave.SAVE_EXTENSION)
        self.assertFalse(os.path.exists(path))
        RLsave.load_game(new_path)
        with self.assertRaises(RLsave.SaveError):
            RLsave.rename_save(new_path, "other save")      # won't replace another save
        self.assertTrue(os.path.exists(other))
        with self.assertRaises(RLsave.SaveError):
            RLsave.rename_save(new_path, "   ")
        self.assertEqual(RLsave.rename_save(new_path, "Better Name"), new_path)
        RLsave.delete_save(new_path)
        self.assertEqual([n for n, _, _ in RLsave.list_saves(self.folder)], ["other save"])
        with self.assertRaises(RLsave.SaveError):
            RLsave.delete_save(new_path)

    def test_a_failed_save_keeps_the_old_one(self):
        loaded, path = self.roundtrip()
        before = os.path.getsize(path)
        with mock.patch("RLsave.json.dumps", side_effect=OSError("disk full")):
            with self.assertRaises(RLsave.SaveError):
                RLsave.save_game(self.league, path)
        self.assertEqual(os.path.getsize(path), before)
        RLsave.load_game(path)


def to_draft(league):
    """Plays the season and the playoffs, and stops at the start of the Draft phase."""
    quiet(league.sim_regular_season, "season")
    quiet(league.start_playoffs)
    quiet(league.sim_playoffs, "all")
    while league.calendar.phase == "Playoffs":
        quiet(league.advance_day)


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(5)
        self.team = self.league.user_team
        for player in sorted(self.team.roster, key=lambda p: p.overall)[:3]:
            player.contract_years = 1   # three players in the last year of their deals

    def test_contracts_lose_a_year_when_the_season_ends(self):
        before = {p.player_id: p.contract_years for t in self.league.teams for p in t.roster}
        quiet(self.league.sim_regular_season, "season")
        self.assertEqual(before, {p.player_id: p.contract_years for t in self.league.teams for p in t.roster})
        to_draft(self.league)
        for t in self.league.teams:
            for p in t.roster:
                self.assertEqual(p.contract_years, before[p.player_id] - 1)

    def test_final_year_players_are_listed_before_they_expire(self):
        final = self.league.final_year_players(self.team)
        self.assertTrue(final)
        self.assertTrue(all(p.contract_years == 1 for p in final))
        self.assertIn(final[0].player_last, RLui.contracts_banner(self.league))
        to_draft(self.league)
        expired = self.league.expired_players(self.team)
        self.assertEqual({p.player_id for p in expired}, {p.player_id for p in final})
        self.assertIn("need a decision", RLui.contracts_banner(self.league))

    def test_free_agency_is_blocked_until_every_expired_contract_is_decided(self):
        to_draft(self.league)
        self.league.draft_done = True
        with self.assertRaises(ContractsPending):
            while self.league.calendar.phase == "Draft":
                quiet(self.league.advance_day)
        self.assertEqual(self.league.calendar.phase, "Draft")
        player = self.league.expired_players(self.team)[0]
        quiet(self.league.release_expired, self.team, player)
        self.assertIn(player, self.league.free_agents)
        self.assertNotIn(player, self.team.roster)
        self.assertEqual(self.team.dead_cap, 0)
        self.league.auto_resolve_user_contracts()
        self.assertFalse(self.league.expired_players(self.team))
        while self.league.calendar.phase == "Draft":
            quiet(self.league.advance_day)
        self.assertEqual(self.league.calendar.phase, "Free Agency")

    def test_cpu_teams_settle_their_contracts_when_free_agency_opens(self):
        to_draft(self.league)
        self.league.auto_resolve_user_contracts()
        while self.league.calendar.phase == "Draft":
            quiet(self.league.advance_day)
        for t in self.league.teams:
            self.assertFalse(self.league.expired_players(t), t.team_name)
            self.assertEqual(t.payroll, sum(p.salary for p in t.roster))
        kept = sum(1 for t in self.league.teams for p in t.roster if p.asking_salary is None and p.contract_years >= 1)
        self.assertGreater(len(self.league.free_agents), 30)
        self.assertGreater(kept, 150)
        self.assertTrue(all(p.contract_years >= 1 and p.asking_salary is None for p in self.league.free_agents))

    def test_expired_contracts_stop_counting_against_the_cap(self):
        before = self.team.total_payroll()
        player = max(self.team.roster, key=lambda p: p.salary)
        player.contract_years = 0
        self.assertEqual(self.team.total_payroll(), before - player.salary)
        self.assertEqual(self.team.available_salary(), SALARY_CAP - before + player.salary)
        self.league.resign_player(self.team, player, player.salary, 2)
        self.assertEqual(self.team.total_payroll(), before)

    def test_re_signing_can_go_over_the_cap(self):
        player = max(self.team.roster, key=lambda p: p.overall)
        player.contract_years = 0
        self.team.payroll += SALARY_CAP   # pretend the team is far over the cap
        self.league.resign_player(self.team, player, 30_000_000, 4)
        self.assertEqual((player.salary, player.contract_years), (30_000_000, 4))
        self.assertEqual(self.team.active_payroll(), sum(p.salary for p in self.team.roster) + SALARY_CAP)

    def test_a_player_can_turn_down_a_bad_situation(self):
        player = make_player("PG", 80, age=31)
        player.motivation = "Winning"
        ask = 20_000_000
        weak = Team("Weak", "East", "Atlantic")
        weak.tier = "Rebuilding"
        weak.roster = [player]
        self.assertFalse(RLcontracts.evaluate_offer(player, weak, ask, ask)["accepted"])
        strong = Team("Strong", "East", "Atlantic")
        strong.tier = "Champion Favorite"
        strong.roster = [player]
        self.assertTrue(RLcontracts.evaluate_offer(player, strong, ask, ask)["accepted"])

    def test_more_money_never_makes_a_player_less_willing(self):
        player = make_player("SG", 75)
        team = self.league.teams[1]
        ask = 10_000_000
        scores = [RLcontracts.evaluate_offer(player, team, int(ask * r / 10), ask)["total"] for r in range(5, 16)]
        self.assertEqual(scores, sorted(scores))

    def test_the_quoted_minimum_salary_is_exactly_enough(self):
        random.seed(3)
        checked = 0
        for _ in range(200):
            team = random.choice(self.league.teams)
            player = make_player(random.choice(PRINT_POSITIONS), random.randint(55, 90), age=random.randint(20, 36))
            player.motivation = random.choice(RLcontracts.MOTIVATIONS)
            ask = random.randint(1, 30) * 1_000_000
            needed = RLcontracts.min_acceptable_salary(player, team, ask)
            if needed is None:
                self.assertFalse(RLcontracts.evaluate_offer(player, team, int(ask * RLcontracts.MAX_ASK_RATIO), ask)["accepted"])
                continue
            checked += 1
            self.assertTrue(RLcontracts.evaluate_offer(player, team, needed, ask)["accepted"])
            self.assertFalse(RLcontracts.evaluate_offer(player, team, needed - 20_000, ask)["accepted"])
        self.assertGreater(checked, 50)

    def test_signing_a_free_agent_who_refuses_leaves_everything_unchanged(self):
        team = self.team
        team.tier = "Rebuilding"
        player = make_player("C", 82, age=32, salary=2_000_000)
        player.motivation = "Winning"
        self.league.free_agents.append(player)
        answers = iter([player.player_id, "n", "x"])
        with mock.patch("builtins.input", lambda prompt="": next(answers)):
            quiet(RLui.sign_free_agent, self.league)
        self.assertIn(player, self.league.free_agents)
        self.assertEqual(player.salary, 2_000_000)
        self.assertNotIn(player, team.roster)

    def test_a_free_agent_who_is_asked_for_more_money_signs(self):
        team = self.team
        team.tier = "Retooling"
        player = make_player("C", 70, age=28, salary=1_000_000)
        player.motivation = "Money"
        self.league.free_agents.append(player)
        while len(team.roster) >= MAX_ROSTER:
            team.remove_player(team.roster[-1].player_id)
        answers = iter([player.player_id, "y", "n"])
        with mock.patch("builtins.input", lambda prompt="": next(answers)):
            quiet(RLui.sign_free_agent, self.league)
        if player in team.roster:
            self.assertGreaterEqual(player.salary, 1_000_000)
        else:
            self.assertIn(player, self.league.free_agents)
            self.assertEqual(player.salary, 1_000_000)

    def test_contracts_survive_a_save(self):
        to_draft(self.league)
        data = RLsave.encode(self.league)
        loaded = RLsave.decode(json.loads(json.dumps(data)))
        self.assertEqual(
            sorted((p.player_id, p.contract_years, p.motivation) for t in loaded.teams for p in t.roster),
            sorted((p.player_id, p.contract_years, p.motivation) for t in self.league.teams for p in t.roster))

    def test_saves_from_before_contracts_still_work(self):
        player = make_player()
        del player.__dict__["motivation"], player.__dict__["asking_salary"], player.__dict__["asking_years"]
        self.assertEqual((player.motivation, player.asking_salary), ("Balanced", None))
        self.assertEqual(player.ask_terms(), (player.salary, player.contract_years))


def play_full_season(league):
    quiet(league.sim_regular_season, "season")
    quiet(league.start_playoffs)
    quiet(league.sim_playoffs, "all")


class AwardsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.league = make_league(4)
        play_full_season(cls.league)
        cls.record = cls.league.history[0]

    def test_a_record_is_kept_when_the_playoffs_end(self):
        league = self.league
        self.assertEqual(len(league.history), 1)
        record = self.record
        self.assertEqual(record["season"], league.calendar.get_season_label())
        self.assertEqual(f"{record['champion']} ({record['season']})", league.champions[-1])
        self.assertNotEqual(record["champion"], record["runner_up"])
        self.assertEqual(len(record["teams"]), len(league.teams))
        self.assertEqual(sum(1 for t in record["teams"].values() if t["result"] == "Champions"), 1)
        results = Counter(t["result"] for t in record["teams"].values())
        self.assertEqual(results["Lost in the Finals"], 1)
        self.assertEqual(results["Missed the playoffs"], len(league.teams) - 14)

    def test_awards_go_to_players_who_played_enough(self):
        for name in ("MVP", "Defensive Player of the Year", "Sixth Man of the Year", "Finals MVP"):
            self.assertIn(name, self.record["awards"])
        self.assertNotIn("Rookie of the Year", self.record["awards"])   # nobody is a rookie in the first season
        by_id = {p.player_id: p for p in self.league.all_players}
        for name in ("MVP", "Defensive Player of the Year", "Sixth Man of the Year"):
            player = by_id[self.record["awards"][name]["id"]]
            self.assertGreaterEqual(player.season_stats.games, 0.7 * 60 - 1)
        self.assertEqual(self.record["awards"]["Finals MVP"]["team"], self.record["champion"])

    def test_all_league_teams_have_fifteen_different_players(self):
        teams = self.record["all_league"]
        self.assertEqual([len(t) for t in teams], [5, 5, 5])
        ids = [e["id"] for t in teams for e in t]
        self.assertEqual(len(set(ids)), 15)
        self.assertEqual(self.record["awards"]["MVP"]["id"], teams[0][0]["id"])

    def test_award_winners_get_the_award_on_their_player(self):
        by_id = {p.player_id: p for p in self.league.all_players}
        mvp = by_id[self.record["awards"]["MVP"]["id"]]
        self.assertIn(f"{self.record['season']} MVP", mvp.awards)
        self.assertIn(f"{self.record['season']} All-League 1st Team", mvp.awards)

    def test_the_best_scorer_among_qualifiers_leads_points(self):
        leaders = self.record["leaders"]
        self.assertEqual(set(leaders), {"Points", "Rebounds", "Assists", "Steals", "Blocks"})
        pool = RLawards.eligible(self.league)
        best = max(p.season_stats.per_game("pts") for p, _ in pool)
        self.assertAlmostEqual(leaders["Points"]["value"], best, places=1)

    def test_a_rookie_can_win_rookie_of_the_year(self):
        league = make_league(4)
        play_full_season(league)
        finish_offseason(league)
        play_full_season(league)
        rookies = [p for p in league.all_players if p.rookie_season == league.season]
        self.assertTrue(rookies)
        roy = league.history[1]["awards"].get("Rookie of the Year")
        if roy:
            winner = next(p for p in league.all_players if p.player_id == roy["id"])
            self.assertEqual(winner.rookie_season, league.season)

    def test_the_award_race_is_empty_before_games_and_ranked_after(self):
        league = make_league(4)
        self.assertEqual(RLawards.race(league, "MVP"), [])
        quiet(league.sim_regular_season, "month")
        top = RLawards.race(league, "MVP")
        self.assertEqual(len(top), 5)
        self.assertEqual([s for s, _, _ in top], sorted((s for s, _, _ in top), reverse=True))

    def test_history_survives_a_save_and_old_saves_still_work(self):
        loaded = RLsave.decode(json.loads(json.dumps(RLsave.encode(self.league))))
        self.assertEqual(loaded.history, self.league.history)
        old = make_league(4)
        del old.__dict__["history"]
        self.assertEqual(old.history, ())
        play_full_season(old)
        self.assertEqual(len(old.history), 1)

    def test_award_counts_add_up(self):
        counts = RLawards.award_counts(self.league.history)
        self.assertEqual(sum(sum(c.values()) for c in counts.values()), len(self.record["awards"]) + 15)


class MenuTests(unittest.TestCase):
    def run_view(self, answers):
        league = make_league(2)
        calls = iter(answers)
        with mock.patch("builtins.input", lambda prompt="": next(calls)):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                RLui.view_menu(league)
        return out.getvalue()

    def test_the_view_menu_has_few_choices_and_groups_the_rest(self):
        out = self.run_view(["7"])
        numbered = [line for line in out.splitlines() if line[:1].isdigit()]
        self.assertEqual(len(numbered), 7)   # six groups and Back
        self.assertIn("1. Rosters and Players", out)

    def test_a_submenu_opens_and_goes_back(self):
        out = self.run_view(["1", "1", "6", "7"])    # Rosters and Players > My Team Roster > Back > Back
        self.assertIn("My Team Roster", out)
        self.assertIn("All Players in League", out)

    def test_a_bad_choice_is_rejected_without_leaving(self):
        out = self.run_view(["99", "x", "7"])
        self.assertEqual(out.count("Invalid choice"), 2)

    def test_every_view_screen_can_be_opened(self):
        names = ["display_all_rosters", "display_all_players", "display_free_agents", "display_draft_picks", "display_tiers", "display_schedule",
                 "box_scores_menu", "display_team_stats", "display_stat_leaders", "display_award_race", "display_payroll",
                 "display_expiring", "history_menu", "display_trade_log"]
        with contextlib.ExitStack() as stack:
            mocks = [stack.enter_context(mock.patch.object(RLui, name)) for name in names]
            mocks += [stack.enter_context(mock.patch.object(League, name)) for name in ("get_team_roster", "display_standings")]
            for group, size in ((1, 5), (2, 2), (3, 2), (4, 3), (5, 2), (6, 2)):
                for option in range(1, size + 1):
                    self.run_view([str(group), str(option), str(size + 1), "7"])
        self.assertTrue(all(m.call_count >= 1 for m in mocks), [m for m in mocks if not m.call_count])


class DraftOrderTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(6, user_team=False)
        to_draft(self.league)
        self.playoff_ids = {t.team_id for t in self.league.playoffs.eastern_seeds + self.league.playoffs.western_seeds}

    def test_only_teams_that_missed_the_playoffs_are_in_the_lottery(self):
        n = len(self.league.teams)
        for seed in range(30):
            random.seed(seed)
            draft = Draft(self.league)
            draft.determine_draft_order()
            top = [pick.original_team for pick in draft.slots[:4]]
            self.assertTrue(all(t.team_id not in self.playoff_ids for t in top), seed)
            self.assertEqual(len(draft.slots), 2 * n)
            self.assertEqual(draft.total_picks, 2 * n)

    def test_each_team_picks_once_per_round_and_round_two_goes_worst_to_best(self):
        draft = Draft(self.league)
        draft.determine_draft_order()
        n = len(self.league.teams)
        for start in (0, n):
            self.assertEqual(len({p.original_team.team_id for p in draft.slots[start:start + n]}), n)
        self.assertEqual({p.round for p in draft.slots[:n]}, {1})
        self.assertEqual({p.round for p in draft.slots[n:]}, {2})
        second = [p.original_team.win_pct for p in draft.slots[n:]]
        self.assertEqual(second, sorted(second))
        # after the lottery picks, the rest of the teams that missed the playoffs follow by record, then the playoff teams
        rest = [p.original_team for p in draft.slots[4:n]]
        missed = [t for t in rest if t.team_id not in self.playoff_ids]
        made = [t for t in rest if t.team_id in self.playoff_ids]
        self.assertEqual(rest, missed + made)
        self.assertEqual([t.win_pct for t in made], sorted(t.win_pct for t in made))

    def test_picks_go_to_whoever_owns_them(self):
        team_a, team_b = self.league.teams[0], self.league.teams[1]
        year = self.league.calendar.get_draft_year()
        pick = next(p for p in self.league.draft_picks if p.original_team is team_a and p.year == year and p.round == 1)
        pick.owner = team_b
        draft = Draft(self.league)
        draft.determine_draft_order()
        slot = draft.slots.index(pick)
        self.assertIs(draft.draft_order[slot], team_b)
        self.assertIn("from", pick.label())

    def test_drafts_use_up_the_picks_and_add_a_new_year(self):
        year = self.league.calendar.get_draft_year()
        n = len(self.league.teams)
        self.assertEqual(len(self.league.draft_picks), 3 * 2 * n)
        quiet(self.league.run_draft)
        years = sorted({p.year for p in self.league.draft_picks})
        self.assertEqual(years, [year + 1, year + 2, year + 3])
        self.assertEqual(len(self.league.draft_picks), 3 * 2 * n)


class DraftPickValueTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(6, user_team=False)

    def test_first_round_picks_are_worth_more_than_second_round_and_bad_teams_more_than_good(self):
        year = self.league.calendar.get_draft_year()
        worst = min(self.league.teams, key=lambda t: RLpicks.strength_position(self.league, t))
        best = max(self.league.teams, key=lambda t: RLpicks.strength_position(self.league, t))
        pick = lambda team, rnd, yr=year: next(p for p in self.league.draft_picks if p.original_team is team and p.round == rnd and p.year == yr)
        value = lambda p: RLpicks.pick_value(self.league, p)
        self.assertGreater(value(pick(worst, 1)), value(pick(best, 1)))
        self.assertGreater(value(pick(best, 1)), value(pick(worst, 2)))
        self.assertGreater(value(pick(worst, 2)), value(pick(best, 2)))
        # a pick two drafts away says less about where it will land than the next one
        spread_now = value(pick(worst, 1)) - value(pick(best, 1))
        spread_later = value(pick(worst, 1, year + 2)) - value(pick(best, 1, year + 2))
        self.assertLess(spread_later, spread_now)

    def test_old_saves_without_picks_get_them(self):
        old = make_league(6, user_team=False)
        del old.__dict__["draft_picks"]
        self.assertEqual(old.draft_picks, ())
        old.ensure_draft_picks()
        self.assertEqual(len(old.draft_picks), 3 * 2 * len(old.teams))


class PickTradeTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(6)
        self.user = self.league.user_team
        self.other = next(t for t in self.league.teams if t is not self.user)
        self.year = self.league.calendar.get_draft_year()
        self.mine = lambda rnd, yr=None: next(p for p in self.league.draft_picks if p.original_team is self.user and p.round == rnd and p.year == (yr or self.year))
        self.theirs = lambda rnd: next(p for p in self.league.draft_picks if p.original_team is self.other and p.round == rnd and p.year == self.year)

    def make_trade(self):
        trade = T.Trade(self.league)
        trade.select_team(self.user, self.other)
        return trade

    def test_you_can_only_trade_picks_you_own(self):
        trade = self.make_trade()
        self.assertFalse(trade.add_offered_pick(self.theirs(1))[0])
        self.assertFalse(trade.add_requested_pick(self.mine(1))[0])
        self.assertTrue(trade.add_offered_pick(self.mine(1))[0])
        self.assertFalse(trade.add_offered_pick(self.mine(1))[0])

    def test_a_pick_for_a_player_changes_owners(self):
        player = max((p for p in self.other.roster if T.is_tradeable(p, self.league.calendar.current_date)), key=lambda p: p.overall)
        trade = self.make_trade()
        for rnd in (1, 2):
            trade.add_offered_pick(self.mine(rnd))
        trade.add_offered_pick(self.mine(1, self.year + 1))
        self.assertGreater(trade.value_margin(), -1000)
        with mock.patch.object(T.Trade, "value_margin", return_value=1), mock.patch.object(T, "salary_problem", return_value=None):
            trade.add_requested_player(player)
            while self.user.roster_count() >= MAX_ROSTER:
                self.user.remove_player(self.user.roster[-1].player_id)
            ok, message = trade.evaluate_trade()
            self.assertTrue(ok, message)
            offered = list(trade.picks_offered)
            trade.execute_trade()
        self.assertTrue(all(p.owner is self.other for p in offered))
        self.assertIn(player, self.user.roster)
        self.assertIn("pick", self.league.trade_log[-1][1])
        self.assertEqual(trade.picks_offered, [])

    def test_the_cpu_values_picks_when_it_decides(self):
        league = self.league
        trade = self.make_trade()
        asked = max((p for p in self.other.roster if T.is_tradeable(p, league.calendar.current_date)), key=lambda p: p.overall)
        trade.add_requested_player(asked)
        without = trade.value_margin()
        trade.add_offered_pick(self.mine(1))
        with_one = trade.value_margin()
        trade.add_offered_pick(self.mine(2))
        with_two = trade.value_margin()
        self.assertGreater(with_one, without)
        self.assertGreater(with_two, with_one)

    def test_a_cpu_asks_a_premium_for_its_own_pick(self):
        trade = self.make_trade()
        trade.add_offered_pick(self.mine(1))
        base = trade.value_margin()
        trade_other = self.make_trade()
        trade_other.add_requested_pick(self.theirs(1))
        self.assertLess(trade_other.value_margin(), 0)
        self.assertGreater(base, 0)

    def test_picks_survive_saving_with_their_owners(self):
        pick = self.mine(1)
        pick.owner = self.other
        loaded = RLsave.decode(json.loads(json.dumps(RLsave.encode(self.league))))
        again = next(p for p in loaded.draft_picks if p.year == pick.year and p.round == 1 and p.original_team.team_id == self.user.team_id)
        self.assertEqual(again.owner.team_id, self.other.team_id)
        self.assertIn(again.owner, loaded.teams)
        self.assertIn(again.original_team, loaded.teams)

    def test_players_with_expired_contracts_cannot_be_traded(self):
        player = self.user.roster[0]
        player.contract_years = 0
        self.assertFalse(T.is_tradeable(player, self.league.calendar.current_date))


class DraftPickingTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(8)
        to_draft(self.league)
        self.team = self.league.user_team
        self.draft = Draft(self.league)

    def test_a_team_with_no_room_passes_instead_of_cutting_someone(self):
        team = next(t for t in self.league.teams if t is not self.team)
        while team.roster_count() < MAX_ROSTER:
            team.add_player(make_player(salary=600_000), exempt=True)
        roster, dead = list(team.roster), team.dead_cap
        self.draft.current_pick = 1
        quiet(self.draft.cpu_pick, team)
        self.assertEqual((team.roster, team.dead_cap), (roster, dead))
        self.assertEqual(self.draft.current_pick, 2)
        self.assertEqual(self.draft.picks_made, [])

    def test_expired_contracts_leave_room_for_picks(self):
        team = next(t for t in self.league.teams if t is not self.team)
        while team.roster_count() < MAX_ROSTER:
            team.add_player(make_player(salary=600_000), exempt=True)
        for player in team.roster[:2]:
            player.contract_years = 0
        self.assertEqual(team.roster_count(), MAX_ROSTER - 2)
        quiet(self.draft.cpu_pick, team)
        quiet(self.draft.cpu_pick, team)
        self.assertEqual(len(self.draft.picks_made), 2)
        self.assertEqual(team.roster_count(), MAX_ROSTER)
        quiet(self.draft.cpu_pick, team)
        self.assertEqual(len(self.draft.picks_made), 2)

    def test_rebuilding_teams_take_upside_and_contenders_take_ready_players(self):
        ready = make_player("SF", 70)
        ready.potential = 72
        upside = make_player("SF", 52)
        upside.potential = 92
        team = Team("Test", "East", "Atlantic")
        team.tier = "Rebuilding"
        self.assertGreater(self.draft.draft_value(upside, team, []), self.draft.draft_value(ready, team, []))
        team.tier = "Champion Favorite"
        self.assertGreater(self.draft.draft_value(ready, team, []), self.draft.draft_value(upside, team, []))

    def test_need_is_only_a_tiebreaker(self):
        star = make_player("C", 70)
        star.potential = 90
        filler = make_player("PG", 50)
        filler.potential = 55
        team = Team("Test", "East", "Atlantic")
        team.tier = "Playoff Team"
        self.assertGreater(self.draft.draft_value(star, team, ["PG"]), self.draft.draft_value(filler, team, ["PG"]))
        twin = make_player("PG", 70)
        twin.potential = 90
        self.assertGreater(self.draft.draft_value(twin, team, ["PG"]), self.draft.draft_value(star, team, ["PG"]))

    def test_auto_pick_takes_the_best_available_rookie_for_you(self):
        self.draft.determine_draft_order()
        self.draft.current_pick = 1
        best = self.draft.best_available(self.team)
        while self.team.roster_count() >= MAX_ROSTER:
            self.team.remove_player(self.team.roster[-1].player_id)
        with mock.patch("builtins.input", return_value="4"):
            quiet(self.draft.user_pick)
        self.assertIn(best, self.team.roster)
        self.assertEqual(self.draft.picks_made[-1][2], best)

    def test_quiet_mode_keeps_cpu_picks_for_a_recap(self):
        self.draft.determine_draft_order()
        self.draft.show_all = False
        other = next(t for t in self.league.teams if t is not self.team)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.draft.cpu_pick(other)
        self.assertEqual(out.getvalue(), "")
        self.assertEqual(len(self.draft.pick_log), 1)
        with mock.patch("builtins.input", return_value="3"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.draft.user_pick()
        self.assertIn("Picks since your last turn", out.getvalue())
        self.assertEqual(self.draft.pick_log, [])

    def test_a_full_draft_never_leaves_a_team_over_the_limit_or_adds_dead_cap(self):
        dead = {t.team_id: t.dead_cap for t in self.league.teams}
        with mock.patch("builtins.input", return_value="3"):
            quiet(self.league.run_draft)
        for team in self.league.teams:
            self.assertLessEqual(team.roster_count(), MAX_ROSTER)
            if team is not self.team:
                self.assertEqual(team.dead_cap, dead[team.team_id])

    def test_re_signing_needs_a_roster_spot(self):
        team = self.team
        while team.roster_count() < MAX_ROSTER:
            team.add_player(make_player(salary=600_000), exempt=True)
        expired = team.roster[0]
        expired.contract_years = 0
        self.assertTrue(self.league.resign_player(team, expired, 5_000_000, 2))
        self.assertEqual(team.roster_count(), MAX_ROSTER)
        other = team.roster[1]
        other.contract_years = 0
        team.add_player(make_player(salary=600_000), exempt=True)
        self.assertFalse(self.league.resign_player(team, other, 5_000_000, 2))


class MainMenuTests(unittest.TestCase):
    def test_the_main_action_follows_the_phase(self):
        league = make_league(2)
        labels = {}
        for phase in ("Regular Season", "Trade Deadline", "Playoffs", "Draft", "Free Agency"):
            league.calendar.phase = phase
            labels[phase] = RLui.phase_action(league)[0]
        self.assertEqual(labels["Regular Season"], "Simulate Games")
        self.assertEqual(labels["Trade Deadline"], "Simulate Games")
        self.assertEqual(labels["Playoffs"], "Playoffs")
        self.assertEqual(labels["Draft"], "Draft and Contracts")
        self.assertEqual(labels["Free Agency"], "Free Agency")

    def test_the_header_shows_team_date_and_what_is_next(self):
        league = make_league(2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            RLui.print_header(league)
        text = out.getvalue()
        self.assertIn(league.user_team.team_name.upper(), text)
        self.assertIn("Regular Season", text)
        self.assertIn("Next: Trade deadline", text)

    def test_main_menu_has_five_choices_and_closed_trading_is_labelled(self):
        league = make_league(2)
        league.calendar.phase = "Playoffs"
        answers = iter(["5", "n"])
        out = io.StringIO()
        with mock.patch("builtins.input", lambda prompt="": next(answers)), contextlib.redirect_stdout(out):
            RLui.main_menu(league)
        text = out.getvalue()
        self.assertEqual(len([l for l in text.splitlines() if l[:2] in ("1.", "2.", "3.", "4.", "5.")]), 5)
        self.assertIn("Trades (closed until the draft)", text)

    def test_simulate_menu_numbers_stay_in_order_after_the_deadline(self):
        league = make_league(2)
        league.calendar.phase = "Trade Deadline"
        answers = iter(["5"])
        out = io.StringIO()
        with mock.patch("builtins.input", lambda prompt="": next(answers)), contextlib.redirect_stdout(out):
            RLui.simulate_menu(league)
        lines = [l for l in out.getvalue().splitlines() if l[:1].isdigit()]
        self.assertEqual([l.split(".")[0] for l in lines], ["1", "2", "3", "4", "5"])
        self.assertNotIn("Trade Deadline", "".join(lines))


class TradeDeadlineSimTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(7)
        self.deadline = self.league.calendar.trade_deadline

    def test_sim_to_the_deadline_stops_the_day_before_with_trading_still_open(self):
        quiet(self.league.sim_regular_season, "deadline")
        self.assertEqual(self.league.calendar.phase, "Regular Season")
        self.assertEqual(self.league.calendar.current_date, self.deadline - timedelta(days=1))
        self.assertEqual(self.league.days_to_deadline(), 1)
        self.assertTrue(T.is_trading_open(self.league))

    def test_sim_to_the_deadline_does_nothing_on_the_last_day(self):
        quiet(self.league.sim_regular_season, "deadline")
        date_before = self.league.calendar.current_date
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.league.sim_regular_season("deadline")
        self.assertEqual(self.league.calendar.current_date, date_before)
        self.assertIn("last day", out.getvalue())

    def test_the_next_day_passes_the_deadline(self):
        quiet(self.league.sim_regular_season, "deadline")
        quiet(self.league.sim_regular_season, "game")
        self.assertEqual(self.league.calendar.phase, "Trade Deadline")
        self.assertIsNone(self.league.days_to_deadline())

    def test_which_sims_would_cross_the_deadline(self):
        league = self.league
        self.assertFalse(league.sim_crosses_deadline("week"))
        self.assertFalse(league.sim_crosses_deadline("month"))
        league.calendar.current_date = self.deadline - timedelta(days=5)
        self.assertTrue(league.sim_crosses_deadline("week"))
        self.assertTrue(league.sim_crosses_deadline("month"))
        league.calendar.current_date = self.deadline - timedelta(days=20)
        self.assertFalse(league.sim_crosses_deadline("week"))
        self.assertTrue(league.sim_crosses_deadline("month"))
        for mode in ("deadline", "season"):
            self.assertFalse(league.sim_crosses_deadline(mode))
        league.calendar.phase = "Trade Deadline"
        self.assertFalse(league.sim_crosses_deadline("month"))

    def run_menu(self, answers):
        feed = iter(answers)
        out = io.StringIO()
        with mock.patch("builtins.input", lambda prompt="": next(feed)), contextlib.redirect_stdout(out):
            RLui.simulate_menu(self.league)
        return out.getvalue()

    def test_the_menu_warns_before_a_sim_that_passes_the_deadline(self):
        while self.league.days_to_deadline() > 3:
            self.league.advance_day(False)
        text = self.run_menu(["2", "c", "6"])           # Sim 1 Week, then cancel, then Back
        self.assertIn("pass the trade deadline", text)
        self.assertEqual(self.league.calendar.phase, "Regular Season")
        self.assertEqual(self.league.days_to_deadline(), 3)
        self.run_menu(["2", "y", "5"])                  # accept the stop on the last day before (the deadline option is gone afterwards, so Back is 5)
        self.assertEqual(self.league.days_to_deadline(), 1)
        self.assertEqual(self.league.calendar.phase, "Regular Season")
        self.run_menu(["2", "y", "5"])                  # on the last day: confirm passing it
        self.assertEqual(self.league.calendar.phase, "Trade Deadline")

    def test_the_crossing_check_agrees_with_what_the_sim_does(self):
        for mode in ("game", "week", "month"):
            for start in (30, 12, 6, 3, 2, 1):
                league = make_league(7)
                while league.days_to_deadline() > start:
                    league.advance_day(False)
                expected = league.sim_crosses_deadline(mode)
                quiet(league.sim_regular_season, mode)
                self.assertEqual(league.calendar.phase == "Trade Deadline", expected, (mode, start))


class OfferExpiryTests(unittest.TestCase):
    def test_an_offer_expires_when_a_player_in_it_has_an_expired_contract(self):
        league = make_league(2)
        cpu = league.teams[3]
        offered, wanted = cpu.roster[0], league.user_team.roster[0]
        trade = T.Trade(league)
        trade.select_team(cpu, league.user_team)
        trade.assets_offered, trade.assets_requested = [offered], [wanted]
        league.pending_offers = [T.TradeOffer(trade, league.calendar.current_date)]
        league.expire_offers()
        self.assertEqual(len(league.pending_offers), 1)
        wanted.contract_years = 0    # his contract runs out, from your side
        league.expire_offers()
        self.assertEqual(league.pending_offers, [])

    def test_an_expired_contract_on_the_cpu_side_also_ends_the_offer(self):
        league = make_league(2)
        cpu = league.teams[3]
        offered, wanted = cpu.roster[0], league.user_team.roster[0]
        trade = T.Trade(league)
        trade.select_team(cpu, league.user_team)
        trade.assets_offered, trade.assets_requested = [offered], [wanted]
        league.pending_offers = [T.TradeOffer(trade, league.calendar.current_date)]
        offered.contract_years = 0
        league.expire_offers()
        self.assertEqual(league.pending_offers, [])


class OfferStopTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(League, "stop_on_offers", True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def stub_offer(self, league):
        return mock.Mock(team_a=league.teams[3])

    def test_a_new_offer_stops_a_long_sim_on_the_day_it_arrives(self):
        league = make_league(2)
        league.stop_on_offers = True
        start = league.calendar.current_date
        offer = self.stub_offer(league)
        out = io.StringIO()
        with mock.patch.object(League, "generate_user_offer", side_effect=[None, None, offer, None, None]), contextlib.redirect_stdout(out):
            league.sim_regular_season("month")
        self.assertEqual((league.calendar.current_date - start).days, 3)
        self.assertIn("New trade offer from the", out.getvalue())
        self.assertIn(league.teams[3].team_name, out.getvalue())
        self.assertIn("simulated 3 days", out.getvalue())

    def test_without_offers_the_sim_runs_its_full_length(self):
        league = make_league(2)
        league.stop_on_offers = True
        start = league.calendar.current_date
        with mock.patch.object(League, "generate_user_offer", return_value=None):
            quiet(league.sim_regular_season, "month")
        self.assertEqual((league.calendar.current_date - start).days, 30)

    def test_the_whole_season_sim_also_stops_and_can_be_resumed(self):
        league = make_league(2)
        league.stop_on_offers = True
        offer = self.stub_offer(league)
        with mock.patch.object(League, "generate_user_offer", side_effect=[None] * 10 + [offer] + [None] * 1000):
            quiet(league.sim_regular_season, "season")
            self.assertEqual(league.calendar.phase, "Regular Season")
            quiet(league.sim_regular_season, "season")
        self.assertEqual(league.calendar.phase, "Playoffs")

    def test_a_league_without_a_user_team_never_stops(self):
        league = make_league(2, user_team=False)
        league.stop_on_offers = True
        with mock.patch.object(League, "generate_user_offer", return_value=mock.Mock(team_a=league.teams[0])):
            quiet(league.sim_regular_season, "season")
        self.assertEqual(league.calendar.phase, "Playoffs")


class DifficultyTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(10, user_team=False)
        self.ranked = sorted(self.league.teams, key=lambda t: (t.get_average_overall(), t.team_id))

    def pick(self, answers):
        self.league.user_team = None
        feed = iter(answers)
        with mock.patch("builtins.input", lambda prompt="": next(feed)):
            quiet(RLui.display_teams, self.league)

    def test_easy_lets_you_choose_any_team(self):
        best = self.ranked[-1]
        self.pick(["1", best.team_name])
        self.assertIs(self.league.user_team, best)
        self.assertEqual(self.league.difficulty, "Easy")

    def test_normal_only_offers_the_weakest_half(self):
        half = self.ranked[:len(self.ranked) // 2]
        self.assertEqual(self.league.starting_teams("Normal"), half)
        self.pick(["2", self.ranked[-1].team_name, half[0].team_id])   # the best team is refused, the weakest is accepted
        self.assertIs(self.league.user_team, half[0])
        self.assertEqual(self.league.difficulty, "Normal")

    def test_hard_only_offers_the_three_weakest(self):
        weakest = self.ranked[:3]
        self.assertEqual(self.league.starting_teams("Hard"), weakest)
        self.pick(["3", self.ranked[3].team_name, weakest[2].team_id])   # the 4th weakest is refused
        self.assertIs(self.league.user_team, weakest[2])
        self.assertEqual(self.league.difficulty, "Hard")

    def test_your_own_tier_is_not_shown(self):
        team = self.ranked[0]
        team.tier, team.posture = "Rebuilding", "Seller"
        self.league.user_team = team
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            RLui.print_header(self.league)
            RLui.display_tiers(self.league)
        out = buf.getvalue()
        self.assertNotIn("Rebuilding", out.split("Team Tiers")[0])
        mine = [line for line in out.splitlines() if line.startswith(team.team_name) and "OVR" in line][0]
        self.assertNotIn("Rebuilding", mine)
        self.assertNotIn("Seller", mine)

    def test_bad_difficulty_answers_are_asked_again(self):
        self.pick(["9", "x", "1", self.ranked[0].team_name])
        self.assertIs(self.league.user_team, self.ranked[0])

    def test_difficulty_is_saved_and_old_saves_default_to_easy(self):
        self.league.difficulty = "Hard"
        loaded = RLsave.decode(json.loads(json.dumps(RLsave.encode(self.league))))
        self.assertEqual(loaded.difficulty, "Hard")
        del self.league.__dict__["difficulty"]
        self.assertEqual(self.league.difficulty, "Easy")


class CpuFreeAgentTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(7, user_team=False)
        self.team = self.league.teams[0]
        while not self.team.has_room():
            self.team.remove_player(self.team.roster[-1].player_id)
        self.pos = max(POSITION_POOL, key=lambda pos: sum(1 for p in self.team.roster if p.position == pos))

    def free_agent(self, motivation, overall=50, age=27):
        player = make_player(self.pos, overall, age=age, salary=1_000_000)
        player.motivation = motivation
        return player

    def test_a_player_who_wants_to_win_turns_down_a_rebuilding_team(self):
        self.team.tier = "Rebuilding"
        player = self.free_agent("Winning", overall=85, age=33)
        self.assertIsNone(self.league.cpu_signing_price(self.team, player))
        self.assertEqual(player.salary, 1_000_000)   # looking doesn't change his salary

    def test_a_team_pays_a_raise_to_win_a_player_over(self):
        self.team.tier = "Retooling"
        player = self.free_agent("Money")
        ask = player.salary
        price = self.league.cpu_signing_price(self.team, player)
        self.assertIsNotNone(price)
        self.assertGreater(price, ask)
        self.assertLessEqual(price, ask * 1.2)
        self.assertTrue(RLcontracts.evaluate_offer(player, self.team, price, ask)["accepted"])

    def test_a_raise_over_the_limit_is_not_paid_unless_the_team_has_to(self):
        self.team.tier = "Rebuilding"
        player = self.free_agent("Money")
        self.assertIsNone(self.league.cpu_signing_price(self.team, player))
        self.assertGreater(self.league.cpu_signing_price(self.team, player, RLcontracts.MAX_ASK_RATIO), player.salary * 1.2)

    def test_signing_uses_the_agreed_price(self):
        player = self.free_agent("Balanced", overall=70)
        self.league.free_agents.append(player)
        self.assertTrue(self.league.cpu_sign(self.team, player, 1_200_000))
        self.assertEqual(player.salary, 1_200_000)
        self.assertIn(player, self.team.roster)
        self.assertNotIn(player, self.league.free_agents)
        self.assertEqual(self.team.payroll, sum(p.salary for p in self.team.roster))

    def test_a_signing_that_fails_leaves_the_salary_alone(self):
        player = self.free_agent("Balanced")
        while self.team.has_room():
            self.team.add_player(make_player(self.pos, 60, salary=500_000))
        self.assertFalse(self.league.cpu_sign(self.team, player, 1_200_000))
        self.assertEqual(player.salary, 1_000_000)

    def test_everyone_the_cpu_signs_in_free_agency_was_willing(self):
        league = make_league(9, user_team=False)
        quiet(league.sim_regular_season, "season")
        quiet(league.start_playoffs)
        quiet(league.sim_playoffs, "all")
        with mock.patch("builtins.input", return_value="3"):
            while league.calendar.phase == "Playoffs":
                quiet(league.advance_day)
            quiet(league.run_draft)
            while league.calendar.phase == "Draft":
                quiet(league.advance_day)
        signed = []
        real = League.cpu_sign
        def spy(self, team, player, price):
            verdict = RLcontracts.evaluate_offer(player, team, price, player.salary)
            ok = real(self, team, player, price)
            if ok:
                signed.append((verdict["accepted"], price))
            return ok
        with mock.patch.object(League, "cpu_sign", spy):
            while league.calendar.phase == "Free Agency":
                quiet(league.cpu_free_agency_day)
                quiet(league.advance_day)
        self.assertTrue(signed)
        self.assertTrue(all(accepted for accepted, _ in signed))


class CpuPickTradeTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(8, user_team=False)
        self.seller, self.buyer = self.league.teams[0], self.league.teams[1]
        for p in self.seller.roster:
            p.age, p.overall = 30, 80
        for p in self.buyer.roster:
            p.overall = 60
        self.seller.tier, self.buyer.tier = "Retooling", "Contender"
        self.always_ok = mock.patch.object(T.Trade, "evaluate_trade", return_value=(True, ""))
        self.always_ok.start()
        self.addCleanup(self.always_ok.stop)

    def test_a_seller_asks_a_buyer_for_a_pick_in_return_for_a_veteran(self):
        trade = T.find_vet_for_pick(self.league, self.seller, self.buyer, "vet")
        self.assertIsNotNone(trade)
        self.assertEqual(len(trade.assets_offered), 1)
        self.assertIn(trade.assets_offered[0], self.seller.roster)
        self.assertEqual(trade.assets_requested, [])
        self.assertEqual(len(trade.picks_requested), 1)
        self.assertIs(trade.picks_requested[0].owner, self.buyer)
        self.assertEqual(trade.picks_offered, [])

    def test_a_buyer_offers_a_pick_for_a_veteran(self):
        trade = T.find_vet_for_pick(self.league, self.buyer, self.seller, "young")
        self.assertIsNotNone(trade)
        self.assertEqual(trade.assets_offered, [])
        self.assertIn(trade.assets_requested[0], self.seller.roster)
        self.assertIs(trade.picks_offered[0].owner, self.buyer)

    def test_a_rebuilding_team_keeps_its_first_round_picks(self):
        self.buyer.tier = "Rebuilding"
        picks = T.tradeable_picks(self.league, self.buyer)
        self.assertTrue(picks)
        self.assertTrue(all(p.round == 2 for p in picks))
        self.assertTrue(any(p.round == 1 for p in T.tradeable_picks(self.league, self.seller)))

    def test_a_team_will_not_trade_down_to_a_tiny_roster(self):
        while self.seller.roster_count() > T.MIN_ROSTER_AFTER_TRADE:
            self.seller.remove_player(self.seller.roster[-1].player_id)
        self.assertIsNone(T.find_vet_for_pick(self.league, self.seller, self.buyer, "vet"))

    def test_a_cpu_team_that_gives_up_players_signs_free_agents_back_to_twelve(self):
        trade = T.find_vet_for_pick(self.league, self.seller, self.buyer, "vet")
        trade.execute_trade()
        self.assertGreaterEqual(self.seller.roster_count(), 12)
        self.assertEqual(trade.picks_requested, [])

    def test_the_log_and_pick_owners_after_a_pick_deal(self):
        trade = T.find_vet_for_pick(self.league, self.seller, self.buyer, "vet")
        pick = trade.picks_requested[0]
        trade.execute_trade()
        self.assertIs(pick.owner, self.seller)
        self.assertIn("pick", self.league.trade_log[-1][1])


class PickOfferTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(5)
        self.user = self.league.user_team
        self.cpu = self.league.teams[1]
        self.mine = next(p for p in self.league.draft_picks if p.owner is self.user and p.round == 1)
        self.theirs = next(p for p in self.league.draft_picks if p.owner is self.cpu and p.round == 2)
        self.vet = max(self.cpu.roster, key=lambda p: p.age)
        trade = T.Trade(self.league)
        trade.select_team(self.cpu, self.user)
        trade.assets_offered = [self.vet]
        trade.picks_offered = [self.theirs]
        trade.picks_requested = [self.mine]
        self.offer = T.TradeOffer(trade, self.league.calendar.current_date)

    def test_an_offer_can_hold_picks_and_turns_back_into_a_trade(self):
        self.assertTrue(self.offer.is_valid(self.league))
        trade = self.offer.to_trade(self.league)
        self.assertEqual(trade.picks_offered, [self.theirs])
        self.assertEqual(trade.picks_requested, [self.mine])

    def test_an_offer_expires_when_a_pick_in_it_changes_hands(self):
        self.mine.owner = self.cpu
        self.assertFalse(self.offer.is_valid(self.league))

    def test_an_offer_expires_when_its_pick_is_used_in_the_draft(self):
        self.league.draft_picks.remove(self.theirs)
        self.assertFalse(self.offer.is_valid(self.league))

    def test_offers_saved_before_picks_existed_still_work(self):
        del self.offer.__dict__["picks_offered"], self.offer.__dict__["picks_requested"]
        self.assertEqual(list(self.offer.picks_offered), [])
        self.assertTrue(self.offer.is_valid(self.league))

    def test_picks_in_an_offer_survive_saving(self):
        self.league.pending_offers.append(self.offer)
        loaded = RLsave.decode(json.loads(json.dumps(RLsave.encode(self.league))))
        offer = loaded.pending_offers[0]
        self.assertEqual(len(offer.picks_offered), 1)
        self.assertIn(offer.picks_offered[0], loaded.draft_picks)
        self.assertIn(offer.picks_requested[0], loaded.draft_picks)
        self.assertTrue(offer.is_valid(loaded))

    def test_the_offers_screen_shows_the_picks(self):
        self.league.pending_offers.append(self.offer)
        out = io.StringIO()
        with mock.patch("builtins.input", return_value="x"), contextlib.redirect_stdout(out):
            RLui.view_offers(self.league)
        text = out.getvalue()
        self.assertIn(f"{self.theirs.label()} pick", text)
        self.assertIn(f"{self.mine.label()} pick", text)

    def test_cpu_offers_do_not_reuse_a_pick_that_is_already_in_an_offer(self):
        self.league.pending_offers.append(self.offer)
        found = []
        real = T.find_cpu_trade
        def spy(*args, **kwargs):
            trade = real(*args, **kwargs)
            if trade is not None:
                found.append(trade)
            return trade
        with mock.patch("RLleague.find_cpu_trade", spy), mock.patch("RLleague.random.random", return_value=0.0):
            for _ in range(15):
                offer = self.league.generate_user_offer()
                if offer is not None:
                    self.assertNotIn(self.mine, offer.picks_requested)
                    self.assertNotIn(self.theirs, offer.picks_offered)
                    self.league.pending_offers = [self.offer]


class SkipFreeAgencyTests(unittest.TestCase):
    def reach_free_agency(self, league):
        quiet(league.sim_regular_season, "season")
        quiet(league.start_playoffs)
        quiet(league.sim_playoffs, "all")
        while league.calendar.phase == "Playoffs":
            quiet(league.advance_day, False)
        with mock.patch("builtins.input", return_value="3"):
            quiet(league.run_draft)
        league.auto_resolve_user_contracts()
        while league.calendar.phase == "Draft":
            quiet(league.advance_day, False)

    def skip(self, league):
        answers = iter(["skip", "y"])
        out = io.StringIO()
        with mock.patch("builtins.input", lambda prompt="": next(answers)), mock.patch.object(RLui, "autosave"), contextlib.redirect_stdout(out):
            RLui.skip_free_agency(league)
        return out.getvalue()

    def test_skipping_free_agency_stops_when_an_offer_arrives_and_can_be_resumed(self):
        league = make_league(3)
        self.reach_free_agency(league)
        self.assertEqual(league.calendar.phase, "Free Agency")
        league.stop_on_offers = True
        start = league.calendar.current_date
        offer = mock.Mock(team_a=league.teams[3])
        with mock.patch.object(League, "generate_user_offer", side_effect=[None, None, offer] + [None] * 500):
            text = self.skip(league)
            self.assertEqual(league.calendar.phase, "Free Agency")
            self.assertEqual((league.calendar.current_date - start).days, 3)
            self.assertIn("New trade offer from the", text)
            self.assertIn("Skip stopped", text)
            text = self.skip(league)
        self.assertNotEqual(league.calendar.phase, "Free Agency")
        self.assertIn("Free Agency skipped!", text)

    def test_skipping_runs_straight_through_when_offers_are_off(self):
        league = make_league(3)
        self.reach_free_agency(league)
        league.stop_on_offers = False
        with mock.patch.object(League, "generate_user_offer", return_value=mock.Mock(team_a=league.teams[3])):
            text = self.skip(league)
        self.assertNotEqual(league.calendar.phase, "Free Agency")
        self.assertIn("Free Agency skipped!", text)


class StarTradeValueTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(4, user_team=False)

    def test_rotation_players_get_no_star_premium(self):
        for overall in (60, 70, 75, T.STAR_START):
            self.assertEqual(T.star_premium(make_player("SF", overall, age=28)), 0)

    def test_the_premium_keeps_growing_with_rating(self):
        values = [T.star_premium(make_player("SF", ovr, age=28)) for ovr in range(78, 100, 2)]
        self.assertEqual(values, sorted(values))
        self.assertGreater(values[-1], values[0] + 50)

    def test_a_young_player_counts_by_where_he_is_headed(self):
        prospect = make_player("SF", 70, age=20)
        prospect.potential = 94
        plain = make_player("SF", 70, age=20)
        plain.potential = 70
        self.assertGreater(T.star_premium(prospect), T.star_premium(plain))

    def test_a_superstar_is_worth_more_than_a_prospect_and_two_firsts(self):
        star = make_player("PF", 97, age=28)
        prospect = make_player("SG", 64, age=20)
        prospect.potential = 85
        picks = [p for p in self.league.draft_picks if p.round == 1][:2]
        offer = T.calculate_trade_value(prospect) + sum(RLpicks.pick_value(self.league, p) for p in picks)
        self.assertGreater(T.calculate_trade_value(star), offer)

    def test_a_cpu_team_turns_down_a_prospect_for_its_star(self):
        seller, user_side = self.league.teams[0], self.league.teams[1]
        star = max(seller.roster, key=lambda p: p.overall)
        star.overall, star.age = 97, 28
        prospect = make_player("SG", 64, age=20)
        prospect.potential = 85
        user_side.roster.append(prospect)
        trade = T.Trade(self.league)
        trade.select_team(user_side, seller)
        trade.assets_offered = [prospect]
        trade.assets_requested = [star]
        self.assertLess(trade.value_margin(), 0)


class RosterLimitTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(3)
        self.user = self.league.user_team

    def shrink(self, count):
        while self.user.roster_count() > count:
            self.user.remove_player(self.user.roster[-1].player_id)

    def to_last_free_agency_day(self):
        league = self.league
        quiet(league.sim_regular_season, "season")
        quiet(league.start_playoffs)
        quiet(league.sim_playoffs, "all")
        while league.calendar.phase == "Playoffs":
            quiet(league.advance_day, False)
        with mock.patch("builtins.input", return_value="3"):
            quiet(league.run_draft)
        league.auto_resolve_user_contracts()
        while league.calendar.phase == "Draft":
            quiet(league.advance_day, False)
        league.calendar.current_date = league.calendar.season_end - timedelta(days=1)

    def test_the_limits_are_ten_and_fifteen(self):
        self.assertEqual((MIN_ROSTER, MAX_ROSTER), (10, 15))

    def test_a_trade_cannot_take_a_team_below_the_minimum(self):
        self.shrink(10)
        other = self.league.teams[1]
        trade = T.Trade(self.league)
        trade.select_team(self.user, other)
        trade.assets_offered = list(self.user.roster[:2])
        trade.assets_requested = [other.roster[0]]
        with mock.patch.object(T.Trade, "value_margin", return_value=100):
            ok, message = trade.evaluate_trade()
        self.assertFalse(ok)
        self.assertIn("10 player minimum", message)

    def test_a_trade_that_keeps_you_at_ten_is_fine(self):
        self.shrink(10)
        other = self.league.teams[1]
        trade = T.Trade(self.league)
        trade.select_team(self.user, other)
        trade.assets_offered = [self.user.roster[0]]
        trade.assets_requested = [other.roster[0]]
        with mock.patch.object(T.Trade, "value_margin", return_value=100), mock.patch.object(T, "salary_problem", return_value=None):
            ok, message = trade.evaluate_trade()
        self.assertTrue(ok, message)

    def test_a_team_already_under_the_minimum_can_still_swap_players(self):
        self.shrink(8)
        other = self.league.teams[1]
        trade = T.Trade(self.league)
        trade.select_team(self.user, other)
        trade.assets_offered = [self.user.roster[0]]
        trade.assets_requested = [other.roster[0]]
        with mock.patch.object(T.Trade, "value_margin", return_value=100), mock.patch.object(T, "salary_problem", return_value=None):
            ok, message = trade.evaluate_trade()
        self.assertTrue(ok, message)

    def test_the_season_cannot_start_with_fewer_than_ten_players(self):
        self.to_last_free_agency_day()
        self.shrink(9)
        with self.assertRaises(RosterTooSmall):
            quiet(self.league.advance_day, False)
        self.assertEqual(self.league.calendar.phase, "Free Agency")

    def test_earlier_free_agency_days_are_not_blocked(self):
        self.to_last_free_agency_day()
        self.league.calendar.current_date -= timedelta(days=10)
        self.shrink(9)
        quiet(self.league.advance_day, False)
        self.assertEqual(self.league.calendar.phase, "Free Agency")

    def test_signing_up_to_ten_lets_the_season_start(self):
        self.to_last_free_agency_day()
        self.shrink(9)
        self.league.auto_fill_user_roster()
        self.assertEqual(self.user.roster_count(), 10)
        quiet(self.league.advance_day, False)
        self.assertEqual(self.league.calendar.phase, "Regular Season")

    def test_the_free_agency_menu_explains_instead_of_crashing(self):
        self.to_last_free_agency_day()
        self.shrink(9)
        answers = iter(["3", "5"])
        out = io.StringIO()
        with mock.patch("builtins.input", lambda prompt="": next(answers)), contextlib.redirect_stdout(out):
            RLui.free_agency_day(self.league)
        self.assertIn("at least 10 players", out.getvalue())
        self.assertIn("Roster 9/15", out.getvalue())
        self.assertEqual(self.league.calendar.phase, "Free Agency")

    def test_skipping_free_agency_stops_at_the_roster_minimum(self):
        self.to_last_free_agency_day()
        self.league.calendar.current_date -= timedelta(days=5)
        self.shrink(9)
        answers = iter(["skip", "y"])
        out = io.StringIO()
        with mock.patch("builtins.input", lambda prompt="": next(answers)), mock.patch.object(RLui, "autosave"), contextlib.redirect_stdout(out):
            RLui.skip_free_agency(self.league)
        self.assertIn("at least 10 players", out.getvalue())
        self.assertEqual(self.league.calendar.phase, "Free Agency")
        self.assertNotIn("Free Agency skipped!", out.getvalue())

    def test_the_main_menu_warns_when_the_roster_is_short(self):
        self.to_last_free_agency_day()
        self.shrink(8)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            RLui.print_header(self.league)
        self.assertIn("ROSTER: 8 players", out.getvalue())
        self.user.add_player(make_player("SF", 60, salary=500_000))
        self.user.add_player(make_player("SF", 60, salary=500_000))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            RLui.print_header(self.league)
        self.assertNotIn("ROSTER:", out.getvalue())


class FreeAgentRetirementTests(unittest.TestCase):
    def setUp(self):
        self.league = make_league(12, user_team=False)

    def fa(self, age, overall, unsigned=0, potential=None):
        player = make_player("SF", overall, age=age, salary=1_000_000)
        player.seasons_unsigned = unsigned
        if potential is not None:
            player.potential = potential
        return player

    def test_who_retires(self):
        retires = self.league.should_retire_unsigned
        self.assertTrue(retires(self.fa(28, 45)))                      # old rule: 27+ and under 50
        self.assertTrue(retires(self.fa(34, 62)))                      # a veteran nobody wants
        self.assertFalse(retires(self.fa(34, 68)))                     # still good enough to keep
        self.assertFalse(retires(self.fa(29, 60, unsigned=2)))         # hasn't waited long enough
        self.assertTrue(retires(self.fa(29, 60, unsigned=3)))          # waited three seasons
        self.assertFalse(retires(self.fa(29, 66, unsigned=5)))         # rated 65+ never retires for waiting
        self.assertFalse(retires(self.fa(22, 58, unsigned=4, potential=80)))   # young with real potential stays
        self.assertTrue(retires(self.fa(22, 52, unsigned=4, potential=60)))    # young without it doesn't

    def test_retiring_removes_the_player_from_the_game(self):
        player = self.fa(35, 55)
        self.league.free_agents.append(player)
        self.league.all_players.append(player)
        self.league.retire_unwanted_free_agents()
        self.assertNotIn(player, self.league.free_agents)
        self.assertNotIn(player, self.league.all_players)

    def test_old_saves_start_the_count_at_zero(self):
        player = self.fa(30, 60)
        del player.__dict__["seasons_unsigned"]
        self.assertEqual(player.seasons_unsigned, 0)

    def test_the_count_goes_up_each_rollover_and_resets_when_signed(self):
        league = self.league
        waiting = self.fa(25, 66)      # good enough that he never retires
        waiting.potential = 66
        league.free_agents.append(waiting)
        league.all_players.append(waiting)
        for _ in range(2):
            quiet(league.sim_regular_season, "season")
            quiet(league.start_playoffs)
            quiet(league.sim_playoffs, "all")
            with mock.patch("builtins.input", return_value="3"):
                finish_offseason(league)
            if waiting not in league.free_agents:
                break
        if waiting in league.free_agents:
            self.assertEqual(waiting.seasons_unsigned, 2)
        else:
            self.assertIn(waiting, [p for t in league.teams for p in t.roster])
            self.assertEqual(waiting.seasons_unsigned, 0)

    def test_the_pool_stops_growing(self):
        league = self.league
        sizes = []
        for _ in range(6):
            quiet(league.sim_regular_season, "season")
            quiet(league.start_playoffs)
            quiet(league.sim_playoffs, "all")
            with mock.patch("builtins.input", return_value="3"):
                finish_offseason(league)
            sizes.append(len(league.free_agents))
        self.assertLess(sizes[-1], sizes[2] + 60, sizes)
        self.assertGreater(sum(1 for p in league.free_agents if p.overall >= 60), 10)   # cheap depth is still there for roster minimums


if __name__ == "__main__":
    unittest.main()
