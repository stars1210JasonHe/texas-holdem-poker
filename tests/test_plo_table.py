"""Pot-Limit Omaha at the table: 4 hole cards, Omaha settlement (exactly 2 hole + 3 board), action order,
and pot-limit betting for humans (strict: over-limit rejected) and bots (clamped), all-in capped at the limit."""
import contextlib
import io
import os
import sys
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.card import Card, Deck, Rank, Suit  # noqa: E402
from poker_engine.hand_evaluator import HandEvaluator  # noqa: E402
from poker_engine.player import Player, PlayerAction as A, PlayerStatus  # noqa: E402
from poker_engine import pot_limit  # noqa: E402
from poker_engine.table import Table, GameStage  # noqa: E402
from poker_engine.variant import Variant  # noqa: E402

SB, BB = 10, 20


def quiet(fn, *a, **k):
    with contextlib.redirect_stdout(io.StringIO()):
        return fn(*a, **k)


def make(n, chips=None, players=None):
    t = Table('t', 't', SB, BB, 9, 1000, variant=Variant.PLO)
    ps = players or [Player(f'p{i}', f'P{i}', 1000) for i in range(n)]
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


def reject(t, p, action, amount):
    assert t.get_current_player() is p
    before = (p.chips, p.current_bet, t.pot, t.current_bet)
    r = quiet(t.process_player_action, p.id, action, amount)
    assert not r['success'], r
    assert (p.chips, p.current_bet, t.pot, t.current_bet) == before   # a rejected action changes nothing
    return r['message']


