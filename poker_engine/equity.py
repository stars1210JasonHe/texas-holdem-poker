"""
胜率（权益）计算
Equity calculation for bots and helper tools

- eval7: 快速的 5~7 张牌评估，返回可直接比较大小的元组（牌型 + 点数/踢脚），
  牌型编号与 HandRank 一致（1 高牌 … 9 同花顺，10 皇家同花顺）
- equity_vs_random: 对若干名随机手牌对手的蒙特卡洛胜率
- equity_vs_known: 已知所有对手底牌时的精确胜率（剩余公共牌可穷举时穷举，否则抽样）
- preflop_equity: 翻牌前胜率，按手牌类型（点数 + 是否同花）与对手人数缓存
- 所有胜率函数接受 variant（默认德州扑克 Variant.NLHE）：牌堆、底牌张数与牌型评估都随玩法切换。
  短牌用 eval7_short_deck（36 张，A-6-7-8-9 顺子，同花 > 葫芦，三条/顺子顺序可切换）。
"""

import itertools
import random
import zlib
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

from .card import Card, Suit
from .variant import Variant, KIND_HOLDEM, KIND_SHORT_DECK

_SUIT_INDEX = {Suit.HEARTS: 0, Suit.DIAMONDS: 1, Suit.CLUBS: 2, Suit.SPADES: 3}
FULL_DECK = [rank * 4 + suit for rank in range(2, 15) for suit in range(4)]


def full_deck_ints(ranks) -> List[int]:
    """某玩法的整副牌（整数编码），顺序与 FULL_DECK 相同：点数从小到大，每个点数 4 种花色"""
    ranks = tuple(sorted(ranks))
    if ranks == tuple(range(2, 15)):
        return FULL_DECK
    return [rank * 4 + suit for rank in ranks for suit in range(4)]


def card_to_int(card: Card) -> int:
    """牌编码为整数：点数 * 4 + 花色（点数 2~14）"""
    return card.rank.numeric_value * 4 + _SUIT_INDEX[card.suit]


def cards_to_ints(cards: Sequence[Card]) -> List[int]:
    return [card_to_int(c) for c in cards]


def _straight_high(rank_set) -> int:
    """返回顺子的最大点数（A-2-3-4-5 返回 5），没有顺子返回 0"""
    for high in range(14, 5, -1):
        if (high in rank_set and high - 1 in rank_set and high - 2 in rank_set
                and high - 3 in rank_set and high - 4 in rank_set):
            return high
    if 14 in rank_set and 2 in rank_set and 3 in rank_set and 4 in rank_set and 5 in rank_set:
        return 5
    return 0


def eval7(cards: Sequence[int]) -> Tuple[int, ...]:
    """评估 5~7 张牌中最好的五张，返回 (牌型, 关键点数...)，元组越大牌越大"""
    rank_count = [0] * 15
    suit_ranks: List[List[int]] = [[], [], [], []]
    for c in cards:
        r = c >> 2
        rank_count[r] += 1
        suit_ranks[c & 3].append(r)

    for ranks in suit_ranks:
        if len(ranks) >= 5:
            high = _straight_high(set(ranks))
            if high:
                return (10,) if high == 14 else (9, high)
            flush = sorted(ranks, reverse=True)[:5]
            flush_hand = (6, *flush)
            break
    else:
        flush_hand = None

    quads, trips, pairs, singles = [], [], [], []
    for r in range(14, 1, -1):
        n = rank_count[r]
        if n == 4:
            quads.append(r)
        elif n == 3:
            trips.append(r)
        elif n == 2:
            pairs.append(r)
        elif n == 1:
            singles.append(r)

    if quads:
        kicker = max([r for r in range(14, 1, -1) if rank_count[r] and r != quads[0]] or [0])
        return (8, quads[0], kicker)
    if trips and (len(trips) > 1 or pairs):
        pair = max(trips[1:] + pairs)
        return (7, trips[0], pair)
    if flush_hand:
        return flush_hand
    high = _straight_high({r for r in range(2, 15) if rank_count[r]})
    if high:
        return (5, high)
    if trips:
        return (4, trips[0], *sorted(singles + pairs, reverse=True)[:2])
    if len(pairs) >= 2:
        kicker = max(pairs[2:] + singles) if len(pairs) > 2 or singles else 0
        return (3, pairs[0], pairs[1], kicker)
    if pairs:
        return (2, pairs[0], *singles[:3])
    return (1, *singles[:5])


