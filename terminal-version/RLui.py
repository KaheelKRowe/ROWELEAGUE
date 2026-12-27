import os
from RLteam import SALARY_CAP, TAX_LINE, TAX_RATE
from RLstats import StatLine
import RLawards
from RLdifficulty import DIFFICULTIES
from RLcontracts import evaluate_offer, min_acceptable_salary, motivation_text, ContractsPending
from RLteam import MIN_ROSTER, MAX_ROSTER, RosterTooSmall
import RLpicks
from RLtrades import Trade, calculate_trade_value, is_trading_open, describe_player

# Displays a list of the teams in the league to the user and prompts them to choose one, will provide an error if an invalid name or id is entered and prompts the user to try again until a valid team is selected.
def display_teams(league):
    league.teams.sort(key=lambda t: t.team_id)
    print("\nChoose a difficulty. It only decides which teams you can start with.")
    levels = list(DIFFICULTIES)
    for i, level in enumerate(levels, start=1):
        print(f"{i}. {level}: {DIFFICULTIES[level]}")
    while True:
        choice = input("Enter your choice: ")
        if choice.isdigit() and 1 <= int(choice) <= len(levels):
            league.difficulty = levels[int(choice) - 1]
            break
        print("Invalid choice. Please enter a valid choice")

    candidates = league.starting_teams(league.difficulty)
    print(f"\n{'Team ID':<10} {'Team Name':<22} {'Conference':<11} Team OVR")
    print("-" * 55)
    for team in sorted(candidates, key=lambda t: t.team_id):
        print(f"{team.team_id:<10} {team.team_name:<22} {team.conference:<11} {team.get_average_overall():.1f}")
    while True:
        team_choice = input("\nEnter a Team ID or Name to choose it: ")
        for team in candidates:
            if team.team_name == team_choice or team.team_id == team_choice:
                league.get_team_roster(team.team_name)
                league.user_team = team
                break
        if league.user_team:
            print(f"\nYou have selected the {league.user_team.team_name}!")
            break
        else:
            print("Invalid choice. Please enter a valid Team ID or Name.")

# Displays the rosters for every team in the league
def display_all_rosters(league):
    for team in sorted(league.teams, key=lambda t: t.team_name):
        league.get_team_roster(team.team_name)

# Displays a table of players, used for displaying free agents and rookies.
def print_player_table(players):
    print(f"\n{'Player ID':<10} {'Name':<22} {'Position':<15} {'Age':<15} {'OVR':<10} {'Pot':<10}")
    print("-" * 80)
    for player in players:
        name = f"{player.player_first} {player.player_last}"
        print(f"{player.player_id:<10} | {name:<20} | {player.position_label:<10} | Age: {player.age:<10} | OVR: {player.overall:<10} | {player.archetype:<18} | Pot: {player.get_potential_grade():<10}")

# Handles the sort options for viewing players.
def sort_and_display(player_list, label="Players"):
    player_list.sort(key=lambda p: p.overall, reverse=True)
    print_player_table(player_list)
    choice = None
    while choice != '2':
        print("| 1. Sort | 2. Exit")
        choice = input("Enter your choice: ")
        if choice == '1':
            choice_2 = None
            while choice_2 != '6':
                print("| 1. OVR | 2. Pos | 3. Salary | 4. Age | 5. Pot")
                print("6. Exit")
                choice_2 = input("Enter sort choice: ")
                if choice_2 == '1':
                    player_list.sort(key=lambda p: p.overall, reverse=True)
                    print_player_table(player_list)
                elif choice_2 == '2':
                    position_map = {'1': 'PG', '2': 'SG', '3': 'SF', '4': 'PF', '5': 'C'}
                    print("1. PG | 2. SG | 3. SF | 4. PF | 5. C")
                    choice_3 = input("Enter position choice: ")
                    if choice_3 in position_map:
                        player_list.sort(key=lambda p: p.overall, reverse=True)
                        filtered = [p for p in player_list if p.position == position_map[choice_3]]
                        print_player_table(filtered)
                    else:
                        print("Invalid position choice. Please try again.")
                elif choice_2 == '3':
                    player_list.sort(key=lambda p: p.salary, reverse=True)
                    print_player_table(player_list)
                elif choice_2 == '4':
                    player_list.sort(key=lambda p: p.age)
                    print_player_table(player_list)
                elif choice_2 == '5':
                    player_list.sort(key=lambda p: p.potential, reverse=True)
                    print_player_table(player_list)
                elif choice_2 == '6':
                    return
                else:
                    print("Invalid choice. Please enter a valid choice")
        elif choice == '2':
            return
        else:
            print("Invalid choice. Please enter a valid choice")

# Displays the free agents in the league
def display_free_agents(league):
    sort_and_display(league.free_agents)

# Displays all players in the league
def display_all_players(league):
    sort_and_display(league.all_players)

# Reads a salary typed by the user. "12.5" means $12.5 million, and a number over 10,000 is read as dollars.
def parse_salary(text):
    try:
        value = float(text.replace(",", "").replace("$", ""))
    except ValueError:
        return None
    return int(value if value > 10_000 else value * 1_000_000)

def money(amount):
    return f"${amount / 1_000_000:.2f}M"

# Allows the user to sign a free agent. The player decides whether he wants to join (see RLcontracts):
# if he says no, you can see what it would take to change his mind.
def sign_free_agent(league):
    team = league.user_team
    while True:
        agent_choice = input("\nEnter a Player ID to sign (or 'x' to go back): ")
        if agent_choice.lower() == 'x':
            return
        player = next((p for p in league.free_agents if p.player_id == agent_choice), None)
        if player is None:
            print("Player ID invalid. Please try again.")
            continue
        ask = player.salary
        ok, reason = team.can_sign(player)
        if not ok:
            print(f"\n{reason}")
            return
        verdict = evaluate_offer(player, team, ask, ask)
        if not verdict["accepted"]:
            print(f"\n{player.player_first} {player.player_last} turned down the contract. {verdict['reason']}")
            print(f"He {motivation_text(player)}.")
            higher = min_acceptable_salary(player, team, ask)
            if higher is None:
                print("No offer would change his mind.")
                return
            player.salary = higher
            affordable, why = team.can_sign(player)
            player.salary = ask
            if not affordable:
                print(f"He would sign for {money(higher)}, but you can't fit that. {why}")
                return
            if input(f"He would sign for {money(higher)} a year. Offer that? (y/n): ").lower() != 'y':
                return
            player.salary = higher
        if team.add_player(player):
            league.free_agents.remove(player)
            player.acquired_date = league.calendar.current_date
            league.refresh_minutes(team)
            print(f"\nSigned {player.player_first} {player.player_last} | {player.position} | OVR: {player.overall} | Age: {player.age} | Salary: ${player.salary:,}")
            if input("Would you like to sign another player? (y/n): ").lower() == 'n':
                return
        else:
            player.salary = ask
            print("\nThe contract could not be completed.")
            return

