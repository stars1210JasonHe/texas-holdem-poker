"""An exception during settlement must not leave the table stuck (README known limitation, fixed 2026-12-14).
Before: the table stayed in SHOWDOWN with the pot unpaid; voting, restart and start_hand could not recover it.
Now every chip goes back (each player gets exactly what they had before the hand) and the hand ends."""
import contextlib, io

import pytest

from poker_engine.player import Player, PlayerAction
from poker_engine.table import GameStage, Table

STACKS = [300, 1000, 2500]   # unequal, so the all-ins below build side pots


def play_to_settlement(t):
    with contextlib.redirect_stdout(io.StringIO()):
        assert t.start_new_hand()
        for _ in range(50):
            cur = t.get_current_player()
            if cur is None or not t.hand_in_progress():
                break
            t.process_player_action(cur.id, PlayerAction.ALL_IN)


@pytest.fixture
def table():
    t = Table('t', 't', small_blind=10, big_blind=20, max_players=3, initial_chips=1000)
    for i, s in enumerate(STACKS):
        t.add_player(Player('p%d' % i, 'P%d' % i, s))
    return t


def test_settlement_error_refunds_every_chip_and_ends_the_hand(table, monkeypatch):
    # the inner settlement step raises (on the code before the fix, the only step is _determine_winner)
    inner = '_settle_hand' if hasattr(Table, '_settle_hand') else '_determine_winner'

    def boom(self):
        raise RuntimeError('injected settlement failure')

    monkeypatch.setattr(Table, inner, boom)
    try:
        play_to_settlement(table)
    except RuntimeError:
        pass   # before the fix the error escapes; the assertions below then show the stuck state
    assert table.game_stage == GameStage.FINISHED, table.game_stage
    assert [p.chips for p in table.players] == STACKS
    assert table.pot == 0


def test_normal_settlement_conserves_chips(table):
    # control: the same hand without the error settles normally and conserves the total
    play_to_settlement(table)
    assert table.game_stage == GameStage.FINISHED
    assert sum(p.chips for p in table.players) == sum(STACKS)


def tournament_table():
    from poker_engine.tournament import Tournament
    t = Table('tt', 'tt', small_blind=10, big_blind=20, max_players=3, initial_chips=1000,
              tournament=Tournament(1000, [(10, 20), (20, 40)], 5))
    for i, s in enumerate(STACKS):
        t.add_player(Player('q%d' % i, 'Q%d' % i, s))
    return t


def test_tournament_hand_without_error_busts_players():
    # control: the same tournament hand without the error does bust players and record them
    t = tournament_table()
    play_to_settlement(t)
    assert t.tournament.bust_order, 'no elimination: the restore test below would prove nothing'


def test_error_after_settlement_work_restores_statuses_and_tournament(monkeypatch):
    # the settlement finishes its work (chips paid, BROKE set, eliminations and the winner recorded) and only
    # then raises: everything it changed must be undone, not only chips and pot
    t = tournament_table()
    inner = '_settle_hand' if hasattr(Table, '_settle_hand') else '_determine_winner'
    orig = getattr(Table, inner)

    def late(self):
        orig(self)
        raise RuntimeError('injected failure after settlement')

    monkeypatch.setattr(Table, inner, late)
    try:
        play_to_settlement(t)
    except RuntimeError:
        pass
    assert [p.chips for p in t.players] == [1000, 1000, 1000]   # a tournament starts everyone on its stack
    assert all(p.status.value != 'broke' for p in t.players), [p.status.value for p in t.players]
    assert t.tournament.bust_order == [] and not t.tournament.finished and t.tournament.winner is None


def test_refund_without_recorded_bets_conserves_chips(table, monkeypatch):
    # after a server restart total_bet is not restored (0): the pot must still come back in full
    inner = '_settle_hand' if hasattr(Table, '_settle_hand') else '_determine_winner'

    def boom(self):
        for p in self.players:
            p.total_bet = 0
        raise RuntimeError('injected settlement failure')

    monkeypatch.setattr(Table, inner, boom)
    try:
        play_to_settlement(table)
    except RuntimeError:
        pass
    assert table.game_stage == GameStage.FINISHED
    assert sum(p.chips for p in table.players) == sum(STACKS)
    assert table.pot == 0
