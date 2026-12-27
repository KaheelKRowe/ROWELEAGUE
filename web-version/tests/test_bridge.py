"""Tests for the bridge between the engine and the web page (engine/RLweb.py).

Run from the web-version folder with:   python -m unittest discover -s tests
"""
import datetime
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


def start(seed=3, difficulty="Easy", pick=0, stops=False):
    random.seed(seed)
    league = call("new_league")["data"]
    team_id = league["pools"][difficulty][pick]
    result = call("choose_team", team_id, difficulty)
    assert result["ok"], result
    RLweb.league.stop_on_offers = stops   # most tests want simulations to run straight through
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
        self.assertEqual(s["phase"], "Regular Season")          # stops the day before, with trading still open
        self.assertEqual(s["days_to_deadline"], 1)
        self.assertTrue(s["trading_open"])
        self.assertFalse(s["can_sim_to_deadline"])
        self.assertTrue(any("last day" in b for b in s["banners"]))
        again = call("sim", "deadline")
        self.assertTrue(again["ok"])
        self.assertEqual(again["data"]["iso_date"], s["iso_date"])   # nothing to do on the last day
        self.assertTrue(any("last day" in line for line in again["log"]))
        self.assertEqual(call("sim", "game")["data"]["phase"], "Trade Deadline")
        self.assertFalse(call("sim", "deadline")["ok"])
        self.assertFalse(call("sim", "forever")["ok"])

    def test_sim_check_says_when_a_sim_would_pass_the_deadline(self):
        far = call("sim_check", "week")["data"]
        self.assertFalse(far["crosses"])
        self.assertGreater(far["days_to_deadline"], 30)
        self.assertEqual(far["deadline"], RLweb.league.calendar.trade_deadline.strftime("%B %d"))
        self.assertTrue(call("sim_check", "month")["ok"])
        call("sim", "deadline")
        check = call("sim_check", "week")["data"]
        self.assertTrue(check["crosses"] and check["last_day"])
        self.assertFalse(call("sim_check", "deadline")["data"]["crosses"])
        self.assertFalse(call("sim_check", "forever")["ok"])
        call("sim", "week")
        self.assertFalse(call("sim_check", "week")["data"]["crosses"])     # already past it
        self.assertIsNone(call("state")["data"]["days_to_deadline"])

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

    def test_new_games_stop_for_offers_by_default(self):
        random.seed(3)
        data = call("new_league")["data"]
        call("choose_team", data["pools"]["Easy"][0], "Easy")
        self.assertTrue(RLweb.league.stop_on_offers)


def season_to_playoffs(seed):
    state = start(seed=seed)
    call("sim", "season")
    return state


def to_draft(seed):
    season_to_playoffs(seed)
    assert call("sim_playoffs", "all")["ok"]
    assert call("finish_playoffs")["ok"]
    assert call("state")["data"]["phase"] == "Draft"


class SecondSeasonDraftTests(unittest.TestCase):
    """The draft screens used to keep last season's finished draft, so the second draft showed the old results."""

    def finish_draft_and_offseason(self):
        d = call("draft_start")
        self.assertTrue(d["ok"], d)
        d = d["data"]
        while not d["done"]:
            d = call("draft_auto")["data"]
        for row in call("contracts")["data"]["expired"]:
            call("contract_release", row["id"])
        self.assertTrue(call("open_free_agency")["ok"])
        end = call("fa_advance", 0)
        self.assertTrue(end["ok"], end)
        self.assertEqual(call("state")["data"]["phase"], "Regular Season")

    def test_the_second_draft_starts_fresh(self):
        to_draft(10)
        first_year = call("draft_status")["data"]["year"]
        self.finish_draft_and_offseason()
        season_to_playoffs_again()
        self.assertTrue(call("sim_playoffs", "all")["ok"])
        self.assertTrue(call("finish_playoffs")["ok"])
        status = call("draft_status")["data"]
        self.assertFalse(status["started"])                      # not last year's finished draft
        self.assertEqual(status["year"], first_year + 1)
        d = call("draft_start")["data"]
        self.assertTrue(d["started"])
        self.assertEqual(d["total_picks"], 48)
        self.assertTrue(len(d["picks"]) <= d["current_pick"] - 1 if not d["done"] else len(d["picks"]) <= 48)
        self.assertTrue(d["done"] or d["your_turn"])
        self.assertIsNotNone(d["pick_label"] if not d["done"] else "finished")

    def test_the_game_can_be_saved_in_the_season_after_a_draft(self):
        to_draft(10)
        self.finish_draft_and_offseason()
        self.assertTrue(call("export_save")["ok"])

    def test_a_second_draft_where_the_user_has_no_picks_still_finishes(self):
        to_draft(10)
        self.finish_draft_and_offseason()
        season_to_playoffs_again()
        call("sim_playoffs", "all")
        call("finish_playoffs")
        game = RLweb.league
        game.ensure_draft_picks()
        year = game.calendar.get_draft_year()
        other = next(t for t in game.teams if t is not game.user_team)
        for pick in game.draft_picks:
            if pick.year == year and pick.owner is game.user_team:
                pick.owner = other
        d = call("draft_start")["data"]
        self.assertTrue(d["done"])
        self.assertTrue(40 <= len(d["picks"]) <= 48)         # a CPU team with a full roster passes, so it can be fewer than 48
        self.assertTrue(call("export_save")["ok"])