# Runs the free agency period, letting the user compete with CPU teams for free agents day by day.
def free_agency_day(league):

    while True:
        title(f"Free Agency | {league.calendar.current_date.strftime('%b %d')} | Roster {league.user_team.roster_count()}/{MAX_ROSTER} | Cap space ${max(0, league.user_team.available_salary()):,}")
        print("1. View Free Agents")
        print("2. Sign a Free Agent")
        print("3. Advance One Day")
        print("4. Skip to the End of Free Agency")
        print("5. Back")
        choice = input("Enter your choice: ")
        if choice == '1':
            display_free_agents(league)
        elif choice == '2':
            sign_free_agent(league)
        elif choice == '3':
            league.cpu_free_agency_day()
            prev_label = league.calendar.get_season_label()
            try:
                league.advance_day()
            except RosterTooSmall as problem:
                print(f"\n{problem} Sign free agents (or make a trade) first.")
                continue
            print("\n--- Day Advanced ---")
            if league.offer_arrived is not None:
                print(f"New trade offer from the {league.offer_arrived.team_a.team_name}! (Trades > View Offers)")
            if league.calendar.phase != "Free Agency":
                print("\nFree Agency has ended!")
                league.end_of_season(prev_label)
                autosave(league)
                return
        elif choice == '4':
            skip_free_agency(league)
            if league.calendar.phase != "Free Agency":
                return
        elif choice == '5':
            return
        else:
            print("Invalid choice. Please enter a valid choice")

# Lets the user build and submit a trade proposal to a CPU team
# Lists a team's draft picks with what they are worth, and lets the user choose some by number. Returns the chosen picks.
def choose_picks(league, owner, prompt):
    picks = RLpicks.picks_owned(league, owner)
    if not picks:
        return []
    print(f"\n{owner.team_name}'s draft picks:")
    for i, pick in enumerate(picks, start=1):
        print(f"{i}. {pick.label()} | value about {RLpicks.pick_value(league, pick):.0f}")
    chosen = []
    for part in input(f"{prompt} (numbers separated by commas, or press Enter for none): ").replace(" ", "").split(","):
        if part.isdigit() and 1 <= int(part) <= len(picks) and picks[int(part) - 1] not in chosen:
            chosen.append(picks[int(part) - 1])
        elif part:
            print(f"Ignored '{part}'.")
    return chosen

def propose_trade(league):
    print("\nSelect a team to propose a trade with:")
    other_teams = [t for t in league.teams if t != league.user_team]
    other_teams.sort(key=lambda t: t.team_name)
    
    for i, team in enumerate(other_teams, start=1):
        print(f"{i}. {team.team_name} | Tier: {team.tier} | Record: {team.wins}-{team.losses}")
    
    choice = input("\nEnter a number, or 'x' to cancel: ")
    if choice.lower() == 'x':
        return
    
    try:
        index = int(choice) - 1
        team_b = other_teams[index]
    except (ValueError, IndexError):
        print("Invalid selection.")
        return
    
    trade = Trade(league)
    trade.select_team(league.user_team, team_b)
    
    print(f"\nProposing a trade with {team_b.team_name}...")

    print(f"\nYour Roster ({league.user_team.team_name}):")
    print_player_table(league.user_team.roster)

    while True:
        player_choice = input("\nEnter a Player ID to offer, or 'done' when finished: ")
        if player_choice.lower() == 'done':
            break

        player = None
        for p in league.user_team.roster:
            if p.player_id == player_choice:
                player = p
                break

        if player is None:
            print("Invalid Player ID.")
            continue
    
        success, message = trade.add_offered_player(player)
        print(message)

    for pick in choose_picks(league, league.user_team, "Picks to offer"):
        print(trade.add_offered_pick(pick)[1])

    print(f"\n{team_b.team_name}'s Roster: ")
    print_player_table(team_b.roster)

    while True:
        player_choice = input("\nEnter a Player ID to request, or 'done' when finished: ")
        if player_choice.lower() == 'done':
            break

        player = None
        for p in team_b.roster:
            if p.player_id == player_choice:
                player = p
                break

        if player is None:
            print("Invalid Player ID.")
            continue
    
        success, message = trade.add_requested_player(player)
        print(message)

    for pick in choose_picks(league, team_b, "Picks to request"):
        print(trade.add_requested_pick(pick)[1])

    print("\n--- Trade Summary ---")
    print("\nYou are offering:")
    if trade.assets_offered:
        print_player_table(trade.assets_offered)
    elif not trade.picks_offered:
        print("(nothing)")
    
    for pick in trade.picks_offered:
        print(f"  Draft pick: {pick.label()}")

    print("\nYou are requesting:")
    if trade.assets_requested:
        print_player_table(trade.assets_requested)
    elif not trade.picks_requested:
        print("(nothing)")
    for pick in trade.picks_requested:
        print(f"  Draft pick: {pick.label()}")

    pick_offered, pick_requested = trade.pick_values()
    offered_value = sum(calculate_trade_value(p) for p in trade.assets_offered) + pick_offered
    requested_value = sum(calculate_trade_value(p) for p in trade.assets_requested) + pick_requested
    print(f"\nTotal value offered: {offered_value:.1f}")
    print(f"Total value requested: {requested_value:.1f}")
    
    confirm = input("\nSubmit this trade proposal? (y/n): ")
    if confirm.lower() != 'y':
        print("Trade cancelled.")
        return
    
    success, message = trade.evaluate_trade()
    print(f"\n{message}")
    
    if success:
        trade.execute_trade()
        print("Trade completed!")

