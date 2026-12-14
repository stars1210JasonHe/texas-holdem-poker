"""A tournament room survives a server restart (README: "Tournaments and server restarts").

Three processes share one temp cwd, hence one SQLite file:
  1. play: create a 4-entrant sit-and-go through the socket events, play until the level has risen and someone
     has busted, deal the next hand and exit abruptly in the middle of it;
  2. reload lobby: fresh interpreter, the lobby list reloads the room (first reload site), then the player rejoins;
  3. reload join: fresh interpreter, joining reloads the room (second reload site), then one more hand is played.
Rule checked: the state at the end of the last completed hand is restored; the hand cut off by the restart is void.
Before 2026-12-14 the reloaded room had no tournament at all (tournament=None, a cash table).
"""
import json, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SEED = 7
STACK, ENTRANTS, HANDS_PER_LEVEL = 300, 4, 2
SCHEDULE = [[10, 20], [25, 50], [50, 100], [100, 200], [150, 300], [200, 400]]


def run_phase(cwd, *args):
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_restart.py'), *args], cwd=str(cwd), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    res = json.loads(line[len('RESULT '):])
    assert 'exception' not in res, res['exception']
    return res


@pytest.fixture(scope='module')
def phases(tmp_path_factory):
    cwd = tmp_path_factory.mktemp('restart')
    play = run_phase(cwd, 'play', str(SEED))
    assert play.get('created'), play
    assert not play.get('game_over_before_preconditions'), 'tournament ended before the test preconditions'
    assert play.get('at_hand_end'), play
    assert play.get('cookie'), play
    lobby = run_phase(cwd, 'reload', 'lobby', play['table_id'], play['nickname'], play['cookie'])
    join = run_phase(cwd, 'reload', 'join', play['table_id'], play['nickname'], play['cookie'])
    return play, lobby, join


def test_preconditions_level_rose_someone_busted_and_exit_was_mid_hand(phases):
    play, _, _ = phases
    before = play['at_hand_end']
    assert before['tournament']['level'] >= 2
    assert len(before['bust_ids']) >= 1
    assert before['tournament']['remaining'] >= 2 and not before['tournament']['finished']
    # the process exited during the next hand: the tournament had already counted it
    assert play['at_exit']['stage'] not in ('waiting', 'finished')
    assert play['hands_played_at_exit'] == before['tournament']['hands_played'] + 1
    assert play['db_row_at_hand_end']['tournament_state'], 'checkpoint not written at hand end'


@pytest.mark.parametrize('which', ['lobby', 'join'])
def test_reloaded_room_is_the_same_tournament(phases, which):
    play, lobby, join = phases
    res = {'lobby': lobby, 'join': join}[which]
    assert res['tables_in_memory_at_start'] == 0, 'not a fresh process'
    assert res['joined'] and res['reconnected'], res
    before, after = play['at_hand_end'], res['after_reload']
    t = after['tournament']
    assert t is not None, 'room came back as a cash table'
    # settings
    assert t['schedule'] == SCHEDULE
    assert (t['hands_per_level'], t['starting_stack'], t['entrants']) == (HANDS_PER_LEVEL, STACK, ENTRANTS)
    # progress = end of the last completed hand; the hand cut off by the restart is void
    assert t['started'] and not t['finished']
    assert t['hands_played'] == before['tournament']['hands_played']
    assert t['level'] == before['tournament']['level']
    assert after['entrants'] == before['entrants']
    assert after['bust_ids'] == before['bust_ids']
    assert t['bust_order'] == before['tournament']['bust_order']
    assert after['chips'] == before['chips']
    assert sum(after['chips'].values()) == STACK * ENTRANTS
    assert after['seats'] == before['seats']
    assert after['dealer_id'] == before['dealer_id']
    for pid in before['bust_ids']:
        assert after['chips'][pid] == 0 and after['status'][pid] == 'broke'
    assert res['joined_state_tournament'] and res['joined_state_tournament']['hands_played'] == t['hands_played']
    if which == 'lobby':
        assert res['lobby_row'] and res['lobby_row']['tournament'] is True


def test_next_hand_after_restart_continues_the_schedule(phases):
    play, _, join = phases
    before = play['at_hand_end']
    hand = join['next_hand']
    assert 'started' in hand and 'ended' in hand, hand
    n = before['tournament']['hands_played'] + 1
    level = min((n - 1) // HANDS_PER_LEVEL, len(SCHEDULE) - 1)
    assert [hand['started']['small_blind'], hand['started']['big_blind']] == SCHEDULE[level]
    alive = [pid for pid in before['entrants'] if pid not in before['bust_ids']]
    assert sorted(hand['dealt']) == sorted(alive), 'busted players dealt in, or live ones left out'
    # the button moves on from the dealer saved at the checkpoint, to the next live seat
    seats = before['seats']
    order = sorted(alive, key=lambda pid: seats[pid])
    prev = seats[before['dealer_id']]
    expected = next((pid for pid in order if seats[pid] > prev), order[0])
    assert hand['started']['dealer_id'] == expected
    end = hand['ended']['tournament']
    assert end['hands_played'] == n
    assert sum(hand['ended']['chips'].values()) == STACK * ENTRANTS


def test_unreadable_checkpoint_is_refused_not_guessed(tmp_path_factory):
    """A tournament row whose stored state cannot be trusted does not come back as a cash table: the lobby leaves
    it out (the other rooms still list) and joining it fails with an error."""
    r = run_phase(tmp_path_factory.mktemp('corrupt'), 'corrupt')
    assert r['lobby_status'] == 200
    assert r['ids']['cash'] in r['lobby_ids'] and r['ids']['tour'] not in r['lobby_ids']
    assert not r['join_tour_ok'] and r['errors'], r
