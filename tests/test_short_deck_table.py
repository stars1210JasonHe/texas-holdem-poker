"""Short Deck at the table: forced bets (every player antes + button blind), action order, settlement
through the variant's evaluator, deck, and the game_mode guard."""
import contextlib
import io
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poker_engine.card import Card, Rank, Suit  # noqa: E402
from poker_engine.player import Player, PlayerAction as A, PlayerStatus  # noqa: E402
from poker_engine.table import Table, GameStage  # noqa: E402
from poker_engine.variant import Variant  # noqa: E402

ANTE, BUTTON_BLIND = 10, 20


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def make(n, variant=Variant.SHORT_DECK, chips=None):
    t = Table('t', 't', ANTE, BUTTON_BLIND, 9, 1000, variant=variant)
    ps = [Player(f'p{i}', f'P{i}', 1000) for i in range(n)]
    for p in ps:
        quiet(t.add_player, p)
    if chips:
        for p, c in zip(ps, chips):
            p.chips = c
    assert quiet(t.start_new_hand)
    return t, ps


def act(t, p, action, amount=0):
    assert t.get_current_player() is p, (t.get_current_player().id if t.get_current_player() else None, p.id)
    r = quiet(t.process_player_action, p.id, action, amount)
    assert r['success'], r
    return r


def C(text):
    rank = {r.symbol: r for r in Rank}
    rank['T'] = Rank.TEN
    suit = {'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS, 's': Suit.SPADES}
    return [Card(suit[x[-1]], rank[x[:-1]]) for x in text.split()]


def test_every_player_antes_and_the_button_posts_the_button_blind():
    t, (a, b, c, d) = make(4)
    assert a.is_dealer
    assert t.pot == 4 * ANTE + BUTTON_BLIND
    assert [p.total_bet for p in (a, b, c, d)] == [ANTE + BUTTON_BLIND, ANTE, ANTE, ANTE]
    assert t.current_bet == BUTTON_BLIND
    assert [p.current_bet for p in (a, b, c, d)] == [BUTTON_BLIND, 0, 0, 0]   # antes are dead money
    assert not any(p.is_small_blind or p.is_big_blind for p in (a, b, c, d))
    assert len(t.deck.cards) == 36 - 4 * 2
    assert all(card.rank.numeric_value >= 6 for p in (a, b, c, d) for card in p.hole_cards)


def test_preflop_starts_left_of_button_and_button_has_the_option():
    t, (a, b, c, d) = make(4)
    act(t, b, A.CALL)
    act(t, c, A.CALL)
    act(t, d, A.CALL)
    assert t.get_current_player() is a          # button blind still has the option
    act(t, a, A.CHECK)
    assert t.game_stage == GameStage.FLOP
    assert t.get_current_player() is b          # post-flop: left of the button first
    assert t.pot == 4 * ANTE + 4 * BUTTON_BLIND


def test_heads_up_non_button_acts_first_on_every_street():
    t, (a, b) = make(2)
    assert a.is_dealer and t.get_current_player() is b
    act(t, b, A.CALL)
    act(t, a, A.CHECK)
    assert t.game_stage == GameStage.FLOP and t.get_current_player() is b


def test_min_bet_and_min_raise_follow_the_button_blind():
    t, (a, b, c) = make(3)
    assert t.min_raise_to() == 2 * BUTTON_BLIND
    act(t, b, A.RAISE, 60)
    assert t.min_raise_to() == 100


def test_short_ante_goes_all_in_and_chips_are_conserved():
    t, (a, b, c) = make(3, chips=[1000, 5, 1000])
    assert b.status == PlayerStatus.ALL_IN and b.total_bet == 5
    assert t.pot == 5 + 2 * ANTE + BUTTON_BLIND
    start = 1000 + 5 + 1000
    act(t, c, A.CALL)
    act(t, a, A.CHECK)
    guard = 0
    while t.game_stage != GameStage.FINISHED and guard < 10:
        guard += 1
        p = t.get_current_player()
        if p is None:
            quiet(t.process_game_flow)
            continue
        act(t, p, A.CHECK)
    assert t.game_stage == GameStage.FINISHED
    assert a.chips + b.chips + c.chips == start


def _showdown(variant, hole_a, hole_b, board):
    t, (a, b) = make(2, variant=variant)
    a.hole_cards, b.hole_cards = C(hole_a), C(hole_b)
    t.community_cards = C(board)
    info = quiet(t._determine_winner)
    return info['winners'][0]['player_id'], {sp['player_id']: sp['hand_name'] for sp in info['showdown_players']}


def test_settlement_uses_the_variant_ranking():
    # P0 trips (7s), P1 straight (9-K): Short Deck default -> trips win; Hold'em -> straight wins
    sd, names = _showdown(Variant.SHORT_DECK, '7s 7h', 'Js Qd', '7d 9c Th Kc 6s')
    assert sd == 'p0' and names == {'p0': '三条', 'p1': '顺子'}
    nl, _ = _showdown(Variant.NLHE, '7s 7h', 'Js Qd', '7d 9c Th Kc 6s')
    assert nl == 'p1'
    classic = Variant.SHORT_DECK.with_options(straight_beats_trips=True)
    assert _showdown(classic, '7s 7h', 'Js Qd', '7d 9c Th Kc 6s')[0] == 'p1'
    # flush (P0) vs full house (P1) on a shared board
    assert _showdown(Variant.SHORT_DECK, 'Kh 8h', '9s 9d', 'Kd Ks 9h 6h Th')[0] == 'p0'
    assert _showdown(Variant.NLHE, 'Kh 8h', '9s 9d', 'Kd Ks 9h 6h Th')[0] == 'p1'


def test_game_mode_ante_is_nlhe_only():
    with pytest.raises(ValueError):
        Table('t', 't', 10, 20, 9, 1000, game_mode='ante', variant=Variant.SHORT_DECK)
    Table('t', 't', 10, 20, 9, 1000, game_mode='ante')   # still allowed for NLHE


def test_table_state_tells_the_client_the_variant():
    t, _ = make(3)
    v = t.get_table_state()['variant']
    assert v['name'] == 'short_deck' and v['hole_cards'] == 2 and v['min_rank'] == 6 and v['deck_size'] == 36
    ranks = sorted(t.variant.ranks)          # the 36-card deck itself (was read through the removed card tracker)
    assert len(ranks) == 9 and ranks[0] == 6 and 2 not in ranks and t.variant.deck_size == 4 * len(ranks) == 36
