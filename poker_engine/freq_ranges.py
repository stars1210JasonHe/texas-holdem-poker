"""Opponent ranges for the 6-max river solve on the "called exactly one open" line: from the opponent's observed
preflop frequencies (ranges='freq') or from INTERMEDIATE's own preflop call rule (ranges='oracle', a diagnostic
only: no real player knows the opponent's rule). Pre-registered in docs/bots_expert/EXPECTED_FREQ_RANGE.md; do not
change the model, the gate or the constants here without a new pre-registration.

Observations (freq). The hero counts each opponent's preflop action at chart nodes `<Q>:vs_<P>_open_<size>`: a hand
dealt to six players, exactly one voluntary raise so far (every other preflop action a fold), nobody has called it
yet, and the seats and raise size map to a node of the 6-max chart. The action is recorded as fold, call or raise (a
raise or an all-in above the current bet). Only actions seen at the table are used (no cards, no showdowns). Per
observation the hero also adds the chart's combo-weighted call share p_c and raise share p_r at that node. The counts
live in the hero's opponent-model memory (bot.opponent_patterns[id][COUNT_KEY]).

Gate. z_call = (calls - sum p_c) / sqrt(sum p_c (1 - p_c)), z_raise likewise. The frequency range is used if
n >= 8 AND (|z_call| > 2 OR |z_raise| > 2); else the chart range, unchanged.

Range when gated in. c = (calls + 4 mean p_c) / (n + 4), r = (raises + 4 mean p_r) / (n + 4). The 169 classes are
ranked by preflop equity against one random hand (equity.preflop_equity(hole, 1)); each class covers the interval of
cumulative combo share it takes in that order (6 / 4 / 12 combos of 1326), from 0 at the top. Class weight = the
fraction of its interval inside (r, r + c], at least the floor (POKER_RANGE_FLOOR, default 0.02).

Oracle. At the node the opponent actually faced, class weight = INTERMEDIATE's probability of calling with that
class (bot.py _intermediate_strategy, NLHE thresholds for the preflop street and its number of opponents), from what
was public at that decision (pot, amount to call, number of opponents, position, its chips), floor as above.

Nothing here touches the global random.
"""
import math
from typing import Dict, List, Optional, Sequence, Tuple

from . import bot_thresholds, expert_tables
from .card import Card, Rank, Suit
from .equity import preflop_equity

COUNT_KEY = 'pf_vs_open'          # the counts' key in a bot's opponent pattern
PRIOR_OBS = 4.0                   # pseudo-observations at the chart's mean shares
GATE_MIN_N = 8
GATE_Z = 2.0
TOTAL_COMBOS = 1326
CLASS_COMBOS = [6 if len(c) == 2 else (4 if c[2] == 's' else 12) for c in expert_tables.CLASSES]
SIXMAX_NAMES = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')          # by seat offset from the button


def floor() -> float:
    from .river_ranges import floor as range_floor
    return range_floor()


def sixmax_positions(dealt: Sequence) -> Optional[Dict[str, str]]:
    """Seat names by player id for a hand dealt to six players (seat order, one dealer), else None."""
    dealer = [i for i, p in enumerate(dealt) if p.is_dealer]
    if len(dealt) != 6 or len(dealer) != 1:
        return None
    return {dealt[(dealer[0] + k) % 6].id: name for k, name in enumerate(SIXMAX_NAMES)}


# ---------- the chart node an action was taken at ----------

def node_shares(node: Dict) -> Tuple[float, float]:
    """The chart's combo-weighted call share and raise share (every raise size and all-in) at a node."""
    actions = node['actions']
    ci = [k for k, a in enumerate(actions) if a == 'call']
    ri = [k for k, a in enumerate(actions) if a == 'allin' or a.startswith('raise_')]
    pc = pr = 0.0
    for combos, row in zip(CLASS_COMBOS, node['probs']):
        pc += combos * sum(row[k] for k in ci)
        pr += combos * sum(row[k] for k in ri)
    return pc / TOTAL_COMBOS, pr / TOTAL_COMBOS


def facing_open(prior: Sequence[Dict], actor_id: str, bb: int) -> Optional[Dict]:
    """The one voluntary raise the actor faces, or None. prior: this hand's log before the actor's action. Every
    preflop action before must be a fold except exactly one raise above the big blind, by another player, that
    nobody has called."""
    raise_e = None
    for e in prior:
        if e['stage'] != 'pre_flop':
            return None
        if e['action'] == 'fold':
            continue
        if raise_e is None and e['action'] in ('raise', 'all_in') and e['to'] > bb:
            raise_e = e
            continue
        return None                       # a limp, a call of the raise, a second raise
    if raise_e is None or raise_e['player'] == actor_id:
        return None
    return raise_e


