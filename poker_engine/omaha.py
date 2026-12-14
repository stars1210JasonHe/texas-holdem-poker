"""
Pot-Limit Omaha hand evaluation and bot equity.

Omaha rule: a player's hand is made from EXACTLY 2 of their 4 hole cards and EXACTLY 3 of the board cards
(6 x 10 = 60 five-card combinations on a full board). The best of those combinations is the hand.

Two evaluators, same ordering:
- evaluate_omaha(hole, board) -> (HandRank, kickers): for settlement. Runs HandEvaluator._evaluate_cards on each of
  the 60 combinations and keeps the max, so results compare with HandEvaluator.compare_hands exactly like the NLHE
  results the table already compares.
- omaha_value(hole, board) -> int: for Monte Carlo. A lookup table (prime-product key per 5-card rank multiset,
  separate table for flushes) built at import time FROM HandEvaluator._evaluate_cards, so the integer order equals the
  settlement order by construction. Higher int = better hand; equal int = tie.

Bot equity (same return shape as equity.equity_vs_random):
- plo_equity_vs_random(hole, board, num_opponents, iterations)
- plo_equity_vs_known(hole, opponent_holes, board, max_boards)   exact enumeration when the runouts fit
- plo_preflop_equity(hole, num_opponents, iterations)            cached per suit-isomorphic hand
"""

import itertools
import math
import random
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

from .card import Card, Rank, Suit
from .hand_evaluator import HandEvaluator, HandRank

HOLE_CARD_COUNT = 4          # PLO. The evaluator itself works for any hole count >= 2 (see _check).
HOLE_CARDS_USED = 2
BOARD_CARDS_USED = 3

# Defaults a bot uses per decision; callers may pass their own. Measured speed: see WIRING.md.
DEFAULT_ITERATIONS = 1000
DEFAULT_PREFLOP_ITERATIONS = 6000   # same as equity._preflop_equity_cached; cached per suit class
# What the bots use preflop (via equity.preflop_equity). There are ~16k suit classes x opponent counts, so the cache
# rarely hits in play and every miss is paid at decision time: 6000 iterations ~0.15-0.3 s, 2000 a third of that.
# Standard error at 2000 is ~0.011, below the gaps between the bots' preflop thresholds.
BOT_PREFLOP_ITERATIONS = 2000

# ---------- card encoding (same as equity.card_to_int: rank * 4 + suit, rank 2..14) ----------

_SUIT_INDEX = {Suit.HEARTS: 0, Suit.DIAMONDS: 1, Suit.CLUBS: 2, Suit.SPADES: 3}
_INDEX_SUIT = {v: k for k, v in _SUIT_INDEX.items()}
_RANK_BY_VALUE = {r.numeric_value: r for r in Rank}
FULL_DECK = [rank * 4 + suit for rank in range(2, 15) for suit in range(4)]

_PRIMES = {2: 2, 3: 3, 4: 5, 5: 7, 6: 11, 7: 13, 8: 17, 9: 19, 10: 23, 11: 29, 12: 31, 13: 37, 14: 41}
_P = [0] * 60
for _c in FULL_DECK:
    _P[_c] = _PRIMES[_c >> 2]


def card_to_int(card: Card) -> int:
    return card.rank.numeric_value * 4 + _SUIT_INDEX[card.suit]


def cards_to_ints(cards: Sequence[Card]) -> List[int]:
    return [card_to_int(c) for c in cards]


def int_to_card(c: int) -> Card:
    return Card(_INDEX_SUIT[c & 3], _RANK_BY_VALUE[c >> 2])


# ---------- lookup tables built from the settlement evaluator ----------

