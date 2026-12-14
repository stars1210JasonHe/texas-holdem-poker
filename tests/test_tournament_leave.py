"""A human leaving a running tournament (README: tournament rules).

Before 2026-12-14: when a departure left one player with chips, the tournament never finished (no hand could be
dealt, so the hand-settlement hook that records eliminations never ran again, and no game_over was sent).
Now a departure between hands is recorded at once; if one player is left, that player is 1st.
A dropped connection is a departure only with POKER_ABSENT_TOURNAMENT=eliminate; the default blind_off (WS6, Euler's
plan v0.3) keeps the absent player's seat, dealt in and checked/folded automatically, so the tournament goes on.
"""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))


def run(scenario, tmp_path_factory, **extra_env):
    cwd = tmp_path_factory.mktemp('leave_' + scenario)
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading', **extra_env)
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_leave.py'), scenario], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    res = json.loads(line[len('RESULT '):])
    assert 'exception' not in res, res['exception']
    return res


@pytest.mark.parametrize('scenario', ['two_humans', 'two_humans_disc'])
def test_departure_leaving_one_player_finishes_the_tournament(tmp_path_factory, scenario):
    r = run(scenario, tmp_path_factory, POKER_ABSENT_TOURNAMENT='eliminate')
    a, b = r['ids']['A'], r['ids']['B']
    assert r['seated'] == 2 and r['hand1_bust_order'] == [], r   # hand 1 was played and busted nobody
    t = r['tournament']
    assert t['finished'], t
    assert r['winner']['id'] == a
    assert [(s['id'], s['place']) for s in t['standings']] == [(a, 1), (b, 2)]
    assert r['bust_ids'] == [b]
    # A is told, with the tournament standings
    go = r['game_over']
    assert go and go.get('tournament') and go['champion'] == 'LA_' + scenario
    assert [s['place'] for s in go['standings']] == [1, 2]
    # the finished state is in the database checkpoint (survives a restart)
    assert r['db_state'] and r['db_state']['finished'] and r['db_state']['winner']['id'] == a


def test_dropped_connection_keeps_the_seat_under_blind_off(tmp_path_factory):
    """The WS6 default: B's connection drops after hand 1 and is not restored. B keeps the seat and is marked away
    (dealt in, checked/folded automatically); nobody is eliminated and the tournament is not over."""
    r = run('two_humans_disc', tmp_path_factory, POKER_ABSENT_TOURNAMENT='blind_off')
    a, b = r['ids']['A'], r['ids']['B']
    assert r['seated'] == 2 and r['hand1_bust_order'] == [], r
    assert not r['tournament']['finished'] and r['winner'] is None and r['game_over'] is None
    assert r['bust_ids'] == [] and r['b_seated'], (r['bust_ids'], r['b_seated'])
    assert r['b_status'] == 'disconnected', (r['b_status'], r['away_ids'])   # no next hand is dealt in the run


def test_departure_leaving_two_players_does_not_finish(tmp_path_factory):
    r = run('with_bot', tmp_path_factory)
    a, b = r['ids']['A'], r['ids']['B']
    assert r['seated'] == 3 and r['hand1_bust_order'] == [], r
    t = r['tournament']
    assert not t['finished'] and r['winner'] is None
    assert r['game_over'] is None
    assert r['bust_ids'] == [b] and t['remaining'] == 2
    assert r['next_hand_started'] and r['next_hand_dealt'] == sorted([a, r['bot_id']])


def test_departure_during_a_hand(tmp_path_factory):
    """B leaves while hand 1 is running, A alone in it: the hand is settled and A wins the tournament."""
    r = run('mid_hand', tmp_path_factory)
    a, b = r['ids']['A'], r['ids']['B']
    t = r['tournament']
    assert t['finished'] and r['winner']['id'] == a, (r['stage'], t, r['a_events'][-15:])
    assert r['bust_ids'] == [b]
    assert r['game_over'] and r['game_over'].get('tournament')
