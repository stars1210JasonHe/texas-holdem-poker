"""Card visibility over every socket payload (tests/socket_card_visibility.py in a subprocess, temp cwd).

Security-critical: no client (seated player or spectator) receives another player's face-down card unless it was
shown at a real showdown, and no client receives a card that is in nobody's hand and not on the board. The scan is
shown able to fail: a planted leak and a planted deck card are flagged, and the cards legitimately shown at
showdowns are seen (shown_seen > 0).
"""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


@pytest.fixture(scope='module')
def result(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('vis')
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_card_visibility.py')], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=600)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    res = json.loads(line[len('RESULT '):])
    assert 'crash' not in res, res['crash']
    return res


def test_every_scenario_ran(result):
    kinds = {(s['variant'], s['kind']) for s in result['scenarios']}
    assert kinds == {(v, k) for v in ('nlhe', 'short_deck', 'plo') for k in ('humans', 'bots')}, result['scenarios']
    for s in result['scenarios']:
        if s['kind'] == 'humans':
            assert s['showdown'] and s['fold_win'], s
        else:
            assert s['hands'] >= 1, s
    assert result['errors'] == [], result['errors']


def test_the_scan_can_fail(result):
    assert result['control'] == {'leak_flagged': True, 'deck_card_flagged': True}, result['control']
    assert result['shown_seen'] > 0, 'no shown card was ever seen: the scan may not be looking'
    assert result['events'] > 300 and result['cards'] > 500, (result['events'], result['cards'])


def test_no_hidden_card_reaches_another_client(result):
    assert result['leaks'] == [], result['leaks']


def test_no_card_outside_the_hands_and_board_is_sent(result):
    assert result['unexpected'] == [], result['unexpected']


def test_every_emitted_table_state_carries_a_valid_contract_state(result):
    assert result['state_missing'] == 0, result['state_missing']
    assert result['states'] > 300, result['states']
    assert result['invalid_states'] == [], result['invalid_states']
    assert result['foreign_viewer'] == [], result['foreign_viewer']


def test_private_cards_and_turn_notices_use_the_contract(result):
    assert result['your_cards'] > 0 and result['your_cards_with_down_cards'] == result['your_cards'], result
    assert result['your_turn'] > 0 and result['your_turn_with_legal'] == result['your_turn'], result


def test_rooms_are_rebuilt_through_the_family_registry(result):
    assert result['registry'] == {'used_registry': True, 'variant': 'plo'}, result['registry']
