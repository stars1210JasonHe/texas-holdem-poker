"""Drives app.py's create_table through the Socket.IO test client (the path the lobby uses) and reports the
room's game_mode as the engine and the database hold it. Run in a temp cwd (app.py opens SQLite by relative path).

usage: python tests/socket_game_mode.py   -> prints 'RESULT {...}'
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')
_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02))
with contextlib.redirect_stdout(io.StringIO()):
    import app as A


def create(c, **extra):
    req = {'title': 'gm room', 'small_blind': 10, 'big_blind': 20, 'max_players': 4, 'initial_chips': 1000,
           'bots': {'beginner': 1}}
    req.update(extra)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('create_table', req)
    ev = c.get_received()
    created = [e['args'][0] for e in ev if e['name'] == 'room_created' and e['args'][0].get('success')]
    errors = [e['args'][0].get('message') for e in ev if e['name'] == 'error']
    if not created:
        return {'created': False, 'errors': errors}
    tid = created[0]['table_id']
    t = A.tables[tid]
    row = A.db.get_table(tid) or {}
    return {'created': True, 'engine_mode': t.game_mode, 'engine_ante_pct': t.ante_percentage,
            'db_mode': row.get('game_mode'), 'db_ante_pct': row.get('ante_percentage'), 'errors': errors}


out = {}
for name, extra in [('ante', {'game_mode': 'ante', 'ante_percentage': 0.05}),
                    ('blinds', {'game_mode': 'blinds'}),
                    ('ante_short_deck', {'game_mode': 'ante', 'variant': 'short_deck'}),
                    ('bogus_mode', {'game_mode': 'limit'})]:
    c = A.socketio.test_client(A.app)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': 'GM' + name})
    c.get_received()
    out[name] = create(c, **extra)
    c.disconnect()
print('RESULT ' + json.dumps(out, ensure_ascii=False))