# Shows the CPU offers waiting on the user and lets them accept or decline each one
def view_offers(league):
    while True:
        league.expire_offers()
        if not league.pending_offers:
            print("\nNo trade offers right now.")
            return
        print("\nTrade Offers (they expire if a player in the offer moves, or when the trade deadline arrives)")
        for i, offer in enumerate(league.pending_offers, start=1):
            print(f"\n{i}. {offer.team_a.team_name} | Tier: {offer.team_a.tier} | {offer.date.strftime('%b %d, %Y')}")
            sends = [describe_player(p) for p in offer.offered] + [f"{p.label()} pick" for p in offer.picks_offered]
            wants = [describe_player(p) for p in offer.requested] + [f"{p.label()} pick" for p in offer.picks_requested]
            print("   They send: " + ", ".join(sends))
            print("   They want: " + ", ".join(wants))
            send_value = sum(calculate_trade_value(p) for p in offer.offered) + sum(RLpicks.pick_value(league, p) for p in offer.picks_offered)
            want_value = sum(calculate_trade_value(p) for p in offer.requested) + sum(RLpicks.pick_value(league, p) for p in offer.picks_requested)
            print(f"   Value they send: {send_value:.1f} | Value they want: {want_value:.1f}")
        choice = input("\nEnter an offer number to respond to, or 'x' to go back: ")
        if choice.lower() == 'x':
            return
        try:
            offer = league.pending_offers[int(choice) - 1]
        except (ValueError, IndexError):
            print("Invalid selection.")
            continue
        action = input("1. Accept | 2. Decline | 3. Back: ")
        if action == '1':
            trade = offer.to_trade(league)
            success, message = trade.evaluate_trade()
            print(f"\n{message}")
            if success:
                trade.execute_trade()
                print("Trade completed!")
            league.pending_offers.remove(offer)
        elif action == '2':
            league.pending_offers.remove(offer)
            print("Offer declined.")

# Handles the trade menu. Trading is only open from the draft through the regular season, until the trade deadline.
def trade_menu(league):
    if not is_trading_open(league):
        print(f"\nTrading is closed during the {league.calendar.phase} phase. It reopens at the next Draft.")
        return
    if not league.user_team.roster:
        print("\nYou need a full roster before proposing trades.")
        return
    while True:
        league.expire_offers()
        title("Trades")
        print("1. Propose a Trade")
        print(f"2. View Offers ({len(league.pending_offers)})")
        print("3. View Draft Picks")
        print("4. Back")
        choice = input("Enter your choice: ")
        if choice == '1':
            propose_trade(league)
        elif choice == '2':
            view_offers(league)
        elif choice == '3':
            display_draft_picks(league)
        elif choice == '4':
            return
        else:
            print("Invalid choice. Please enter a valid choice")

# Allows the user to skip the free agency period
def skip_free_agency(league):
    confirm = input("\nWould you like to actively manage free agency, or skip to the end? (manage/skip): ")
    if confirm.lower() == 'skip':
        confirm_skip = input("Are you sure? You won't be able to sign free agents this period. (y/n): ")
        if confirm_skip.lower() == 'y':
            while league.calendar.phase == "Free Agency":
                league.cpu_free_agency_day()
                prev_label = league.calendar.get_season_label()
                try:
                    league.advance_day()
                except RosterTooSmall as problem:
                    print(f"\n{problem} Sign free agents (or make a trade) first.")
                    return
                if league.offer_arrived is not None and league.stop_on_offers and league.calendar.phase == "Free Agency":
                    print(f"\nNew trade offer from the {league.offer_arrived.team_a.team_name}! Skip stopped on {league.calendar.current_date.strftime('%b %d')} (Trades > View Offers).")
                    return
            print(f"\nFree Agency skipped! Phase advanced to: {league.calendar.phase}")
            league.end_of_season(prev_label)
            autosave(league)
            return

# ---- Contracts ----

# One line for the main menu: who is in their last contract year, or who has to be decided on now
def contracts_banner(league):
    team = league.user_team
    expired = league.expired_players(team)
    if expired:
        return f"CONTRACTS: {len(expired)} player(s) need a decision before free agency opens: " + ", ".join(p.player_last for p in expired)
    final = league.final_year_players(team)
    if final:
        return f"Contracts: {len(final)} player(s) in the last year of their deal: " + ", ".join(p.player_last for p in final)
    return None

# Lists the user's players with a contract that is up or about to be
def display_expiring(league):
    team = league.user_team
    expired = league.expired_players(team)
    final = league.final_year_players(team)
    if not expired and not final:
        print("\nNone of your players are in the last year of their contract.")
        return
    print("\nContracts")
    for title, group in (("Need a decision now", expired), ("Last year of the deal", final)):
        if group:
            print(f"\n{title}:")
            for p in sorted(group, key=lambda p: p.overall, reverse=True):
                print(f"  {p.player_first} {p.player_last} | {p.position_label} | Age {p.age} | OVR {p.overall} | ${p.salary:,} | He {motivation_text(p)}")

# Contract talks with one of the user's players. Returns True once the player is re-signed or let go.
def negotiate_player(league, player):
    team = league.user_team
    if player.asking_salary is None:
        player.set_asking_contract()
    ask, ask_years = player.asking_salary, player.asking_years
    while True:
        print(f"\n{player.player_first} {player.player_last} | {player.position_label} | Age {player.age} | OVR {player.overall} | Pot {player.get_potential_grade()} | Was paid ${player.salary:,}")
        print(f"He wants {money(ask)} a year for {ask_years} year(s). He {motivation_text(player)}.")
        print(f"Your payroll without him: ${team.total_payroll():,} (cap ${SALARY_CAP:,}, tax line ${TAX_LINE:,}). You can go over the cap to re-sign your own players.")
        print("1. Offer a contract")
        print("2. Ask what it would take")
        print("3. Let him go")
        print("4. Back")
        choice = input("Enter your choice: ")
        if choice == '1':
            salary = parse_salary(input(f"Salary per year in $ millions (Enter for {ask / 1_000_000:.2f}): ") or str(ask))
            years_text = input(f"Years, 1 to 5 (Enter for {ask_years}): ") or str(ask_years)
            if salary is None or not years_text.isdigit() or not 1 <= int(years_text) <= 5 or salary < 500_000:
                print("That isn't a valid offer.")
                continue
            verdict = evaluate_offer(player, team, salary, ask, re_signing=True)
            if verdict["accepted"]:
                league.resign_player(team, player, salary, int(years_text))
                league.refresh_minutes(team)
                print(f"\n{player.player_first} {player.player_last} re-signed for {money(salary)} a year through {int(years_text)} year(s).")
                return True
            print(f"\nHe turned it down. {verdict['reason']}")
        elif choice == '2':
            needed = min_acceptable_salary(player, team, ask, re_signing=True)
            if needed is None:
                print("\nNothing you can offer will keep him. He is leaving either way.")
            else:
                print(f"\nHe would re-sign for {money(needed)} a year.")
        elif choice == '3':
            if input(f"Let {player.player_last} go to free agency? (y/n): ").lower() == 'y':
                league.release_expired(team, player)
                league.refresh_minutes(team)
                print(f"\n{player.player_first} {player.player_last} is now a free agent.")
                return True
        elif choice == '4':
            return False
        else:
            print("Invalid choice. Please enter a valid choice")