def classify(entry: Dict, open_to: int) -> Optional[str]:
    """fold / call / raise of an action facing an open to `open_to` (an all-in above the current bet is a raise)."""
    a = entry['action']
    if a == 'fold':
        return 'fold'
    if a == 'call':
        return 'call'
    if a in ('raise', 'all_in', 'bet'):
        return 'raise' if entry['to'] > open_to else 'call'
    return None


def vs_open_observation(entry: Dict, prior: Sequence[Dict], dealt: Sequence, bb: int,
                        tables) -> Optional[Tuple[str, float, float]]:
    """(fold|call|raise, p_c, p_r) when `entry` (an action of this hand) was taken at a chart node
    `<Q>:vs_<P>_open_<size>` of the 6-max chart, else None."""
    if entry.get('stage') != 'pre_flop' or not bb:
        return None
    pos = sixmax_positions(dealt)
    if pos is None or entry['player'] not in pos:
        return None
    raise_e = facing_open(prior, entry['player'], bb)
    if raise_e is None or raise_e['player'] not in pos:
        return None
    label = classify(entry, raise_e['to'])
    if label is None:
        return None
    by_id = {p.id: p for p in dealt}
    q, p = by_id[entry['player']], by_id[raise_e['player']]
    stack = min(q.chips + q.total_bet, p.chips + p.total_bet) / bb
    table = tables.preflop('6max', stack)
    if table is None:
        return None
    node = tables.preflop_node(table, pos[q.id], 'open', pos[p.id], raise_e['to'] / bb, bool(raise_e['all_in']))
    if node is None:
        return None
    pc, pr = node_shares(node)
    return label, pc, pr


# ---------- counts and the gate ----------

def new_counts() -> Dict:
    return {'n': 0, 'calls': 0, 'raises': 0, 'sum_pc': 0.0, 'sum_pr': 0.0, 'var_c': 0.0, 'var_r': 0.0}


def record(counts: Dict, label: str, pc: float, pr: float) -> None:
    counts['n'] += 1
    counts['calls'] += label == 'call'
    counts['raises'] += label == 'raise'
    counts['sum_pc'] += pc
    counts['sum_pr'] += pr
    counts['var_c'] += pc * (1.0 - pc)
    counts['var_r'] += pr * (1.0 - pr)


def _z(observed: float, expected: float, var: float) -> float:
    if var > 0:
        return (observed - expected) / math.sqrt(var)
    return 0.0 if abs(observed - expected) < 1e-12 else math.copysign(math.inf, observed - expected)


def gate(counts: Optional[Dict]) -> Dict:
    """{'n', 'z_call', 'z_raise', 'in'}: the frequency range is used iff n >= 8 and |z_call| > 2 or |z_raise| > 2."""
    if not counts or counts['n'] <= 0:
        return {'n': 0, 'z_call': None, 'z_raise': None, 'in': False}
    zc = _z(counts['calls'], counts['sum_pc'], counts['var_c'])
    zr = _z(counts['raises'], counts['sum_pr'], counts['var_r'])
    return {'n': counts['n'], 'z_call': zc, 'z_raise': zr,
            'in': counts['n'] >= GATE_MIN_N and (abs(zc) > GATE_Z or abs(zr) > GATE_Z)}


def pooled_shares(counts: Dict) -> Tuple[float, float]:
    """(c, r) with PRIOR_OBS pseudo-observations at the chart's mean shares."""
    n = counts['n']
    mean_pc, mean_pr = counts['sum_pc'] / n, counts['sum_pr'] / n
    c = (counts['calls'] + PRIOR_OBS * mean_pc) / (n + PRIOR_OBS)
    r = (counts['raises'] + PRIOR_OBS * mean_pr) / (n + PRIOR_OBS)
    return c, r


# ---------- class ranking and the frequency range ----------

_RANK = {r.numeric_value: r for r in Rank}
_order: Optional[List[int]] = None


def class_cards(name: str) -> List[Card]:
    """Two representative cards of a class ('AKs' -> As Ks, 'AKo' -> As Kh, 'AA' -> As Ah)."""
    hi = _RANK[expert_tables.RANKS.index(name[0]) + 2]
    lo = _RANK[expert_tables.RANKS.index(name[1]) + 2]
    suited = len(name) == 3 and name[2] == 's'
    return [Card(Suit.SPADES, hi), Card(Suit.SPADES if suited else Suit.HEARTS, lo)]


def equity_order() -> List[int]:
    """Class indices ranked by preflop equity against one random hand, best first (ties by class index)."""
    global _order
    if _order is None:
        eq = [preflop_equity(class_cards(c), 1) for c in expert_tables.CLASSES]
        _order = sorted(range(169), key=lambda i: (-eq[i], i))
    return list(_order)


def band_weights(r: float, c: float, fl: Optional[float] = None) -> List[float]:
    """169 class weights: the fraction of each class's cumulative-combo interval (equity order) inside (r, r + c],
    at least the floor."""
    fl = floor() if fl is None else fl
    lo_band, hi_band = r, r + c
    w = [0.0] * 169
    acc = 0.0
    for i in equity_order():
        size = CLASS_COMBOS[i] / TOTAL_COMBOS
        a, b = acc, acc + size
        inside = max(0.0, min(b, hi_band) - max(a, lo_band))
        w[i] = max(fl, inside / size)
        acc = b
    return w


