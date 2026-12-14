"""Gate (a): Variant.NLHE evaluators are unchanged from ffdf949.

Reference = frozen copies of ffdf949's poker_engine/hand_evaluator.py and equity.py in tests/reference/.
On DIFF_HANDS (default 100 000) seeded random 7-card hands, for BOTH evaluators:
  - settlement (hand_evaluator): (HandRank, kickers) identical, and compare_hands(old) == compare_hands(new)
    on consecutive pairs;
  - bots (equity.eval7 via Variant.NLHE.bot_eval): identical tuples and identical pair comparisons.
Plus the equity functions that took a variant parameter: identical results with identical RNG seeds.
"""
import importlib.util
import os
import random
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from poker_engine.card import Card, Rank, Suit  # noqa: E402
from poker_engine.variant import Variant  # noqa: E402
from poker_engine import equity as new_eq  # noqa: E402
from poker_engine.table import Table  # noqa: E402

N = int(os.environ.get('DIFF_HANDS', '100000'))


def _load_reference(filename, modname):
    # loaded as poker_engine.<modname> so its relative import `from .card import ...` resolves
    spec = importlib.util.spec_from_file_location(f'poker_engine.{modname}', os.path.join(HERE, 'reference', filename))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


old_he = _load_reference('hand_evaluator_ffdf949.py', '_ref_hand_evaluator_ffdf949')
old_eq = _load_reference('equity_ffdf949.py', '_ref_equity_ffdf949')
NEW_HE = Table('d', 'd').evaluator       # what a default table settles with
NEW_EVAL7 = Variant.NLHE.bot_eval        # what NLHE bots use

DECK = [Card(s, r) for s in Suit for r in Rank]


def _hands(n, seed):
    rng = random.Random(seed)
    for _ in range(n):
        yield rng.sample(DECK, 7)


def test_settlement_evaluator_identical_to_ffdf949():
    assert NEW_HE.__name__ == 'HandEvaluator'
    diffs, cmp_diffs, prev_old, prev_new, n = [], [], None, None, 0
    for cards in _hands(N, 1):
        o = old_he.HandEvaluator.evaluate_hand(cards[:2], cards[2:])
        w = NEW_HE.evaluate_hand(cards[:2], cards[2:])
        if (o[0].value, o[1]) != (w[0].value, w[1]):
            diffs.append((cards, o, w))
        if prev_old is not None:
            # old comparison runs on old results, new on new results: two independent pipelines
            if old_he.HandEvaluator.compare_hands(o, prev_old) != NEW_HE.compare_hands(w, prev_new):
                cmp_diffs.append(cards)
        prev_old, prev_new = o, w
        n += 1
    print(f'settlement: compared {n} hands, rank diffs {len(diffs)}, comparison diffs {len(cmp_diffs)}')
    assert n == N
    assert not diffs, diffs[:3]
    assert not cmp_diffs, cmp_diffs[:3]


def test_bot_evaluator_identical_to_ffdf949():
    diffs, cmp_diffs, prev_old, prev_new, n = 0, 0, None, None, 0
    for cards in _hands(N, 2):
        ints = new_eq.cards_to_ints(cards)
        o = old_eq.eval7(ints)
        w = NEW_EVAL7(ints)
        diffs += o != w
        if prev_old is not None:
            cmp_diffs += ((o > prev_old) - (o < prev_old)) != ((w > prev_new) - (w < prev_new))
        prev_old, prev_new = o, w
        n += 1
    print(f'bot eval7: compared {n} hands, tuple diffs {diffs}, comparison diffs {cmp_diffs}')
    assert n == N and diffs == 0 and cmp_diffs == 0


def test_equity_functions_identical_to_ffdf949():
    rng = random.Random(3)
    spots = 0
    for _ in range(150):
        cards = rng.sample(DECK, 9)
        hole, board = cards[:2], cards[2:2 + rng.choice([0, 3, 4, 5])]
        opps = rng.randint(1, 5)
        seed = rng.randrange(10 ** 9)
        o = old_eq.equity_vs_random(hole, board, opps, 200, rng=random.Random(seed))
        w = new_eq.equity_vs_random(hole, board, opps, 200, rng=random.Random(seed))
        w2 = new_eq.equity_vs_random(hole, board, opps, 200, rng=random.Random(seed), variant=Variant.NLHE)
        assert o == w == w2, (hole, board, opps)
        opp_holes = [cards[7:9]]
        board3 = cards[2:5]
        o = old_eq.equity_vs_known(hole, opp_holes, board3, rng=random.Random(seed))
        w = new_eq.equity_vs_known(hole, opp_holes, board3, rng=random.Random(seed), variant=Variant.NLHE)
        assert o == w
        spots += 1
    for hole in ([DECK[12], DECK[25]], [DECK[0], DECK[1]], [DECK[5], DECK[44]]):
        for k in (1, 3):
            assert old_eq.preflop_equity(hole, k) == new_eq.preflop_equity(hole, k, Variant.NLHE)
    print(f'equity functions: {spots} spots identical')


if __name__ == '__main__':
    sys.exit(pytest.main([__file__, '-q', '-s']))
