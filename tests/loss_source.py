"""Where the hero's money comes from (docs/bots_expert/EXPECTED_LOSS_SOURCE.md). Read-only: labels each hero hand of
the 6-seat bench by position, preflop line, how the hand ended for the hero and the source of the hero's last
decision, and, for river-only treatments, where the hero's river play first differs from the control's. The summary
splits each per-deal result (absolute, or a difference between worlds) over the labels; every hand's net goes to
exactly one label per dimension, so the labels' sums equal the total exactly (integer chips; counted, must be 0).

Nothing here changes play: the Recorder wraps the hero's decide_action, reads the EXPERT counters before and after
the call and passes the decision through unchanged.
"""
import math

STREET_OF = {0: 'pre_flop', 3: 'flop', 4: 'turn', 5: 'river'}
STREET_CODE = {'pre_flop': 'P', 'flop': 'F', 'turn': 'T', 'river': 'R'}
CODE_STREET = {v: k for k, v in STREET_CODE.items()}
# EXPERT counter -> source label, in the order they are tested (each decision increments at most one of them)
SOURCE_KEYS = (('river_solver', 'river_solver'), ('preflop_table', 'preflop_table'), ('pushfold_sb', 'pushfold'),
               ('pushfold_bb', 'pushfold'), ('advanced', 'advanced'))
POSITIONS = ('BTN', 'SB', 'BB', 'UTG', 'HJ', 'CO')
DIMS = ('position', 'line', 'end', 'last')
RIVER_ENDS = ('showdown', 'won_river', 'fold_river')
GROUPS = {'check>bet': 'more_aggressive', 'bet>check': 'less_aggressive', 'bet>call': 'less_aggressive',
          'call>fold': 'bluff_catch', 'fold>call': 'bluff_catch', 'sizing': 'sizing', 'same': 'same'}


def source_of(before, after, level):
    """The source of one decision from the EXPERT counters before and after it; a non-EXPERT bot: its level."""
    for key, label in SOURCE_KEYS:
        if after.get(key, 0) > before.get(key, 0):
            return label
    return 'unattributed' if level == 'expert' else level


class Recorder:
    """Wraps bot.decide_action; `decisions` holds (street, source) of each decision since the last begin()."""

    def __init__(self, bot):
        self.decisions = []
        inner = bot.decide_action
        level = bot.bot_level.value

        def decide_action(game_state):
            before = dict(bot.expert_stats)
            result = inner(game_state)
            street = STREET_OF.get(len(game_state.get('community_cards') or []), '?')
            self.decisions.append((street, source_of(before, bot.expert_stats, level)))
            return result
        bot.decide_action = decide_action

    def begin(self):
        self.decisions = []


def kinds(log, bb):
    """Each log entry as (stage, player, kind, to): kind check / fold / call / bet (a bet, a raise, or an all-in above
    the street's current bet). Preflop starts at the big blind (blinds are not in the log)."""
    out, stage, cur = [], None, 0
    for e in log:
        if e['stage'] != stage:
            stage, cur = e['stage'], (bb if e['stage'] == 'pre_flop' else 0)
        a, to = e['action'], e['to']
        if a in ('bet', 'raise') or (a == 'all_in' and to > cur):
            kind, cur = 'bet', max(cur, to)
        elif a in ('call', 'all_in'):
            kind = 'call'
        else:
            kind = a
        out.append((stage, e['player'], kind, to))
    return out


def preflop_line(acts, hero, n_dealt):
    pf = [a for a in acts if a[0] == 'pre_flop']
    hero_pf = [a for a in pf if a[1] == hero]
    folded = {a[1] for a in pf if a[2] == 'fold'}
    to_flop = n_dealt - len(folded)
    raises = [a for a in pf if a[2] == 'bet']
    voluntary = any(a[2] in ('call', 'bet') for a in hero_pf)
    if not hero_pf:
        return 'walk' if to_flop == 1 else 'other'
    if not voluntary:
        if hero in folded:
            return 'pf_fold'
        return 'limp_pot' if not raises else 'other'
    if not raises:
        return 'limp_pot'
    if len(raises) >= 2:
        return '3bet_pot'
    if hero in folded:
        return 'other'                     # limped, then folded to the one raise
    if raises[0][1] == hero:
        if to_flop == 1:
            return 'open_won'
        return 'open_called_hu' if to_flop == 2 else 'open_called_mw'
    return 'called_open_hu' if to_flop == 2 else 'called_open_mw'


def hand_end(acts, hero, n_dealt):
    folded = [a for a in acts if a[2] == 'fold']
    mine = [a for a in folded if a[1] == hero]
    last = acts[-1][0] if acts else 'pre_flop'
    if mine:
        return 'fold_' + mine[0][0]
    if n_dealt - len({a[1] for a in folded}) == 1:
        return 'won_' + last
    return 'showdown' if last == 'river' else 'allin_' + last


