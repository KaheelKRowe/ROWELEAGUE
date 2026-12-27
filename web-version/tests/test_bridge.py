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


def season_to_playoffs(seed):
    state = start(seed=seed)
    call("sim", "season")
    return state


def to_draft(seed):
    season_to_playoffs(seed)
    assert call("sim_playoffs", "all")["ok"]
    assert call("finish_playoffs")["ok"]
    assert call("state")["data"]["phase"] == "Draft"


class PlayoffTests(unittest.TestCase):
    def setUp(self):
        season_to_playoffs(8)

    def test_the_bracket_starts_with_seven_seeds_a_side_and_three_series_each(self):
        data = call("playoffs")["data"]
        self.assertEqual([len(data["seeds"][c]) for c in ("Eastern", "Western")], [7, 7])
        self.assertEqual(len(data["rounds"]), 1)
        self.assertEqual(len(data["rounds"][0]["series"]), 6)
        self.assertFalse(data["complete"])

    def test_a_day_of_games_moves_every_series(self):
        call("sim_playoffs", "game")
        series = call("playoffs")["data"]["rounds"][0]["series"]
        self.assertTrue(all(s["wins1"] + s["wins2"] == 1 for s in series))

    def test_simming_the_round_builds_the_next_one(self):
        call("sim_playoffs", "round")
        data = call("playoffs")["data"]
        self.assertEqual(len(data["rounds"]), 2)
        self.assertEqual(len(data["rounds"][1]["series"]), 4)

    def test_the_whole_playoffs_end_with_a_champion_and_then_the_draft_opens(self):
        self.assertFalse(call("finish_playoffs")["ok"])      # not finished yet
        call("sim_playoffs", "all")
        data = call("playoffs")["data"]
        self.assertTrue(data["complete"])
        self.assertIsNotNone(data["champion"])
        self.assertFalse(call("sim_playoffs", "game")["ok"])
        self.assertEqual(call("finish_playoffs")["data"]["phase"], "Draft")

    def test_the_playoffs_are_not_available_in_the_regular_season(self):
        start(seed=9)
        self.assertFalse(call("playoffs")["ok"])
        self.assertFalse(call("sim_playoffs", "all")["ok"])


class DraftTests(unittest.TestCase):
    def setUp(self):
        to_draft(10)

    def test_the_draft_runs_up_to_the_users_pick(self):
        s = call("draft_status")["data"]
        self.assertFalse(s["started"])
        d = call("draft_start")["data"]
        self.assertTrue(d["started"])
        self.assertEqual(d["total_picks"], 48)
        self.assertTrue(d["your_turn"] or d["done"])
        self.assertEqual(len(d["picks"]), d["current_pick"] - 1 if not d["done"] else len(d["picks"]))
        self.assertFalse(call("draft_start")["ok"])        # can't start twice

    def test_picking_a_prospect_signs_him_and_moves_on(self):
        d = call("draft_start")["data"]
        self.assertTrue(d["your_turn"])
        before = RLweb.league.user_team.roster_count()
        target = d["prospects"][0]["id"]
        result = call("draft_pick", target, True)
        self.assertTrue(result["ok"], result)
        self.assertEqual(RLweb.league.user_team.roster_count(), before + 1)
        self.assertTrue(any(p["player"]["id"] == target and p["user"] and p["kept"] for p in result["data"]["picks"]))

    def test_not_signing_sends_him_to_free_agency(self):
        d = call("draft_start")["data"]
        target = d["prospects"][0]["id"]
        before = RLweb.league.user_team.roster_count()
        call("draft_pick", target, False)
        self.assertEqual(RLweb.league.user_team.roster_count(), before)
        self.assertIn(target, [p.player_id for p in RLweb.league.free_agents])

    def test_you_cannot_pick_out_of_turn_or_take_a_player_twice(self):
        d = call("draft_start")["data"]
        self.assertFalse(call("draft_pick", "nobody", True)["ok"])
        target = d["prospects"][0]["id"]
        call("draft_pick", target, True)
        d = call("draft_status")["data"]
        if d["your_turn"]:
            self.assertFalse(call("draft_pick", target, True)["ok"])
        else:
            self.assertFalse(call("draft_pick", d["prospects"][0]["id"], True)["ok"])

    def test_a_full_roster_blocks_signing_until_someone_is_released(self):
        team = RLweb.league.user_team
        while team.roster_count() < 15:
            player = RLweb.league.free_agents[0]
            RLweb.league.free_agents.remove(player)
            player.salary, player.contract_years = 500_000, 2
            team.roster.append(player)
        d = call("draft_start")["data"]
        self.assertTrue(d["your_turn"])
        refused = call("draft_pick", d["prospects"][0]["id"], True)
        self.assertFalse(refused["ok"])
        self.assertIn("roster is full", refused["error"])
        release = d["signable"][-1]["id"]
        self.assertTrue(call("release_player", release)["ok"])
        self.assertTrue(call("draft_pick", d["prospects"][0]["id"], True)["ok"])

    def test_auto_pick_and_pass_work_and_the_draft_finishes(self):
        d = call("draft_start")["data"]
        guard = 0
        while not d["done"] and guard < 10:
            d = call("draft_auto")["data"] if guard % 2 == 0 else call("draft_pass")["data"]
            guard += 1
        self.assertTrue(d["done"])
        self.assertEqual(d["prospects"], [])
        self.assertTrue(call("state")["data"]["draft_done"])
        self.assertFalse(call("draft_auto")["ok"])

    def test_a_save_in_the_middle_of_the_draft_is_refused(self):
        call("draft_start")
        self.assertFalse(call("export_save")["ok"])


