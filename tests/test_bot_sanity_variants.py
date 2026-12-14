"""Gate 2 bot sanity: Short Deck bots actually play (PLAN Phase 2, Gate 2).

Two seeded 300-hand bot runs of tests/golden/variant_bot_recorder.py with the same seed, one per variant, recorded
now on the current tree (so the NLHE side always reflects the current NLHE engine). Pass:
  - share of Short Deck hands with a voluntary bet/raise/all-in >= half the NLHE share;
  - share of Short Deck hands reaching showdown >= half the NLHE share;
  - no freeze (hand unfinished within 200 actions), chips conserved every hand, in both runs;
  - every Short Deck deck is 36 cards and no card below 6 appears in a deck, a hand or on a board.
A bot that only folds (or only checks/folds) has a bet/raise share of 0 and fails.
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
RECORDER = os.path.join(HERE, 'golden', 'variant_bot_recorder.py')
HANDS = int(os.environ.get('SANITY_HANDS', '300'))
AGGRESSIVE = ('bet', 'raise', 'all_in')


def rates(records):
    n = len(records)
    aggr = sum(any(a[4] in AGGRESSIVE for a in r['actions']) for r in records)
    showdown = sum(bool(r.get('is_showdown')) for r in records)
    return n, aggr / n, showdown / n


def record(variant, out):
    env = dict(os.environ, PYTHONHASHSEED='0', PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    r = subprocess.run([sys.executable, RECORDER, str(out), '--hands', str(HANDS), '--seed', '20261214',
                        '--variant', variant],
                       cwd=REPO, env=env, capture_output=True, encoding='utf-8', errors='replace', timeout=1800)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    with open(out, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def test_short_deck_bots_play_like_nlhe_bots(tmp_path):
    with ThreadPoolExecutor(2) as pool:
        f_sd = pool.submit(record, 'short_deck', tmp_path / 'sd.jsonl')
        f_nl = pool.submit(record, 'nlhe', tmp_path / 'nl.jsonl')
        sd, nl = f_sd.result(), f_nl.result()

    n_sd, aggr_sd, show_sd = rates(sd)
    n_nl, aggr_nl, show_nl = rates(nl)
    print(f'\nNLHE  {n_nl} hands: bet/raise in {aggr_nl:.1%}, showdown {show_nl:.1%}'
          f'\nSHORT {n_sd} hands: bet/raise in {aggr_sd:.1%}, showdown {show_sd:.1%}')

    for name, run in (('short deck', sd), ('nlhe', nl)):
        assert len(run) == HANDS, f'{name} run stopped after {len(run)} hands (freeze?)'
        assert not [x['hand'] for x in run if x.get('freeze')], name
        assert all(x['chips_conserved'] for x in run), name
    assert aggr_sd > 0 and show_sd > 0
    assert aggr_sd >= 0.5 * aggr_nl, (aggr_sd, aggr_nl)
    assert show_sd >= 0.5 * show_nl, (show_sd, show_nl)

    low = {'2', '3', '4', '5'}
    for x in sd:
        assert len(x['deck']) == 36
        seen = x['deck'] + x['board'] + [c for h in x['holes'].values() for c in h]
        assert not [c for c in seen if c[:-1] in low], x['hand']
        assert all(len(h) == 2 for h in x['holes'].values())