def classify(log, hero, n_dealt, dealer_index, hero_index, bb, decisions, net):
    """One hero hand -> a record dict. dealer_index / hero_index: seats in the hand's player order."""
    acts = kinds(log, bb)
    hero_acts = [a for a in acts if a[1] == hero]
    position = POSITIONS[(hero_index - dealer_index) % n_dealt] if n_dealt == 6 else f'seat{hero_index}'
    last = f'{decisions[-1][0]}:{decisions[-1][1]}' if decisions else 'none'
    river = [(a[2], a[3]) for a in hero_acts if a[0] == 'river']
    return {'net': int(net), 'position': position, 'line': preflop_line(acts, hero, n_dealt),
            'end': hand_end(acts, hero, n_dealt), 'last': last, 'river': river,
            'dec': [(s, src) for s, src in decisions], 'aligned': len(decisions) == len(hero_acts)}


def divergence(control_river, treatment_river):
    """The first differing pair of the hero's river actions, as 'C>T'; 'sizing' for two bets of different size;
    'same' when one sequence is a prefix of the other (the hero's own play did not differ)."""
    for (ck, cto), (tk, tto) in zip(control_river, treatment_river):
        if (ck, cto) == (tk, tto):
            continue
        if ck == tk == 'bet':
            return 'sizing'
        if ck == tk:
            continue                       # a call or check of a different amount: the opponents differed first
        return f'{ck}>{tk}'
    return 'same'


def solver_river_checks(rec):
    """Hero river checks decided by the solve in one record (a check means nothing to call; with
    riverbet=advanced there must be none: docs/bots_expert/EXPECTED_RIVER_FIRST_BET.md K7). The hero's river
    decisions and river actions are paired in order (an unaligned record is counted by the alignment check)."""
    decs = [src for street, src in rec['dec'] if street == 'river']
    return sum(kind == 'check' and src == 'river_solver' for (kind, _), src in zip(rec['river'], decs))


def group_of(label):
    return GROUPS.get(label, 'other')


# ---------- compact serialisation (one string per record in the bench JSON) ----------

def dumps(deal, seat, world, rec):
    river = ';'.join(f'{k}:{to}' for k, to in rec['river'])
    dec = ';'.join(f'{STREET_CODE.get(s, "?")}.{src}' for s, src in rec['dec'])
    return '|'.join(str(v) for v in (deal, seat, world, rec['net'], rec['position'], rec['line'], rec['end'],
                                       rec['last'], river, dec, int(rec['aligned'])))


def loads(s):
    deal, seat, world, net, position, line, end, last, river, dec, aligned = s.split('|')
    return {'deal': int(deal), 'seat': int(seat), 'world': int(world), 'net': int(net), 'position': position,
            'line': line, 'end': end, 'last': last,
            'river': [(k, int(to)) for k, to in (x.split(':') for x in river.split(';'))] if river else [],
            'dec': [(CODE_STREET.get(c, c), src) for c, src in (x.split('.', 1) for x in dec.split(';'))]
            if dec else [], 'aligned': aligned == '1'}


# ---------- summary ----------

def stat(values, bb):
    """values: per-deal chips. bb/100 = 50 x mean in bb, CI = 50 x (mean +- 1.96 sd / sqrt(n))."""
    n = len(values)
    mean = sum(values) / n / bb
    sd = math.sqrt(sum((v / bb - mean) ** 2 for v in values) / (n - 1)) if n > 1 else 0.0
    half = 1.96 * 50 * sd / math.sqrt(n)
    return {'bb_per_100': 50 * mean, 'ci95': [50 * mean - half, 50 * mean + half], 'sd_per_deal_bb': sd, 'deals': n}


def _fill(records, n_worlds, river_only):
    """{world: {(deal, seat): record}}; a river-only treatment's unplayed hand is the control's record."""
    by = {w: {} for w in range(n_worlds)}
    for r in records:
        by[r['world']][(r['deal'], r['seat'])] = r
    for w in river_only:
        for key, r in by[0].items():
            by[w].setdefault(key, r)
    return by


def _per_deal(by_w, deals, label_of):
    """{label: [per-deal chips]} and the per-deal totals, for one world."""
    totals = {d: 0 for d in deals}
    parts = {}
    for (d, _), r in by_w.items():
        totals[d] += r['net']
        lab = label_of(r)
        parts.setdefault(lab, {}).setdefault(d, 0)
        parts[lab][d] += r['net']
    return totals, parts