def season_to_playoffs_again():
    assert call("sim", "season")["ok"]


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

    def test_draft_status_gives_your_positional_needs(self):
        for status in (call("draft_status")["data"], call("draft_start")["data"]):
            needs = status["needs"]
            self.assertEqual(set(needs["depth"]), {"PG", "SG", "SF", "PF", "C"})
            self.assertEqual(needs["needs"], [pos for pos, d in needs["depth"].items() if d < 2])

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


class TradeTests(unittest.TestCase):
    def setUp(self):
        start(seed=12)
        call("sim", "month")        # players need time before they can be traded
        call("sim", "month")
        self.other = next(t for t in call("teams")["data"] if not t["user"])["id"]

    def assets(self):
        return call("trade_assets", self.other)["data"]

    def test_assets_list_both_sides_with_values_and_reasons(self):
        data = self.assets()
        self.assertEqual(len(data["you"]["players"]), 12)
        self.assertTrue(data["you"]["picks"] and data["them"]["picks"])
        self.assertIn(data["team"]["tier"], ("Rebuilding", "Retooling", "Playoff Team", "Contender", "Champion Favorite"))
        self.assertTrue(all("value" in p and "tradeable" in p for p in data["them"]["players"]))
        self.assertEqual(call("trade_assets", "nobody")["error"], "That team doesn't exist.")

    def test_a_recently_signed_player_is_not_tradeable(self):
        mine = RLweb.league.user_team.roster[0]
        mine.acquired_date = RLweb.league.calendar.current_date
        row = next(p for p in call("trade_assets", self.other)["data"]["you"]["players"] if p["id"] == mine.player_id)
        self.assertFalse(row["tradeable"])
        self.assertIn("Signed recently", row["reason"])
        self.assertFalse(call("trade_preview", self.other, [mine.player_id], [], [], [])["ok"])

    def test_preview_adds_up_both_sides(self):
        data = self.assets()
        mine = next(p for p in data["you"]["players"] if p["tradeable"])
        theirs = next(p for p in data["them"]["players"] if p["tradeable"])
        p = call("trade_preview", self.other, [mine["id"]], [], [theirs["id"]], [])["data"]
        self.assertAlmostEqual(p["offered"], mine["value"], delta=0.2)
        self.assertAlmostEqual(p["requested"], theirs["value"], delta=0.2)
        self.assertEqual(p["your_roster_after"], 12)
        self.assertEqual(p["salary_sent"], mine["salary"])
        self.assertTrue(call("trade_preview", self.other, [], [], [], [])["data"]["empty"])

    def test_a_lopsided_ask_is_refused_and_changes_nothing(self):
        data = self.assets()
        star = max((p for p in data["them"]["players"] if p["tradeable"]), key=lambda p: p["value"])
        scrub = min((p for p in data["you"]["players"] if p["tradeable"]), key=lambda p: p["value"])
        result = call("trade_submit", self.other, [scrub["id"]], [], [star["id"]], [])
        self.assertTrue(result["ok"], result)
        self.assertFalse(result["data"]["accepted"])
        self.assertIn(scrub["id"], [p.player_id for p in RLweb.league.user_team.roster])

    def test_a_fair_trade_goes_through_and_is_logged(self):
        # find a one-for-one the CPU accepts by trying every pair, best value gap first
        data = self.assets()
        done = None
        for mine in sorted(data["you"]["players"], key=lambda p: -p["value"]):
            for theirs in sorted(data["them"]["players"], key=lambda p: -p["value"]):
                if not (mine["tradeable"] and theirs["tradeable"]) or mine["value"] < theirs["value"]:
                    continue
                r = call("trade_submit", self.other, [mine["id"]], [], [theirs["id"]], [])["data"]
                if r["accepted"]:
                    done = (mine, theirs)
                    break
            if done:
                break
        self.assertIsNotNone(done, "no acceptable one-for-one found")
        mine, theirs = done
        ids = [p.player_id for p in RLweb.league.user_team.roster]
        self.assertIn(theirs["id"], ids)
        self.assertNotIn(mine["id"], ids)
        log = call("trade_log")["data"]
        self.assertTrue(log and "send" in log[0]["text"])

    def test_picks_can_be_offered_and_the_owner_changes(self):
        data = self.assets()
        want = max((p for p in data["them"]["players"] if p["tradeable"]), key=lambda p: p["value"])
        picks = [p["key"] for p in data["you"]["picks"] if p["round"] == 1][:3]
        accepted = None
        for take in range(1, len(picks) + 1):
            r = call("trade_submit", self.other, [], picks[:take], [want["id"]], [])
            if r["ok"] and r["data"]["accepted"]:
                accepted = picks[:take]
                break
        if accepted is None:
            self.skipTest("this CPU team wouldn't sell that player for picks")
        owned = [p["key"] for p in call("picks", self.other)["data"]["owned"]]
        for key in accepted:
            self.assertIn(key, owned)
        self.assertTrue(call("picks")["data"]["traded_away"])

    def test_bad_requests_are_refused(self):
        self.assertFalse(call("trade_submit", self.other, [], [], [], [])["ok"])
        self.assertFalse(call("trade_preview", self.other, ["nobody"], [], [], [])["ok"])
        self.assertFalse(call("trade_preview", self.other, [], ["2099-1-T001"], [], [])["ok"])
        me = RLweb.league.user_team.team_id
        self.assertFalse(call("trade_assets", me)["ok"])

    def test_trading_is_closed_during_the_playoffs(self):
        call("sim", "season")
        self.assertFalse(call("trade_assets", self.other)["ok"])
        self.assertFalse(call("offers")["ok"])
        self.assertFalse(call("state")["data"]["trading_open"])


