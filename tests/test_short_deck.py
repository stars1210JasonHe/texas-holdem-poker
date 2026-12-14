"""Short Deck (6+): evaluators checked against PokerKit, plus hand-written rule cases.

PokerKit 0.7.8's ShortDeckHoldemHand ranks a STRAIGHT ABOVE TRIPS (classic order; its lookup adds
trips, then straight, then full house, flush, ...) and has no switch for it. To check the SixPlus order
(trips above straight, our default) the test builds the same lookup with those two lines swapped.
Both of our orders are compared: classic against PokerKit as shipped, SixPlus against the swapped lookup.
Both of our evaluators are compared: settlement (hand_evaluator) and bots (equity.eval7_short_deck).

SD_HANDS (default 10 000) random 2-player spots: two hole pairs + a 5-card board from the 36-card deck.
"""
import os
import random
import sys
from collections import Counter
from dataclasses import dataclass

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from pokerkit import ShortDeckHoldemHand  # noqa: E402
from pokerkit.hands import CombinationHand  # noqa: E402
from pokerkit.lookups import Label, Lookup, ShortDeckHoldemLookup  # noqa: E402
from pokerkit.utilities import RankOrder  # noqa: E402

from poker_engine.card import Card, Deck, Rank, Suit  # noqa: E402
from poker_engine.equity import cards_to_ints, eval7_short_deck  # noqa: E402
from poker_engine.hand_evaluator import HandRank, ShortDeckEvaluator, ShortDeckClassicEvaluator  # noqa: E402
from poker_engine.variant import Variant  # noqa: E402

N = int(os.environ.get('SD_HANDS', '10000'))


@dataclass
class SixPlusShortDeckLookup(Lookup):
    """PokerKit's ShortDeckHoldemLookup with trips moved above the straight (SixPlus order)."""
    rank_order = RankOrder.SHORT_DECK_HOLDEM

    def _add_entries(self) -> None:
        self._add_multisets(Counter({1: 5}), (False,), Label.HIGH_CARD)
        self._add_multisets(Counter({2: 1, 1: 3}), (False,), Label.ONE_PAIR)
        self._add_multisets(Counter({2: 2, 1: 1}), (False,), Label.TWO_PAIR)
        self._add_straights(5, (False,), Label.STRAIGHT)                                   # swapped
        self._add_multisets(Counter({3: 1, 1: 2}), (False,), Label.THREE_OF_A_KIND)       # swapped
        self._add_multisets(Counter({3: 1, 2: 1}), (False,), Label.FULL_HOUSE)
        self._add_multisets(Counter({1: 5}), (True,), Label.FLUSH)
        self._add_multisets(Counter({4: 1, 1: 1}), (False,), Label.FOUR_OF_A_KIND)
        self._add_straights(5, (True,), Label.STRAIGHT_FLUSH)


class SixPlusShortDeckHand(CombinationHand):
    lookup = SixPlusShortDeckLookup()
    low = False
    card_count = 5


PK_RANK = {6: '6', 7: '7', 8: '8', 9: '9', 10: 'T', 11: 'J', 12: 'Q', 13: 'K', 14: 'A'}
PK_SUIT = {Suit.HEARTS: 'h', Suit.DIAMONDS: 'd', Suit.CLUBS: 'c', Suit.SPADES: 's'}
SD_DECK = list(Deck(Variant.SHORT_DECK.ranks).cards)


def pk(cards):
    return ''.join(PK_RANK[c.rank.numeric_value] + PK_SUIT[c.suit] for c in cards)


def sign(x):
    return (x > 0) - (x < 0)