def summarize(records, worlds, x, bb, x_reference=None):
    """records: dicts from loads() (world 0 = control). worlds: [(index, spec, kind)], kind control / treatment
    (river-only) / reference. x: the bench's per-deal treatment-minus-control lists, one per treatment, in deal order
    (the deals are the control's (deal, seat) keys, sorted). Returns the decomposition and its checks."""
    n_worlds = len(worlds)
    river_only = [w for w, _, kind in worlds if kind == 'treatment']
    by = _fill(records, n_worlds, river_only)
    deals = sorted({d for d, _ in by[0]})
    dims = {dim: (lambda r, dim=dim: r[dim]) for dim in DIMS}
    out = {'deals': len(deals), 'absolute': {}, 'versus_control': {}, 'checks': {}}
    sum_errors, labels = 0, {}
    for w, spec, kind in worlds:
        labels[w] = {}
        for dim, f in dims.items():
            totals, parts = _per_deal(by[w], deals, f)
            for d in deals:
                if sum(p.get(d, 0) for p in parts.values()) != totals[d]:
                    sum_errors += 1
            labels[w][dim] = (totals, parts)
        totals = labels[w]['position'][0]
        hands = {dim: {} for dim in DIMS}
        for r in by[w].values():
            for dim in DIMS:
                hands[dim][r[dim]] = hands[dim].get(r[dim], 0) + 1
        out['absolute'][spec] = {
            'world': w, 'kind': kind, 'total': stat([totals[d] for d in deals], bb),
            **{dim: {lab: dict(stat([p.get(d, 0) for d in deals], bb), hands=hands[dim][lab])
                     for lab, p in sorted(labels[w][dim][1].items())} for dim in DIMS}}
    # differences: treatment minus control, control minus reference
    x_errors = 0
    tr_index = 0
    for w, spec, kind in worlds:
        if kind == 'control':
            continue
        a, b = (w, 0) if kind == 'treatment' else (0, w)
        ta = labels[a]['position'][0]
        tb = labels[b]['position'][0]
        diff_tot = [ta[d] - tb[d] for d in deals]
        if kind == 'treatment':
            ref = x[tr_index]
            tr_index += 1
        else:
            ref = x_reference
        if ref is not None:
            x_errors += sum(abs(v / bb - r) > 1e-9 for v, r in zip(diff_tot, ref)) + (len(ref) != len(deals))
        res = {'kind': 'treatment_minus_control' if kind == 'treatment' else 'control_minus_reference',
               'total': stat(diff_tot, bb)}
        for dim in DIMS:
            pa, pb = labels[a][dim][1], labels[b][dim][1]
            res[dim] = {lab: stat([pa.get(lab, {}).get(d, 0) - pb.get(lab, {}).get(d, 0) for d in deals], bb)
                        for lab in sorted(set(pa) | set(pb))}
        if kind == 'treatment':
            div, grp, k3_non_river, k3_solver, n_div = {}, {}, {d: 0 for d in deals}, {d: 0 for d in deals}, {}
            for key, c in by[0].items():
                t = by[w][key]
                d = key[0]
                delta = t['net'] - c['net']
                lab = divergence(c['river'], t['river'])
                n_div[lab] = n_div.get(lab, 0) + (t is not c)
                for table, key2 in ((div, lab), (grp, group_of(lab))):
                    if key2 not in table:                # (setdefault would build the zero row on every hand)
                        table[key2] = dict.fromkeys(deals, 0)
                    table[key2][d] += delta
                if c['end'] not in RIVER_ENDS and t['end'] not in RIVER_ENDS:
                    k3_non_river[d] += delta
                if any(src == 'river_solver' for _, src in t['dec']):
                    k3_solver[d] += delta
            res['divergence'] = {lab: dict(stat([v[d] for d in deals], bb), replayed_hands=n_div[lab])
                                 for lab, v in sorted(div.items())}
            res['divergence_group'] = {g: stat([v[d] for d in deals], bb) for g, v in sorted(grp.items())}
            total = sum(diff_tot)
            res['k3'] = {'non_river_chips': sum(k3_non_river.values()),
                         'solver_hands_chips': sum(k3_solver.values()), 'total_chips': total,
                         'solver_share': sum(k3_solver.values()) / total if total else None}
        out['versus_control'][spec] = res
    align = {spec: sum(not r['aligned'] for r in records if r['world'] == w) for w, spec, _ in worlds}
    unattributed = {spec: sum(src == 'unattributed' for r in records if r['world'] == w for _, src in r['dec'])
                    for w, spec, _ in worlds}
    solver_checks = {spec: sum(solver_river_checks(r) for r in records if r['world'] == w) for w, spec, _ in worlds}
    out['checks'] = {'sum_errors': sum_errors, 'x_errors': x_errors, 'alignment_errors': align,
                     'unattributed_decisions': unattributed, 'river_solver_checks': solver_checks}
    return out
