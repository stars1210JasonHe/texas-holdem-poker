"""NLHE golden master: a seeded 100-game bot run must reproduce tests/golden/nlhe_baseline.jsonl byte for byte.

The baseline was recorded 2026-12-14 after the action-order fix (484 hands, 3920 actions). Against the
recording made before the fix, 75 of 100 games were identical and in the other 25 the first difference
was always WHO acts next (tests/golden_master.py diff). Any engine change that alters NLHE behaviour
breaks this test; if a change is meant to alter it, re-record and explain the diff in the commit.
Skip with SKIP_GOLDEN=1 (takes ~2 minutes).
"""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
BASELINE = os.path.join(HERE, 'golden', 'nlhe_baseline.jsonl')


@pytest.mark.skipif(os.environ.get('SKIP_GOLDEN') == '1', reason='SKIP_GOLDEN=1')
def test_nlhe_golden_master(tmp_path):
    out = tmp_path / 'now.jsonl'
    env = dict(os.environ, PYTHONUTF8='1')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'golden_master.py'), 'record', str(out)],
                       env=env, capture_output=True, encoding='utf-8', errors='replace', timeout=900)
    assert r.returncode == 0, r.stderr[-2000:]
    now = out.read_bytes()
    base = open(BASELINE, 'rb').read()
    if now != base:
        d = subprocess.run([sys.executable, os.path.join(HERE, 'golden_master.py'), 'diff', BASELINE, str(out)],
                           env=env, capture_output=True, encoding='utf-8', errors='replace', timeout=300)
        pytest.fail('NLHE behaviour changed vs the golden master:\n' + d.stdout[-3000:])
