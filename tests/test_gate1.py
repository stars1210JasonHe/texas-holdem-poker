"""Gate 1 as a test: seeded bot run, every payout recomputed independently with PokerKit, coverage >= 1 each.
Skip with SKIP_SLOW=1 (it takes a few minutes)."""
import os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.skipif(os.environ.get('SKIP_SLOW') == '1', reason='SKIP_SLOW=1')
def test_gate1_bot_run():
    env = dict(os.environ, PYTHONUTF8='1')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'gate1_bot_run.py'), '--hands', '500'], env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=1800)
    assert r.returncode == 0 and 'GATE1 PASS' in r.stdout, r.stdout[-3000:] + r.stderr[-1000:]
