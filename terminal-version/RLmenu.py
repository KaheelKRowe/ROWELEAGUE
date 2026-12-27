from RLleague import League
from RLui import main_menu, start_screen

league = start_screen(League)

if league is not None:
    main_menu(league)