# The user has to decide on every player whose contract has run out before free agency can open.
# Returns True when none are left, or False if the user stepped away to finish later.
def resolve_contracts(league):
    team = league.user_team
    while True:
        expired = league.expired_players(team)
        if not expired:
            return True
        print("\nYour contracts that have run out. Free agency opens when you've decided on each player.")
        for i, p in enumerate(sorted(expired, key=lambda p: p.overall, reverse=True), start=1):
            print(f"{i}. {p.player_first} {p.player_last} | {p.position_label} | Age {p.age} | OVR {p.overall} | was ${p.salary:,}")
        choice = input("Enter a number to talk to a player, or 'x' to finish later: ")
        if choice.lower() == 'x':
            return False
        ordered = sorted(expired, key=lambda p: p.overall, reverse=True)
        try:
            player = ordered[int(choice) - 1]
        except (ValueError, IndexError):
            print("Invalid selection.")
            continue
        negotiate_player(league, player)


# ---------------------------------------------------------------------------
# League history and awards
# ---------------------------------------------------------------------------
def award_line(e):
    return f"{e['name']} ({e['team']}, {e['pos']}, OVR {e['ovr']}) | {e['line']}"

# Picks a season from the record. Returns the record or None.
def choose_season(league):
    for i, r in enumerate(league.history, start=1):
        print(f"{i}. {r['season']} | Champion: {r['champion']}")
    choice = input("Enter a number (or 'x' to go back): ")
    if choice.isdigit() and 1 <= int(choice) <= len(league.history):
        return league.history[int(choice) - 1]
    return None

def display_season_summaries(league):
    print(f"\n{'Season':<8} {'Champion':<22} {'Runner-up':<22} {'MVP':<20} {'Finals MVP'}")
    print("-" * 100)
    for r in league.history:
        mvp = r["awards"].get("MVP", {}).get("name", "-")
        fmvp = r["awards"].get("Finals MVP", {}).get("name", "-")
        print(f"{r['season']:<8} {r['champion']:<22} {r['runner_up'] + ' (' + r['finals'] + ')':<22} {mvp:<20} {fmvp}")

def display_season_detail(record):
    print(f"\n{record['season']} season")
    print("=" * 60)
    print(f"Champion: {record['champion']} beat {record['runner_up']} {record['finals']} | Best record: {record['best_record'][0]} ({record['best_record'][1]})")
    print("\nAwards")
    for name in RLawards.AWARD_NAMES:
        if name in record["awards"]:
            print(f"  {name}: {award_line(record['awards'][name])}")
    for number, team_list in enumerate(record["all_league"]):
        print(f"\n{RLawards.ALL_LEAGUE_NAMES[number]}")
        for e in team_list:
            print(f"  {award_line(e)}")
    print("\nStat leaders (per game)")
    for label, e in record["leaders"].items():
        print(f"  {label}: {e['name']} ({e['team']}) {e['value']}")

def display_award_winners(league):
    names = RLawards.AWARD_NAMES
    for i, name in enumerate(names, start=1):
        print(f"{i}. {name}")
    choice = input("Enter a number (or 'x' to go back): ")
    if not (choice.isdigit() and 1 <= int(choice) <= len(names)):
        return
    name = names[int(choice) - 1]
    print(f"\n{name}")
    for r in league.history:
        if name in r["awards"]:
            print(f"  {r['season']}: {award_line(r['awards'][name])}")

# Players with the most awards on record
def display_award_counts(league):
    counts = RLawards.award_counts(league.history)
    if not counts:
        return
    ranked = sorted(counts.items(), key=lambda item: (sum(item[1].values()), item[1].get("MVP", 0)), reverse=True)[:15]
    print("\nMost awards (all-time)")
    for rank, (name, awards) in enumerate(ranked, start=1):
        detail = ", ".join(f"{count} {award}" for award, count in sorted(awards.items(), key=lambda a: -a[1]))
        print(f"{rank:>2}. {name:<22} {sum(awards.values()):>2} | {detail}")

# The user's team, season by season
def display_team_history(league):
    team = league.user_team
    print(f"\n{team.team_name} history")
    rows = [(r["season"], r["teams"].get(team.team_name)) for r in league.history if team.team_name in r["teams"]]
    for season, row in rows:
        print(f"  {season}: {row['record']:<7} {row['result']}")
    titles = sum(1 for r in league.history if r["champion"] == team.team_name)
    print(f"Championships: {titles}")

# Who is leading each regular season award right now
def display_award_race(league):
    shown = False
    for name in RLawards.AWARD_NAMES[:4]:
        top = RLawards.race(league, name)
        if not top:
            continue
        shown = True
        print(f"\n{name} race")
        for rank, (_, player, team) in enumerate(top, start=1):
            print(f"{rank:>2}. {player.player_first} {player.player_last:<16} {team.team_name:<20} {RLawards.stat_text(player.season_stats)}")
    if not shown:
        print("\nNot enough games have been played yet.")

def history_menu(league):
    while True:
        print("\nLeague History and Awards")
        print("1. Season Summaries")
        print("2. Season Details")
        print("3. Award Winners")
        print("4. Most Awards (All-Time)")
        print("5. My Team History")
        print("6. Award Race (This Season)")
        print("7. Back")
        choice = input("Enter your choice: ")
        if choice == '7':
            return
        elif choice == '6':
            display_award_race(league)
        elif choice in '12345':
            if not league.history:
                print("\nNo seasons have been completed yet.")
            elif choice == '1':
                display_season_summaries(league)
            elif choice == '2':
                record = choose_season(league)
                if record:
                    display_season_detail(record)
            elif choice == '3':
                display_award_winners(league)
            elif choice == '4':
                display_award_counts(league)
            else:
                display_team_history(league)
        else:
            print("Invalid choice. Please enter a valid choice")


