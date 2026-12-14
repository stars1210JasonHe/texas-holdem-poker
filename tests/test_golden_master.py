"""Gate (b): the NLHE golden master recorded on ffdf949 replays byte-identically.

tests/golden/nlhe_ffdf949_500.jsonl was recorded by tests/golden/record.py on commit ffdf949 (before any
Variant code): 500 seeded bot hands, deck order, every action, pots, payouts. This test re-records with the
same seed on the current tree and compares bytes. GOLDEN_HANDS=<n> compares only the first n hands
(faster; the full 500 is the gate).

NOTE: the action-order fix in Table.get_current_player (main clone) changes NLHE play on purpose; after it is
merged the baseline must be re-recorded on the fixed tree (PLAN Phase 1 step 3), not this test relaxed.
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
BASELINE = os.path.join(HERE, 'golden', 'nlhe_ffdf949_500.jsonl')


def test_nlhe_golden_master_byte_identical(tmp_path):
    hands = int(os.environ.get('GOLDEN_HANDS', '500'))
    out = tmp_path / 'replay.jsonl'
    env = dict(os.environ, PYTHONHASHSEED='0', PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'golden', 'record.py'), str(out),
                        '--hands', str(hands), '--seed', '20261214'],
                       cwd=REPO, env=env, capture_output=True, encoding='utf-8', errors='replace', timeout=1800)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
    with open(BASELINE, 'rb') as f:
        expected = f.read().replace(b'\r\n', b'\n').split(b'\n')[:hands]
    with open(out, 'rb') as f:
        got = f.read().split(b'\n')[:hands]
    assert len(expected) == hands and len(got) == hands
    first = next((i for i, (a, b) in enumerate(zip(expected, got)) if a != b), None)
    assert first is None, f'hand {first + 1} differs:\nexpected {expected[first][:400]!r}\n     got {got[first][:400]!r}'
