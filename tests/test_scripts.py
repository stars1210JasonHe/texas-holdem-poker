"""Runs each check script in its own process and fails if it fails.

A script passes only if: exit code 0, no 'FAIL ' line, and at least MIN_PASS 'PASS ' lines.
The minimum catches a script that silently stops running its checks (counts measured 2026-12-14
on the merged tree; raise them when you add checks, never lower them to make a run pass).
"""
import os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

MIN_PASS = {
    'test_bot_games.py': 1,
    'test_bot_strategy.py': 15,
    'test_equity.py': 8,
    'test_game_over.py': 6,
    'test_table_rules.py': 26,
}


def run_script(name, timeout=900):
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    return subprocess.run([sys.executable, os.path.join(HERE, name)], cwd=REPO, env=env,
                          capture_output=True, encoding='utf-8', errors='replace', timeout=timeout)


@pytest.mark.parametrize('name', sorted(MIN_PASS))
def test_script(name):
    r = run_script(name)
    out = (r.stdout or '') + (r.stderr or '')
    lines = out.splitlines()
    fails = [l for l in lines if l.startswith('FAIL ')]
    passes = [l for l in lines if l.startswith('PASS ')]
    assert r.returncode == 0, f'{name} exit {r.returncode}\n' + '\n'.join(lines[-30:])
    assert not fails, f'{name}: ' + '; '.join(fails)
    assert len(passes) >= MIN_PASS[name], f'{name}: only {len(passes)} PASS lines, expected >= {MIN_PASS[name]}'
