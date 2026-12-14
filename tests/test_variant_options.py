"""Short Deck hand order as a room option (tests/socket_variant_options.py in a subprocess, temp cwd)."""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('vopt')
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_variant_options.py')], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(line[len('RESULT '):])


def test_new_rooms_default_to_straight_over_trips_and_the_choice_is_kept(result):
    assert result['created'] == {'default': True, 'false': False, 'true': True, 'bad_refused': True}, result


def test_players_and_lobby_see_the_order(result):
    assert result['state_carries_order'], result
    assert result['lobby'] == {'false': False, 'true': True}, result


def test_the_order_survives_a_restart(result):
    assert result['restored'] == {'default': True, 'false': False, 'true': True}, result


def test_a_room_stored_before_the_option_keeps_trips_over_straight(result):
    assert result['legacy_restored'] is False, result