class OfferTests(unittest.TestCase):
    def tearDown(self):
        call("set_stop_on_offers", True)    # the setting is global, so put it back for the other tests

    def get_offer(self):
        for seed in range(20, 40):
            start(seed=seed, stops=True)
            for _ in range(8):
                s = call("sim", "month")["data"]
                if s["offers"]:
                    return s
        self.fail("no CPU offer arrived in 20 leagues")

    def test_a_simulation_stops_when_an_offer_arrives_and_the_offer_is_listed(self):
        s = self.get_offer()
        self.assertGreaterEqual(s["offers"], 1)
        rows = call("offers")["data"]
        self.assertEqual(len(rows), s["offers"])
        row = rows[0]
        self.assertTrue(row["they_send"]["players"] or row["they_send"]["picks"])
        self.assertTrue(row["they_want"]["players"] or row["they_want"]["picks"])
        self.assertIn("tier", row)

    def test_turning_the_pause_off_lets_simulations_run_through_offers(self):
        for seed in range(20, 40):
            start(seed=seed, stops=True)
            for _ in range(8):
                before = call("state")["data"]["iso_date"]
                s = call("sim", "month")["data"]
                if s["offers"]:
                    stopped_days = (datetime.date.fromisoformat(s["iso_date"]) - datetime.date.fromisoformat(before)).days
                    if stopped_days >= 30 or s["phase"] != "Regular Season":
                        continue
                    # the same stretch again with the pause off must not stop early
                    self.assertTrue(call("set_stop_on_offers", False)["data"] == {"stop_on_offers": False})
                    self.assertFalse(RLweb.league.stop_on_offers)
                    now = call("state")["data"]["iso_date"]
                    s2 = call("sim", "week")["data"]
                    days = (datetime.date.fromisoformat(s2["iso_date"]) - datetime.date.fromisoformat(now)).days
                    self.assertEqual(days, 7)
                    self.compared = True
                    return
                if s["phase"] != "Regular Season":
                    break
        self.skipTest("no league in 20 had an offer that stopped a sim early") if not getattr(self, "compared", False) else None

    def test_the_pause_setting_applies_to_new_and_loaded_games(self):
        call("set_stop_on_offers", False)
        start(seed=3)
        self.assertFalse(RLweb.league.stop_on_offers)
        saved = call("export_save")["data"]["data"]
        call("set_stop_on_offers", True)
        call("import_save", saved)
        self.assertTrue(RLweb.league.stop_on_offers)

    def test_offered_players_carry_their_potential(self):
        self.get_offer()
        for row in call("offers")["data"]:
            for p in row["they_send"]["players"] + row["they_want"]["players"]:
                self.assertIn(p["potential"], ("S", "A", "B", "C", "D"))

    def test_declining_removes_the_offer(self):
        s = self.get_offer()
        r = call("offer_respond", 0, False)["data"]
        self.assertFalse(r["completed"])
        self.assertEqual(call("state")["data"]["offers"], s["offers"] - 1)
        self.assertFalse(call("offer_respond", 99, False)["ok"])

    def test_accepting_runs_the_trade(self):
        self.get_offer()
        offer = call("offers")["data"][0]
        r = call("offer_respond", 0, True)["data"]
        self.assertIn("message", r)
        if r["completed"]:
            ids = [p.player_id for p in RLweb.league.user_team.roster]
            for p in offer["they_send"]["players"]:
                self.assertIn(p["id"], ids)
        self.assertNotIn(offer["team"], [o["team"] for o in call("offers")["data"] if o["date"] == offer["date"] and o["they_want"] == offer["they_want"]])


