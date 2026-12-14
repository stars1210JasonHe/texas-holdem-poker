"""WS7: per-table lock.

The socket test forces the double-action race (tests/socket_race.py): a second socket of the same player sends an
action while the first is provably inside the window between the turn check and the change. Without the lock both
are applied (measured on c10646b: 10/10 runs in threading mode, 10/10 in eventlet mode); with it the second is
refused. Each run also checks the control: the second action started inside the window.

Eventlet mode needs an interpreter where eventlet imports. eventlet 0.33.3 (requirements.txt at c10646b) imports
distutils, which Python 3.12 removed; POKER_EVENTLET_PYTHON names another interpreter for this test (default: the
one running pytest). A failed import fails the test with that reason; it is not skipped.
"""
import json, os, subprocess, sys, tempfile, threading, time

import pytest

from table_locks import TableLock, table_lock, locked_table, sleep_unlocked

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = 50


def run_race(mode, python):
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', POKER_ASYNC_MODE=mode)
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run([python, os.path.join(HERE, 'socket_race.py'), str(RUNS)], cwd=cwd, env=env,
                           capture_output=True, encoding='utf-8', errors='replace', timeout=600)
    lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
    assert lines, f'no RESULT (rc={r.returncode}):\n{(r.stdout or "")[-1500:]}\n{(r.stderr or "")[-2500:]}'
    out = json.loads(lines[-1][len('RESULT '):])
    assert 'exception' not in out, out['exception']
    return out


def check_serialised(out):
    s = out['summary']
    assert s['all_threads_done'], s
    # control: in every run the second action began while the first was between its turn check and its change
    assert s['second_started_in_window'] == RUNS, s
    assert s['second_ended_after_window'] == RUNS, s
    assert s['double_applied'] == 0, s
    assert s['single_applied'] == RUNS, s


def test_double_action_refused_threading():
    out = run_race('threading', sys.executable)
    assert out['mode'] == 'threading'
    check_serialised(out)


def test_double_action_refused_eventlet():
    python = os.environ.get('POKER_EVENTLET_PYTHON') or sys.executable
    probe = subprocess.run([python, '-c', 'import eventlet'], capture_output=True, encoding='utf-8',
                           errors='replace')
    assert probe.returncode == 0, (
        f'eventlet does not import in {python}; set POKER_EVENTLET_PYTHON or use an eventlet that supports '
        f'this Python:\n{probe.stderr[-800:]}')
    out = run_race('eventlet', python)
    assert out['mode'] == 'eventlet' and out['monkey_patched'] is True, out
    check_serialised(out)


# --- TableLock unit tests ---

def test_reentrant_and_exclusive():
    lock = TableLock()
    got = []
    with lock:
        with lock:                                  # same thread: re-entrant
            t = threading.Thread(target=lambda: got.append(lock.acquire() and lock.release() is None))
            t.start()
            t.join(0.2)
            assert t.is_alive() and not got         # another thread waits while either level is held
    t.join(2)
    assert got == [True]


def test_released_gives_up_every_level_and_restores_depth():
    lock = TableLock()
    seen = []
    with lock:
        with lock:
            with lock.released():
                t = threading.Thread(target=lambda: (lock.acquire(), seen.append('other'), lock.release()))
                t.start()
                t.join(2)
            assert seen == ['other']                # the other thread got the lock during released()
            assert lock.held_by_me()
        assert lock.held_by_me()                    # depth 2 restored: one release leaves it held
    assert not lock.held_by_me()


def test_release_by_non_owner_raises():
    lock = TableLock()
    with pytest.raises(RuntimeError):
        lock.release()


def test_locked_table_reresolves_after_waiting():
    """The id a handler resolved can change while it waits for that lock (its socket moved to another room);
    it must then run under the new room's lock, not the old one."""
    current = ['room-x']
    seen = {}

    @locked_table(lambda: current[0])
    def handler():
        seen['x'] = table_lock('room-x').held_by_me()
        seen['y'] = table_lock('room-y').held_by_me()

    with table_lock('room-x'):
        t = threading.Thread(target=handler)
        t.start()
        time.sleep(0.2)                          # the handler resolved room-x and waits for it
        current[0] = 'room-y'                    # meanwhile the socket moved
    t.join(5)
    assert seen == {'x': False, 'y': True}, seen