def _straight_high_short_deck(rank_set) -> int:
    """短牌顺子的最大点数（A-6-7-8-9 返回 9），没有顺子返回 0"""
    for high in range(14, 9, -1):
        if (high in rank_set and high - 1 in rank_set and high - 2 in rank_set
                and high - 3 in rank_set and high - 4 in rank_set):
            return high
    if 14 in rank_set and 6 in rank_set and 7 in rank_set and 8 in rank_set and 9 in rank_set:
        return 9
    return 0


def eval7_short_deck(cards: Sequence[int], straight_beats_trips: bool = False) -> Tuple[int, ...]:
    """
    短牌：评估 5~7 张牌中最好的五张，返回可比较的元组（元组越大牌越大）。
    元组首位是短牌的牌型强弱：1 高牌 2 一对 3 两对 4/5 顺子与三条（按规则）6 葫芦 7 同花 8 四条 9 同花顺 10 皇家同花顺
    """
    rank_count = [0] * 15
    suit_ranks: List[List[int]] = [[], [], [], []]
    for c in cards:
        r = c >> 2
        rank_count[r] += 1
        suit_ranks[c & 3].append(r)

    flush_hand = None
    for ranks in suit_ranks:
        if len(ranks) >= 5:
            high = _straight_high_short_deck(set(ranks))
            if high:
                return (10,) if high == 14 else (9, high)
            flush_hand = (7, *sorted(ranks, reverse=True)[:5])
            break

    quads, trips, pairs, singles = [], [], [], []
    for r in range(14, 5, -1):
        n = rank_count[r]
        if n == 4:
            quads.append(r)
        elif n == 3:
            trips.append(r)
        elif n == 2:
            pairs.append(r)
        elif n == 1:
            singles.append(r)

    if quads:
        kicker = max([r for r in range(14, 5, -1) if rank_count[r] and r != quads[0]] or [0])
        return (8, quads[0], kicker)
    if flush_hand:                      # 同花 > 葫芦
        return flush_hand
    if trips and (len(trips) > 1 or pairs):
        return (6, trips[0], max(trips[1:] + pairs))
    straight_code, trips_code = (5, 4) if straight_beats_trips else (4, 5)
    high = _straight_high_short_deck({r for r in range(6, 15) if rank_count[r]})
    trips_hand = (trips_code, trips[0], *sorted(singles + pairs, reverse=True)[:2]) if trips else None
    if straight_beats_trips:
        if high:
            return (straight_code, high)
        if trips_hand:
            return trips_hand
    else:
        if trips_hand:
            return trips_hand
        if high:
            return (straight_code, high)
    if len(pairs) >= 2:
        kicker = max(pairs[2:] + singles) if len(pairs) > 2 or singles else 0
        return (3, pairs[0], pairs[1], kicker)
    if pairs:
        return (2, pairs[0], *singles[:3])
    return (1, *singles[:5])


def _eval7_short_deck_trips_first(cards: Sequence[int]) -> Tuple[int, ...]:
    return eval7_short_deck(cards, False)


def _eval7_short_deck_straight_first(cards: Sequence[int]) -> Tuple[int, ...]:
    return eval7_short_deck(cards, True)


def bot_evaluator(kind: str, straight_beats_trips: bool = False):
    """按玩法返回快速评估函数（整数牌 -> 可比较元组）"""
    if kind == KIND_HOLDEM:
        return eval7
    if kind == KIND_SHORT_DECK:
        return _eval7_short_deck_straight_first if straight_beats_trips else _eval7_short_deck_trips_first
    raise ValueError(f'unknown variant kind {kind!r}')


def _remaining_deck(known: Sequence[int], full_deck: Sequence[int] = FULL_DECK) -> List[int]:
    known_set = set(known)
    return [c for c in full_deck if c not in known_set]


def _score(my_value, opp_values) -> float:
    """我的得分：独赢 1，与 k 人并列最大时 1/(k+1)，输 0"""
    best_opp = max(opp_values)
    if my_value > best_opp:
        return 1.0
    if my_value < best_opp:
        return 0.0
    return 1.0 / (1 + sum(1 for v in opp_values if v == my_value))