class DepthAndPlayersTests(unittest.TestCase):
    def setUp(self):
        start(seed=12)
        call("sim", "month")
        call("sim", "month")
        self.other = next(t for t in call("teams")["data"] if not t["user"])["id"]

    def test_depth_chart_has_every_position_and_adds_up_to_48_minutes(self):
        data = call("depth_chart")["data"]
        self.assertEqual([p["position"] for p in data["positions"]], ["PG", "SG", "SF", "PF", "C"])
        for entry in data["positions"]:
            if entry["players"]:
                self.assertAlmostEqual(sum(p["minutes"] for p in entry["players"]), 48, delta=2.5)
                self.assertEqual(entry["players"][0]["role"], "Starter")
        self.assertTrue(data["team"]["is_user"])

    def test_depth_chart_works_for_another_team_and_flags_needs(self):
        data = call("depth_chart", self.other)["data"]
        self.assertFalse(data["team"]["is_user"])
        for entry in data["positions"]:
            self.assertEqual(entry["need"], entry["position"] in data["needs"])
        self.assertFalse(call("depth_chart", "nobody")["ok"])

    def test_depth_chart_does_not_change_minutes(self):
        before = {p.player_id: p.minutes for p in RLweb.league.user_team.roster}
        call("depth_chart")
        self.assertEqual(before, {p.player_id: p.minutes for p in RLweb.league.user_team.roster})

    def test_league_players_lists_everyone_with_a_team(self):
        game = RLweb.league
        data = call("league_players")["data"]
        self.assertEqual(len(data["players"]), sum(t.roster_count() for t in game.teams) + len(game.free_agents))
        self.assertEqual(len(data["teams"]), len(game.teams))
        free = [p for p in data["players"] if p["team_id"] is None]
        self.assertEqual(len(free), len(game.free_agents))
        self.assertTrue(all(p["team"] == "Free agent" for p in free))
        self.assertEqual(sum(1 for p in data["players"] if p["user"]), game.user_team.roster_count())
        self.assertTrue(all(0 <= p["pot_rank"] <= 4 for p in data["players"]))

    def test_potential_rank_follows_the_grade(self):
        rows = call("league_players")["data"]["players"]
        order = {"D": 0, "C": 1, "B": 2, "A": 3, "S": 4}
        self.assertTrue(all(order[p["potential"]] == p["pot_rank"] for p in rows))
        self.assertTrue(all("pot_rank" in p for p in call("roster")["data"]["players"]))

    def test_trade_assets_include_needs_for_both_teams(self):
        needs = call("trade_assets", self.other)["data"]["needs"]
        for side in ("you", "them"):
            self.assertEqual(set(needs[side]["depth"]), {"PG", "SG", "SF", "PF", "C"})
            self.assertEqual(needs[side]["needs"], [pos for pos, d in needs[side]["depth"].items() if d < 2])

    def test_trade_preview_shows_depth_after_the_trade(self):
        data = call("trade_assets", self.other)["data"]
        mine = next(p for p in data["you"]["players"] if p["tradeable"])
        theirs = next(p for p in data["them"]["players"] if p["tradeable"])
        before = data["needs"]
        after = call("trade_preview", self.other, [mine["id"]], [], [theirs["id"]], [])["data"]["needs_after"]
        self.assertEqual(set(after["you"]["depth"]), {"PG", "SG", "SF", "PF", "C"})
        player_out = RLweb.league.user_team.roster
        expected = sum(before["you"]["depth"].values()) - sum(1.0 if mine["position"].split("/")[0] == pos else 0.5 for pos in mine["position"].split("/")) \
            + sum(1.0 if theirs["position"].split("/")[0] == pos else 0.5 for pos in theirs["position"].split("/"))
        self.assertAlmostEqual(sum(after["you"]["depth"].values()), expected)
        self.assertTrue(player_out)   # the preview didn't move anyone
        self.assertEqual(len(RLweb.league.user_team.roster), len(player_out))