# Displays the championship history of the league
def display_champions(league):
    print("\nChampionship History")
    print("-" * 30)
    if not league.champions:
        print("No championships yet.")
    for champ in league.champions:
        print(champ)

# Displays the most recent completed trades in the league
def display_trade_log(league):
    print("\nTrade Log (most recent first)")
    print("-" * 50)
    if not league.trade_log:
        print("No trades yet.")
    for date, text in reversed(league.trade_log[-25:]):
        print(f"{date.strftime('%b %d, %Y')} | {text}")

# Displays how teams feel about where they currently stand(relevant to trading)
def display_tiers(league):
    print("\nTeam Tiers")
    print("-" * 50)
    for team in sorted(league.teams, key=lambda t: t.team_name):
        pct = team.win_pct
        tier, posture = ("-", "-") if team is league.user_team else (team.tier, team.posture)   # your own team's tier is hidden
        print(f"{team.team_name:<20} | {tier:<20} | {posture:<13} | OVR: {team.get_average_overall():.1f} | Record: {team.wins}-{team.losses} ({pct:.3f})")

# Handles the view menu
# The draft picks a team owns, and the ones it has traded away. Defaults to the user's team; pick a number to see another team.
def display_draft_picks(league):
    league.ensure_draft_picks()
    team = league.user_team
    teams = sorted(league.teams, key=lambda t: t.team_name)
    print("\nTeams: " + " | ".join(f"{i}. {t.team_name}" for i, t in enumerate(teams, start=1)))
    while True:
        print(f"\n{team.team_name} draft picks")
        owned = RLpicks.picks_owned(league, team)
        for pick in owned:
            print(f"  {pick.label()} | value about {RLpicks.pick_value(league, pick):.0f}")
        if not owned:
            print("  (none)")
        away = RLpicks.picks_traded_away(league, team)
        if away:
            print("Traded away:")
            for pick in away:
                print(f"  {pick.year} Round {pick.round} -> {pick.owner.team_name}")
        choice = input("\nEnter a team number to see its picks (1-%d), or 'x' to go back: " % len(teams))
        if choice.isdigit() and 1 <= int(choice) <= len(teams):
            team = teams[int(choice) - 1]
        elif choice.lower() == 'x':
            return
        else:
            print("Invalid choice.")

# Shows a numbered menu of (label, action) options plus Back, and runs the chosen action until the user goes back.
# An action can be a function (called with no arguments) or a list of (label, action) options, which opens a submenu.
def run_menu(name, options):
    while True:
        print(f"\n--- {name} ---")
        for i, (label, _) in enumerate(options, start=1):
            print(f"{i}. {label}")
        print(f"{len(options) + 1}. Back")
        choice = input("Enter your choice: ")
        if choice == str(len(options) + 1):
            return
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            label, action = options[int(choice) - 1]
            if isinstance(action, list):
                run_menu(label, action)
            else:
                action()
        else:
            print("Invalid choice. Please enter a valid choice")

# The View menu: related screens are grouped into submenus
def view_menu(league):
    run_menu("View", [
        ("Rosters and Players", [
            ("My Team Roster", lambda: league.get_team_roster(league.user_team.team_name)),
            ("All Team Rosters", lambda: display_all_rosters(league)),
            ("All Players in League", lambda: display_all_players(league)),
            ("Free Agents", lambda: display_free_agents(league)),
            ("Draft Picks", lambda: display_draft_picks(league)),
        ]),
        ("Standings and Teams", [
            ("League Standings", lambda: league.display_standings()),
            ("Team Tiers", lambda: display_tiers(league)),
        ]),
        ("Schedule and Results", [
            ("My Schedule", lambda: display_schedule(league)),
            ("Box Scores", lambda: box_scores_menu(league)),
        ]),
        ("Stats", [
            ("My Team Stats", lambda: display_team_stats(league, league.user_team)),
            ("Stat Leaders", lambda: display_stat_leaders(league)),
            ("Award Race (This Season)", lambda: display_award_race(league)),
        ]),
        ("Money", [
            ("Payroll and Luxury Tax", lambda: display_payroll(league)),
            ("Contracts", lambda: display_expiring(league)),
        ]),
        ("History", [
            ("League History and Awards", lambda: history_menu(league)),
            ("Trade Log", lambda: display_trade_log(league)),
        ]),
    ])

# Shows the user's recent results and upcoming games
def display_schedule(league):
    games = league.get_team_schedule(league.user_team)
    played = [g for g in games if g.winner is not None]
    upcoming = [g for g in games if g.winner is None]
    user = league.user_team

    print(f"\n{user.team_name} Schedule | Record: {user.wins}-{user.losses} | Games left: {len(upcoming)}")
    print("-" * 50)
    if played:
        print("Recent results:")
        for g in played[-10:]:
            result = "W" if g.winner is user else "L"
            where = "vs" if g.home is user else "@"
            score = g.box.score_text() if g.box else ""
            print(f"  {g.date.strftime('%b %d')} | {result} {score} {where} {g.opponent_of(user).team_name}")
    if upcoming:
        print("Upcoming:")
        for g in upcoming[:10]:
            where = "vs" if g.home is user else "@"
            print(f"  {g.date.strftime('%b %d')} | {where} {g.opponent_of(user).team_name}")
    if not games:
        print("No games scheduled.")

# Handles the regular season simulation options
def simulate_menu(league):
    if league.calendar.phase not in ("Regular Season", "Trade Deadline"):
        print("\nGames are only played during the regular season.")
        print(f"Current phase: {league.calendar.phase}")
        return
    while league.calendar.phase in ("Regular Season", "Trade Deadline"):
        title(f"Simulate | {league.calendar.current_date.strftime('%b %d')} | Your record: {league.user_team.wins}-{league.user_team.losses}")
        options = [("Sim to Your Next Game", "game"), ("Sim 1 Week", "week"), ("Sim 30 Days", "month")]
        if league.calendar.phase == "Regular Season" and league.days_to_deadline() > 1:
            options.append(("Sim to the Last Day Before the Trade Deadline", "deadline"))
        options.append(("Sim the Rest of the Regular Season", "season"))
        for i, (label, _) in enumerate(options, start=1):
            print(f"{i}. {label}")
        print(f"{len(options) + 1}. Back")
        choice = input("Enter your choice: ")
        if choice == str(len(options) + 1):
            return
        if choice.isdigit() and 1 <= int(choice) <= len(options):
            label, mode = options[int(choice) - 1]
            if mode == "season" and input("\nSimulate the rest of the regular season? (y/n): ").lower() != 'y':
                continue
            if league.sim_crosses_deadline(mode):
                deadline = league.calendar.trade_deadline.strftime("%B %d")
                print(f"\nThis simulation would pass the trade deadline ({deadline}). Trading closes until the next Draft.")
                if league.days_to_deadline() > 1:
                    answer = input("Sim to the last day before the deadline instead? (y = yes, n = sim past it anyway, c = cancel): ").lower()
                    if answer == "c":
                        continue
                    if answer == "y":
                        mode = "deadline"
                elif input("Today is the last day to trade. Sim past the deadline? (y/n): ").lower() != "y":
                    continue
            league.sim_regular_season(mode)
        else:
            print("Invalid choice. Please enter a valid choice")
    if league.calendar.phase == "Playoffs":
        league.display_standings()

