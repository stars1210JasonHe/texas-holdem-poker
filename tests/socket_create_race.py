"""Two create_table requests from one player at once (two tabs). Each run: a wrapper on other_table_blocker holds
the first request inside the window between the "not seated elsewhere" check and the seat (a Barrier, 2 parties);
the second request is sent only once the first is in that window.
- Without a per-player lock both pass the check and the player ends up seated at two tables (or, after each
  request gives up "the other" seat, at none).
- With it the second waits, the barrier times out, and the player ends up at exactly one table.

usage: python tests/socket_create_race.py [runs]   -> prints 'RESULT {...}'
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

with contextlib.redirect_stdout(io.StringIO()):
    import app as A
import threading

RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 10
WINDOW_S = 0.3
out = {'runs': RUNS, 'per_run': [], 'errors': []}
real_blocker = A.other_table_blocker


def one_run(i):
    c1 = A.socketio.test_client(A.app)
    c1.emit('register_player', {'nickname': f'Racer{i}'})
    ev = c1.get_received()
    pid = next(e['args'][0]['player_id'] for e in ev if e['name'] == 'register_response')
    c2 = A.socketio.test_client(A.app)
    sid2 = next(e['args'][0]['session_id'] for e in c2.get_received() if e['name'] == 'connected')
    A.player_sessions[sid2] = dict(next(v for v in A.player_sessions.values() if v.get('player_id') == pid))

    barrier = threading.Barrier(2, timeout=WINDOW_S)
    in_window = threading.Event()
    rec = {'entered': 0, 'both_in_window': False}

    def blocker(player_id, table_id=None):
        r = real_blocker(player_id, table_id)
        if player_id == pid and table_id is None:
            rec['entered'] += 1
            in_window.set()
            try:
                barrier.wait()
                rec['both_in_window'] = True
            except threading.BrokenBarrierError:
                pass
        return r
    A.other_table_blocker = blocker
    req = {'title': f'room{i}', 'small_blind': 10, 'big_blind': 20, 'max_players': 4, 'initial_chips': 500,
           'game_mode': 'blinds', 'bots': {}}
    try:
        t1 = threading.Thread(target=lambda: c1.emit('create_table', dict(req)))
        t1.start()
        if not in_window.wait(5):
            out['errors'].append(f'run {i}: first request never reached the check')
        t2 = threading.Thread(target=lambda: c2.emit('create_table', dict(req)))
        t2.start()
        t1.join(20)
        t2.join(20)
    finally:
        A.other_table_blocker = real_blocker
    seated = [tid for tid, t in list(A.tables.items()) if t.get_player(pid) is not None]
    out['per_run'].append({'seated_tables': len(seated), 'both_in_window': rec['both_in_window'],
                           'entered': rec['entered']})


with contextlib.redirect_stdout(io.StringIO()):
    for i in range(RUNS):
        try:
            one_run(i)
        except Exception as e:
            out['errors'].append(repr(e))
runs = out['per_run']
out['seated_not_one'] = sum(r['seated_tables'] != 1 for r in runs)
out['both_in_window'] = sum(r['both_in_window'] for r in runs)
print('RESULT ' + json.dumps(out), file=sys.__stdout__, flush=True)
