"""tests/bench_variant_levels.py extensions: side specs for EXPERT, reset depth, and the all-in EV adjustment
(reported only)."""
import os
import random
import time
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import bench_variant_levels as bench  # noqa: E402
from poker_engine.bot import BotLevel  # noqa: E402
from poker_engine.card import Card, Rank, Suit  # noqa: E402
from poker_engine import expert_tables  # noqa: E402


@pytest.fixture(autouse=True)
def _restore_sleep(monkeypatch):
    """run_chunk replaces time.sleep with a no-op for the whole process (it is meant for worker processes). Put the
    real one back afterwards, or later tests that wait with time.sleep (the browser tests) stop waiting."""
    monkeypatch.setattr(time, 'sleep', time.sleep)


def test_side_specs():
    b = bench.make_bot('a', 'A', 'expert/switch=20', 200)
    assert b.bot_level == BotLevel.EXPERT and b.expert_switch_bb == 20.0 and b.chips == 200
    b = bench.make_bot('a', 'A', 'expert/permuted=7', 200)
    assert b.expert_tables.permutation == expert_tables.permutation(7)
    assert bench.make_bot('a', 'A', 'advanced', 200).bot_level == BotLevel.ADVANCED
    for bad in ('advanced/switch=20', 'expert/foo=1'):
        with pytest.raises(ValueError):
            bench.make_bot('a', 'A', bad, 200)


def _c(rank, suit):
    return Card(suit, rank)


def test_allin_ev_preflop_and_river():
    aa = [_c(Rank.ACE, Suit.SPADES), _c(Rank.ACE, Suit.HEARTS)]
    kk = [_c(Rank.KING, Suit.SPADES), _c(Rank.KING, Suit.HEARTS)]
    ev = bench._allin_ev({'board': [], 'holes': [aa, kk], 'invested': [200, 300]}, 5)
    # AA vs KK (these suits) wins about 82%: EV = (2 * 0.82 - 1) * 200 = +128, sampled with 2000 boards
    assert 115 < ev < 140
    board = [_c(Rank.ACE, Suit.CLUBS), _c(Rank.TWO, Suit.CLUBS), _c(Rank.SEVEN, Suit.DIAMONDS),
             _c(Rank.NINE, Suit.HEARTS), _c(Rank.JACK, Suit.SPADES)]
    assert bench._allin_ev({'board': board, 'holes': [aa, kk], 'invested': [400, 400]}, 5) == 400
    assert bench._allin_ev({'board': board, 'holes': [kk, aa], 'invested': [400, 400]}, 5) == -400
    assert bench._allin_ev(None, 5) is None


def test_chunk_at_short_depth_adjusts_allins_and_keeps_raw():
    r = bench.run_chunk('nlhe', 'expert/switch=20', 'advanced', 12, 3, 0, 10)
    assert len(r['results']) == len(r['adjusted']) == 12
    assert r['chip_errors'] == 0 and r['unfinished'] == 0
    assert r['allin_hands_adjusted'] > 0
    assert r['expert_stats']['a']['pushfold_sb'] == 12          # EXPERT is the SB once per deal
    # deals without an adjusted hand are unchanged
    assert sum(x == y for x, y in zip(r['results'], r['adjusted'])) >= 12 - r['allin_hands_adjusted']
    # the raw results do not depend on the adjustment (same seed, same numbers twice)
    assert bench.run_chunk('nlhe', 'expert/switch=20', 'advanced', 12, 3, 0, 10)['results'] == r['results']


def test_stack_depth_is_applied():
    r100 = bench.run_chunk('nlhe', 'advanced', 'beginner', 4, 9, 0)
    r10 = bench.run_chunk('nlhe', 'advanced', 'beginner', 4, 9, 0, 10)
    assert all(abs(x) <= 20 for x in r10['results'])            # nobody can lose more than 10 bb per hand
    assert r100['results'] != r10['results']