# Handles the playoffs: the user can play one day, one round, up to the Finals, or the whole thing
def playoffs_menu(league):
    if league.calendar.phase != "Playoffs":
        print("\nThe playoffs are not currently open.")
        print(f"Current phase: {league.calendar.phase}")
        return
    if league.playoffs is None:
        league.start_playoffs()
        league.playoffs.display_seeds()
    while True:
        playoffs = league.playoffs
        if playoffs.is_complete:
            while league.calendar.phase == "Playoffs":
                league.advance_day()
            print(f"\nPlayoffs complete! Phase advanced to: {league.calendar.phase}")
            return
        title(f"Playoffs | {playoffs.current_round_name} | {league.calendar.current_date.strftime('%b %d')}")
        series = playoffs.series_for(league.user_team)
        if series:
            print(f"Your series: {series.team1.team_name} vs {series.team2.team_name} | {series.score_text()}")
        else:
            print("Your team is not in the playoffs right now.")
        print("1. Sim 1 Game (a day of games)")
        print("2. Sim to End of Round")
        print("3. Sim to the Finals")
        print("4. Sim Entire Playoffs")
        print("5. View Bracket")
        print("6. View Seeds")
        print("7. Back")
        choice = input("Enter your choice: ")
        if choice == '1':
            league.sim_playoffs("game")
        elif choice == '2':
            league.sim_playoffs("round")
        elif choice == '3':
            league.sim_playoffs("finals")
        elif choice == '4':
            league.sim_playoffs("all")
        elif choice == '5':
            playoffs.display_bracket()
        elif choice == '6':
            playoffs.display_seeds()
        elif choice == '7':
            return
        else:
            print("Invalid choice. Please enter a valid choice")

# Displays the main menu and handles user input for all game actions.
# ---------------------------------------------------------------------------
# Main menu
# ---------------------------------------------------------------------------
WIDTH = 56

# A section title, used at the top of each screen: "--- Title ---"
def title(text):
    print(f"\n--- {text} ---")

# What happens next on the calendar, for the main menu header
def next_milestone(league):
    cal = league.calendar
    upcoming = {"Regular Season": ("Trade deadline", cal.trade_deadline), "Trade Deadline": ("Playoffs start", cal.playoffs_start),
                "Playoffs": ("Draft", cal.draft_date), "Draft": ("Free agency opens", cal.free_agency_start),
                "Free Agency": ("New season", cal.season_end)}
    label, day = upcoming[cal.phase]
    return f"Next: {label}, {day.strftime('%b %d')}"

# The header at the top of the main menu: team, date, record and what is coming up
def print_header(league):
    team = league.user_team
    cal = league.calendar
    print("\n" + "=" * WIDTH)
    print(f" {team.team_name.upper()}  |  {team.wins}-{team.losses}")
    print(f" {cal.current_date.strftime('%B %d, %Y')}  |  {cal.phase}  |  {league.difficulty}")
    print(f" {next_milestone(league)}  |  Payroll ${team.total_payroll() / 1_000_000:.1f}M")
    print("=" * WIDTH)
    notice = contracts_banner(league)
    if notice:
        print(f" {notice}")
    if league.calendar.phase in ("Draft", "Free Agency") and team.roster_count() < MIN_ROSTER:
        print(f" ROSTER: {team.roster_count()} players. You need at least {MIN_ROSTER} before the season starts.")

# The draft: runs it, then the user settles every expired contract before free agency can open
def draft_menu(league):
    if not league.draft_done:
        league.run_draft()
    if resolve_contracts(league):
        try:
            while league.calendar.phase == "Draft":
                league.advance_day()
        except ContractsPending:
            print("\nYou still have contracts to decide.")
        else:
            print(f"\nDraft complete! Phase advanced to: {league.calendar.phase}")
    else:
        print("\nFree agency stays closed until you decide on every player whose contract has run out. Choose Draft and Contracts to continue.")

# The main action for the current phase: what the user does to move the game forward
def phase_action(league):
    phase = league.calendar.phase
    if phase in ("Regular Season", "Trade Deadline"):
        return "Simulate Games", lambda: simulate_menu(league)
    if phase == "Playoffs":
        return "Playoffs", lambda: playoffs_menu(league)
    if phase == "Draft":
        return ("Draft and Contracts" if league.expired_players(league.user_team) or not league.draft_done else "Contracts and Free Agency"), lambda: draft_menu(league)
    return "Free Agency", lambda: free_agency_day(league)

# Displays the main menu and handles user input for all game actions.
def main_menu(league):
    while True:
        league.expire_offers()
        print_header(league)
        play_label, play_action = phase_action(league)
        offers = f" ({len(league.pending_offers)} offers)" if league.pending_offers and is_trading_open(league) else ""
        trades = f"Trades{offers}" if is_trading_open(league) else "Trades (closed until the draft)"
        print(f"1. {play_label}")
        print(f"2. {trades}")
        print("3. View: rosters, standings, stats, history")
        print("4. Save / Load Game")
        print("5. Exit")
        choice = input("Enter your choice: ")
        if choice == '1':
            play_action()
        elif choice == '2':
            trade_menu(league)
        elif choice == '3':
            view_menu(league)
        elif choice == '4':
            league = save_load_menu(league)
        elif choice == '5':
            if input("Save before exiting? (y/n): ").lower() == 'y':
                save_game_prompt(league)
            print("Exiting the game. Goodbye!")
            break
        else:
            print("Invalid choice. Please enter 1-5.")


# ---------------------------------------------------------------------------
# Box scores and player stats
# ---------------------------------------------------------------------------