def equity_vs_random(hole: Sequence[Card], board: Sequence[Card], num_opponents: int,
                     iterations: int = 1000, rng: Optional[random.Random] = None,
                     variant: Optional[Variant] = None) -> Dict[str, float]:
    """对 num_opponents 名随机手牌对手的蒙特卡洛胜率：{'equity', 'win', 'tie', 'lose'}"""
    rng = rng or random
    variant = variant or Variant.NLHE
    eval7 = variant.bot_eval
    h = variant.hole_cards
    num_opponents = max(1, num_opponents)
    my_cards = cards_to_ints(hole)
    board_ints = cards_to_ints(board)
    deck = _remaining_deck(my_cards + board_ints, variant.full_deck_ints)
    need_board = 5 - len(board_ints)
    need = need_board + h * num_opponents
    if need > len(deck):
        num_opponents = (len(deck) - need_board) // h
        need = need_board + h * num_opponents

    wins = ties = 0
    equity = 0.0
    for _ in range(iterations):
        draw = rng.sample(deck, need)
        full_board = board_ints + draw[:need_board]
        mine = eval7(my_cards + full_board)
        opps = [eval7(draw[need_board + h * i: need_board + h * i + h] + full_board) for i in range(num_opponents)]
        s = _score(mine, opps)
        equity += s
        if s == 1.0:
            wins += 1
        elif s > 0:
            ties += 1
    return {
        'equity': equity / iterations,
        'win': wins / iterations,
        'tie': ties / iterations,
        'lose': 1 - (wins + ties) / iterations,
    }


def equity_vs_known(hole: Sequence[Card], opponent_holes: Sequence[Sequence[Card]], board: Sequence[Card],
                    max_boards: int = 2000, rng: Optional[random.Random] = None,
                    dead_cards: Sequence[Card] = (), variant: Optional[Variant] = None) -> float:
    """
    已知所有对手底牌时的胜率。剩余公共牌组合不超过 max_boards 时穷举（翻牌后），否则随机抽样（翻牌前）。
    dead_cards：已知不会再出现的牌（如弃牌玩家的底牌）。
    """
    rng = rng or random
    variant = variant or Variant.NLHE
    eval7 = variant.bot_eval
    my_cards = cards_to_ints(hole)
    opp_cards = [cards_to_ints(h) for h in opponent_holes if len(h) == variant.hole_cards]
    if not opp_cards:
        return 1.0
    board_ints = cards_to_ints(board)
    deck = _remaining_deck(my_cards + board_ints + [c for h in opp_cards for c in h] + cards_to_ints(dead_cards),
                           variant.full_deck_ints)
    need = 5 - len(board_ints)

    if need == 0:
        runouts = [()]
    else:
        total = 1
        for i in range(need):
            total = total * (len(deck) - i) // (i + 1)
        if total <= max_boards:
            runouts = itertools.combinations(deck, need)
        else:
            runouts = (rng.sample(deck, need) for _ in range(max_boards))

    equity = 0.0
    count = 0
    for extra in runouts:
        full_board = board_ints + list(extra)
        mine = eval7(my_cards + full_board)
        equity += _score(mine, [eval7(h + full_board) for h in opp_cards])
        count += 1
    return equity / count if count else 0.0


def hand_class(hole: Sequence[Card]) -> Tuple[int, int, bool]:
    """翻牌前手牌类型：(大点数, 小点数, 是否同花)，共 169 种"""
    a, b = hole[0].rank.numeric_value, hole[1].rank.numeric_value
    return max(a, b), min(a, b), hole[0].suit == hole[1].suit and a != b


_PREFLOP_VARIANTS: Dict[str, Variant] = {}


@lru_cache(maxsize=4096)
def _preflop_equity_cached(high: int, low: int, suited: bool, num_opponents: int, variant_key: str = 'nlhe') -> float:
    variant = _PREFLOP_VARIANTS.get(variant_key, Variant.NLHE)
    eval7 = variant.bot_eval
    hole_ints = [high * 4 + 0, low * 4 + (0 if suited else 1)]
    seed = high * 1000 + low * 10 + suited + num_opponents * 100000
    if variant_key != 'nlhe':
        seed += 10_000_000 * (1 + zlib.crc32(variant_key.encode('utf-8')) % 997)  # 稳定、与德州不同
    rng = random.Random(seed)
    deck = _remaining_deck(hole_ints, variant.full_deck_ints)
    iterations = 6000  # 结果按手牌类型缓存，只算一次，多算一些降低抽样误差（约 ±0.6%）
    equity = 0.0
    need = 5 + 2 * num_opponents
    for _ in range(iterations):
        draw = rng.sample(deck, need)
        board = draw[:5]
        mine = eval7(hole_ints + board)
        opps = [eval7(draw[5 + 2 * i: 7 + 2 * i] + board) for i in range(num_opponents)]
        equity += _score(mine, opps)
    return equity / iterations