class ContractAndFreeAgencyTests(unittest.TestCase):
    def finish_draft(self):
        d = call("draft_start")["data"]
        while not d["done"]:
            d = call("draft_pass")["data"]

    def setUp(self):
        to_draft(11)
        self.finish_draft()

    def test_expired_players_show_what_they_ask_for(self):
        data = call("contracts")["data"]
        self.assertTrue(data["expired"])
        row = data["expired"][0]
        for key in ("id", "name", "ask_salary", "ask_years", "motivation", "ovr"):
            self.assertIn(key, row)
        self.assertEqual(call("state")["data"]["expired"], len(data["expired"]))

    def test_free_agency_is_blocked_until_every_contract_is_decided(self):
        refused = call("open_free_agency")
        self.assertFalse(refused["ok"])
        self.assertIn("contracts", refused["error"].lower())

    def test_offering_his_asking_price_or_letting_him_go_settles_a_contract(self):
        for row in call("contracts")["data"]["expired"]:
            offer = call("contract_offer", row["id"], row["ask_salary"], row["ask_years"])
            self.assertTrue(offer["ok"], offer)
            if not offer["data"]["signed"]:
                self.assertIn("reason", offer["data"])
                call("contract_release", row["id"])
        self.assertEqual(call("contracts")["data"]["expired"], [])

    def test_bad_offers_are_rejected(self):
        row = call("contracts")["data"]["expired"][0]
        self.assertFalse(call("contract_offer", row["id"], 100, 2)["ok"])
        self.assertFalse(call("contract_offer", row["id"], 5_000_000, 9)["ok"])
        self.assertFalse(call("contract_offer", "nobody", 5_000_000, 2)["ok"])
        low = call("contract_offer", row["id"], 600_000, 1)
        self.assertTrue(low["ok"])
        self.assertFalse(low["data"]["signed"])       # far below his ask

    def test_what_it_takes_returns_a_salary_or_none(self):
        row = call("contracts")["data"]["expired"][0]
        self.assertIn("salary", call("contract_ask", row["id"])["data"])

    def test_a_full_offseason_runs_screen_by_screen_into_the_next_season(self):
        for row in call("contracts")["data"]["expired"]:
            if not call("contract_offer", row["id"], row["ask_salary"], row["ask_years"])["data"]["signed"]:
                call("contract_release", row["id"])
        s = call("open_free_agency")
        self.assertTrue(s["ok"], s)
        self.assertEqual(s["data"]["phase"], "Free Agency")
        pool = call("free_agents")["data"]
        self.assertGreater(len(pool["players"]), 50)
        # sign someone, with the extra-money path if he refuses
        signed = None
        for p in pool["players"]:
            if not p["fits"]:
                continue
            result = call("sign_free_agent", p["id"])["data"]
            if not result["signed"] and result.get("would_sign_for") and result.get("affordable"):
                result = call("sign_free_agent", p["id"], result["would_sign_for"])["data"]
            if result["signed"]:
                signed = p
                break
        self.assertIsNotNone(signed)
        self.assertNotIn(signed["id"], [p["id"] for p in call("free_agents")["data"]["players"]])
        self.assertIn(signed["id"], [p["id"] for p in call("roster")["data"]["players"]])
        # a day passes, then fill the roster and skip to the end
        day = call("fa_advance", 1)["data"]
        self.assertEqual(day["phase"], "Free Agency")
        while RLweb.league.user_team.roster_count() < 10:
            p = next(p for p in call("free_agents")["data"]["players"] if p["fits"])
            call("sign_free_agent", p["id"])
            if p["id"] in [x["id"] for x in call("free_agents")["data"]["players"]]:
                RLweb.league.auto_fill_user_roster()
        season = call("state")["data"]["season"]
        end = call("fa_advance", 0)["data"]
        self.assertEqual(end["phase"], "Regular Season")
        self.assertEqual(end["season"], season + 1)
        self.assertIsNone(end["notice"])

    def test_skipping_free_agency_with_too_few_players_stops_with_a_notice(self):
        for row in call("contracts")["data"]["expired"]:
            call("contract_release", row["id"])
        call("open_free_agency")
        team = RLweb.league.user_team
        for p in list(team.roster)[3:]:
            team.remove_player(p.player_id, charge_dead_cap=False)
        end = call("fa_advance", 0)["data"]
        self.assertEqual(end["phase"], "Free Agency")
        self.assertIn("at least 10", end["notice"])

    def test_signing_with_no_cap_room_explains_why(self):
        for row in call("contracts")["data"]["expired"]:
            call("contract_release", row["id"])
        call("open_free_agency")
        team = RLweb.league.user_team
        team.payroll = team.salary_cap + 20_000_000
        expensive = max(RLweb.league.free_agents, key=lambda p: p.salary)
        result = call("sign_free_agent", expensive.player_id)["data"]
        self.assertFalse(result["signed"])
        self.assertIn("cap", result["reason"].lower())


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
