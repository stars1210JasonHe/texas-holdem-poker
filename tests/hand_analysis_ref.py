"""Reference numbers for the hand-analysis panel (static/js/hand_analysis.js), computed in Python.

Shared by tests/test_hand_analysis_reference.py and tests/test_browser_analysis_panel.py.

Panel semantics: on the CURRENT board (no run-out), over every hole hand an opponent can hold from the unseen cards,
count how many my best hand beats (wins) and ties. Two Python references:
  - pokerkit_*: PokerKit's ShortDeckHoldemHand / OmahaHoldemHand / StandardHighHand (independent implementation).
    PokerKit's Short Deck ranks straight > trips; our default (SixPlus) ranks trips > straight.
  - engine_counts: this repo's settlement evaluators (hand_evaluator.ShortDeckEvaluator / omaha.omaha_value_ints),
    a second implementation in a different language from the JS panel.
Cards are strings like 'As', 'Td', '9h'.
"""
import itertools
import random

from pokerkit import OmahaHoldemHand, ShortDeckHoldemHand, StandardHighHand

from poker_engine.card import Card, Rank, Suit
from poker_engine.hand_evaluator import HandEvaluator, HandRank, short_deck_evaluator
from poker_engine import omaha

SUIT_OF = {'s': Suit.SPADES, 'h': Suit.HEARTS, 'd': Suit.DIAMONDS, 'c': Suit.CLUBS}
JS_SUIT = {'s': '♠', 'h': '♥', 'd': '♦', 'c': '♣'}
VALUE_OF = {'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14, **{str(i): i for i in range(2, 10)}}
SYMBOL_OF = {v: k for k, v in VALUE_OF.items()}
RANK_BY_VALUE = {r.numeric_value: r for r in Rank}
SUIT_LETTER = {v: k for k, v in SUIT_OF.items()}

# PokerKit label -> HandRank number used by the panel (PokerKit has no separate royal flush: 9 and 10 merge)
PK_LABEL_TO_RANK = {'High card': 1, 'One pair': 2, 'Two pair': 3, 'Three of a kind': 4, 'Straight': 5,
                    'Flush': 6, 'Full house': 7, 'Four of a kind': 8, 'Straight flush': 9}


def split(s):
    s = s.replace(' ', '')
    return [s[i:i + 2] for i in range(0, len(s), 2)]


def to_card(s):
    return Card(SUIT_OF[s[1]], RANK_BY_VALUE[VALUE_OF[s[0]]])


def card_str(card):
    return SYMBOL_OF[card.rank.numeric_value] + SUIT_LETTER[card.suit]


def to_js(cards):
    return [{'value': VALUE_OF[c[0]], 'suit': JS_SUIT[c[1]]} for c in cards]


def from_js(cards):
    inv = {v: k for k, v in JS_SUIT.items()}
    return [SYMBOL_OF[c['value']] + inv[c['suit']] for c in cards]


def deck(variant):
    lo = 6 if variant == 'short_deck' else 2
    return [SYMBOL_OF[v] + s for s in 'shdc' for v in range(lo, 15)]


def opponents(variant, hole, board):
    """Every opponent hole hand from the unseen cards, in a fixed order."""
    seen = set(hole) | set(board)
    rest = [c for c in deck(variant) if c not in seen]
    k = 4 if variant == 'plo' else 2
    return list(itertools.combinations(rest, k))


def _pk_class(variant):
    return {'short_deck': ShortDeckHoldemHand, 'plo': OmahaHoldemHand, 'nlhe': StandardHighHand}[variant]


def pokerkit_hand(variant, hole, board):
    return _pk_class(variant).from_game(''.join(hole), ''.join(board))


def pokerkit_verdict(variant, hole, opp, board, mine=None):
    """1 / 0 / -1 for my hand vs opp, and both PokerKit labels."""
    a = mine or pokerkit_hand(variant, hole, board)
    b = pokerkit_hand(variant, opp, board)
    v = 1 if a > b else (-1 if a < b else 0)
    return v, a.entry.label.value, b.entry.label.value


def engine_counts(variant, hole, board, straight_beats_trips=False):
    """Exact (wins, ties, total) with this repo's settlement evaluators."""
    opps = opponents(variant, hole, board)
    wins = ties = 0
    if variant == 'plo':
        b = omaha.cards_to_ints([to_card(c) for c in board])
        mine = omaha.omaha_value_ints(omaha.cards_to_ints([to_card(c) for c in hole]), b)
        for o in opps:
            v = omaha.omaha_value_ints(omaha.cards_to_ints([to_card(c) for c in o]), b)
            wins += mine > v
            ties += mine == v
        return wins, ties, len(opps)
    ev = short_deck_evaluator(straight_beats_trips) if variant == 'short_deck' else HandEvaluator
    bc = [to_card(c) for c in board]
    mine = ev.evaluate_hand([to_card(c) for c in hole], bc)
    for o in opps:
        r = ev.compare_hands(mine, ev.evaluate_hand([to_card(c) for c in o], bc))
        wins += r > 0
        ties += r == 0
    return wins, ties, len(opps)


def sample_opponents(variant, hole, board, n, seed):
    rng = random.Random(seed)
    opps = opponents(variant, hole, board)
    return opps if len(opps) <= n else rng.sample(opps, n)