def freq_weights(counts: Dict, fl: Optional[float] = None) -> List[float]:
    c, r = pooled_shares(counts)
    return band_weights(r, c, fl)


# ---------- the "called exactly one open" line and the public state at the call ----------

def blind_of(name: str, sb: int, bb: int) -> int:
    return {'SB': sb, 'BB': bb}.get(name, 0)


def position_at(dealt: Sequence, live_ids, pid: str) -> str:
    """Table._position_of for player pid when the players in live_ids are the ones still in the hand."""
    order = [p for p in dealt if p.id in live_ids]
    me = next(p for p in dealt if p.id == pid)
    if me not in order or len(order) <= 2:
        return 'late' if me.is_dealer else 'early'
    dealer_idx = next((i for i, p in enumerate(dealt) if p.is_dealer), 0)
    acting = [dealt[(dealer_idx + 1 + i) % len(dealt)] for i in range(len(dealt))]
    acting = [p for p in acting if p in order]
    frac = acting.index(me) / (len(acting) - 1)
    return 'late' if frac >= 0.67 else ('early' if frac <= 0.34 else 'middle')


def called_one_open(log: Sequence[Dict], dealt: Sequence, hero_id: str, opp_id: str, bb: int,
                    sb: int) -> Optional[Dict]:
    """When the opponent's preflop line is exactly: call of the hero's open (the first voluntary raise; every other
    player only folded preflop), the public state at the opponent's call: {'pot', 'to_call', 'num_opponents',
    'position', 'chips', 'open_to'} as the table gave it to the opponent. Else None."""
    pos = sixmax_positions(dealt)
    if pos is None or hero_id not in pos or opp_id not in pos:
        return None
    pre = [e for e in log if e['stage'] == 'pre_flop']
    k = next((i for i, e in enumerate(pre) if e['player'] == opp_id), None)
    if k is None:
        return None
    mine = [e for e in pre if e['player'] in (hero_id, opp_id)]
    if len(mine) != 2 or mine[0]['player'] != hero_id or mine[1] is not pre[k]:
        return None
    if any(e['action'] != 'fold' for e in pre if e['player'] not in (hero_id, opp_id)):
        return None
    raise_e = facing_open(pre[:k], opp_id, bb)
    if raise_e is None or raise_e['player'] != hero_id or classify(pre[k], raise_e['to']) != 'call':
        return None
    put = {p.id: blind_of(pos[p.id], sb, bb) for p in dealt}
    for e in pre[:k]:
        put[e['player']] = max(put[e['player']], e['to'])
    folded = {e['player'] for e in pre[:k] if e['action'] == 'fold'}
    live = {p.id for p in dealt if p.id not in folded}
    opp = next(p for p in dealt if p.id == opp_id)
    return {'pot': sum(put.values()), 'to_call': raise_e['to'] - put[opp_id],
            'num_opponents': max(1, len(live) - 1), 'position': position_at(dealt, live, opp_id),
            'chips': opp.chips + opp.total_bet - put[opp_id], 'open_to': raise_e['to']}


# ---------- the oracle ----------

def intermediate_call_prob(hole: Sequence[Card], pot: int, to_call: int, num_opponents: int, position: str,
                           chips: int, variant_name: str = 'nlhe') -> float:
    """INTERMEDIATE's probability of calling preflop facing to_call > 0 (bot.py _intermediate_strategy)."""
    if to_call >= chips:
        return 0.0                                       # an all-in call is outside this line
    t = bot_thresholds.View(variant_name, 'intermediate', 'pre_flop', num_opponents)
    equity = preflop_equity(hole, num_opponents)
    bonus = {'early': t['position_bonus_early'], 'middle': 0, 'late': t['position_bonus_late']}.get(position, 0)
    strength = max(0.0, min(1.0, preflop_equity(hole, 1) + bonus))
    po = to_call / (pot + to_call) if (pot + to_call) > 0 else 1
    if equity > po + t['call_margin']:
        if strength > t['big_raise']:
            return 0.0
        if strength > t['min_raise']:
            return 1.0 - t['min_raise_prob']
        return 1.0
    if equity > po - t['loose_call_margin']:
        return float(t['loose_call_prob'])
    return 0.0


def oracle_weights(ctx: Dict, fl: Optional[float] = None) -> List[float]:
    """169 class weights: INTERMEDIATE's call probability per class at the public state ctx, at least the floor."""
    fl = floor() if fl is None else fl
    return [max(fl, intermediate_call_prob(class_cards(c), ctx['pot'], ctx['to_call'], ctx['num_opponents'],
                                           ctx['position'], ctx['chips']))
            for c in expert_tables.CLASSES]