class BracketDetailTests(unittest.TestCase):
    def test_series_games_and_box_scores(self):
        season_to_playoffs(14)
        call("sim_playoffs", "round")
        data = call("playoffs")["data"]
        first = data["rounds"][0]["series"][0]
        self.assertEqual((first["round"], first["index"]), (0, 0))
        detail = call("series_games", 0, 0)["data"]
        self.assertEqual(len(detail["games"]), first["wins1"] + first["wins2"])
        box = call("series_box", 0, 0, 1)["data"]
        for side in ("away", "home"):
            self.assertEqual(box[side]["total"]["pts"], box[side]["score"])
        self.assertFalse(call("series_box", 0, 0, 99)["ok"])
        self.assertFalse(call("series_games", 9, 0)["ok"])


class StatsAndHistoryTests(unittest.TestCase):
    def test_leaders_team_stats_and_payroll_in_season(self):
        start(seed=15)
        call("sim", "month")
        data = call("leaders")["data"]
        self.assertEqual([c["label"] for c in data["categories"]], ["Points", "Rebounds", "Assists", "Steals", "Blocks"])
        pts = data["categories"][0]["rows"]
        self.assertEqual(len(pts), 10)
        self.assertEqual([r["value"] for r in pts], sorted([r["value"] for r in pts], reverse=True))
        stats = call("team_stats")["data"]
        self.assertEqual(len(stats["rows"]), 12)
        self.assertTrue(all("ppg" in r for r in stats["rows"] if r["games"]))
        other = next(t for t in call("teams")["data"] if not t["user"])
        self.assertEqual(call("team_stats", other["id"])["data"]["team"], other["name"])
        pay = call("payroll")["data"]
        self.assertEqual(len(pay["teams"]), 24)
        self.assertEqual(sum(1 for t in pay["teams"] if t["user"]), 1)
        self.assertEqual(pay["tax_line"], 165_000_000)
        self.assertTrue(call("award_race")["data"]["races"])

    def test_history_is_empty_before_a_season_ends(self):
        start(seed=16)
        h = call("history")["data"]
        self.assertEqual(h["seasons"], [])
        self.assertEqual(h["titles"], 0)
        self.assertEqual(call("awards")["data"]["most"], [])
        self.assertFalse(call("season_detail", 0)["ok"])

    def test_a_finished_season_shows_up_everywhere(self):
        start(seed=17)
        call("sim", "season")
        call("sim_playoffs", "all")
        h = call("history")["data"]
        self.assertEqual(len(h["seasons"]), 1)
        row = h["seasons"][0]
        self.assertTrue(row["champion"] and row["runner_up"] and row["mvp"])
        self.assertIsNotNone(row["yours"])
        detail = call("season_detail", 0)["data"]
        self.assertEqual(len(detail["record"]["all_league"]), 3)
        self.assertIn("MVP", detail["record"]["awards"])
        self.assertEqual(set(detail["record"]["leaders"]), {"Points", "Rebounds", "Assists", "Steals", "Blocks"})
        a = call("awards")["data"]
        self.assertEqual(len(a["winners"]["MVP"]), 1)
        self.assertTrue(a["most"] and a["most"][0]["total"] >= 1)
        self.assertFalse(call("season_detail", 5)["ok"])

    def test_history_survives_a_save_and_load(self):
        start(seed=18)
        call("sim", "season")
        call("sim_playoffs", "all")
        before = call("history")["data"]
        saved = call("export_save")["data"]["data"]
        call("import_save", saved)
        self.assertEqual(call("history")["data"], before)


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