def _build_tables():
    """
    Every 5-card rank multiset (at most 4 of a rank) -> settlement key, for the non-flush table; every set of 5
    distinct ranks -> settlement key with all five cards in one suit, for the flush table. Keys are then ranked
    into consecutive ints.
    """
    nonflush_keys = {}
    flush_keys = {}
    for ranks in itertools.combinations_with_replacement(range(2, 15), 5):
        if max(ranks.count(r) for r in ranks) > 4:
            continue
        # suits assigned so that no flush is possible (a rank repeats at most 4 times -> suits 0..3 per rank)
        seen = {}
        cards = []
        for r in ranks:
            s = seen.get(r, 0)
            seen[r] = s + 1
            cards.append(Card(_INDEX_SUIT[s], _RANK_BY_VALUE[r]))
        if len(set(ranks)) == 5:
            # five distinct ranks: force a non-flush by putting the first card in another suit
            cards[0] = Card(_INDEX_SUIT[1], _RANK_BY_VALUE[ranks[0]])
            flush_cards = [Card(_INDEX_SUIT[0], _RANK_BY_VALUE[r]) for r in ranks]
            rank, kickers = HandEvaluator._evaluate_cards(flush_cards)
            flush_keys[math.prod(_PRIMES[r] for r in ranks)] = (rank.rank_value, tuple(kickers))
        rank, kickers = HandEvaluator._evaluate_cards(cards)
        nonflush_keys[math.prod(_PRIMES[r] for r in ranks)] = (rank.rank_value, tuple(kickers))

    ordered = sorted(set(nonflush_keys.values()) | set(flush_keys.values()))
    key_to_int = {k: i + 1 for i, k in enumerate(ordered)}
    rank_by_value = {r.rank_value: r for r in HandRank}
    int_to_hand = [None] + [(rank_by_value[k[0]], list(k[1])) for k in ordered]
    nonflush = {p: key_to_int[k] for p, k in nonflush_keys.items()}
    flush = {p: key_to_int[k] for p, k in flush_keys.items()}
    return nonflush, flush, int_to_hand


_NONFLUSH, _FLUSH, _INT_TO_HAND = _build_tables()


def value_to_hand(value: int) -> Tuple[HandRank, List[int]]:
    """Fast int value -> the (HandRank, kickers) tuple the settlement evaluator would return."""
    rank, kickers = _INT_TO_HAND[value]
    return rank, list(kickers)


def eval5_value(cards: Sequence[int]) -> int:
    """Value of exactly 5 cards (ints). Higher is better."""
    a, b, c, d, e = cards
    prod = _P[a] * _P[b] * _P[c] * _P[d] * _P[e]
    s = a & 3
    if (b & 3) == s and (c & 3) == s and (d & 3) == s and (e & 3) == s:
        return _FLUSH[prod]
    return _NONFLUSH[prod]


# ---------- the 2 + 3 rule ----------

def _pair_keys(hole: Sequence[int]):
    """(prime product, suit or -1 when the two cards differ in suit) for each hole pair"""
    return [(_P[a] * _P[b], (a & 3) if (a & 3) == (b & 3) else -1) for a, b in itertools.combinations(hole, 2)]


def _triple_keys(board: Sequence[int]):
    """(prime product, suit or -2 when the three cards are not one suit) for each board triple"""
    return [(_P[x] * _P[y] * _P[z], (x & 3) if (x & 3) == (y & 3) == (z & 3) else -2)
            for x, y, z in itertools.combinations(board, 3)]


def _best_from_keys(pairs, triples) -> int:
    best = 0
    nf, fl = _NONFLUSH, _FLUSH
    for pp, ps in pairs:
        for tp, ts in triples:
            v = fl[pp * tp] if ps == ts else nf[pp * tp]
            if v > best:
                best = v
    return best


def omaha_value_ints(hole: Sequence[int], board: Sequence[int]) -> int:
    return _best_from_keys(_pair_keys(hole), _triple_keys(board))


def _check(hole_cards: Sequence[Card], community_cards: Sequence[Card], hole_count: int = HOLE_CARD_COUNT):
    if len(hole_cards) != hole_count:
        raise ValueError(f'Omaha needs {hole_count} hole cards, got {len(hole_cards)}')
    if not 3 <= len(community_cards) <= 5:
        raise ValueError(f'Omaha needs 3 to 5 board cards, got {len(community_cards)}')
    all_cards = list(hole_cards) + list(community_cards)
    if len(set(all_cards)) != len(all_cards):
        raise ValueError('duplicate card')


def omaha_value(hole_cards: Sequence[Card], community_cards: Sequence[Card]) -> int:
    """Fast comparable value (int, higher is better) of the best 2-hole + 3-board hand."""
    _check(hole_cards, community_cards)
    return omaha_value_ints(cards_to_ints(hole_cards), cards_to_ints(community_cards))


