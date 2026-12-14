"""Derive the Short Deck and PLO bot thresholds from the NLHE ones by percentile mapping.

    python tests/derive_bot_thresholds.py [--samples 4000] [--iters 300] [--workers 14] [--write]

Why: the bots compare hand strength (equity against random hands, or a hand-class ladder) with absolute thresholds
tuned for NLHE. Equities run closer together in PLO and the hand classes are distributed differently in Short Deck,
so the same absolute number selects a different share of hands. The mapping keeps the SHARE: a threshold T passes
a share p of random hands in NLHE (on that street, against that many opponents); its variant value is the number
that passes the same share p of random hands in the variant.

Distributions (each over seeded random deals, per variant):
  pre1          preflop_equity(hole, 1) - what intermediate/advanced compare preflop (one value per hole hand)
  beg_pre       clip((pre1 - 0.30) / 0.55) - the beginner's preflop strength
  eq/<street>/N equity_vs_random(hole, board, N, iters) on the flop / turn / river, N = 1..5 opponents
  cat/<street>  evaluator.strength(hand class) / 10 - the beginner's postflop strength (discrete)
Continuous metrics map through quantiles; the discrete hand-class ladder picks the cut between classes whose pass
share is closest. Pot-odds margins and probabilities are not hand-strength thresholds and are not mapped.

Without --write it prints the table; with --write it replaces "variants" (and "_derivation") in
poker_engine/bot_thresholds.json and writes the distribution summary next to it.
"""
import argparse
import bisect
import json
import os
import random
import sys
import time
import zlib
from concurrent.futures import ProcessPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

TABLE = os.path.join(REPO, 'poker_engine', 'bot_thresholds.json')
SUMMARY = os.path.join(REPO, 'poker_engine', 'bot_thresholds_derivation.json')
VARIANTS = ('nlhe', 'short_deck', 'plo')
STREETS = {'flop': 3, 'turn': 4, 'river': 5}
NS = (1, 2, 3, 4, 5)
POST = ('flop', 'turn', 'river')

# name -> (comparison, metric before the flop or None = keep base, metric after the flop or None = keep base)
MAPPED = {
    'beginner': {
        'bet_strength': ('>', 'beg_pre', 'cat'),
        'allin_strength': ('>', 'beg_pre', 'cat'),
        'fold_below': ('<', 'beg_pre', 'cat'),
        'marginal_below': ('<', 'beg_pre', 'cat'),
        'medium_below': ('<', 'beg_pre', 'cat'),
    },
    'intermediate': {
        'value_bet': ('>', 'pre1', 'eq'),
        'semibluff_min': ('>', None, 'eq'),
        'big_raise': ('>', 'pre1', 'eq'),
        'min_raise': ('>', 'pre1', 'eq'),
        'size_big': ('>', 'pre1', 'eq'),
        'size_mid': ('>', 'pre1', 'eq'),
    },
    'advanced': {
        'open_check_early': ('>', 'pre1', None),
        'open_check_middle': ('>', 'pre1', None),
        'open_check_late': ('>', 'pre1', None),
        'open_facing_early': ('>', 'pre1', None),
        'open_facing_middle': ('>', 'pre1', None),
        'open_facing_late': ('>', 'pre1', None),
        'threebet': ('>', 'pre1', None),
        'value_loose': ('>', None, 'eq'),
        'value': ('>', None, 'eq'),
        'big_value': ('>', None, 'eq'),
        'semibluff_min': ('>', None, 'eq'),
        'river_bluff_max': ('<', None, 'eq'),
        'raise_equity': ('>', None, 'eq'),
        'bluffraise_max': ('<', None, 'eq'),
    },
}


def _variant(name):
    from poker_engine.variant import Variant
    return Variant.by_name(name)


def _deal(rng, v, board_n):
    from poker_engine.card import Card, Rank, Suit
    deck = [Card(s, r) for s in Suit for r in Rank if r.numeric_value in v.ranks]
    cards = rng.sample(deck, v.hole_cards + board_n)
    return cards[:v.hole_cards], cards[v.hole_cards:]


def cell_pre(name, samples):
    """Two hole cards: every starting hand once (exact distribution). PLO: `samples` random hands."""
    import itertools
    from poker_engine.card import Card, Rank, Suit
    from poker_engine.equity import preflop_equity
    v = _variant(name)
    if v.hole_cards == 2:
        deck = [Card(s, r) for s in Suit for r in Rank if r.numeric_value in v.ranks]
        return ('pre1', name, sorted(preflop_equity(list(h), 1, v) for h in itertools.combinations(deck, 2)))
    rng = random.Random(zlib.crc32(f'{name}:pre'.encode()))
    return ('pre1', name, sorted(preflop_equity(_deal(rng, v, 0)[0], 1, v) for _ in range(samples)))


def cell_eq(name, street, n, samples, iters):
    from poker_engine.equity import equity_vs_random
    v = _variant(name)
    rng = random.Random(zlib.crc32(f'{name}:{street}:{n}'.encode()))
    out = []
    for _ in range(samples):
        hole, board = _deal(rng, v, STREETS[street])
        out.append(equity_vs_random(hole, board, n, iters, rng=rng, variant=v)['equity'])
    return (f'eq/{street}/{n}', name, sorted(out))


