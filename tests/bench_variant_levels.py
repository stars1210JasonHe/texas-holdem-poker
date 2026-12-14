"""Bot level strength per variant: duplicate heads-up matches, bb/100 with a 95% confidence interval.

    python tests/bench_variant_levels.py OUT.json [--variants nlhe,short_deck,plo] [--deals 400] [--chunks 1]
                                         [--seed 1] [--workers 6]
                                         [--pairs advanced:intermediate,intermediate:beginner,advanced:beginner]

Same method as tests/bench_bot_strength.py, for any variant: two levels play heads-up; each deal is played twice
with seats AND hole cards swapped and the same board (the deck order is fixed by a per-deal seed), which cancels
most card luck. Both stacks are reset to 100 big blinds (Short Deck: 100 button blinds) before every hand. The unit
of the sample is the deal (two hands): mean and standard error over deals, scaled to bb per 100 hands; the 95% CI is
mean +- 1.96 SE (normal approximation; deals are independent, hundreds to thousands per pair).

Each (variant, pair) is split into --chunks seeded chunks (seed derived from --seed, the chunk index and the pair),
run in parallel processes; results do not depend on --workers. The bot threshold profile in force is whatever
poker_engine.bot_thresholds loads (POKER_BOT_THRESHOLDS env var for an override file), recorded in the output.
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


def _play_hand(table_cls, variant, first, second, deck_seed):
    from poker_engine.table import GameStage
    t = table_cls('bench', 'bench', BB // 2, BB, 2, STACK, variant=variant)
    with contextlib.redirect_stdout(io.StringIO()):
        for bot in (first, second):
            bot.chips = STACK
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
    return first.chips - STACK, second.chips - STACK, finished


def run_chunk(variant_name, level_a, level_b, deals, seed, chunk):
    """One chunk of a pair: `deals` duplicate deals; returns the per-deal results (bb won by level_a)."""
    time.sleep = lambda s: None
    from poker_engine.table import Table
    from poker_engine.bot import Bot, BotLevel
    from poker_engine.variant import Variant
    from poker_engine import bot_thresholds
    variant = Variant.by_name(variant_name)
    chunk_seed = seed * 1_000_003 + chunk * 7919 + zlib.crc32(f'{variant_name}:{level_a}:{level_b}'.encode())
    rng = random.Random(chunk_seed)
    random.seed(chunk_seed)
    a, b = Bot('a', 'A', STACK, BotLevel(level_a)), Bot('b', 'B', STACK, BotLevel(level_b))
    results, unfinished, conserved_bad = [], 0, 0
    t0 = time.perf_counter()
    for _ in range(deals):
        deck_seed = rng.randrange(1 << 30)
        a1, b1, f1 = _play_hand(Table, variant, a, b, deck_seed)
        b2, a2, f2 = _play_hand(Table, variant, b, a, deck_seed)
        unfinished += (not f1) + (not f2)
        conserved_bad += (a1 + b1 != 0) + (a2 + b2 != 0)
        results.append((a1 + a2) / BB)
    return {'key': (variant_name, level_a, level_b), 'results': results, 'unfinished': unfinished,
            'chip_errors': conserved_bad, 'profile': bot_thresholds.source(), 'seconds': time.perf_counter() - t0}


def summarize(variant_name, level_a, level_b, chunks):
    results = [x for c in chunks for x in c['results']]
    n = len(results)
    mean = sum(results) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in results) / (n - 1))
    per100, se100 = mean / 2 * 100, sd / math.sqrt(n) / 2 * 100
    return {'variant': variant_name, 'a': level_a, 'b': level_b, 'deals': n, 'hands': 2 * n,
            'bb_per_100': per100, 'se': se100, 'ci95': [per100 - 1.96 * se100, per100 + 1.96 * se100],
            'sd_per_deal_bb': sd, 'unfinished_hands': sum(c['unfinished'] for c in chunks),
            'chip_errors': sum(c['chip_errors'] for c in chunks), 'profile': chunks[0]['profile'],
            'cpu_seconds': sum(c['seconds'] for c in chunks)}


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
    a = ap.parse_args()
    pairs = [(v, *p.split(':')) for v in a.variants.split(',') for p in a.pairs.split(',')]
    per = a.deals // a.chunks
    jobs = [(v, la, lb, per, a.seed, c) for (v, la, lb) in pairs for c in range(a.chunks)]
    with ProcessPoolExecutor(a.workers) as pool:
        chunks = list(pool.map(_job, jobs))
    results = []
    for (v, la, lb) in pairs:
        r = summarize(v, la, lb, [c for c in chunks if c['key'] == (v, la, lb)])
        results.append(r)
        print(f'{v:10} {la:>12} vs {lb:<12} {r["bb_per_100"]:+8.1f} bb/100  '
              f'95% CI [{r["ci95"][0]:+.1f}, {r["ci95"][1]:+.1f}]  ({r["hands"]} hands, '
              f'sd/deal {r["sd_per_deal_bb"]:.1f} bb, unfinished {r["unfinished_hands"]}, '
              f'chip errors {r["chip_errors"]}, cpu {r["cpu_seconds"]:.0f}s)', flush=True)
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        json.dump({'args': vars(a), 'results': results}, f, indent=1)


if __name__ == '__main__':
    main()
