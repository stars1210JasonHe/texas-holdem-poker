"""Narrow the EXPERT river solve's ranges by the flop and turn actions (docs/bots_expert/EXPECTED_RANGE.md).

The river solve (poker_engine/river_solver.py) starts from both players' preflop-chart ranges for the line played.
Here every two-card combo of those ranges is re-weighted by the likelihood of each flop and turn action its owner
actually took, under ADVANCED's flop/turn rule (bot.py `_advanced_strategy`, thresholds from
poker_engine/bot_thresholds.json `base.advanced`), which is how EXPERT plays the flop and turn:

- e(c) = the combo's equity against one random hand on the street's board (what ADVANCED estimates by Monte Carlo):
  exact on the turn (every river card x every opponent hand); on the flop from 98 runouts (every turn card, two
  river cards each from a private RNG seeded by the flop; per runout every opponent hand), with its standard error.
- ADVANCED compares a noisy estimate with fixed thresholds, so each step is smoothed:
  S(x) = P(estimate * f >= x) = Phi((e*f - x) / (f*sigma)), sigma^2 = e(1-e)/mc_iterations + se(e)^2,
  f = 1 when no bet is faced, else ADVANCED's read of the bettor (clip(0.85 - 0.3(t-0.5) + 0.2(a-0.5), 0.6, 1)).
- no bet faced: P(bet) = S(v) + q_semi * (S(semibluff_min) - S(v)), v = value_loose if the actor reads the other
  player's tightness below loose_table_tightness else value; q_semi = semibluff_prob_late for the dealer, else
  semibluff_prob; a check has 1 - P(bet);
- facing a bet: P(raise) = S(raise_equity) + q_bluff * (1 - S(min(bluffraise_max, po + m))) (q_bluff =
  bluffraise_prob on the turn, for the dealer, when the actor reads the other's aggression above
  bluffraise_aggression; else 0); P(call) = max(0, S(po + m) - S(raise_equity)); po = to_call / (pot + to_call),
  m = margin_base + margin_depth * min(SPR, 10) / 10; facing a bet of the actor's whole stack or more:
  P(call) = S(po);
- every factor is at least the floor (POKER_RANGE_FLOOR, default 0.02): the model can be wrong.
In a 6-max hand (docs/bots_expert/EXPECTED_MULTIWAY.md) the same model is used with what 6-max forces: positions
are the chart's seat names, the pot includes the dead money of the players who folded, and `dealer` is the button
(ADVANCED's `late` position when two players remain), not the player in position.
Bet and raise sizes are not used. A fold, an action type that cannot be classified, or a log that cannot be rebuilt
into pot / stack / amount to call does not narrow (counted as skipped). A player whose narrowed live weight is below
EMPTY_MASS gets the chart range back (counted). The global `random` is never touched.

Cards here are ints as in poker_engine.equity (rank * 4 + suit, rank 2..14, suit hearts 0, diamonds 1, clubs 2,
spades 3); combos are (low int, high int).
"""
import math
import os
import random
import zlib
from functools import lru_cache
from typing import Dict, List, Optional, Sequence, Tuple

from . import bot_thresholds
from . import expert_tables
from .equity import FULL_DECK, eval7

RANK_STR = {r: '23456789TJQKA'[r - 2] for r in range(2, 15)}
SUIT_STR = {0: 'h', 1: 'd', 2: 'c', 3: 's'}
STR_SUIT = {v: k for k, v in SUIT_STR.items()}
FLOP_RIVERS_PER_TURN = 2
EMPTY_MASS = 1e-9
MIN_SIGMA = 1e-3


def floor() -> float:
    try:
        v = float(os.environ.get('POKER_RANGE_FLOOR', 0.02))
    except ValueError:
        v = 0.02
    return min(1.0, max(0.0, v))


def cint(s: str) -> int:
    """'Ah' -> int."""
    r = 'TJQKA'.index(s[0]) + 10 if s[0] in 'TJQKA' else int(s[0])
    return r * 4 + STR_SUIT[s[1]]


def cstr(c: int) -> str:
    return RANK_STR[c >> 2] + SUIT_STR[c & 3]


def combo_str(combo: Tuple[int, int]) -> str:
    """Higher card first: (low, high) -> 'AhKd'."""
    a, b = combo
    return cstr(b) + cstr(a)


