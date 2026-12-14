"""Tournament.to_state / from_state: the checkpoint written to the database at the end of every settled hand."""
import contextlib, io, json, random, time

import pytest

from poker_engine.bot import Bot, BotLevel
from poker_engine.table import Table, GameStage
from poker_engine.tournament import Tournament

SCHEDULE = [(10, 20), (25, 50), (50, 100), (100, 200), (200, 400)]


def quiet(fn, *a, **kw):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **kw)


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', lambda s: None)


def play_until(t, cond, max_hands=200):
    for _ in range(max_hands):
        if cond():
            return True
        if not quiet(t.start_new_hand):
            return False
        guard = 0
        while t.game_stage != GameStage.FINISHED:
            guard += 1
            assert guard < 300
            quiet(t.process_bot_actions)
    return cond()


def test_round_trip_mid_tournament(no_sleep):
    random.seed(3)
    tour = Tournament(300, SCHEDULE, 2)
    t = Table('s', 's', 10, 20, max_players=4, initial_chips=300, tournament=tour)
    for i in range(4):
        quiet(t.add_player, Bot(f'b{i}', f'B{i}', 300, BotLevel.BEGINNER))
    assert play_until(t, lambda: tour.bust_order and tour.hands_played > 2 and not tour.finished)
    state = json.loads(json.dumps(tour.to_state()))   # through JSON, as stored
    back = Tournament.from_state(state)
    assert back.to_state() == tour.to_state()
    assert back.to_dict() == tour.to_dict()
    assert back.blinds_for_hand(back.hands_played + 1) == tour.blinds_for_hand(tour.hands_played + 1)


def test_round_trip_not_started_and_finished(no_sleep):
    fresh = Tournament(500, SCHEDULE, 3)
    assert Tournament.from_state(fresh.to_state()).to_dict() == fresh.to_dict()
    random.seed(5)
    tour = Tournament(200, SCHEDULE, 1)
    t = Table('f', 'f', 10, 20, max_players=3, initial_chips=200, tournament=tour)
    for i in range(3):
        quiet(t.add_player, Bot(f'b{i}', f'B{i}', 200, BotLevel.BEGINNER))
    assert play_until(t, lambda: tour.finished)
    back = Tournament.from_state(json.loads(json.dumps(tour.to_state())))
    assert back.finished and back.winner == tour.winner and back.standings() == tour.standings()


@pytest.mark.parametrize('breakage', ['version', 'bust_not_entrant', 'finished_without_winner', 'schedule'])
def test_corrupt_state_is_refused(breakage):
    tour = Tournament(500, SCHEDULE, 3)
    tour.started = True
    tour.hands_played = 4
    tour.entrants = [{'id': 'a', 'nickname': 'A', 'is_bot': False, 'seat': 0},
                     {'id': 'b', 'nickname': 'B', 'is_bot': True, 'seat': 1},
                     {'id': 'c', 'nickname': 'C', 'is_bot': True, 'seat': 2}]
    tour.bust_order = [{'id': 'c', 'nickname': 'C', 'is_bot': True, 'hand': 3, 'start_chips': 40}]
    state = tour.to_state()
    Tournament.from_state(dict(state))   # the unbroken state loads
    if breakage == 'version':
        state['version'] = 99
    elif breakage == 'bust_not_entrant':
        state['bust_order'] = state['bust_order'] + [{'id': 'zz', 'nickname': 'Z', 'is_bot': True, 'hand': 4,
                                                     'start_chips': 1}]
    elif breakage == 'finished_without_winner':
        state['finished'] = True
    elif breakage == 'schedule':
        state['schedule'] = [[20, 10]]
    with pytest.raises(ValueError):
        Tournament.from_state(state)
