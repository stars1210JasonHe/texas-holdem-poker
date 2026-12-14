"""Gate 2, Pot-Limit Omaha: seeded PLO bot run (300+ hands), every payout recomputed independently with PokerKit's
OmahaHoldemHand, pot limit checked on every action, 0 freezes (200 actions / 5 s), chips conserved, coverage >= 1
each (multi-pot, odd chip, short all-in, bust, heads-up, over-limit request clamped, over-limit all-in capped).
Skip with SKIP_SLOW=1 (it takes several minutes)."""
import os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.mark.skipif(os.environ.get('SKIP_SLOW') == '1', reason='SKIP_SLOW=1')
def test_gate_plo_bot_run():
    env = dict(os.environ, PYTHONUTF8='1')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'gate1_bot_run.py'), '--hands', '300', '--variant', 'plo'],
                       env=env, capture_output=True, encoding='utf-8', errors='replace', timeout=3000)
    print(r.stdout[-1500:])
    assert r.returncode == 0 and 'GATE1 PASS' in r.stdout, r.stdout[-3000:] + r.stderr[-1000:]
