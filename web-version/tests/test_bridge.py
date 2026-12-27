"""Tests for the bridge between the engine and the web page (engine/RLweb.py).

Run from the web-version folder with:   python -m unittest discover -s tests
"""
import json
import os
import random
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "engine"))
sys.path.insert(0, os.path.join(HERE, "..", "..", "terminal-version"))

import RLweb  # noqa: E402


def call(name, *args):
    result = json.loads(RLweb.call(name, json.dumps(list(args))))
    return result


def start(seed=3, difficulty="Easy", pick=0):
    random.seed(seed)
    league = call("new_league")["data"]
    team_id = league["pools"][difficulty][pick]
    result = call("choose_team", team_id, difficulty)
    assert result["ok"], result
    return result["data"]


class StartingTests(unittest.TestCase):
    def test_a_new_league_lists_the_teams_each_difficulty_allows(self):
        random.seed(1)
        data = call("new_league")["data"]
        self.assertEqual(len(data["teams"]), 24)
        self.assertEqual([len(data["pools"][d]) for d in ("Easy", "Normal", "Hard")], [24, 12, 3])
        self.assertEqual(set(data["difficulties"]), {"Easy", "Normal", "Hard"})

    def test_normal_and_hard_only_allow_the_weaker_teams(self):
        random.seed(2)
        data = call("new_league")["data"]
        by_id = {t["id"]: t for t in data["teams"]}
        strongest = max(data["teams"], key=lambda t: t["ovr"])["id"]
        for level in ("Normal", "Hard"):
            self.assertNotIn(strongest, data["pools"][level])
            refused = call("choose_team", strongest, level)
            self.assertFalse(refused["ok"])
            self.assertIn("isn't available", refused["error"])
        weakest = data["pools"]["Hard"][0]
        self.assertTrue(call("choose_team", weakest, "Hard")["ok"])
        self.assertEqual(call("state")["data"]["difficulty"], "Hard")
        self.assertEqual(call("state")["data"]["team"]["id"], by_id[weakest]["id"])

    def test_choosing_before_generating_a_league_is_an_error(self):
        RLweb.candidate = None
        self.assertFalse(call("choose_team", "T001", "Easy")["ok"])

    def test_unknown_difficulty_and_actions_are_errors(self):
        random.seed(1)
        call("new_league")
        self.assertFalse(call("choose_team", "T001", "Impossible")["ok"])
        self.assertFalse(call("no_such_action")["ok"])


class ViewTests(unittest.TestCase):
    def setUp(self):
        self.state = start()

    def test_state_describes_the_game(self):
        s = self.state
        self.assertEqual(s["phase"], "Regular Season")
        self.assertEqual((s["team"]["wins"], s["team"]["losses"]), (0, 0))
        self.assertTrue(s["can_sim"] and s["can_sim_to_deadline"])
        self.assertEqual(s["games_left"], 60)
        self.assertEqual(s["roster_count"], 12)
        self.assertEqual((s["min_roster"], s["max_roster"]), (10, 15))
        self.assertIn("Trade deadline", s["next"])
        self.assertEqual(s["action"], "Simulate Games")

    def test_roster_lists_players_with_their_contracts(self):
        data = call("roster")["data"]
        self.assertEqual(len(data["players"]), 12)
        self.assertTrue(data["team"]["is_user"])
        player = data["players"][0]
        for key in ("id", "name", "position", "age", "ovr", "archetype", "potential", "salary", "years", "minutes", "ppg"):
            self.assertIn(key, player)

    def test_another_teams_roster_can_be_viewed(self):
        other = next(t for t in call("teams")["data"] if not t["user"])
        data = call("roster", other["id"])["data"]
        self.assertFalse(data["team"]["is_user"])
        self.assertEqual(data["team"]["name"], other["name"])
        self.assertFalse(call("roster", "T999")["ok"])

    def test_standings_have_two_conferences_and_six_divisions(self):
        data = call("standings")["data"]
        self.assertEqual([c["conference"] for c in data["conferences"]], ["Eastern", "Western"])
        self.assertEqual(sum(len(c["divisions"]) for c in data["conferences"]), 6)
        self.assertEqual(sum(len(d["teams"]) for c in data["conferences"] for d in c["divisions"]), 24)
        self.assertEqual(sum(1 for c in data["conferences"] for d in c["divisions"] for t in d["teams"] if t["user"]), 1)

    def test_the_schedule_starts_with_nothing_played(self):
        data = call("schedule")["data"]
        self.assertEqual(data["played"], [])
        self.assertEqual(len(data["upcoming"]), 15)
        self.assertEqual(data["left"], 60)


