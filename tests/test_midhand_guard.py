"""A hand in progress cannot be ended by vote_next_round or restart_game (review findings 2026-12-14).

Before the fix (measured with tests/socket_midhand.py): vote_next_round sent on the human's turn started hand 2 and
30 chips vanished (2000 -> 1970); restart_game sent while one player was all-in reset every stack, so the all-in
player escaped the hand.
"""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('midhand')
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_midhand.py')], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[len('RESULT '):])
    assert 'setup_failed' not in out, out
    return out


def test_vote_mid_hand_refused(result):
    r = result['vote_mid_hand']
    assert not r['new_hand'] and r['chips_conserved'] and r['errors'], r


def test_restart_while_all_in_refused(result):
    r = result['restart_mid_allin']
    assert not r['restarted'] and not r['new_hand'] and r['errors'], r


def test_maintenance_keeps_all_in_player(result):
    r = result['cleanup_mid_allin']
    assert r['all_in_player_still_seated'] and r['chips_conserved'], r