def class_of(combo: Tuple[int, int]) -> int:
    """Index in expert_tables.CLASSES."""
    a, b = combo
    hi, lo = max(a >> 2, b >> 2), min(a >> 2, b >> 2)
    name = RANK_STR[hi] + RANK_STR[lo]
    if hi != lo:
        name += 's' if (a & 3) == (b & 3) else 'o'
    return expert_tables.CLASS_INDEX[name]


ALL_COMBOS: List[Tuple[int, int]] = [(FULL_DECK[i], FULL_DECK[j]) for i in range(52) for j in range(i + 1, 52)]
COMBO_CLASS: Dict[Tuple[int, int], int] = {c: class_of(c) for c in ALL_COMBOS}


# ---------- equity against one random hand, every combo, one board ----------

def _runout_equities(full5: Sequence[int], deck: Sequence[int]) -> Dict[Tuple[int, int], float]:
    """Exact showdown equity of every combo from `deck` against one random combo from the rest of `deck`, on a
    complete 5-card board. Card removal by inclusion-exclusion over the rank-sorted combos."""
    combos = [(deck[i], deck[j]) for i in range(len(deck)) for j in range(i + 1, len(deck))]
    board = list(full5)
    # on a fixed board a hand's value depends only on the two hole ranks and, when the board has 3+ cards of one
    # suit, on which hole cards are of that suit: evaluate once per such key
    suit_n = [0, 0, 0, 0]
    for c in board:
        suit_n[c & 3] += 1
    fs = next((s for s in range(4) if suit_n[s] >= 3), -1)
    memo = {}
    vals = []
    for a, b in combos:
        key = (a >> 2, b >> 2, (a & 3) == fs, (b & 3) == fs)
        v = memo.get(key)
        if v is None:
            v = memo[key] = eval7([a, b] + board)
        vals.append(v)
    order = sorted(range(len(combos)), key=vals.__getitem__)
    n_opp = (len(deck) - 2) * (len(deck) - 3) / 2
    below = [0] * 64                     # per card: combos strictly below the current group that hold it
    done = 0
    out = {}
    k = 0
    while k < len(order):
        g = k
        v = vals[order[k]]
        while g < len(order) and vals[order[g]] == v:
            g += 1
        group = [combos[order[i]] for i in range(k, g)]
        in_group = {}
        for a, b in group:
            in_group[a] = in_group.get(a, 0) + 1
            in_group[b] = in_group.get(b, 0) + 1
        size = len(group)
        for a, b in group:
            wins = done - below[a] - below[b]
            ties = size - in_group[a] - in_group[b] + 1
            out[(a, b)] = (wins + 0.5 * ties) / n_opp
        for a, b in group:
            below[a] += 1
            below[b] += 1
        done += size
        k = g
    return out


@lru_cache(maxsize=32)
def equity_table(board: Tuple[int, ...]) -> Dict[Tuple[int, int], Tuple[float, float]]:
    """combo -> (equity vs one random hand, squared standard error of that number) for every combo not touching
    the board. 4 cards (turn): exact. 3 cards (flop): every turn card with FLOP_RIVERS_PER_TURN river cards drawn
    by a private RNG seeded from the flop."""
    board = tuple(board)
    rest = [c for c in FULL_DECK if c not in board]
    if len(board) == 4:
        runouts = [(r,) for r in rest]
    elif len(board) == 3:
        rng = random.Random(zlib.crc32(','.join(map(str, sorted(board))).encode()))
        runouts = []
        for t in rest:
            rivers = rng.sample([c for c in rest if c != t], FLOP_RIVERS_PER_TURN)
            runouts += [(t, r) for r in rivers]
    else:
        raise ValueError('board must have 3 or 4 cards')
    acc: Dict[Tuple[int, int], List[float]] = {}
    for ro in runouts:
        deck = [c for c in rest if c not in ro]
        for combo, e in _runout_equities(list(board) + list(ro), deck).items():
            s = acc.get(combo)
            if s is None:
                acc[combo] = [e, e * e, 1]
            else:
                s[0] += e
                s[1] += e * e
                s[2] += 1
    out = {}
    for combo, (s1, s2, n) in acc.items():
        m = s1 / n
        se2 = 0.0 if len(board) == 4 else max(0.0, s2 / n - m * m) / n
        out[combo] = (m, se2)
    return out


# ---------- ADVANCED's flop/turn choice as a likelihood ----------