def cell_cat(name, street, samples):
    v = _variant(name)
    ev = v.evaluator
    rng = random.Random(zlib.crc32(f'{name}:cat:{street}'.encode()))
    out = []
    for _ in range(samples):
        hole, board = _deal(rng, v, STREETS[street])
        rank, _ = ev.evaluate_hand(hole, board)
        out.append(ev.strength(rank) / 10.0)
    return (f'cat/{street}', name, sorted(out))


def _call(job):
    fn, args = job
    return fn(*args)


def pass_share(xs, t, op):
    """Share of sorted xs passing `x op t`."""
    if op == '>':
        return (len(xs) - bisect.bisect_right(xs, t)) / len(xs)
    return bisect.bisect_left(xs, t) / len(xs)


def quantile(xs, q):
    q = min(1.0, max(0.0, q))
    pos = q * (len(xs) - 1)
    i = int(pos)
    j = min(i + 1, len(xs) - 1)
    return xs[i] + (xs[j] - xs[i]) * (pos - i)


def map_continuous(src, dst, t, op):
    p = pass_share(src, t, op)
    return round(quantile(dst, 1 - p if op == '>' else p), 4), p


def map_discrete(src, dst, t, op):
    p = pass_share(src, t, op)
    cuts = [round(0.05 + 0.1 * k, 2) for k in range(10)]
    best = min(cuts, key=lambda c: (abs(pass_share(dst, c, op) - p), abs(c - t)))
    return best, p


def derive(dists, base):
    variants, notes = {}, {}
    for name in ('short_deck', 'plo'):
        out = {}
        for level, names in MAPPED.items():
            out[level] = {}
            for key, (op, pre_metric, post_metric) in names.items():
                t = base[level][key]
                entry = {}
                if pre_metric:
                    m = 'pre1'
                    src, dst = dists['nlhe'][m], dists[name][m]
                    if pre_metric == 'beg_pre':
                        lo, span = base['beginner']['preflop_scale_lo'], base['beginner']['preflop_scale_span']
                        src = [max(0.0, min(1.0, (x - lo) / span)) for x in src]
                        dst = [max(0.0, min(1.0, (x - lo) / span)) for x in dst]
                    entry['pre_flop'], p = map_continuous(src, dst, t, op)
                    notes[f'{name}.{level}.{key}.pre_flop'] = round(p, 4)
                else:
                    entry['pre_flop'] = t
                for street in POST:
                    if post_metric == 'eq':
                        entry[street] = {}
                        for n in NS:
                            m = f'eq/{street}/{n}'
                            entry[street][str(n)], p = map_continuous(dists['nlhe'][m], dists[name][m], t, op)
                            notes[f'{name}.{level}.{key}.{street}.{n}'] = round(p, 4)
                    elif post_metric == 'cat':
                        m = f'cat/{street}'
                        entry[street], p = map_discrete(dists['nlhe'][m], dists[name][m], t, op)
                        notes[f'{name}.{level}.{key}.{street}'] = round(p, 4)
                    else:
                        entry[street] = t
                out[level][key] = entry
        variants[name] = out
    return variants, notes


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('--samples', type=int, default=4000)
    ap.add_argument('--iters', type=int, default=300)
    ap.add_argument("--workers", type=int, default=14)
    ap.add_argument('--write', action='store_true')
    a = ap.parse_args()
    t0 = time.time()
    jobs = []
    for name in VARIANTS:
        jobs.append((cell_pre, (name, a.samples * 2)))
        for street in POST:
            jobs.append((cell_cat, (name, street, a.samples * 4)))
            for n in NS:
                jobs.append((cell_eq, (name, street, n, a.samples, a.iters)))
    dists = {name: {} for name in VARIANTS}
    with ProcessPoolExecutor(a.workers) as pool:
        for metric, name, xs in pool.map(_call, jobs):
            dists[name][metric] = xs
    with open(TABLE, encoding='utf-8') as f:
        table = json.load(f)
    variants, notes = derive(dists, table['base'])
    summary = {
        'method': __doc__.strip().splitlines()[0],
        'samples': a.samples, 'iters': a.iters, 'seconds': round(time.time() - t0, 1),
        'percentiles': {name: {m: [round(quantile(xs, q), 4) for q in (0.1, 0.25, 0.5, 0.75, 0.9)]
                               for m, xs in sorted(d.items())} for name, d in dists.items()},
        'nlhe_pass_share': notes,
    }
    print(json.dumps(variants, indent=1)[:6000])
    for name in VARIANTS:
        for m in ('pre1', 'eq/flop/1', 'eq/flop/3', 'eq/river/1', 'cat/flop', 'cat/river'):
            print(f'{name:10} {m:11} p10..p90 {summary["percentiles"][name][m]}')
    print(f'{time.time() - t0:.0f}s')
    if a.write:
        table['variants'] = variants
        table['_derivation'] = {k: summary[k] for k in ('method', 'samples', 'iters')} | {
            'script': 'tests/derive_bot_thresholds.py', 'summary': os.path.basename(SUMMARY)}
        with open(TABLE, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(table, f, indent=2, ensure_ascii=False)
            f.write('\n')
        with open(SUMMARY, 'w', encoding='utf-8', newline='\n') as f:
            json.dump(summary, f, indent=1, ensure_ascii=False)
            f.write('\n')
        print('written', TABLE, SUMMARY)


if __name__ == '__main__':
    main()
