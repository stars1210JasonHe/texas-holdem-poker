"""PLO bots use the Omaha equity on every path (PLAN Phase 2: a bot fed hold'em numbers or equity 0.0 for 4 cards
"plays" but proves nothing).

For every bot level x every street, decide_action on a real PLO table must:
  - call at least one PLO function (plo_equity_vs_random / plo_equity_vs_known / plo_preflop_equity /
    OmahaEvaluator.evaluate_hand);
  - never reach the hold'em scorers with a 4-card hand (equity.eval7, HandEvaluator.evaluate_hand);
  - never fall back to _fallback_strategy (decide_action swallows exceptions into it, so an exception in a PLO
    path would otherwise look like a normal decision).
Plus: the equity numbers for 4 cards are the Omaha ones, not 0.0.
"""
import contextlib
import io
import os
import random
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from poker_engine import equity, omaha  # noqa: E402
from poker_engine.bot import Bot, BotLevel  # noqa: E402
from poker_engine.card import Card, Rank, Suit  # noqa: E402
from poker_engine.hand_evaluator import HandEvaluator  # noqa: E402
from poker_engine.table import Table  # noqa: E402
from poker_engine.variant import Variant  # noqa: E402


def C(text):
    rank = {r.symbol: r for r in Rank}
    rank['T'] = Rank.TEN
    suit = {'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS, 's': Suit.SPADES}
    return [Card(suit[x[-1]], rank[x[:-1]]) for x in text.split()]


@pytest.fixture
def spies(monkeypatch):
    calls = {'plo': [], 'holdem': [], 'fallback': 0}

    def wrap_plo(mod, name):
        orig = getattr(mod, name)

        def f(*a, **k):
            calls['plo'].append(name)
            return orig(*a, **k)
        monkeypatch.setattr(mod, name, f)

    for name in ('plo_equity_vs_random', 'plo_equity_vs_known', 'plo_preflop_equity'):
        wrap_plo(omaha, name)
    orig_omaha_eval = omaha.OmahaEvaluator.evaluate_hand.__func__

    def omaha_eval(cls, hole, board):
        calls['plo'].append('OmahaEvaluator.evaluate_hand')
        return orig_omaha_eval(cls, hole, board)
    monkeypatch.setattr(omaha.OmahaEvaluator, 'evaluate_hand', classmethod(omaha_eval))

    orig_eval7 = equity.eval7

    def eval7(cards):
        calls['holdem'].append('eval7')
        return orig_eval7(cards)
    monkeypatch.setattr(equity, 'eval7', eval7)
    orig_he = HandEvaluator.__dict__['evaluate_hand'].__func__

    def he_eval(cls, hole, board):
        if len(hole) == 4:
            calls['holdem'].append('HandEvaluator.evaluate_hand')
        return orig_he(cls, hole, board)
    monkeypatch.setattr(HandEvaluator, 'evaluate_hand', classmethod(he_eval))

    orig_fb = Bot._fallback_strategy

    def fallback(self, gs):
        calls['fallback'] += 1
        return orig_fb(self, gs)
    monkeypatch.setattr(Bot, '_fallback_strategy', fallback)
    return calls


def table_at(street, level, facing_bet):
    random.seed(7)
    t = Table('t', 't', 10, 20, 9, 1000, variant=Variant.PLO)
    bots = [Bot(f'b{i}', f'B{i}', 1000, level) for i in range(3)]
    with contextlib.redirect_stdout(io.StringIO()):
        for b in bots:
            t.add_player(b)
        t.start_new_hand()
    me = bots[0]
    me.hole_cards = C('Ah As Kh Ks')                # a strong hand, so value paths (bet/raise) are reached too
    bots[1].hole_cards = C('7c 8d 2s 3h')
    bots[2].hole_cards = C('Jc Td 9s 6h')
    t.community_cards = C('Ad 9h 4c 2d 7s')[:{'pre_flop': 0, 'flop': 3, 'turn': 4, 'river': 5}[street]]
    if street != 'pre_flop':
        for p in bots:
            p.current_bet = 0
        t.current_bet = 0
    if facing_bet:
        bots[1].current_bet = t.current_bet = max(t.current_bet, 0) + 60
    else:
        me.current_bet = t.current_bet
    return t, me


@pytest.mark.parametrize('level', list(BotLevel))
@pytest.mark.parametrize('street', ['pre_flop', 'flop', 'turn', 'river'])
@pytest.mark.parametrize('facing_bet', [False, True])
def test_every_bot_path_uses_omaha_equity(spies, level, street, facing_bet):
    t, me = table_at(street, level, facing_bet)
    with contextlib.redirect_stdout(io.StringIO()):
        action, amount = me.decide_action(t._bot_game_state(me))
    assert spies['fallback'] == 0, (level, street)
    assert spies['plo'], f'{level.value} {street}: no PLO function called'
    assert not spies['holdem'], (level, street, spies['holdem'])


def test_omaha_equity_numbers_reach_the_bots_not_zero():
    aakk = C('Ah As Kh Ks')
    v = Variant.PLO
    pre = equity.preflop_equity(aakk, 1, v)
    assert 0.6 < pre < 0.8, pre                             # AAKK double-suited vs one random PLO hand ~0.70
    assert pre == omaha.plo_preflop_equity(aakk, 1, omaha.BOT_PREFLOP_ITERATIONS)
    flop = C('Ad 9h 4c')
    r1 = equity.equity_vs_random(aakk, flop, 2, 2000, random.Random(1), variant=v)
    r2 = omaha.plo_equity_vs_random(aakk, flop, 2, 2000, random.Random(1))
    assert r1 == r2 and r1['equity'] > 0.5
    known = equity.equity_vs_known(aakk, [C('7c 8d 2s 3h')], flop, variant=v)
    assert known == omaha.plo_equity_vs_known(aakk, [C('7c 8d 2s 3h')], flop)
    assert 0.5 < known < 1.0
    bot = Bot('b', 'B', 1000, BotLevel.INTERMEDIATE)
    bot.hole_cards = aakk
    bot.variant = v
    assert bot._improved_monte_carlo(flop, 1, 500) > 0.5
    assert bot._preflop_win_rate(1) == pre and bot._evaluate_preflop_hand() > 0
    with pytest.raises(ValueError):
        v.bot_eval                                           # no hold'em scorer exists for Omaha


def test_analysis_win_probability_uses_omaha():
    t = Table('t', 't', 10, 20, 9, 1000, variant=Variant.PLO)
    bots = [Bot(f'b{i}', f'B{i}', 1000) for i in range(2)]
    with contextlib.redirect_stdout(io.StringIO()):
        for b in bots:
            t.add_player(b)
        t.start_new_hand()
    bots[0].hole_cards = C('Ah As Kh Ks')
    bots[1].hole_cards = C('7c 8d 2s 3h')
    t.community_cards = C('Ad 9h 4c')
    wp = t.calculate_win_probability('b0', simulations=2000)
    assert wp is not None and wp['win'] > 0.5
