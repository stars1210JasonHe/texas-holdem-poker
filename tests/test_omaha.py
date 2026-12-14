"""Omaha (2 hole + 3 board) evaluation and PLO bot equity: poker_engine/omaha.py."""
import itertools
import math
import random

import pytest

from poker_engine.hand_evaluator import HandEvaluator, HandRank
from poker_engine.omaha import (FULL_DECK, canonical_hole, compare_omaha, describe_omaha, eval5_value,
                                evaluate_omaha, best_omaha_hand, int_to_card, omaha_value, omaha_value_ints,
                                plo_equity_vs_known, plo_equity_vs_random, plo_preflop_equity, value_to_hand)

RANKS = '23456789TJQKA'
SUITS = 'hdcs'  # same order as omaha._SUIT_INDEX: hearts 0, diamonds 1, clubs 2, spades 3


def ints(s):
    return [(RANKS.index(s[i]) + 2) * 4 + SUITS.index(s[i + 1]) for i in range(0, len(s), 2)]


def cards(s):
    return [int_to_card(c) for c in ints(s)]


def pk_str(card_ints):
    return ''.join(RANKS[(c >> 2) - 2] + SUITS[c & 3] for c in card_ints)


# ---------- hand cases ----------

def test_board_flush_with_one_suited_hole_card_is_not_a_flush():
    board = cards('AhKh7h4h2c')
    assert evaluate_omaha(cards('QhJs9d3c'), board)[0] != HandRank.FLUSH
    assert evaluate_omaha(cards('QhJs9d3c'), cards('AhKh7h4h2h'))[0] != HandRank.FLUSH  # five on board, still no
    assert HandEvaluator.evaluate_hand(cards('QhJs9d3c'), board)[0] == HandRank.FLUSH  # hold'em rules would say yes
    assert evaluate_omaha(cards('QhJh9d3c'), board) == (HandRank.FLUSH, [14, 13, 12, 11, 7])  # two suited: flush


def test_four_to_a_straight_on_board_plus_one_hole_card_is_not_a_straight():
    board = cards('9c8d7h6s2c')
    assert evaluate_omaha(cards('ThAdKsQc'), board)[0] != HandRank.STRAIGHT
    assert HandEvaluator.evaluate_hand(cards('ThAdKsQc'), board)[0] == HandRank.STRAIGHT
    assert evaluate_omaha(cards('ThJdKsQc'), board) == (HandRank.STRAIGHT, [11])  # T J + 9 8 7


def test_quads_on_board_do_not_give_quads():
    board = cards('9c9d9h9s2c')
    assert evaluate_omaha(cards('AhKd3s4c'), board) == (HandRank.THREE_OF_A_KIND, [9, 14, 13])
    assert HandEvaluator.evaluate_hand(cards('AhKd3s4c'), board)[0] == HandRank.FOUR_OF_A_KIND
    assert evaluate_omaha(cards('AhAd3s4c'), board) == (HandRank.FULL_HOUSE, [9, 14])
    assert describe_omaha(cards('AhKd3s4c'), board) == '三条9'


def test_two_plus_three_beats_a_hand_that_needs_one_plus_four():
    board = cards('AhKhQhJh2c')
    royal_in_holdem = cards('Th3c4d5s')   # Th + four board hearts = royal flush in hold'em, nothing in Omaha
    nines = cards('9s9d3h8d')
    assert HandEvaluator.evaluate_hand(royal_in_holdem, board)[0] == HandRank.ROYAL_FLUSH
    # Omaha: Th + one of 3/4/5 with three board cards -> no straight (T-A needs the J too), no flush, no pair
    assert evaluate_omaha(royal_in_holdem, board) == (HandRank.HIGH_CARD, [14, 13, 12, 10, 5])
    assert evaluate_omaha(nines, board) == (HandRank.PAIR, [9, 14, 13, 12])
    assert compare_omaha(royal_in_holdem, nines, board) == -1
    assert compare_omaha(nines, royal_in_holdem, board) == 1


def test_two_plus_three_beats_one_plus_four_when_one_plus_four_is_the_only_big_hand():
    board = cards('AhKhQh7h2c')
    one_heart = cards('Jh3c4d5s')     # hold'em: Jh + four board hearts = flush; Omaha: needs 2 hearts, has 1
    two_pair = cards('Kd7d3c8s')      # K + 7 hole with K + 7 board: two pair
    assert HandEvaluator.evaluate_hand(one_heart, board)[0] == HandRank.FLUSH
    assert evaluate_omaha(one_heart, board) == (HandRank.HIGH_CARD, [14, 13, 12, 11, 5])
    assert evaluate_omaha(two_pair, board) == (HandRank.TWO_PAIR, [13, 7, 14])
    assert compare_omaha(two_pair, one_heart, board) == 1
    assert compare_omaha(one_heart, two_pair, board) == -1
    assert omaha_value(two_pair, board) > omaha_value(one_heart, board)


