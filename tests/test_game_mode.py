"""The lobby's game mode reaches the table: before 2026-12-14 create_table ignored game_mode, so a room created
as proportional betting ('ante') played with blinds. Also: the proportional mode passes the payout gate."""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('gm')
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_game_mode.py')], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(line[len('RESULT '):])


def test_ante_mode_reaches_engine_and_database(result):
    r = result['ante']
    assert r['created'], r
    assert (r['engine_mode'], r['db_mode']) == ('ante', 'ante')
    assert abs(r['engine_ante_pct'] - 0.05) < 1e-9 and abs(r['db_ante_pct'] - 0.05) < 1e-9


def test_blinds_mode_unchanged(result):
    r = result['blinds']
    assert r['created'] and (r['engine_mode'], r['db_mode']) == ('blinds', 'blinds'), r


def test_ante_with_short_deck_refused(result):
    r = result['ante_short_deck']
    assert not r['created'] and r['errors'], r


def test_unknown_mode_refused(result):
    r = result['bogus_mode']
    assert not r['created'] and r['errors'], r


@pytest.mark.skipif(os.environ.get('SKIP_SLOW') == '1', reason='SKIP_SLOW=1')
def test_ante_mode_payout_gate():
    env = dict(os.environ, PYTHONUTF8='1')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'gate1_bot_run.py'), '--hands', '300',
                        '--game-mode', 'ante'], env=env, capture_output=True, encoding='utf-8',
                       errors='replace', timeout=1800)
    assert r.returncode == 0 and 'GATE1 PASS' in r.stdout, r.stdout[-3000:] + r.stderr[-1000:]