class PlayingTests(unittest.TestCase):
    def setUp(self):
        self.state = start(seed=4)

    def test_sim_to_the_next_game_plays_it(self):
        result = call("sim", "game")
        self.assertTrue(result["ok"], result)
        s = result["data"]
        self.assertEqual(s["team"]["wins"] + s["team"]["losses"], 1)
        self.assertTrue(any("simulated" in line for line in result["log"]))

    def test_a_played_game_has_a_box_score_that_adds_up(self):
        call("sim", "week")
        played = call("schedule")["data"]["played"]
        self.assertTrue(played)
        box = call("box_score", played[0]["index"])["data"]
        for side in ("away", "home"):
            self.assertEqual(box[side]["total"]["pts"], box[side]["score"])
        self.assertFalse(call("box_score", 59)["ok"])    # not played yet
        self.assertFalse(call("box_score", 999)["ok"])

    def test_sim_lengths(self):
        s = call("sim", "month")["data"]
        self.assertGreater(s["team"]["wins"] + s["team"]["losses"], 5)
        s = call("sim", "deadline")["data"]
        self.assertEqual(s["phase"], "Trade Deadline")
        self.assertFalse(call("sim", "deadline")["ok"])
        self.assertFalse(call("sim", "forever")["ok"])

    def test_simming_the_season_and_the_quick_offseason_roll_into_the_next_season(self):
        s = call("sim", "season")["data"]
        self.assertEqual(s["phase"], "Playoffs")
        self.assertEqual(s["games_left"], 0)
        self.assertEqual(s["team"]["wins"] + s["team"]["losses"], 60)
        self.assertFalse(call("sim", "week")["ok"])
        season = s["season"]
        s = call("quick_offseason")
        self.assertTrue(s["ok"], s)
        s = s["data"]
        self.assertEqual(s["phase"], "Regular Season")
        self.assertEqual(s["season"], season + 1)
        self.assertEqual((s["team"]["wins"], s["team"]["losses"]), (0, 0))
        self.assertEqual(len(s["champions"]), 1)
        self.assertGreaterEqual(s["roster_count"], 10)
        self.assertLessEqual(s["roster_count"], 15)

    def test_the_quick_offseason_is_refused_during_the_regular_season(self):
        self.assertFalse(call("quick_offseason")["ok"])

    def test_offers_do_not_stop_the_simulation_yet(self):
        self.assertFalse(RLweb.league.stop_on_offers)


class SaveTests(unittest.TestCase):
    def test_a_save_round_trips_through_the_bridge(self):
        start(seed=6)
        call("sim", "month")
        before = call("state")["data"]
        saved = call("export_save")["data"]
        self.assertEqual(saved["summary"]["team"], before["team"]["name"])
        call("sim", "month")
        after = call("import_save", saved["data"])
        self.assertTrue(after["ok"], after)
        self.assertEqual(after["data"]["iso_date"], before["iso_date"])
        self.assertEqual(after["data"]["team"], before["team"])

    def test_the_summary_can_be_read_without_loading(self):
        start(seed=6)
        saved = call("export_save")["data"]
        self.assertEqual(call("save_summary", saved["data"])["data"], saved["summary"])

    def test_junk_is_refused(self):
        start(seed=6)
        self.assertFalse(call("import_save", "bm90IGEgc2F2ZQ==")["ok"])
        self.assertFalse(call("save_summary", "bm90IGEgc2F2ZQ==")["ok"])
        self.assertTrue(call("state")["ok"])   # the game in progress is untouched


if __name__ == "__main__":
    unittest.main()
