"""Gate 2 bot sanity: Short Deck and PLO bots actually play (PLAN Phase 2, Gate 2).

Three seeded 300-hand bot runs of tests/golden/variant_bot_recorder.py with the same seed, one per variant, recorded
now on the current tree (so the NLHE side always reflects the current NLHE engine). Pass, per variant:
  - share of hands with a voluntary bet/raise/all-in >= half the NLHE share;
  - share of hands reaching showdown >= half the NLHE share;
  - no freeze (hand unfinished within 200 actions), chips conserved every hand, in every run;
  - Short Deck: every deck is 36 cards and no card below 6 appears in a deck, a hand or on a board;
  - PLO: every deck is 52 cards and every player holds 4 hole cards.
A bot that only folds (or only checks/folds) has a bet/raise share of 0 and fails.
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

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


@pytest.fixture(scope='module')
def runs(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('sanity')
    names = ('nlhe', 'short_deck', 'plo')
    with ThreadPoolExecutor(len(names)) as pool:
        futures = {v: pool.submit(record, v, tmp / f'{v}.jsonl') for v in names}
        return {v: f.result() for v, f in futures.items()}


def check_against_nlhe(name, run, nl):
    n_v, aggr_v, show_v = rates(run)
    n_nl, aggr_nl, show_nl = rates(nl)
    print(f'\nNLHE  {n_nl} hands: bet/raise in {aggr_nl:.1%}, showdown {show_nl:.1%}'
          f'\n{name.upper():5} {n_v} hands: bet/raise in {aggr_v:.1%}, showdown {show_v:.1%}')
    for label, r in ((name, run), ('nlhe', nl)):
        assert len(r) == HANDS, f'{label} run stopped after {len(r)} hands (freeze?)'
        assert not [x['hand'] for x in r if x.get('freeze')], label
        assert all(x['chips_conserved'] for x in r), label
    assert aggr_v > 0 and show_v > 0
    assert aggr_v >= 0.5 * aggr_nl, (aggr_v, aggr_nl)
    assert show_v >= 0.5 * show_nl, (show_v, show_nl)


def test_short_deck_bots_play_like_nlhe_bots(runs):
    sd = runs['short_deck']
    check_against_nlhe('short', sd, runs['nlhe'])
    low = {'2', '3', '4', '5'}
    for x in sd:
        assert len(x['deck']) == 36
        seen = x['deck'] + x['board'] + [c for h in x['holes'].values() for c in h]
        assert not [c for c in seen if c[:-1] in low], x['hand']
        assert all(len(h) == 2 for h in x['holes'].values())


def test_plo_bots_play_like_nlhe_bots(runs):
    plo = runs['plo']
    check_against_nlhe('plo', plo, runs['nlhe'])
    for x in plo:
        assert len(x['deck']) == 52
        assert all(len(h) == 4 for h in x['holes'].values()), x['hand']
