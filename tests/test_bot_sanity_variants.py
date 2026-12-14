"""Gate 2 bot sanity: Short Deck bots actually play (PLAN Phase 2, Gate 2).

A 300-hand seeded bot run on Short Deck (tests/golden/record.py --variant short_deck) against the NLHE baseline
(the first 300 hands of the frozen golden master, which test_golden_master proves equal to a fresh NLHE run of
the same recorder and seed). Pass:
  - share of hands with a voluntary bet/raise/all-in >= half the NLHE share;
  - share of hands reaching showdown >= half the NLHE share;
  - no freeze (hand unfinished within 200 actions), chips conserved every hand;
  - every Short Deck deck is 36 cards and no card below 6 appears in a deck, a hand or on a board.
A bot that only folds (or only checks/folds) has a bet/raise share of 0 and fails.
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
HANDS = int(os.environ.get('SANITY_HANDS', '300'))
AGGRESSIVE = ('bet', 'raise', 'all_in')


def rates(records):
    n = len(records)
    aggr = sum(any(a[4] in AGGRESSIVE for a in r['actions']) for r in records)
    showdown = sum(bool(r.get('is_showdown')) for r in records)
    return n, aggr / n, showdown / n


def load(path, limit):
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()][:limit]


def test_short_deck_bots_play_like_nlhe_bots(tmp_path):
    out = tmp_path / 'sd.jsonl'
    env = dict(os.environ, PYTHONHASHSEED='0', PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'golden', 'record.py'), str(out), '--hands', str(HANDS),
                        '--seed', '20261214', '--variant', 'short_deck'],
                       cwd=REPO, env=env, capture_output=True, encoding='utf-8', errors='replace', timeout=1800)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    sd = load(out, HANDS)
    nl = load(os.path.join(HERE, 'golden', 'nlhe_ffdf949_500.jsonl'), HANDS)

    n_sd, aggr_sd, show_sd = rates(sd)
    n_nl, aggr_nl, show_nl = rates(nl)
    print(f'\nNLHE  {n_nl} hands: bet/raise in {aggr_nl:.1%}, showdown {show_nl:.1%}'
          f'\nSHORT {n_sd} hands: bet/raise in {aggr_sd:.1%}, showdown {show_sd:.1%}')

    assert n_sd == HANDS, f'short deck run stopped after {n_sd} hands (freeze?)'
    assert not [x['hand'] for x in sd if x.get('freeze')]
    assert all(x['chips_conserved'] for x in sd)
    assert aggr_sd > 0 and show_sd > 0
    assert aggr_sd >= 0.5 * aggr_nl, (aggr_sd, aggr_nl)
    assert show_sd >= 0.5 * show_nl, (show_sd, show_nl)

    low = {'2', '3', '4', '5'}
    for x in sd:
        assert len(x['deck']) == 36
        seen = x['deck'] + x['board'] + [c for h in x['holes'].values() for c in h]
        assert not [c for c in seen if c[:-1] in low], x['hand']
        assert all(len(h) == 2 for h in x['holes'].values())