# One team's half of a box score
def print_box_team(box, team, score):
    print(f"\n{team.team_name} - {score}")
    print(f"{'Player':<22} {'POS':<4} {'MIN':>4} {'PTS':>4} {'REB':>4} {'AST':>4} {'STL':>4} {'BLK':>4} {'TO':>3} {'FG':>6} {'3P':>6} {'FT':>6}")
    print("-" * 82)
    lines = sorted(box.lines[team.team_id], key=lambda pl: pl[1].min, reverse=True)
    totals = StatLine()
    for player, line in lines:
        totals.add_game(line)
        name = f"{player.player_first[0]}. {player.player_last}"
        print(f"{name:<22} {player.position:<4} {line.min:>4.0f} {line.pts:>4} {line.reb:>4} {line.ast:>4} {line.stl:>4} {line.blk:>4} {line.tov:>3} "
              f"{str(line.fgm) + '-' + str(line.fga):>6} {str(line.tpm) + '-' + str(line.tpa):>6} {str(line.ftm) + '-' + str(line.fta):>6}")
    print("-" * 82)
    print(f"{'Team':<22} {'':<4} {totals.min:>4.0f} {totals.pts:>4} {totals.reb:>4} {totals.ast:>4} {totals.stl:>4} {totals.blk:>4} {totals.tov:>3} "
          f"{str(totals.fgm) + '-' + str(totals.fga):>6} {str(totals.tpm) + '-' + str(totals.tpa):>6} {str(totals.ftm) + '-' + str(totals.fta):>6}")

def display_box_score(box):
    print(f"\nFinal: {box.away.team_name} {box.away_score}, {box.home.team_name} {box.home_score}" + (" (OT)" if box.overtimes == 1 else f" ({box.overtimes}OT)" if box.overtimes > 1 else ""))
    print_box_team(box, box.away, box.away_score)
    print_box_team(box, box.home, box.home_score)

# Lets the user pick one of their team's recent games and see its box score
def box_scores_menu(league):
    user = league.user_team
    games = [(g.date.strftime('%b %d'), g.box) for g in league.get_team_schedule(user) if g.box is not None]
    if league.playoffs is not None:
        series_list = [s for rnd in league.playoffs.rounds for s in rnd if s.involves(user)]
        for series in series_list:
            for i, box in enumerate(series.boxes, start=1):
                games.append((f"{series.round_name} G{i}", box))
    if not games:
        print("\nNo games have been played yet.")
        return
    recent = games[-10:]
    while True:
        print("\nRecent games (newest last):")
        for i, (label, box) in enumerate(recent, start=1):
            result = "W" if box.winner is user else "L"
            where = "vs" if box.home is user else "@"
            opponent = box.away if box.home is user else box.home
            print(f"{i}. {label} | {result} {box.score_text()} {where} {opponent.team_name}")
        print(f"{len(recent) + 1}. Back")
        choice = input("Enter your choice: ")
        if choice.isdigit() and 1 <= int(choice) <= len(recent):
            display_box_score(recent[int(choice) - 1][1])
        elif choice == str(len(recent) + 1):
            return
        else:
            print("Invalid choice. Please enter a valid choice")

# Season averages for every player on a team
def display_team_stats(league, team):
    print(f"\n{team.team_name} - Season Stats (per game)")
    print(f"{'Player':<22} {'POS':<4} {'GP':>3} {'MPG':>5} {'PPG':>5} {'RPG':>5} {'APG':>5} {'SPG':>4} {'BPG':>4} {'TOV':>4} {'FG%':>5} {'3P%':>5} {'FT%':>5}")
    print("-" * 88)
    for player in sorted(team.roster, key=lambda p: p.season_stats.per_game("pts"), reverse=True):
        st = player.season_stats
        name = f"{player.player_first[0]}. {player.player_last}"
        if st.games == 0:
            print(f"{name:<22} {player.position:<4} {0:>3}")
            continue
        print(f"{name:<22} {player.position:<4} {st.games:>3} {st.per_game('min'):>5.1f} {st.per_game('pts'):>5.1f} {st.per_game('reb'):>5.1f} {st.per_game('ast'):>5.1f} "
              f"{st.per_game('stl'):>4.1f} {st.per_game('blk'):>4.1f} {st.per_game('tov'):>4.1f} "
              f"{st.pct('fgm', 'fga') * 100:>5.1f} {st.pct('tpm', 'tpa') * 100:>5.1f} {st.pct('ftm', 'fta') * 100:>5.1f}")

LEADER_CATEGORIES = [("Points", "pts"), ("Rebounds", "reb"), ("Assists", "ast"), ("Steals", "stl"), ("Blocks", "blk")]

