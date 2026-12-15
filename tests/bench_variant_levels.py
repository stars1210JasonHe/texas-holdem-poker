"""Bot level strength per variant: duplicate heads-up matches, bb/100 with a 95% confidence interval.

    python tests/bench_variant_levels.py OUT.json [--variants nlhe,short_deck,plo] [--deals 400] [--chunks 1]
                                         [--seed 1] [--workers 6] [--stack-bb 100]
                                         [--pairs advanced:intermediate,intermediate:beginner,advanced:beginner]

Same method as tests/bench_bot_strength.py, for any variant: two levels play heads-up; each deal is played twice
with seats AND hole cards swapped and the same board (the deck order is fixed by a per-deal seed), which cancels
most card luck. Both stacks are reset to --stack-bb big blinds (default 100; Short Deck: button blinds) before every
hand. The unit of the sample is the deal (two hands): mean and standard error over deals, scaled to bb per 100
hands; the 95% CI is mean +- 1.96 SE (normal approximation; deals are independent, hundreds to thousands per pair).

Each (variant, pair) is split into --chunks seeded chunks (seed derived from --seed, the chunk index and the pair),
run in parallel processes; results do not depend on --workers. The bot threshold profile in force is whatever
poker_engine.bot_thresholds loads (POKER_BOT_THRESHOLDS env var for an override file), recorded in the output.

A side of a pair is a level name, optionally with options after slashes (EXPERT only):
    expert/switch=20       SB push/fold up to 20 bb effective (default: POKER_EXPERT_SWITCH_BB, 12)
    expert/permuted=7      negative control: every table lookup reads the row of another class
                           (poker_engine.expert_tables.permutation(7))
    expert/river=1         live river solve on (needs POKER_PFSOLVE = the pfsolve binary, else it plays river=0);
                           expert/river=0 (the default) off; expert/river=scrambled the negative control of
                           docs/bots_expert/EXPECTED_RIVER.md (the same solve fed a wrong board)
    expert/ranges=narrow   the river solve's ranges narrowed by the flop and turn actions
                           (docs/bots_expert/EXPECTED_RANGE.md); ranges=chart (the default) the preflop-chart
                           ranges; ranges=scrambled the C-range negative control (narrowed on a wrong flop/turn)
The chunk seeds depend on the full side strings, so `expert` and `expert/switch=20` get different deals.

Reported, not used for any pass/fail (new, untested estimator): `allin_adjusted`, the same bb/100 with an all-in
EV adjustment (a control variate). When both players are all in before the river (no more betting possible), the
realised result of that hand is replaced by its expectation over the remaining board: equity * 2m - m for the
first-named side, m = the smaller total investment this hand, equity from poker_engine.equity.equity_vs_known
(exact over the runouts after the flop, 2000 sampled boards preflop, with a private RNG so the game is unchanged).
"""
import argparse
import contextlib
import io
import json
import math
import os
import random
import sys
import time
import zlib
from concurrent.futures import ProcessPoolExecutor

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

BB = 20
STACK = 100 * BB


def make_bot(player_id, name, spec, stack):
    """A Bot from a side spec ('advanced', 'expert/switch=20/permuted=7')."""
    from poker_engine.bot import Bot, BotLevel
    level, *opts = spec.split('/')
    bot = Bot(player_id, name, stack, BotLevel(level))
    for opt in opts:
        key, _, value = opt.partition('=')
        if level != 'expert' or key not in ('switch', 'permuted', 'river', 'ranges'):
            raise ValueError(f'unknown option {opt!r} for {level}')
        if key == 'switch':
            bot.expert_switch_bb = float(value)
        elif key == 'river':
            modes = {'1': 'on', '0': 'off', 'scrambled': 'scrambled'}
            if value not in modes:
                raise ValueError(f'river={value!r}: use 1, 0 or scrambled')
            bot.expert_river = modes[value]
        elif key == 'ranges':
            if value not in ('chart', 'narrow', 'scrambled'):
                raise ValueError(f'ranges={value!r}: use chart, narrow or scrambled')
            bot.expert_river_ranges = value
        else:
            from poker_engine import expert_tables
            bot.expert_tables = expert_tables.ExpertTables(permutation=expert_tables.permutation(int(value)))
    return bot


def _allin_snapshot(t, first, second):
    """Called after every bot action: the first time both players are committed and no more betting is possible."""
    from poker_engine.player import PlayerStatus
    def hook(_player):
        if t._allin is not None:
            return
        live = [p for p in (first, second) if p.status != PlayerStatus.FOLDED]
        if len(live) != 2 or not any(p.status == PlayerStatus.ALL_IN for p in live):
            return
        can_act = [p for p in live if p.status == PlayerStatus.PLAYING and p.chips > 0]
        if len(can_act) > 1 or any(p.current_bet < t.current_bet for p in can_act):
            return
        t._allin = {'board': list(t.community_cards), 'holes': [list(first.hole_cards), list(second.hole_cards)],
                    'invested': [first.total_bet, second.total_bet]}
    return hook


