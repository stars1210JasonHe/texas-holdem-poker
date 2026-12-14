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

from table_locks import TableLock, table_lock, defer_until_unlocked, holding_any, sleep_unlocked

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


def test_deferred_call_runs_after_the_last_table_lock_is_released():
    calls = []
    with table_lock('t-defer-a'):
        defer_until_unlocked(lambda: calls.append(holding_any()))
        assert calls == []
    assert calls == [False]                         # ran once, with no table lock held
    defer_until_unlocked(lambda: calls.append('now'))
    assert calls == [False, 'now']                  # no lock held: runs at once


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