def _phi(z: float) -> float:
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def read_factor(profile: Dict[str, float]) -> float:
    """ADVANCED's discount of its equity when facing a bet from a player with this profile."""
    f = 0.85 - 0.3 * (profile['tightness'] - 0.5) + 0.2 * (profile['aggression'] - 0.5)
    return max(0.6, min(1.0, f))


def action_prob(kind: str, e: float, se2: float, ctx: Dict, t) -> float:
    """P(ADVANCED takes `kind` | its equity e) for one flop/turn decision. kind: check | bet | call | raise.
    ctx: to_call, pot, chips, bb, dealer (bool), street, read (the actor's profile of the other player).
    t: thresholds view (bot_thresholds.View) for the street."""
    sigma = max(MIN_SIGMA, math.sqrt(max(0.0, e * (1 - e)) / t['mc_iterations'] + se2))
    read = ctx['read']
    if ctx['to_call'] <= 0:
        def s(x):
            return _phi((e - x) / sigma)
        v = t['value_loose'] if read['tightness'] < t['loose_table_tightness'] else t['value']
        q = t['semibluff_prob_late'] if ctx['dealer'] else t['semibluff_prob']
        p_bet = s(v) + q * max(0.0, s(t['semibluff_min']) - s(v))
        if kind == 'bet':
            return p_bet
        if kind == 'check':
            return 1.0 - p_bet
        raise ValueError(kind)
    f = read_factor(read)

    def s(x):
        return _phi((e * f - x) / (f * sigma))
    po = ctx['to_call'] / (ctx['pot'] + ctx['to_call'])
    if ctx['to_call'] >= ctx['chips']:
        if kind == 'call':
            return s(po)
        raise ValueError(kind)
    spr = ctx['chips'] / max(ctx['pot'], ctx['bb'])
    m = t['margin_base'] + t['margin_depth'] * min(spr, 10) / 10
    a = s(t['raise_equity'])
    if kind == 'call':
        return max(0.0, s(po + m) - a)
    if kind == 'raise':
        q = (t['bluffraise_prob'] if ctx['street'] == 'turn' and ctx['dealer']
             and read['aggression'] > t['bluffraise_aggression'] else 0.0)
        return min(1.0, a + q * (1.0 - s(min(t['bluffraise_max'], po + m))))
    raise ValueError(kind)


# ---------- the action log -> decisions ----------

def flop_turn_decisions(log: Sequence[Dict], players: Sequence, bb: int, pos: Optional[Dict[str, str]] = None,
                        dead_money: int = 0):
    """Rebuild every flop/turn action from the hand log: a list of (position, street, kind, ctx), and the number of
    actions that cannot be classified (skipped). players: the two hand players live at the river (chips and
    total_bet as now, current_bet = this river's bets). pos: player id -> position label (default heads-up: 'SB' for
    the dealer, 'BB'); dead_money: chips in the pot from players who folded (6-max), counted in the pot. Returns
    (None, n) when the log cannot be rebuilt."""
    pos = pos or {p.id: ('SB' if p.is_dealer else 'BB') for p in players}
    pos = {p.id: pos[p.id] for p in players}
    by_pos = {pos[p.id]: p for p in players}
    labels = list(by_pos)
    start = {k: p.chips + p.total_bet for k, p in by_pos.items()}
    street_to = {s: {k: 0 for k in labels} for s in ('flop', 'turn')}
    for e in log:
        if e['stage'] in street_to and e['player'] in pos:
            street_to[e['stage']][pos[e['player']]] = max(street_to[e['stage']][pos[e['player']]], e['to'])
    before_river = {k: p.total_bet - p.current_bet for k, p in by_pos.items()}
    preflop = {k: before_river[k] - street_to['flop'][k] - street_to['turn'][k] for k in by_pos}
    if len(labels) != 2 or any(v <= 0 for v in preflop.values()) or len(set(preflop.values())) != 1 or dead_money < 0:
        return None, sum(1 for e in log if e['stage'] in street_to)
    committed = dict(preflop)
    pot_start = sum(preflop.values()) + dead_money
    out, skipped = [], 0
    for street in ('flop', 'turn'):
        cur = {k: 0 for k in labels}
        for e in log:
            if e['stage'] != street:
                continue
            who = pos.get(e['player'])
            if who is None:
                skipped += 1
                continue
            other = labels[1] if who == labels[0] else labels[0]
            to_call = cur[other] - cur[who]
            chips = start[who] - committed[who] - cur[who]
            pot = pot_start + sum(cur.values())
            act = e['action']
            kind = None
            if act == 'fold' or chips <= 0:
                kind = None
            elif to_call <= 0:
                if act == 'check' and e['to'] <= cur[who]:
                    kind = 'check'
                elif act in ('bet', 'raise', 'all_in') and e['to'] > cur[who]:
                    kind = 'bet'
            elif act in ('call', 'all_in') and e['to'] <= cur[other]:
                kind = 'call'
            elif act in ('raise', 'all_in') and e['to'] > cur[other] and to_call < chips:
                kind = 'raise'
            if kind is None:
                skipped += 1
            else:
                out.append((who, street, kind, {'to_call': max(0, to_call), 'pot': pot, 'chips': chips, 'bb': bb,
                                                'dealer': bool(by_pos[who].is_dealer), 'street': street}))
            cur[who] = max(cur[who], e['to'])
        for k in cur:
            committed[k] += cur[k]
        pot_start += sum(cur.values())
    return out, skipped