def C(text):
    """'As 6h 7d' -> [Card]"""
    rank = {r.symbol: r for r in Rank}
    rank['T'] = Rank.TEN
    suit = {'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS, 's': Suit.SPADES}
    return [Card(suit[t[-1]], rank[t[:-1]]) for t in text.split()]


def _agreement(straight_beats_trips):
    settle = ShortDeckClassicEvaluator if straight_beats_trips else ShortDeckEvaluator
    hand_cls = ShortDeckHoldemHand if straight_beats_trips else SixPlusShortDeckHand
    rng = random.Random(7 if straight_beats_trips else 8)
    n = settle_dis = bot_dis = 0
    by_label = Counter()      # which PokerKit hand classes met in a decided pair (shows the cells were hit)
    for _ in range(N):
        cards = rng.sample(SD_DECK, 9)
        a, b, board = cards[:2], cards[2:4], cards[4:]
        ha = hand_cls.from_game(pk(a), pk(board))
        hb = hand_cls.from_game(pk(b), pk(board))
        truth = (ha > hb) - (ha < hb)
        ours = settle.compare_hands(settle.evaluate_hand(a, board), settle.evaluate_hand(b, board))
        ea = eval7_short_deck(cards_to_ints(a + board), straight_beats_trips)
        eb = eval7_short_deck(cards_to_ints(b + board), straight_beats_trips)
        bot = (ea > eb) - (ea < eb)
        settle_dis += ours != truth
        bot_dis += bot != truth
        if truth:
            by_label[frozenset((ha.entry.label.name, hb.entry.label.name))] += 1
        n += 1
    return n, settle_dis, bot_dis, by_label


@pytest.mark.parametrize('straight_beats_trips', [False, True], ids=['sixplus_trips_over_straight', 'classic_straight_over_trips'])
def test_short_deck_matches_pokerkit(straight_beats_trips):
    n, settle_dis, bot_dis, by_label = _agreement(straight_beats_trips)
    trips_vs_straight = by_label[frozenset(('THREE_OF_A_KIND', 'STRAIGHT'))]
    flush_vs_fh = by_label[frozenset(('FLUSH', 'FULL_HOUSE'))]
    print(f'\nstraight_beats_trips={straight_beats_trips}: {n} spots; settlement disagrees {settle_dis}, '
          f'bot eval disagrees {bot_dis}; decided trips-vs-straight pairs {trips_vs_straight}, '
          f'flush-vs-full-house pairs {flush_vs_fh}')
    assert n == N >= 10000 or os.environ.get('SD_HANDS')
    assert settle_dis == 0 and bot_dis == 0
    # the two cells where Short Deck differs from Hold'em must actually have been exercised
    assert trips_vs_straight > 0 and flush_vs_fh > 0


# ---------------- hand-written rule cases (both evaluators) ----------------

def settle_cmp(ev, a, b):
    return ev.compare_hands(ev.evaluate_hand(C(a), []), ev.evaluate_hand(C(b), []))


def bot_cmp(a, b, sbt=False):
    ea, eb = eval7_short_deck(cards_to_ints(C(a)), sbt), eval7_short_deck(cards_to_ints(C(b)), sbt)
    return (ea > eb) - (ea < eb)


def test_ace_six_to_nine_is_a_straight():
    rank, kickers = ShortDeckEvaluator.evaluate_hand(C('As 6h 7d 8c 9s'), [])
    assert rank == HandRank.STRAIGHT and kickers == [9]
    assert eval7_short_deck(cards_to_ints(C('As 6h 7d 8c 9s'))) == (4, 9)
    # the lowest straight: loses to 6-7-8-9-T, beats A-high
    assert settle_cmp(ShortDeckEvaluator, 'As 6h 7d 8c 9s', '6s 7h 8d 9c Ts') == -1
    assert bot_cmp('As 6h 7d 8c 9s', '6s 7h 8d 9c Ts') == -1
    assert settle_cmp(ShortDeckEvaluator, 'As 6h 7d 8c 9s', 'Ah Kd Qc Js 9h') == 1
    # A-6-7-8-9 suited is a straight flush (9 high), not a royal flush
    assert ShortDeckEvaluator.evaluate_hand(C('Ah 6h 7h 8h 9h'), [])[0] == HandRank.STRAIGHT_FLUSH
    assert eval7_short_deck(cards_to_ints(C('Ah 6h 7h 8h 9h'))) == (9, 9)


def test_five_low_wheel_does_not_exist():
    # The cards 2-5 are not in the deck; even if handed them, the short-deck evaluator must not see A-2-3-4-5.
    assert ShortDeckEvaluator.evaluate_hand(C('As 2h 3d 4c 5s'), [])[0] == HandRank.HIGH_CARD
    assert not ShortDeckEvaluator._is_straight([14, 5, 4, 3, 2])[0]
    deck = Deck(Variant.SHORT_DECK.ranks)
    assert len(deck.cards) == 36 and min(c.rank.numeric_value for c in deck.cards) == 6


def test_flush_beats_full_house():
    for ev in (ShortDeckEvaluator, ShortDeckClassicEvaluator):
        assert settle_cmp(ev, '6h 8h 9h Jh Kh', 'As Ah Ad Ks Kh') == 1
    assert bot_cmp('6h 8h 9h Jh Kh', 'As Ah Ad Ks Kh') == 1
    # shared board: one player makes a flush, the other a full house; the flush wins the pot
    board = C('Kd Ks 9h 6h Th')
    flush, boat = C('Kh 8h'), C('9s 9d')
    ev = ShortDeckEvaluator
    hf, hb = ev.evaluate_hand(flush, board), ev.evaluate_hand(boat, board)
    assert hf[0] == HandRank.FLUSH and hb[0] == HandRank.FULL_HOUSE
    assert ev.compare_hands(hf, hb) == 1
    assert eval7_short_deck(cards_to_ints(flush + board)) > eval7_short_deck(cards_to_ints(boat + board))


def test_trips_beat_straight_by_default_and_switch_flips_it():
    assert Variant.SHORT_DECK.straight_beats_trips is False
    assert settle_cmp(ShortDeckEvaluator, '7s 7h 7d Kc As', '9s Th Jd Qc Ks') == 1
    assert bot_cmp('7s 7h 7d Kc As', '9s Th Jd Qc Ks') == 1
    classic = Variant.SHORT_DECK.with_options(straight_beats_trips=True)
    assert classic.evaluator is ShortDeckClassicEvaluator
    assert settle_cmp(classic.evaluator, '7s 7h 7d Kc As', '9s Th Jd Qc Ks') == -1
    assert bot_cmp('7s 7h 7d Kc As', '9s Th Jd Qc Ks', True) == -1


def test_nlhe_rules_unaffected_by_short_deck_classes():
    from poker_engine.hand_evaluator import HandEvaluator
    assert HandEvaluator.evaluate_hand(C('As 2h 3d 4c 5s'), [])[0] == HandRank.STRAIGHT
    assert settle_cmp(HandEvaluator, '6h 8h 9h Jh Kh', 'As Ah Ad Ks Kh') == -1   # Hold'em: FH > flush
