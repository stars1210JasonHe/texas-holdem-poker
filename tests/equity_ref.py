"""Python reference for the panel's exact showdown equity and outs (static/js/hand_analysis.js, docs/EXPECTED_EQUITY.md).

Written from the definition with this repo's engine evaluators, not from the JS: poker_engine.equity.eval7 (Hold'em)
and eval7_short_deck (Short Deck, both hand orders). Loops run opponent-first (the JS runs board-first).

  exact_counts: every opponent hole hand from the unseen cards (or the given ones) x every remaining board;
                (win, tie, lose) counted over (opponent hand, board) pairs.
  outs_counts:  over the opponent hands that beat me on the current board: (behind, sum), sum = for each of them
                the unseen cards not in his hand after which my hand >= his.
Cards are strings like 'As', 'Td', '9h'.
"""
import itertools
import random
from functools import partial

from poker_engine.equity import eval7, eval7_short_deck

VALUE_OF = {'T': 10, 'J': 11, 'Q': 12, 'K': 13, 'A': 14, **{str(i): i for i in range(2, 10)}}
SUIT_OF = {'h': 0, 'd': 1, 'c': 2, 's': 3}
SYMBOL_OF = {v: k for k, v in VALUE_OF.items()}


def to_int(card):
    return VALUE_OF[card[0]] * 4 + SUIT_OF[card[1]]


def deck(variant):
    lo = 6 if variant == 'short_deck' else 2
    return [SYMBOL_OF[v] + s for s in 'shdc' for v in range(lo, 15)]


def evaluator(variant, straight_beats_trips=False):
    if variant == 'short_deck':
        return partial(eval7_short_deck, straight_beats_trips=straight_beats_trips)
    return eval7


def exact_counts(variant, hole, board, straight_beats_trips=False, opponents=None):
    ev = evaluator(variant, straight_beats_trips)
    seen = set(hole) | set(board) | {c for o in (opponents or []) for c in o}
    unseen = [to_int(c) for c in deck(variant) if c not in seen]
    me, bd = [to_int(c) for c in hole], [to_int(c) for c in board]
    need = 5 - len(bd)
    my_value = {}
    for run in itertools.combinations(unseen, need):
        my_value[run] = ev(me + bd + list(run))
    opps = ([[to_int(c) for c in o] for o in opponents] if opponents
            else [list(o) for o in itertools.combinations(unseen, 2)])
    win = tie = lose = 0
    for o in opps:
        rest = [c for c in unseen if c not in o]
        for run in itertools.combinations(rest, need):
            mine, his = my_value[run], ev(o + bd + list(run))
            if mine > his:
                win += 1
            elif mine == his:
                tie += 1
            else:
                lose += 1
    return win, tie, lose


def outs_counts(variant, hole, board, straight_beats_trips=False, opponents=None):
    ev = evaluator(variant, straight_beats_trips)
    seen = set(hole) | set(board) | {c for o in (opponents or []) for c in o}
    unseen = [to_int(c) for c in deck(variant) if c not in seen]
    me, bd = [to_int(c) for c in hole], [to_int(c) for c in board]
    now = ev(me + bd)
    opps = ([[to_int(c) for c in o] for o in opponents] if opponents
            else [list(o) for o in itertools.combinations(unseen, 2)])
    behind = total = 0
    for o in opps:
        if ev(o + bd) <= now:
            continue
        behind += 1
        for c in unseen:
            if c in o:
                continue
            total += ev(me + bd + [c]) >= ev(o + bd + [c])
    return behind, total


# ---------- the 300 pre-registered spots ----------
SEED = 20261215
STREET_BOARD = {'flop': 3, 'turn': 4, 'river': 5}
# Hold'em 200, Short Deck 100: flop 67 + 33, turn 67 + 33, river 66 + 34. Short Deck alternates the room's hand
# order (trips > straight default, then straight > trips).
PLAN = {'flop': (67, 33), 'turn': (67, 33), 'river': (66, 34)}


def spots():
    rng = random.Random(SEED)
    out = []
    sd = 0
    for street, (n_holdem, n_short) in PLAN.items():
        for variant, n in (('nlhe', n_holdem), ('short_deck', n_short)):
            for _ in range(n):
                cards = rng.sample(deck(variant), 2 + STREET_BOARD[street])
                sbt = False
                if variant == 'short_deck':
                    sbt = sd % 2 == 1
                    sd += 1
                out.append({'street': street, 'variant': variant, 'straight_beats_trips': sbt,
                            'hole': cards[:2], 'board': cards[2:]})
    return out


def reference(spot):
    """Everything the JS must reproduce for one spot (run in a worker process)."""
    args = (spot['variant'], spot['hole'], spot['board'], spot['straight_beats_trips'])
    r = {'counts': exact_counts(*args)}
    r['outs'] = outs_counts(*args) if spot['street'] != 'river' else None
    return r