def _allin_ev(snap, deck_seed, variant=None):
    """Expected net chips of the first player from the snapshot (see module docstring)."""
    from poker_engine.equity import equity_vs_known
    if snap is None:
        return None
    rng = random.Random(deck_seed * 7 + 1)
    eq = equity_vs_known(snap['holes'][0], [snap['holes'][1]], snap['board'], max_boards=2000, rng=rng,
                         variant=variant)
    m = min(snap['invested'])
    return eq * 2 * m - m


def _play_hand(table_cls, variant, first, second, deck_seed, stack=STACK):
    """One hand; returns (first net, second net, finished, first's all-in-adjusted net)."""
    from poker_engine.table import GameStage
    t = table_cls('bench', 'bench', BB // 2, BB, 2, stack, variant=variant)
    t._allin = None
    t.on_bot_action = _allin_snapshot(t, first, second)
    with contextlib.redirect_stdout(io.StringIO()):
        for bot in (first, second):
            bot.chips = stack
            t.add_player(bot)
        state = random.getstate()
        random.seed(deck_seed)
        t.start_new_hand()
        random.setstate(state)
        guard = 0
        while t.game_stage != GameStage.FINISHED and guard < 40:
            guard += 1
            t.process_bot_actions()
        finished = t.game_stage == GameStage.FINISHED
    net = first.chips - stack
    ev = _allin_ev(t._allin, deck_seed, t.variant)
    return net, second.chips - stack, finished, (net if ev is None else ev)


def run_chunk(variant_name, level_a, level_b, deals, seed, chunk, stack_bb=100):
    """One chunk of a pair: `deals` duplicate deals; returns the per-deal results (bb won by level_a)."""
    time.sleep = lambda s: None
    from poker_engine.table import Table
    from poker_engine.variant import Variant
    from poker_engine import bot_thresholds
    variant = Variant.by_name(variant_name)
    stack = int(round(stack_bb * BB))
    chunk_seed = seed * 1_000_003 + chunk * 7919 + zlib.crc32(f'{variant_name}:{level_a}:{level_b}'.encode())
    rng = random.Random(chunk_seed)
    random.seed(chunk_seed)
    a, b = make_bot('a', 'A', level_a, stack), make_bot('b', 'B', level_b, stack)
    results, adjusted, unfinished, conserved_bad, allins = [], [], 0, 0, 0
    t0 = time.perf_counter()
    for _ in range(deals):
        deck_seed = rng.randrange(1 << 30)
        a1, b1, f1, e1 = _play_hand(Table, variant, a, b, deck_seed, stack)
        b2, a2, f2, e2b = _play_hand(Table, variant, b, a, deck_seed, stack)
        e2 = -e2b                      # the second hand's adjustment is computed for its first player, b
        unfinished += (not f1) + (not f2)
        conserved_bad += (a1 + b1 != 0) + (a2 + b2 != 0)
        allins += (e1 != a1) + (e2b != b2)
        results.append((a1 + a2) / BB)
        adjusted.append((e1 + e2) / BB)
    stats = {side: dict(bot.expert_stats) for side, bot in (('a', a), ('b', b))}
    times = {side: list(bot.river_solve_times) for side, bot in (('a', a), ('b', b))}
    range_times = {side: list(bot.river_range_times) for side, bot in (('a', a), ('b', b))}
    return {'key': (variant_name, level_a, level_b), 'results': results, 'adjusted': adjusted,
            'unfinished': unfinished, 'chip_errors': conserved_bad, 'allin_hands_adjusted': allins,
            'expert_stats': stats, 'river_solve_seconds': times, 'river_range_seconds': range_times,
            'profile': bot_thresholds.source(),
            'seconds': time.perf_counter() - t0}


def _quantile(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    lo = int(math.floor(k))
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def _mean_ci(values):
    n = len(values)
    mean = sum(values) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in values) / (n - 1))
    per100, se100 = mean / 2 * 100, sd / math.sqrt(n) / 2 * 100
    return per100, se100, sd