def omaha_combinations(hole_cards: Sequence[Card], community_cards: Sequence[Card]):
    """All (2 hole, 3 board) pairs: 6 x 10 = 60 on a full board."""
    for two in itertools.combinations(hole_cards, HOLE_CARDS_USED):
        for three in itertools.combinations(community_cards, BOARD_CARDS_USED):
            yield list(two), list(three)


def best_omaha_hand(hole_cards: Sequence[Card], community_cards: Sequence[Card]
                    ) -> Tuple[Tuple[HandRank, List[int]], List[Card]]:
    """Settlement: ((HandRank, kickers), the five cards used: 2 hole first, then 3 board)."""
    _check(hole_cards, community_cards)
    best = None
    best_key = None
    best_cards = None
    for two, three in omaha_combinations(hole_cards, community_cards):
        rank, kickers = HandEvaluator._evaluate_cards(two + three)
        key = (rank.rank_value, kickers)
        if best_key is None or key > best_key:
            best_key, best, best_cards = key, (rank, kickers), two + three
    return best, best_cards


def evaluate_omaha(hole_cards: Sequence[Card], community_cards: Sequence[Card]) -> Tuple[HandRank, List[int]]:
    """Settlement value, the same shape as HandEvaluator.evaluate_hand (compare with HandEvaluator.compare_hands)."""
    return best_omaha_hand(hole_cards, community_cards)[0]


class OmahaEvaluator(HandEvaluator):
    """
    Settlement evaluator of a PLO table (Variant.PLO.evaluator): the same interface as HandEvaluator, but
    evaluate_hand applies the Omaha rule (exactly 2 of the 4 hole cards + exactly 3 board cards). Ranking order,
    compare_hands, hand_to_string and strength are the standard ones. Raises ValueError for anything but 4 hole
    cards, so a hold'em hand can never be scored here by mistake.
    """

    @classmethod
    def evaluate_hand(cls, hole_cards: List[Card], community_cards: List[Card]) -> Tuple[HandRank, List[int]]:
        return evaluate_omaha(hole_cards, community_cards)


def compare_omaha(hole1: Sequence[Card], hole2: Sequence[Card], community_cards: Sequence[Card]) -> int:
    """1 if hole1 wins, -1 if hole2 wins, 0 for a tie."""
    return HandEvaluator.compare_hands(evaluate_omaha(hole1, community_cards),
                                       evaluate_omaha(hole2, community_cards))


def describe_omaha(hole_cards: Sequence[Card], community_cards: Sequence[Card]) -> str:
    """Best-hand description in the existing (Chinese) wording, e.g. 'A高同花'."""
    return HandEvaluator.hand_to_string(evaluate_omaha(hole_cards, community_cards))


# ---------- equity ----------

def _remaining_deck(known: Sequence[int]) -> List[int]:
    known_set = set(known)
    return [c for c in FULL_DECK if c not in known_set]


def _score(mine: int, opps: Sequence[int]) -> float:
    """1 for an outright win, 1/(k+1) when tied with k opponents for best, 0 for a loss"""
    best_opp = max(opps)
    if mine > best_opp:
        return 1.0
    if mine < best_opp:
        return 0.0
    return 1.0 / (1 + sum(1 for v in opps if v == mine))


def _summary(equity_sum: float, equity_sq_sum: float, wins: int, ties: int, n: int) -> Dict[str, float]:
    mean = equity_sum / n
    var = max(0.0, equity_sq_sum / n - mean * mean)
    return {
        'equity': mean,
        'win': wins / n,
        'tie': ties / n,
        'lose': 1 - (wins + ties) / n,
        'stderr': math.sqrt(var / n) if n > 1 else 0.0,  # Monte Carlo standard error of 'equity'
        'samples': n,
    }


