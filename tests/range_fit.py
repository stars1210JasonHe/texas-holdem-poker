"""How well a solve's assumed opponent range fits the opponent's actual hand (docs/bots_expert/EXPECTED_RANGE_FIT.md).

Measurement only: the bench registers `Observer` in river_solver.observers. After each solved river decision of the
hero, it reads the opponent's actual hole cards from the Player object (the bot never sees them) and records, per
range type (chart, narrow):
    miss   1 if the actual combo has weight 0 in the range
    m      tail mass: (weight of live combos above the actual one + half the weight of ties) / total live weight;
           a miss gives 1; mean 0.5 if the range is the true distribution of the opponent's hand
    ig     log2(w(actual) / W x live count), non-misses only: gain over a uniform range, in bits
plus m for a combo drawn uniformly from the live combos (private RNG: the global random is never touched).
Live combos touch neither the real board nor the hero's cards.

With ranges=freq / oracle (docs/bots_expert/EXPECTED_FREQ_RANGE.md) a record also has, per world:
    freq / oracle   the fit of the opponent range the solve actually used (the replacement range on the
                    "called one open" line, else the chart), plus floor_hit = 1 if the actual combo's weight is at
                    the floor (None when the chart was used: the chart has no floor)
    freq_built      (freq world, on that line) the fit of the frequency range whether or not the gate let it in
    line, gate_in, gate_n, z_call, z_raise   the line flag and the opponent's gate (freq world)
"""
import math
import random
import zlib

from poker_engine import river_ranges, river_solver

COMBO_OF = {frozenset(c): c for c in river_ranges.ALL_COMBOS}
KINDS = ('chart', 'narrow', 'freq', 'oracle', 'freq_built')


def combo_of(cards):
    """river_ranges combo key of two cards (Card objects or strings like 'Ah')."""
    ints = [river_ranges.cint(c if isinstance(c, str) else river_solver.card_str(c)) for c in cards]
    return COMBO_OF[frozenset(ints)]


def chart_weights(class_weights):
    """Per-combo weights of a 169-class range."""
    return {c: class_weights[river_ranges.COMBO_CLASS[c]] for c in river_ranges.ALL_COMBOS}


def live_combos(dead):
    dead = set(dead)
    return [c for c in river_ranges.ALL_COMBOS if c[0] not in dead and c[1] not in dead]


def tail_mass(weights, live, actual):
    """m of `actual` in `weights` over the `live` combos (1 if its weight is 0; None if the range has no live
    weight)."""
    wa = weights.get(actual, 0.0)
    total = above = ties = 0.0
    for c in live:
        w = weights.get(c, 0.0)
        if w <= 0:
            continue
        total += w
        if w > wa:
            above += w
        elif w == wa:
            ties += w
    if total <= 0:
        return None
    return (above + 0.5 * ties) / total


def fit(weights, dead, actual, rand_combo=None):
    """{'miss', 'm', 'ig', 'live', 'm_random'} of the actual combo in `weights` (per-combo), dead = card ints that
    are known not to be in the opponent's hand (board and hero). None if the range has no live weight."""
    live = live_combos(dead)
    total = sum(weights.get(c, 0.0) for c in live)
    if total <= 0:
        return None
    wa = weights.get(actual, 0.0)
    out = {'miss': int(wa <= 0), 'm': tail_mass(weights, live, actual), 'live': len(live),
           'ig': math.log2(wa / total * len(live)) if wa > 0 else None}
    if rand_combo is not None:
        out['m_random'] = tail_mass(weights, live, rand_combo)
    return out


def preflop_role(log, opp_id, bb):
    """'3bet+' if the preflop line has two or more raises (an action raising the amount to call above the big blind
    or the previous raise), else 'opener' or 'caller' for the opponent."""
    level, raisers = bb, []
    for e in log:
        if e['stage'] == 'pre_flop' and e['to'] > level:
            level = e['to']
            raisers.append(e['player'])
    if len(raisers) >= 2:
        return '3bet+'
    return 'opener' if raisers and raisers[0] == opp_id else 'caller'


class Observer:
    """Registered in river_solver.observers by the bench. begin(world, deal, seat) before a hand of a treatment
    world, end(gain_bb) after it; keeps the first solved decision of the hero per hand."""

    def __init__(self, hero_id, seed):
        self.hero_id, self.seed = hero_id, seed
        self.records, self.current, self.ctx = [], None, None

    def begin(self, world, deal, seat):
        self.ctx, self.current = (world, deal, seat), None

    def end(self, gain_bb):
        if self.current is not None:
            self.current['gain'] = gain_bb
            self.records.append(self.current)
        self.ctx, self.current = None, None

    def __call__(self, payload):
        bot = payload['bot']
        if self.ctx is None or self.current is not None or bot.id != self.hero_id:
            return
        gs = payload['game_state']
        opp = payload['opponent']
        actual = combo_of(opp.hole_cards)
        dead = [river_ranges.cint(river_solver.card_str(c)) for c in gs['community_cards']]
        dead += [river_ranges.cint(c) for c in payload['hero_cards']]
        world, deal, seat = self.ctx
        rng = random.Random(zlib.crc32(f'{self.seed}:{deal}:{seat}:{world}'.encode()))
        live = live_combos(dead)
        rand_combo = live[rng.randrange(len(live))]
        rec = {'world': world, 'deal': deal, 'seat': seat, 'opp_pos': payload['opponent_position'],
               'role': preflop_role(gs.get('hand_actions') or [], opp.id, gs.get('big_blind', 0)),
               'chart': fit(chart_weights(payload['chart']), dead, actual, rand_combo)}
        if payload.get('narrowed') is not None:
            rec['narrow'] = fit(payload['narrowed'], dead, actual, rand_combo)
        kind = payload.get('ranges')
        if kind in ('freq', 'oracle'):
            fl = payload['floor']
            used = payload.get('opp_range')
            rec[kind] = _fit_floor(used if used is not None else payload['chart'], dead, actual, rand_combo,
                                   fl if used is not None else None)
            rec['line'] = payload['line_called_open']
            g = payload.get('gate')
            if g is not None:
                rec.update({'gate_in': int(g['in']), 'gate_n': g['n'], 'z_call': g['z_call'], 'z_raise': g['z_raise']})
            if payload.get('freq_built') is not None:
                rec['freq_built'] = _fit_floor(payload['freq_built'], dead, actual, rand_combo, fl)
        self.current = rec