# ---------- 翻牌前「牌力」：跨玩法可比的强度（机器人的加注/开池阈值用它） ----------
# 机器人的阈值是按德州扑克的单挑胜率定的（如「≥ 0.72 再加注」）。短牌的翻牌前胜率更接近（AA 约 0.76 而不是 0.85），
# 同样的阈值在短牌里几乎不会触发。所以对其他玩法，按「这手牌在本玩法所有起手牌中的百分位」换算成
# 德州扑克同一百分位的胜率：前 10% 的牌在两种玩法里都按前 10% 的牌来打。德州扑克本身不换算（原值返回）。
STRENGTH_CALIBRATION_ITERATIONS = 1000


def _hand_classes(ranks) -> List[Tuple[int, int, bool, int]]:
    """所有起手牌类型 (大点, 小点, 同花, 组合数)：对子 6 种、同花 4 种、非同花 12 种"""
    rs = sorted(ranks, reverse=True)
    out = []
    for i, a in enumerate(rs):
        for b in rs[i:]:
            if a == b:
                out.append((a, b, False, 6))
            else:
                out.append((a, b, True, 4))
                out.append((a, b, False, 12))
    return out


@lru_cache(maxsize=16)
def _strength_curve(variant_key: str, iterations: int):
    """(各类型的百分位 {(大,小,同花): p}, 按胜率排序的 [(胜率, 累计组合比例中点)])，对 1 名随机对手"""
    variant = _PREFLOP_VARIANTS.get(variant_key, Variant.NLHE)
    ev = variant.bot_eval
    full = variant.full_deck_ints
    rng = random.Random(zlib.crc32(('strength-curve:' + variant_key).encode('utf-8')))
    rows = []
    for high, low, suited, weight in _hand_classes(variant.ranks):
        hole = [high * 4 + 0, low * 4 + (0 if suited else 1)]
        deck = [c for c in full if c not in hole]
        total = 0.0
        for _ in range(iterations):
            draw = rng.sample(deck, 7)
            board = draw[:5]
            total += _score(ev(hole + board), [ev(draw[5:7] + board)])
        rows.append((total / iterations, (high, low, suited), weight))
    rows.sort()
    weight_sum = sum(w for _, _, w in rows)
    percentile, curve, cum = {}, [], 0
    for eq, cls, w in rows:
        mid = (cum + w / 2) / weight_sum
        percentile[cls] = mid
        curve.append((eq, mid))
        cum += w
    return percentile, curve


def _equity_at_percentile(curve, p: float) -> float:
    if p <= curve[0][1]:
        return curve[0][0]
    for (e0, p0), (e1, p1) in zip(curve, curve[1:]):
        if p <= p1:
            return e0 + (e1 - e0) * (p - p0) / (p1 - p0) if p1 > p0 else e1
    return curve[-1][0]


def preflop_strength(hole: Sequence[Card], variant: Optional[Variant] = None,
                     iterations: int = STRENGTH_CALIBRATION_ITERATIONS) -> float:
    """
    翻牌前牌力（德州扑克单挑胜率的刻度）。德州扑克：就是 preflop_equity(hole, 1)；
    其他玩法：本手牌在该玩法起手牌中的百分位，对应到德州扑克同一百分位的单挑胜率。
    """
    if variant is None or variant.key == 'nlhe':
        return preflop_equity(hole, 1)
    _PREFLOP_VARIANTS.setdefault(variant.key, variant)
    percentile, _ = _strength_curve(variant.key, iterations)
    _, nlhe_curve = _strength_curve('nlhe', iterations)
    return _equity_at_percentile(nlhe_curve, percentile[hand_class(hole)])


def preflop_equity(hole: Sequence[Card], num_opponents: int, variant: Optional[Variant] = None) -> float:
    """翻牌前对 num_opponents 名随机对手的胜率（结果缓存，同一手牌类型只算一次）"""
    high, low, suited = hand_class(hole)
    n = max(1, min(num_opponents, 8))
    if variant is None or variant.key == 'nlhe':
        return _preflop_equity_cached(high, low, suited, n)
    _PREFLOP_VARIANTS.setdefault(variant.key, variant)
    return _preflop_equity_cached(high, low, suited, n, variant.key)