# Top ten players in a stat per game. Players need at least a third of the games played so far to qualify.
def stat_leaders(league, field, count=10):
    rostered = [(p, t) for t in league.teams for p in t.roster]
    most_games = max((p.season_stats.games for p, _ in rostered), default=0)
    minimum = max(1, most_games // 3)
    eligible = [(p, t) for p, t in rostered if p.season_stats.games >= minimum]
    eligible.sort(key=lambda pt: pt[0].season_stats.per_game(field), reverse=True)
    return eligible[:count]

def display_stat_leaders(league):
    while True:
        print("\nStat Leaders (per game)")
        for i, (label, _) in enumerate(LEADER_CATEGORIES, start=1):
            print(f"{i}. {label}")
        print(f"{len(LEADER_CATEGORIES) + 1}. Back")
        choice = input("Enter your choice: ")
        if choice.isdigit() and 1 <= int(choice) <= len(LEADER_CATEGORIES):
            label, field = LEADER_CATEGORIES[int(choice) - 1]
            leaders = stat_leaders(league, field)
            if not leaders:
                print("\nNo games have been played yet.")
                continue
            print(f"\n{label} per game")
            print("-" * 60)
            for rank, (player, team) in enumerate(leaders, start=1):
                st = player.season_stats
                print(f"{rank:>2}. {player.player_first} {player.player_last:<16} {team.team_name:<20} {st.per_game(field):>5.1f}  ({st.games} GP)")
        elif choice == str(len(LEADER_CATEGORIES) + 1):
            return
        else:
            print("Invalid choice. Please enter a valid choice")


# ---------------------------------------------------------------------------
# Payroll and luxury tax
# ---------------------------------------------------------------------------
def display_payroll(league):
    print(f"\nSalary cap: ${SALARY_CAP:,} | Luxury tax line: ${TAX_LINE:,} | Tax rate: ${TAX_RATE:.2f} per $1 over the line")
    print(f"{'Team':<22} {'Payroll':>13} {'Dead Cap':>11} {'Total':>13}  Status")
    print("-" * 90)
    for team in sorted(league.teams, key=lambda t: t.total_payroll(), reverse=True):
        total = team.total_payroll()
        if total > TAX_LINE:
            status = f"Over the tax line by ${total - TAX_LINE:,}"
        elif total > SALARY_CAP:
            status = f"Over the cap by ${total - SALARY_CAP:,}"
        else:
            status = f"Cap space ${SALARY_CAP - total:,}"
        marker = " *" if team is league.user_team else ""
        print(f"{team.team_name + marker:<22} {team.active_payroll():>13,} {team.dead_cap:>11,} {total:>13,}  {status}")
    taxed = [t for t in league.teams if t.tax_paid]
    if taxed:
        print("\nLuxury tax paid this season:")
        for team in sorted(taxed, key=lambda t: t.tax_paid, reverse=True):
            print(f"  {team.team_name:<22} ${team.tax_paid:,}")
    if league.tax_history:
        print("\nLuxury tax history (most recent 15):")
        for label, name, total, tax in league.tax_history[-15:]:
            print(f"  {label} | {name:<22} payroll ${total:,} | tax ${tax:,}")


# ---------------------------------------------------------------------------
# Saving and loading
# ---------------------------------------------------------------------------

def describe_save(name, summary):
    team = summary.get("team") or "no team"
    return f"{name} | {team} | Season {summary.get('season', '?')} | {summary.get('phase', '?')} | Record {summary.get('record') or '-'} | saved {summary.get('saved_at', '?').replace('T', ' ')}"

# Saves automatically at the start of each new season. A failed autosave never stops the game.
def autosave(league):
    import RLsave   # imported here because RLsave needs RLleague, which needs this file
    try:
        RLsave.save_game(league, RLsave.save_path("autosave"))
        print("Game autosaved.")
    except RLsave.SaveError as error:
        print(f"Autosave failed: {error}")

# Prints the numbered list of saves. Returns the list.
def show_saves(saves):
    print("\nSaved games:")
    for i, (name, _, summary) in enumerate(saves, start=1):
        print(f"{i}. {describe_save(name, summary)}")
    return saves

# Asks for a save name and writes the save. Type a number to overwrite one of the saves listed. Returns True if the game was saved.
def save_game_prompt(league):
    import RLsave   # imported here because RLsave needs RLleague, which needs this file
    default = f"{league.user_team.team_name} {league.calendar.get_season_label()}" if league.user_team else "my league"
    saves = RLsave.list_saves()
    if saves:
        show_saves(saves)
    entry = input(f"Save name, or a number to overwrite a save above (press Enter for '{default}'): ").strip()
    if entry.isdigit() and saves and 1 <= int(entry) <= len(saves):
        name, path, _ = saves[int(entry) - 1]
        if input(f"Overwrite '{name}'? (y/n): ").lower() != 'y':
            print("Save cancelled.")
            return False
    else:
        name = entry or default
        try:
            path = RLsave.save_path(name)
        except RLsave.SaveError as error:
            print(f"\nCouldn't save: {error}")
            return False
        if os.path.exists(path) and input(f"'{name}' already exists. Overwrite? (y/n): ").lower() != 'y':
            print("Save cancelled.")
            return False
    try:
        RLsave.save_game(league, path)
    except RLsave.SaveError as error:
        print(f"\nCouldn't save: {error}")
        return False
    print(f"\nGame saved as '{name}'.")
    return True

# The list of saves. Pick one to load, rename or delete it. Returns the loaded league, or None when the user goes back.
def load_game_prompt():
    import RLsave   # imported here because RLsave needs RLleague, which needs this file
    while True:
        saves = RLsave.list_saves()
        if not saves:
            print("\nThere are no saved games yet.")
            return None
        show_saves(saves)
        print(f"{len(saves) + 1}. Back")
        choice = input("Enter a number: ")
        if choice == str(len(saves) + 1):
            return None
        if not (choice.isdigit() and 1 <= int(choice) <= len(saves)):
            print("Invalid choice. Please enter a valid choice")
            continue
        name, path, _ = saves[int(choice) - 1]
        print(f"\n{name}")
        print("1. Load")
        print("2. Rename")
        print("3. Delete")
        print("4. Back")
        action = input("Enter your choice: ")
        if action == '1':
            try:
                league = RLsave.load_game(path)
            except RLsave.SaveError as error:
                print(f"\nCouldn't load '{name}': {error}")
                continue
            print(f"\nLoaded '{name}'.")
            return league
        elif action == '2':
            new_name = input("New name: ").strip()
            if not new_name:
                continue
            try:
                RLsave.rename_save(path, new_name)
                print(f"\nRenamed to '{new_name}'.")
            except RLsave.SaveError as error:
                print(f"\n{error}")
        elif action == '3':
            if input(f"Delete '{name}'? This can't be undone. (y/n): ").lower() == 'y':
                try:
                    RLsave.delete_save(path)
                    print(f"\nDeleted '{name}'.")
                except RLsave.SaveError as error:
                    print(f"\n{error}")
        elif action != '4':
            print("Invalid choice. Please enter a valid choice")

# The save/load menu inside a game. Returns the league to keep playing (a different one if the user loaded a save).
def save_load_menu(league):
    while True:
        title("Save / Load")
        print("1. Save Game")
        print("2. Load / Manage Saves")
        print("3. Back")
        choice = input("Enter your choice: ")
        if choice == '1':
            save_game_prompt(league)
        elif choice == '2':
            loaded = load_game_prompt()
            if loaded is not None:
                return loaded
        elif choice == '3':
            return league
        else:
            print("Invalid choice. Please enter a valid choice")

# The first screen: start a new game or continue a saved one. Returns the league to play.
def start_screen(new_league_factory):
    while True:
        print("\n" + "=" * WIDTH + "\n ROWE LEAGUE\n" + "=" * WIDTH)
        print("1. New Game")
        print("2. Load / Manage Saves")
        print("3. Quit")
        choice = input("Enter your choice: ")
        if choice == '1':
            league = new_league_factory()
            display_teams(league)
            return league
        elif choice == '2':
            loaded = load_game_prompt()
            if loaded is not None:
                return loaded
        elif choice == '3':
            return None
        else:
            print("Invalid choice. Please enter a valid choice")
