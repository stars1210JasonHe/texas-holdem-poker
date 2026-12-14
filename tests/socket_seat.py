"""join_table with an invalid seat must be refused without writing anything (review finding #5, 2026-12-14).
Before: the database row was inserted first and the in-memory add failed after, leaving a ghost seat.
Run in a temp cwd.   usage: python tests/socket_seat.py
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')
_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02) if s < 10 else s)
with contextlib.redirect_stdout(io.StringIO()):
    import app as A


def client(nick):
    c = A.socketio.test_client(A.app)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': nick})
    pid = next(e['args'][0]['player_id'] for e in c.get_received() if e['name'] == 'register_response')
    return c, pid


owner, _ = client('SeatOwner')
with contextlib.redirect_stdout(io.StringIO()):
    owner.emit('create_table', {'title': 'seats', 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
                                'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'beginner': 1}})
tid = next(e['args'][0]['table_id'] for e in owner.get_received()
           if e['name'] == 'room_created' and e['args'][0].get('success'))

out = {}
for name, pos in [('99', 99), ('minus1', -1), ('string', 'x'), ('bool', True)]:
    c, pid = client('Seat' + name)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('join_table', {'table_id': tid, 'position': pos})
    ev = c.get_received()
    rows = [r for r in A.db.get_table_players(tid) if r['player_id'] == pid]
    out[name] = {'joined': any(e['name'] == 'table_joined' and e['args'][0].get('success') for e in ev),
                 'errors': [e['args'][0].get('message') for e in ev if e['name'] == 'error'],
                 'db_rows': len(rows), 'in_memory': A.tables[tid].get_player(pid) is not None}
    c.disconnect()
c, pid = client('SeatGood')
with contextlib.redirect_stdout(io.StringIO()):
    c.emit('join_table', {'table_id': tid, 'position': 3})
ev = c.get_received()
out['valid_seat'] = {'joined': any(e['name'] == 'table_joined' and e['args'][0].get('success') for e in ev),
                     'db_rows': len([r for r in A.db.get_table_players(tid) if r['player_id'] == pid])}
print('RESULT ' + json.dumps(out, ensure_ascii=False), flush=True)
os._exit(0)