def scrambled_streets(board5: Sequence[int], hero: Sequence[int]) -> List[int]:
    """The C-range control: 4 cards (a wrong flop + turn) from the cards that are neither on the real board nor the
    hero's, with a private RNG seeded from them."""
    rng = random.Random(zlib.crc32(('|'.join(map(str, board5)) + '#' + '|'.join(map(str, hero))).encode()))
    deck = [c for c in FULL_DECK if c not in board5 and c not in hero]
    return rng.sample(deck, 4)


def narrow(class_weights: Dict[str, Sequence[float]], log: Sequence[Dict], players: Sequence, bb: int,
           board5: Sequence[int], reads: Dict[str, Dict[str, float]], variant_name: str = 'nlhe',
           streets_board: Optional[Sequence[int]] = None, floor_value: Optional[float] = None,
           pos: Optional[Dict[str, str]] = None, dead_money: int = 0):
    """Narrowed per-combo weights for the two players live at the river.

    class_weights: {position: 169 weights} for the two players (heads-up 'SB' and 'BB'; 6-max the seat names given by
    pos, player id -> position, with the dead money `dead_money`); board5: the river board (ints);
    reads: {position: that player's profile of the other player} ({'tightness', 'aggression'});
    streets_board: the 4 cards used as flop + turn for the equities (default board5[:4]; the control passes a wrong
    one). Returns ({position: {combo: w}, ...}, info) with each range scaled to max 1, combos touching board5
    left out; info = {'skipped': n, 'empty': [positions given back their chart range], 'actions': n used}."""
    fl = floor() if floor_value is None else floor_value
    sb4 = list(board5[:4] if streets_board is None else streets_board)
    dead = set(board5)
    decisions, skipped = flop_turn_decisions(log, players, bb, pos, dead_money)
    info = {'skipped': skipped, 'empty': [], 'actions': 0}
    live = [c for c in ALL_COMBOS if c[0] not in dead and c[1] not in dead]
    out = {}
    for who in class_weights:
        cw = class_weights[who]
        out[who] = {c: cw[COMBO_CLASS[c]] for c in live if cw[COMBO_CLASS[c]] > 0}
    chart = {who: dict(w) for who, w in out.items()}
    for who, street, kind, ctx in decisions or []:
        board = tuple(sb4[:3] if street == 'flop' else sb4[:4])
        eq = equity_table(board)
        t = bot_thresholds.View(variant_name, 'advanced', street, 1)
        ctx = dict(ctx, read=reads[who])
        w = out[who]
        for c in list(w):
            ev = eq.get(c)
            if ev is None:                       # combo touches the (control's) street board: no information
                continue
            w[c] *= max(fl, action_prob(kind, ev[0], ev[1], ctx, t))
        info['actions'] += 1
    for who in class_weights:
        w = out[who]
        if sum(w.values()) < EMPTY_MASS:
            info['empty'].append(who)
            w = chart[who]
        top = max(w.values()) if w else 0.0
        out[who] = {c: x / top for c, x in w.items()} if top > 0 else {}
    return out, info


def range_string(weights: Dict[Tuple[int, int], float]) -> str:
    """GTOpen range text from per-combo weights; weights that round to 0 at 8 decimals are left out."""
    toks = []
    for c in sorted(weights):
        ws = f'{weights[c]:.8f}'.rstrip('0').rstrip('.')
        if ws and float(ws) > 0:
            toks.append(f'{combo_str(c)}:{ws}')
    return ','.join(toks)
