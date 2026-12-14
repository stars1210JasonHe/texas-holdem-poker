"""Disconnecting mid-hand keeps a folded player folded and an all-in player in the pot (review finding #6).

Measured before the fix (tests/socket_disconnect.py): a folded player who disconnected and reconnected came back as
PLAYING in the same hand; an all-in player who disconnected stopped being a contender and came back BROKE.
"""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('dc')
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_disconnect.py')], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[len('RESULT '):])
    assert 'setup_failed' not in out, out
    return out


def test_folded_player_stays_folded(result):
    r = result['folded']
    assert (r['status_after_disconnect'], r['status_after_reconnect']) == ('folded', 'folded'), r


def test_all_in_player_stays_in_the_pot(result):
    r = result['all_in']
    assert r['status_after_disconnect'] == 'all_in' and r['contender_while_away'], r
    assert r['status_after_reconnect'] != 'broke' or not r['same_hand'], r


def test_offline_player_not_dealt_next_hand(result):
    r = result['offline_next_hand']
    assert r['status_at_deal'] == 'disconnected', r


def test_all_in_player_not_removed_before_the_hand_ends(result):
    r = result['allin_removal']
    assert r == {'seated_during_hand': True, 'seated_after_hand': False}, r


def test_reconnect_cancels_the_pending_removal(result):
    r = result['reconnect_cancels']
    assert r == {'seated_right_after_hand': True}, r