def summarize(variant_name, level_a, level_b, chunks):
    results = [x for c in chunks for x in c['results']]
    n = len(results)
    per100, se100, sd = _mean_ci(results)
    adj = [x for c in chunks for x in c.get('adjusted', [])]
    out = {'variant': variant_name, 'a': level_a, 'b': level_b, 'deals': n, 'hands': 2 * n,
           'bb_per_100': per100, 'se': se100, 'ci95': [per100 - 1.96 * se100, per100 + 1.96 * se100],
           'sd_per_deal_bb': sd, 'unfinished_hands': sum(c['unfinished'] for c in chunks),
           'chip_errors': sum(c['chip_errors'] for c in chunks), 'profile': chunks[0]['profile'],
           'cpu_seconds': sum(c['seconds'] for c in chunks)}
    if len(adj) == n:
        ap, ase, asd = _mean_ci(adj)
        out['allin_adjusted'] = {'bb_per_100': ap, 'se': ase, 'ci95': [ap - 1.96 * ase, ap + 1.96 * ase],
                                 'sd_per_deal_bb': asd,
                                 'hands_adjusted': sum(c.get('allin_hands_adjusted', 0) for c in chunks)}
    stats = {}
    for c in chunks:
        for side, s in c.get('expert_stats', {}).items():
            for k, v in s.items():
                stats.setdefault(side, {}).setdefault(k, 0)
                stats[side][k] += v
    out['expert_decisions'] = {side: s for side, s in stats.items() if any(s.values())}
    # throughput per worker process (chunk wall seconds summed), and the wall time of each fresh river solve
    out['hands_per_second'] = 2 * n / out['cpu_seconds'] if out['cpu_seconds'] > 0 else None
    solve_times = {}
    for c in chunks:
        for side, ts in c.get('river_solve_seconds', {}).items():
            solve_times.setdefault(side, []).extend(ts)
    out['river_solve_seconds'] = {side: {'n': len(ts), 'median': _quantile(ts, 0.5), 'p95': _quantile(ts, 0.95),
                                         'max': max(ts), 'sum': sum(ts)}
                                  for side, ts in solve_times.items() if ts}
    range_times = {}
    for c in chunks:
        for side, ts in c.get('river_range_seconds', {}).items():
            range_times.setdefault(side, []).extend(ts)
    out['river_range_seconds'] = {side: {'n': len(ts), 'median': _quantile(ts, 0.5), 'p95': _quantile(ts, 0.95),
                                         'max': max(ts), 'sum': sum(ts)}
                                  for side, ts in range_times.items() if ts}
    return out


def _job(args):
    return run_chunk(*args)


def main():
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--variants', default='nlhe,short_deck,plo')
    ap.add_argument('--pairs', default='advanced:intermediate,intermediate:beginner,advanced:beginner')
    ap.add_argument('--deals', type=int, default=400, help='duplicate deals per pair (2 hands each)')
    ap.add_argument('--chunks', type=int, default=1, help='split each pair into this many seeded chunks')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--workers', type=int, default=6)
    ap.add_argument('--stack-bb', type=float, default=100, help='both stacks are reset to this many big blinds')
    a = ap.parse_args()
    pairs = [(v, *p.split(':')) for v in a.variants.split(',') for p in a.pairs.split(',')]
    for _, la, lb in pairs:
        make_bot('x', 'X', la, STACK), make_bot('y', 'Y', lb, STACK)       # reject a bad spec before any work
    per = a.deals // a.chunks
    jobs = [(v, la, lb, per, a.seed, c, a.stack_bb) for (v, la, lb) in pairs for c in range(a.chunks)]
    with ProcessPoolExecutor(a.workers) as pool:
        chunks = list(pool.map(_job, jobs))
    results = []
    for (v, la, lb) in pairs:
        r = summarize(v, la, lb, [c for c in chunks if c['key'] == (v, la, lb)])
        results.append(r)
        adj = r.get('allin_adjusted')
        extra = (f'  [all-in adjusted {adj["bb_per_100"]:+.1f} [{adj["ci95"][0]:+.1f}, {adj["ci95"][1]:+.1f}], '
                 f'sd {adj["sd_per_deal_bb"]:.1f}, {adj["hands_adjusted"]} hands]') if adj else ''
        print(f'{v:10} {la:>12} vs {lb:<12} {r["bb_per_100"]:+8.1f} bb/100  '
              f'95% CI [{r["ci95"][0]:+.1f}, {r["ci95"][1]:+.1f}]  ({r["hands"]} hands, '
              f'sd/deal {r["sd_per_deal_bb"]:.1f} bb, unfinished {r["unfinished_hands"]}, '
              f'chip errors {r["chip_errors"]}, cpu {r["cpu_seconds"]:.0f}s){extra}', flush=True)
        if r['expert_decisions']:
            print(f'{"":10} expert decisions: {r["expert_decisions"]}', flush=True)
        for side, st in r['river_solve_seconds'].items():
            print(f'{"":10} river solves ({side}): {st["n"]}, wall s median {st["median"]:.3f} p95 {st["p95"]:.3f} '
                  f'max {st["max"]:.3f}', flush=True)
        for side, st in r['river_range_seconds'].items():
            print(f'{"":10} range narrowing ({side}): {st["n"]} decisions, wall s median {st["median"]:.3f} '
                  f'p95 {st["p95"]:.3f} max {st["max"]:.3f}', flush=True)
        if r['hands_per_second']:
            print(f'{"":10} {r["hands_per_second"]:.1f} hands/s per worker', flush=True)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'args': vars(a), 'results': results}, f, indent=1)


if __name__ == '__main__':
    main()