def _fit_floor(class_weights, dead, actual, rand_combo, fl):
    """fit() of a 169-class range, plus floor_hit (None when fl is None)."""
    w = chart_weights(class_weights)
    out = fit(w, dead, actual, rand_combo)
    if out is not None:
        out['floor_hit'] = None if fl is None else int(w[actual] <= fl + 1e-12)
    return out


# ---------- summaries ----------

def _mean_sd(xs):
    n = len(xs)
    if n == 0:
        return None, None
    m = sum(xs) / n
    sd = math.sqrt(sum((x - m) ** 2 for x in xs) / (n - 1)) if n > 1 else 0.0
    return m, sd


def summarize(records, kind):
    """Per range type `kind` ('chart' or 'narrow') over records that have it: n, miss share and CI, mean m and CI,
    top-half cover, mean IG over non-misses, mean m of the random combo, gain link (m > 0.5 minus m <= 0.5), and
    miss / m per preflop role."""
    rs = [r for r in records if r.get(kind)]
    n = len(rs)
    if n == 0:
        return {'n': 0}
    miss = [r[kind]['miss'] for r in rs]
    ms = [r[kind]['m'] for r in rs]
    p = sum(miss) / n
    mm, msd = _mean_sd(ms)
    igs = [r[kind]['ig'] for r in rs if r[kind]['ig'] is not None]
    rnd = [r[kind]['m_random'] for r in rs if r[kind].get('m_random') is not None]
    out = {'n': n, 'miss': p, 'miss_ci95': [p - 1.96 * math.sqrt(p * (1 - p) / n), p + 1.96 * math.sqrt(p * (1 - p) / n)],
           'm_mean': mm, 'm_sd': msd, 'm_ci95': [mm - 1.96 * msd / math.sqrt(n), mm + 1.96 * msd / math.sqrt(n)],
           'top_half_cover': sum(1 for x in ms if x <= 0.5) / n,
           'ig_mean': _mean_sd(igs)[0], 'ig_n': len(igs),
           'm_random_mean': _mean_sd(rnd)[0], 'm_random_sd': _mean_sd(rnd)[1], 'm_random_n': len(rnd)}
    fh = [r[kind]['floor_hit'] for r in rs if r[kind].get('floor_hit') is not None]
    if fh:
        out['floor_hit'], out['floor_hit_n'] = sum(fh) / len(fh), len(fh)
    out['gain_link'] = gain_link(rs, kind)
    out['by_role'] = {}
    for role in ('opener', 'caller', '3bet+'):
        sub = [r for r in rs if r['role'] == role]
        if sub:
            out['by_role'][role] = {'n': len(sub), 'miss': sum(r[kind]['miss'] for r in sub) / len(sub),
                                    'm_mean': _mean_sd([r[kind]['m'] for r in sub])[0]}
    return out


def gate_summary(records):
    """Freq world: records on the "called one open" line, and gate-in counts (all records / on the line)."""
    gated = [r for r in records if r.get('gate_in') is not None]
    if not gated and not any('line' in r for r in records):
        return None
    line = [r for r in records if r.get('line')]
    return {'records': len(records), 'line': len(line), 'gate_records': len(gated),
            'gate_in': sum(r['gate_in'] for r in gated),
            'gate_in_on_line': sum(r.get('gate_in') or 0 for r in line)}


def gain_link(records, kind):
    """Mean gain (bb per hand) of hands with m > 0.5 minus those with m <= 0.5, unpaired se, 95% CI."""
    tail = [r['gain'] for r in records if r.get(kind) and r[kind]['m'] > 0.5 and r.get('gain') is not None]
    head = [r['gain'] for r in records if r.get(kind) and r[kind]['m'] <= 0.5 and r.get('gain') is not None]
    if len(tail) < 2 or len(head) < 2:
        return None
    mt, st = _mean_sd(tail)
    mh, sh = _mean_sd(head)
    d = mt - mh
    se = math.sqrt(st ** 2 / len(tail) + sh ** 2 / len(head))
    return {'tail_n': len(tail), 'tail_mean': mt, 'tail_sd': st, 'head_n': len(head), 'head_mean': mh,
            'head_sd': sh, 'diff': d, 'se': se, 'ci95': [d - 1.96 * se, d + 1.96 * se]}