def test_bot_decision_not_executed_in_a_later_hand():
    """A decision made before the thinking delay must not be executed after a new hand began during the delay
    (the lock is released while the bot thinks). Every executed bot action must have been decided in the hand it
    is executed in. The engine's post-loop fallback may decide again afresh: that is allowed."""
    import contextlib, io
    from poker_engine import Player, Table, Bot, BotLevel
    from poker_engine.player import PlayerAction

    def run(change_hand):
        t = Table('e6', 'e6', 10, 20, max_players=2, initial_chips=1000)
        h, b = Player('h', 'H', 1000), Bot('b', 'B', 1000, BotLevel.BEGINNER)
        with contextlib.redirect_stdout(io.StringIO()):
            t.add_player(h)
            t.add_player(b)
            assert t.start_new_hand()
            if t.get_current_player() is h:
                assert t.process_player_action('h', PlayerAction.CALL, 0)['success']
        assert t.get_current_player() is b
        decided, executed = [], []
        real_decide, real_exec = b.decide_action, t._execute_action
        b.decide_action = lambda *a, **k: (decided.append(t.hand_number), real_decide(*a, **k))[1]
        t._execute_action = lambda p, *a, **k: (executed.append((decided[-1] if decided else None, t.hand_number)),
                                                real_exec(p, *a, **k))[1]
        t.sleep_unlocked = ((lambda s: setattr(t, 'hand_number', t.hand_number + 1)) if change_hand
                            else (lambda s: None))
        with contextlib.redirect_stdout(io.StringIO()):
            t.process_bot_actions()
        return executed

    control = run(change_hand=False)
    assert control and all(d == e for d, e in control), control      # the bot acts, decided in the same hand
    changed = run(change_hand=True)
    assert all(d == e for d, e in changed), changed                  # nothing decided in hand N runs in hand N+1


def test_review_findings_in_app():
    """tests/socket_lock_extras.py: maintenance re-check, resolver preference, no locks for made-up ids.
    Measured on the first WS7 commit (a0676d1): deleted_with_humans ['joinme'], resolver 'old_room', 90 locks."""
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', POKER_ASYNC_MODE='threading')
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run([sys.executable, os.path.join(HERE, 'socket_lock_extras.py')], cwd=cwd, env=env,
                           capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
    assert lines, f'no RESULT (rc={r.returncode}):\n{(r.stderr or "")[-2500:]}'
    out = json.loads(lines[-1][len('RESULT '):])
    assert 'exception' not in out, out['exception']
    c = out['cleanup']
    assert c['join_injected'] and c['bots_only_room_removed'], c      # controls: the join happened; cleanup works
    assert c['deleted_with_humans'] == [] and c['joined_room_kept'], c
    assert out['seat_resolver'] == 'new_room', out
    assert out['locks_added_by_fake_ids'] == 0, out


def test_sleep_unlocked_lets_another_thread_in():
    tid = 't-sleep'
    order = []
    with table_lock(tid):
        t = threading.Thread(target=lambda: (table_lock(tid).acquire(), order.append('other'),
                                             table_lock(tid).release()))
        t.start()
        sleep_unlocked(tid, 0.3, sleep=time.sleep)
        order.append('back')
    t.join(2)
    assert order == ['other', 'back']


@pytest.mark.parametrize('mode', ['threading', 'eventlet'])
def test_two_creates_from_one_player_end_at_one_table(mode):
    """tests/socket_create_race.py. Before the player lock (d240ccb): both requests passed the 'seated elsewhere'
    check together in 10 of 10 runs in both modes; in threading mode 9 of 10 then ended with the player at no
    table (each gave up the other's seat). Under eventlet the seat count happened to end at one."""
    python = sys.executable
    env = dict(os.environ, PYTHONUTF8='1', PYTHONIOENCODING='utf-8', POKER_ASYNC_MODE=mode)
    if mode == 'eventlet':
        python = os.environ.get('POKER_EVENTLET_PYTHON') or sys.executable
    with tempfile.TemporaryDirectory() as cwd:
        r = subprocess.run([python, os.path.join(HERE, 'socket_create_race.py'), '10'], cwd=cwd, env=env,
                           capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    lines = [l for l in (r.stdout or '').splitlines() if l.startswith('RESULT ')]
    assert lines, f'no RESULT (rc={r.returncode}):\n{(r.stderr or "")[-2500:]}'
    out = json.loads(lines[-1][len('RESULT '):])
    assert not out['errors'], out['errors']
    assert all(run['entered'] == 2 for run in out['per_run']), out['per_run']   # both requests were handled
    assert out['both_in_window'] == 0, out['per_run']     # never both past the check at once (red 10/10, both modes)
    assert out['seated_not_one'] == 0, out['per_run']


def test_player_lock_refused_under_a_table_lock():
    from table_locks import per_player, table_lock
    called = []
    f = per_player(lambda: 'p1')(lambda: called.append(1))
    f()
    with table_lock('tl-rule7'):
        with pytest.raises(RuntimeError):
            f()
    assert called == [1]