def C(text):
    rank = {r.symbol: r for r in Rank}
    rank['T'] = Rank.TEN
    suit = {'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS, 's': Suit.SPADES}
    return [Card(suit[x[-1]], rank[x[:-1]]) for x in text.split()]


class FixedBot(Bot):
    """A bot that always requests the same action (to drive the table's non-strict bot path)."""

    def __init__(self, pid, request):
        super().__init__(pid, pid.upper(), 1000, BotLevel.BEGINNER)
        self.request = request

    def decide_action(self, game_state):
        return self.request


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(time, 'sleep', lambda s: None)


# ---------------- variant basics ----------------

def test_plo_table_deals_four_hole_cards_from_a_52_card_deck():
    t, ps = make(4)
    assert all(len(p.hole_cards) == 4 for p in ps)
    assert len(t.deck.cards) == 52 - 4 * 4
    v = t.get_table_state()['variant']
    assert v['name'] == 'plo' and v['hole_cards'] == 4 and v['deck_size'] == 52 and v['betting'] == 'pot_limit'
    assert v['forced_bets'] == 'blinds'
    assert t.evaluator.__name__ == 'OmahaEvaluator'
    # blinds exactly as NLHE: dealer P0, SB P1, BB P2
    assert ps[1].is_small_blind and ps[2].is_big_blind and t.pot == SB + BB and t.current_bet == BB


# ---------------- settlement ----------------

def test_scripted_hand_pays_the_omaha_winner_where_holdem_would_pay_the_other_player():
    # Board has four hearts. P0 holds ONE heart (Ah): hold'em -> ace-high flush; Omaha (2 hole + 3 board) -> no
    # flush, ace high. P1 holds 8c 8d: trips 8s under both rules. Omaha: P1 wins. Hold'em: P0 wins.
    hole_a, hole_b, board = C('Ah Jc 9d 3s'), C('8c 8d 4s 6c'), C('Kh Qh 8h 5h 2c')
    assert HandEvaluator.compare_hands(HandEvaluator.evaluate_hand(hole_a, board),
                                       HandEvaluator.evaluate_hand(hole_b, board)) > 0   # hold'em: P0
    from pokerkit import OmahaHoldemHand                                                  # independent: P1
    assert OmahaHoldemHand.from_game('8c8d4s6c', 'KhQh8h5h2c') > OmahaHoldemHand.from_game('AhJc9d3s', 'KhQh8h5h2c')

    t, (a, b) = make(2)
    a.hole_cards, b.hole_cards = hole_a, hole_b
    used = set(hole_a + hole_b + board)
    t.deck.cards = [c for c in Deck().cards if c not in used] + list(reversed(board))   # pop() deals from the end
    last = None
    guard = 0
    while t.game_stage != GameStage.FINISHED and guard < 20:
        guard += 1
        p = t.get_current_player()
        last = act(t, p, A.CALL if p.current_bet < t.current_bet else A.CHECK)
    assert t.community_cards == board
    assert last['hand_complete']
    assert b.chips == 1000 + BB and a.chips == 1000 - BB          # P1 wins the 40 pot (P0's 20 net)
    names = {sp['player_id']: sp['hand_name'] for sp in last['showdown_info']['showdown_players']}
    assert names == {'p0': '高牌', 'p1': '三条'}


# ---------------- action order ----------------

def test_four_handed_action_order_is_clockwise_like_nlhe_and_participants_include_everyone():
    t, (a, b, c, d) = make(4)
    assert a.is_dealer and b.is_small_blind and c.is_big_blind
    assert t._participants() == [a, b, c, d]
    saved = t.hand_players
    t.hand_players = []                     # as after a server restart: inferred from who holds 4 cards
    assert t._participants() == [a, b, c, d]
    t.hand_players = saved

    assert t.get_current_player() is d      # UTG
    act(t, d, A.RAISE, 70)
    assert t.get_current_player() is a      # the bet passes clockwise to the next seat
    act(t, a, A.CALL)
    assert t.get_current_player() is b
    act(t, b, A.CALL)
    assert t.get_current_player() is c
    act(t, c, A.CALL)
    assert t.game_stage == GameStage.FLOP
    assert t.get_current_player() is b      # post-flop: left of the button
    act(t, b, A.CHECK)
    assert t.get_current_player() is c
    act(t, c, A.BET, 100)
    assert t.get_current_player() is d
    act(t, d, A.FOLD)
    assert t.get_current_player() is a
    act(t, a, A.RAISE, 300)
    assert t.get_current_player() is b      # re-raise: action continues clockwise, not back to the start
    act(t, b, A.FOLD)
    assert t.get_current_player() is c
    act(t, c, A.CALL)
    assert t.game_stage == GameStage.TURN and t.get_current_player() is c


# ---------------- pot limit: humans ----------------

def test_preflop_pot_raise_is_seventy_and_min_raise_rule_is_unchanged():
    t, (a, b, c, d) = make(4)
    assert t.get_table_state()['max_raise_to'] == 70          # 20 + (30 + 20): 3.5 big blinds
    msg = reject(t, d, A.RAISE, 71)
    assert '70' in msg and '底池限注' in msg
    act(t, d, A.RAISE, 70)
    assert t.min_raise_to() == 120                            # min raise unchanged: 70 + last raise 50
    assert t.get_current_player() is a
    assert t.get_table_state()['max_raise_to'] == 240         # 70 + (100 + 70)
    assert '120' in reject(t, a, A.RAISE, 119)
    reject(t, a, A.RAISE, 241)
    act(t, a, A.RAISE, 240)
    assert a.current_bet == 240 and a.chips == 760


def test_pot_100_facing_50_max_raise_to_is_250_through_the_table():
    t, (a, b) = make(2)                     # heads-up: a = button/SB acts first preflop, b first post-flop
    act(t, a, A.RAISE, 50)
    act(t, b, A.CALL)
    assert t.game_stage == GameStage.FLOP and t.pot == 100
    assert t.get_table_state()['max_raise_to'] == 100        # opening bet on an empty street: the pot
    reject(t, b, A.BET, 101)
    act(t, b, A.BET, 50)
    assert t.get_current_player() is a
    assert pot_limit.max_raise_to(100, [50], 0) == 250        # the plan's example, pure function
    assert t.get_table_state()['max_raise_to'] == 250         # the same number from the table
    msg = reject(t, a, A.RAISE, 251)
    assert '250' in msg
    act(t, a, A.RAISE, 250)
    assert a.current_bet == 250 and t.pot == 400


def test_human_all_in_over_the_limit_becomes_a_pot_sized_raise():
    t, (a, b, c, d) = make(4)
    r = act(t, d, A.ALL_IN)
    assert r['action'] == 'raise' and d.current_bet == 70 and d.chips == 930
    assert d.status == PlayerStatus.PLAYING


def test_all_in_under_the_limit_is_still_a_real_all_in():
    t, (a, b, c, d) = make(4, chips=[1000, 1000, 1000, 55])
    r = act(t, d, A.ALL_IN)
    assert r['action'] == 'all_in' and d.current_bet == 55 and d.chips == 0
    assert d.status == PlayerStatus.ALL_IN


def test_no_limit_tables_are_untouched_by_the_cap():
    t = Table('t', 't', SB, BB, 9, 1000)
    ps = [Player(f'p{i}', f'P{i}', 1000) for i in range(4)]
    for p in ps:
        quiet(t.add_player, p)
    quiet(t.start_new_hand)
    assert 'max_raise_to' not in t.get_table_state()
    act(t, ps[3], A.RAISE, 500)                               # far above any pot limit: legal in no-limit
    assert ps[3].current_bet == 500


# ---------------- pot limit: bots ----------------

def test_bot_over_limit_raise_request_is_clamped_to_the_pot(no_sleep):
    bot = FixedBot('bot', (A.RAISE, 100000))
    human = Player('h', 'H', 1000)
    t, _ = make(2, players=[bot, human])                     # bot = button/SB, first to act preflop
    assert t.get_current_player() is bot
    quiet(t.process_bot_actions)
    assert bot.current_bet == 60 and bot.chips == 940          # 20 + (30 + 10)
    assert bot.status == PlayerStatus.PLAYING
    assert t.get_current_player() is human


def test_bot_all_in_request_over_the_limit_is_capped(no_sleep):
    bot = FixedBot('bot', (A.ALL_IN, 1000))
    human = Player('h', 'H', 1000)
    t, _ = make(2, players=[bot, human])
    quiet(t.process_bot_actions)
    assert bot.current_bet == 60 and bot.chips == 940 and bot.status == PlayerStatus.PLAYING


def test_bot_game_state_carries_the_cap():
    bot = FixedBot('bot', (A.CHECK, 0))
    t, _ = make(2, players=[bot, Player('h', 'H', 1000)])
    gs = t._bot_game_state(bot)
    assert gs['max_raise_to'] == 60 and gs['variant'] is Variant.PLO