def test_best_hand_uses_exactly_two_hole_and_three_board_cards():
    hole, board = cards('AsAhKsKh'), cards('Qs7d2cJs9s')
    (rank, kickers), five = best_omaha_hand(hole, board)
    assert rank == HandRank.FLUSH
    assert len(five) == 5 and sum(c in hole for c in five) == 2 and sum(c in board for c in five) == 3


def test_partial_board_and_bad_input():
    assert evaluate_omaha(cards('AsAhKsKh'), cards('Ad7d2c'))[0] == HandRank.THREE_OF_A_KIND  # flop: 6 x 1 combos
    with pytest.raises(ValueError):
        evaluate_omaha(cards('AsAh'), cards('Ad7d2c9h3s'))  # a 2-card NLHE hand must not slip through
    with pytest.raises(ValueError):
        evaluate_omaha(cards('AsAhKsKh'), cards('Ad7d'))
    with pytest.raises(ValueError):
        evaluate_omaha(cards('AsAhKsKh'), cards('As7d2c'))  # duplicate card


def test_lookup_table_has_every_hand_class_once():
    # 7462 distinct 5-card hand classes; fewer would mean the settlement key merges different hands
    from poker_engine import omaha
    assert len(omaha._INT_TO_HAND) - 1 == 7462


def test_fast_value_equals_settlement_value():
    rng = random.Random(5)
    for _ in range(1500):
        d = rng.sample(FULL_DECK, 9)
        h, b = d[:4], d[4:]
        assert list(value_to_hand(omaha_value_ints(h, b))) == list(evaluate_omaha([int_to_card(c) for c in h],
                                                                                   [int_to_card(c) for c in b]))


# ---------- differential against PokerKit ----------

DIFF_DEALS = 10_000


def _holdem_rule_value(hole, board):
    """any 5 of the 9 cards: what a hold'em evaluator would do with 4 hole cards (used only as a discriminating cell)"""
    return max(eval5_value(five) for five in itertools.combinations(hole + board, 5))


def run_pokerkit_differential(n=DIFF_DEALS, seed=20261214):
    from pokerkit import OmahaHoldemHand
    rng = random.Random(seed)
    sign = lambda x: (x > 0) - (x < 0)
    counts = {'deals': 0, 'settlement_mismatch': 0, 'fast_mismatch': 0, 'ties': 0, 'p1': 0, 'p2': 0,
              'holdem_rule_differs': 0}
    for _ in range(n):
        d = rng.sample(FULL_DECK, 13)
        h1, h2, b = d[:4], d[4:8], d[8:]
        pk1 = OmahaHoldemHand.from_game(pk_str(h1), pk_str(b))
        pk2 = OmahaHoldemHand.from_game(pk_str(h2), pk_str(b))
        pk = 1 if pk1 > pk2 else -1 if pk1 < pk2 else 0
        ours = compare_omaha([int_to_card(c) for c in h1], [int_to_card(c) for c in h2], [int_to_card(c) for c in b])
        fast = sign(omaha_value_ints(h1, b) - omaha_value_ints(h2, b))
        holdem = sign(_holdem_rule_value(h1, b) - _holdem_rule_value(h2, b))
        counts['deals'] += 1
        counts['settlement_mismatch'] += ours != pk
        counts['fast_mismatch'] += fast != pk
        counts['holdem_rule_differs'] += holdem != pk
        counts[{1: 'p1', -1: 'p2', 0: 'ties'}[pk]] += 1
    return counts


def test_matches_pokerkit_omaha_on_10000_deals():
    pytest.importorskip('pokerkit')
    c = run_pokerkit_differential()
    print(f'Omaha vs PokerKit: {c}')
    assert c['deals'] >= 10_000
    assert c['settlement_mismatch'] == 0 and c['fast_mismatch'] == 0
    assert c['ties'] > 0  # ties were exercised
    # the comparison can see the 2 + 3 rule: an evaluator using any 5 of 9 cards disagrees on many deals
    assert c['holdem_rule_differs'] > 100


# ---------- equity ----------

def test_river_nuts_equity_is_exactly_one():
    r = plo_equity_vs_random(cards('JhTh4s5s'), cards('AhKhQh2c3d'), 3, iterations=300, rng=random.Random(1))
    assert r['equity'] == 1.0 and r['stderr'] == 0.0 and r['win'] == 1.0


def _pokerkit_exact_vs_known(h1, h2, board):
    """Exact heads-up equity of h1 by enumerating every runout, scored by PokerKit's evaluator."""
    from pokerkit import OmahaHoldemHand
    known = set(h1 + h2 + board)
    deck = [c for c in FULL_DECK if c not in known]
    total = 0.0
    n = 0
    for extra in itertools.combinations(deck, 5 - len(board)):
        full = pk_str(board + list(extra))
        a = OmahaHoldemHand.from_game(pk_str(h1), full)
        b = OmahaHoldemHand.from_game(pk_str(h2), full)
        total += 1.0 if a > b else 0.0 if a < b else 0.5
        n += 1
    return total / n, n