def plo_equity_vs_random(hole: Sequence[Card], board: Sequence[Card], num_opponents: int,
                         iterations: int = DEFAULT_ITERATIONS, rng: Optional[random.Random] = None,
                         dead_cards: Sequence[Card] = ()) -> Dict[str, float]:
    """
    Monte Carlo equity of a 4-card hand against num_opponents random 4-card hands, given 0, 3, 4 or 5 board cards.
    Returns {'equity', 'win', 'tie', 'lose', 'stderr', 'samples'} (equity_vs_random's keys plus two).
    """
    rng = rng or random
    if len(hole) != HOLE_CARD_COUNT:
        raise ValueError(f'need {HOLE_CARD_COUNT} hole cards, got {len(hole)}')
    if len(board) not in (0, 3, 4, 5):
        raise ValueError(f'board must have 0, 3, 4 or 5 cards, got {len(board)}')
    mine = cards_to_ints(hole)
    board_ints = cards_to_ints(board)
    deck = _remaining_deck(mine + board_ints + cards_to_ints(dead_cards))
    need_board = 5 - len(board_ints)
    num_opponents = max(1, num_opponents)
    num_opponents = min(num_opponents, (len(deck) - need_board) // HOLE_CARD_COUNT)
    need = need_board + HOLE_CARD_COUNT * num_opponents
    my_pairs = _pair_keys(mine)
    fixed_triples = _triple_keys(board_ints) if need_board == 0 else None
    sample = rng.sample
    k = HOLE_CARD_COUNT

    eq = eq2 = 0.0
    wins = ties = 0
    for _ in range(iterations):
        draw = sample(deck, need)
        triples = fixed_triples or _triple_keys(board_ints + draw[:need_board])
        me = _best_from_keys(my_pairs, triples)
        opps = [_best_from_keys(_pair_keys(draw[need_board + k * i: need_board + k * i + k]), triples)
                for i in range(num_opponents)]
        s = _score(me, opps)
        eq += s
        eq2 += s * s
        if s == 1.0:
            wins += 1
        elif s > 0:
            ties += 1
    return _summary(eq, eq2, wins, ties, iterations)


def plo_equity_vs_known(hole: Sequence[Card], opponent_holes: Sequence[Sequence[Card]], board: Sequence[Card],
                        max_boards: int = 2000, rng: Optional[random.Random] = None,
                        dead_cards: Sequence[Card] = ()) -> float:
    """
    Equity when every opponent's 4 cards are known (god bot / all-in showdown). Enumerates every remaining board when
    there are at most max_boards of them (exact on the flop: C(n, 2) runouts), otherwise samples max_boards boards.
    """
    rng = rng or random
    mine = cards_to_ints(hole)
    opps = [cards_to_ints(h) for h in opponent_holes if len(h) == HOLE_CARD_COUNT]
    if not opps:
        return 1.0
    board_ints = cards_to_ints(board)
    deck = _remaining_deck(mine + board_ints + [c for h in opps for c in h] + cards_to_ints(dead_cards))
    need = 5 - len(board_ints)
    if need == 0:
        runouts = [()]
    elif math.comb(len(deck), need) <= max_boards:
        runouts = itertools.combinations(deck, need)
    else:
        runouts = (rng.sample(deck, need) for _ in range(max_boards))
    my_pairs = _pair_keys(mine)
    opp_pairs = [_pair_keys(h) for h in opps]
    total = 0.0
    count = 0
    for extra in runouts:
        triples = _triple_keys(board_ints + list(extra))
        total += _score(_best_from_keys(my_pairs, triples), [_best_from_keys(p, triples) for p in opp_pairs])
        count += 1
    return total / count if count else 0.0


def canonical_hole(hole: Sequence[Card]) -> Tuple[int, ...]:
    """Suit-isomorphism class of a hole hand: the smallest sorted int tuple over all 24 suit relabelings."""
    ints = cards_to_ints(hole)
    best = None
    for perm in itertools.permutations(range(4)):
        key = tuple(sorted(((c >> 2) << 2) | perm[c & 3] for c in ints))
        if best is None or key < best:
            best = key
    return best


@lru_cache(maxsize=8192)
def _preflop_cached(canon: Tuple[int, ...], num_opponents: int, iterations: int) -> float:
    rng = random.Random(hash((canon, num_opponents, iterations)) & 0xFFFFFFFF)
    hole = [int_to_card(c) for c in canon]
    return plo_equity_vs_random(hole, [], num_opponents, iterations, rng)['equity']


def plo_preflop_equity(hole: Sequence[Card], num_opponents: int,
                       iterations: int = DEFAULT_PREFLOP_ITERATIONS) -> float:
    """Preflop equity vs num_opponents random hands, cached per suit-isomorphic hand (deterministic per class)."""
    if len(hole) != HOLE_CARD_COUNT:
        raise ValueError(f'need {HOLE_CARD_COUNT} hole cards, got {len(hole)}')
    return _preflop_cached(canonical_hole(hole), max(1, min(num_opponents, 8)), iterations)
