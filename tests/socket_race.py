"""Forces the double-action race on the player_action socket handler and reports what happened.

Two sockets belong to the same player (two tabs). Socket 1 sends an action; a wrapper on that table's
_execute_action holds it inside the window between the turn check and the change (a Barrier, 2 parties). Only once
socket 1 is provably inside that window does socket 2 send its own action.
- No table lock: socket 2 also passes the turn check and reaches the barrier, so both actions are applied.
- With the lock: socket 2 waits for the lock, the barrier times out with one party, socket 1's action is applied,
  and socket 2 is refused by the turn check.
Per run it records how many calls got past the turn check, whether socket 2 started while socket 1 was in the
window (the control that the race was really exercised), and whether socket 2 finished only after socket 1 left it.

Run in a temp cwd (app.py opens SQLite by relative path). POKER_ASYNC_MODE picks threading or eventlet.
usage: python tests/socket_race.py [runs]   -> prints 'RESULT {...}'
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

with contextlib.redirect_stdout(io.StringIO()):
    import app as A          # eventlet mode monkey-patches threading here, before the names below are bound
import threading
from poker_engine import Player, Table

RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 50
WINDOW_S = 0.3               # how long socket 1 waits in the window for socket 2
if A.POKER_ASYNC_MODE == 'eventlet':
    import eventlet.patcher
    patched = eventlet.patcher.is_monkey_patched('thread')
else:
    patched = None
out = {'mode': A.POKER_ASYNC_MODE, 'runs': RUNS, 'monkey_patched': patched, 'per_run': [], 'errors': []}


def sid_of(client):
    ev = [e for e in client.get_received() if e['name'] == 'connected']
    return ev[0]['args'][0]['session_id']


def one_run(i):
    tid = f'race{i}'
    table = Table(tid, tid, 10, 20, max_players=2, initial_chips=1000)
    p1, p2 = Player(f'h1_{i}', f'H1_{i}', 1000), Player(f'h2_{i}', f'H2_{i}', 1000)
    with contextlib.redirect_stdout(io.StringIO()):
        table.add_player(p1)
        table.add_player(p2)
        A.tables[tid] = table
        assert table.start_new_hand()
    actor = table.get_current_player()
    other = p2 if actor is p1 else p1
    c1, c2, c_other = (A.socketio.test_client(A.app) for _ in range(3))
    for c, p in ((c1, actor), (c2, actor), (c_other, other)):
        sid = sid_of(c)
        A.player_sessions[sid] = {'player_id': p.id, 'nickname': p.nickname, 'timestamp': time.time()}
        A.session_tables[sid] = tid

    barrier = threading.Barrier(2, timeout=WINDOW_S)
    in_window = threading.Event()
    rec = {'entered': 0, 'barrier_passed': False}
    seq = []      # event order, not clock times (a 15 ms Windows clock tick made equal times of different events)
    real = table._execute_action

    def wrapped(player, action, amount, strict=True):
        if strict and player is actor:          # the player_action path (bots use strict=False)
            rec['entered'] += 1
            in_window.set()
            try:
                barrier.wait()
                rec['barrier_passed'] = True
            except threading.BrokenBarrierError:
                pass
            if 'left_window' not in seq:
                seq.append('left_window')
        return real(player, action, amount, strict)
    table._execute_action = wrapped

    def send(c, key=None):
        if key:
            seq.append('second_start')
        c.emit('player_action', {'action': 'call'})   # stdout is redirected once around all runs: a
        # redirect_stdout per thread swaps the process-wide sys.stdout, and two threads restore it out of order
        if key:
            seq.append('second_end')

    th1 = threading.Thread(target=send, args=(c1,))
    th1.start()
    started_in_window = in_window.wait(5)
    th2 = threading.Thread(target=send, args=(c2, 'second'))
    th2.start()
    th1.join(10)
    th2.join(10)
    def order(name):
        return seq.index(name) if name in seq else (10 ** 6 if name != 'left_window' else -1)
    got2 = c2.get_received()
    refused = [e['args'][0].get('message') for e in got2 if e['name'] == 'error']
    run = {'past_turn_check': rec['entered'], 'barrier_passed': rec['barrier_passed'],
           'second_started_in_window': bool(started_in_window and order('second_start') < order('left_window')),
           'second_ended_after_window': order('second_end') > order('left_window') >= 0,
           'seq': seq,
           'second_refused': refused[:1],
           'threads_done': not th1.is_alive() and not th2.is_alive()}
    for c in (c1, c2, c_other):
        with contextlib.redirect_stdout(io.StringIO()):
            c.disconnect()
    A.tables.pop(tid, None)
    return run


try:
    with contextlib.redirect_stdout(io.StringIO()):
        for i in range(RUNS):
            out['per_run'].append(one_run(i))
except Exception as e:
    import traceback
    out['exception'] = traceback.format_exc()[-1500:]

runs = out['per_run']
out['summary'] = {
    'double_applied': sum(r['past_turn_check'] >= 2 for r in runs),
    'single_applied': sum(r['past_turn_check'] == 1 for r in runs),
    'second_started_in_window': sum(r['second_started_in_window'] for r in runs),
    'second_ended_after_window': sum(r['second_ended_after_window'] for r in runs),
    'barrier_passed': sum(r['barrier_passed'] for r in runs),
    'all_threads_done': all(r['threads_done'] for r in runs),
}
out['per_run'] = runs[:3]
print('RESULT ' + json.dumps(out, ensure_ascii=False), file=sys.__stdout__, flush=True)