@pytest.mark.parametrize('h1, h2, board', [
    ('AsAhKdKc', 'JhTh9s8s', 'Qh7h2d'),      # overpair vs wrap + flush draw, flop: 820 runouts
    ('AsAhKsKh', '9d8d7c6c', 'Td5c2s'),      # flop: 820 runouts
    ('AsAhKdKc', 'JhTh9s8s', 'Qh7h2d3c'),    # turn: 40 runouts
])
def test_heads_up_all_in_exact_matches_pokerkit_enumeration(h1, h2, board):
    pytest.importorskip('pokerkit')
    ref, n = _pokerkit_exact_vs_known(ints(h1), ints(h2), ints(board))
    ours = plo_equity_vs_known(cards(h1), [cards(h2)], cards(board), max_boards=10_000)
    print(f'{h1} vs {h2} on {board}: ours {ours:.6f} PokerKit exact {ref:.6f} over {n} runouts')
    assert abs(ours - ref) < 1e-12


def test_known_hands_sampled_runouts_within_standard_error_of_exact():
    h1, h2, board = cards('AsAhKdKc'), [cards('JhTh9s8s')], cards('Qh7h2d')
    exact = plo_equity_vs_known(h1, h2, board, max_boards=10_000)
    sampled = plo_equity_vs_known(h1, h2, board, max_boards=400, rng=random.Random(9))  # 400 < 820 -> sampling
    se = math.sqrt(exact * (1 - exact) / 400)
    assert abs(sampled - exact) <= 4 * se, (sampled, exact, se)


# Reference equities computed with PokerKit 0.7.8 calculate_equities (OmahaHoldemHand, random opponents dealt from
# an empty range), 40 000 samples each, random.seed(12345); generator kept outside the repo, values copied here.
POKERKIT_REFS = [
    # (hole, board, opponents, pokerkit equity, pokerkit samples)
    ('AsAhKsKh', '', 1, 0.70435, 40_000),           # AAKK double-suited vs 1 random, preflop
    ('AsAhKsKh', '', 2, 0.5468458, 40_000),         # vs 2 random, preflop
    ('AsAhKsKh', 'Qs7d2c', 1, 0.6708875, 40_000),   # flop
    ('9h8h7d6d', 'Th5c2s', 1, 0.282375, 40_000),    # rundown on a flop it missed
]


@pytest.mark.parametrize('hole, board, opponents, ref, ref_n', POKERKIT_REFS)
def test_equity_vs_random_matches_pokerkit_reference(hole, board, opponents, ref, ref_n):
    r = plo_equity_vs_random(cards(hole), cards(board), opponents, iterations=40_000, rng=random.Random(11))
    tol = 4 * math.sqrt(r['stderr'] ** 2 + 0.25 / ref_n)
    print(f'{hole} {board or "preflop"} vs {opponents}: ours {r["equity"]:.4f} +- {r["stderr"]:.4f}, '
          f'PokerKit {ref:.4f}, tol {tol:.4f}')
    assert abs(r['equity'] - ref) <= tol


def test_equity_vs_random_live_pokerkit_check():
    """Small live run so the comparison does not depend only on stored numbers."""
    pytest.importorskip('pokerkit')
    from pokerkit import Card as PC, Deck, OmahaHoldemHand
    from pokerkit.analysis import calculate_equities
    random.seed(777)
    n = 1500
    ref = calculate_equities(([list(PC.parse('9h8h7d6d'))], [[]]), list(PC.parse('Th5c2s')), 4, 5, Deck.STANDARD,
                             (OmahaHoldemHand,), sample_count=n)[0]
    r = plo_equity_vs_random(cards('9h8h7d6d'), cards('Th5c2s'), 1, iterations=20_000, rng=random.Random(12))
    tol = 4 * math.sqrt(r['stderr'] ** 2 + 0.25 / n)
    print(f'live: ours {r["equity"]:.4f}, PokerKit {ref:.4f} ({n} samples), tol {tol:.4f}')
    assert abs(r['equity'] - ref) <= tol


def test_preflop_equity_cached_per_suit_class():
    assert canonical_hole(cards('AsAhKsKh')) == canonical_hole(cards('AhAsKhKs'))
    assert canonical_hole(cards('AsAhKsKh')) != canonical_hole(cards('AsAhKdKc'))
    a = plo_preflop_equity(cards('AsAhKsKh'), 1)
    assert a == plo_preflop_equity(cards('AdAcKdKc'), 1)   # same class, same cached number
    assert 0.65 < a < 0.76                                 # PokerKit reference ~0.70, SE ~0.6% at 6000 iterations
    assert plo_preflop_equity(cards('AsAhKsKh'), 3) < a
