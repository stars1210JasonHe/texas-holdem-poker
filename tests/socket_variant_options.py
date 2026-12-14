"""Room options of a variant (Short Deck hand order), driven through the Socket.IO test client.

Not a pytest file: tests/test_variant_options.py runs it in a subprocess with a temp cwd (the SQLite file is
relative to the cwd). Prints one JSON line 'RESULT {...}'.
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02) if s < 10 else s)

with contextlib.redirect_stdout(io.StringIO()):
    import app as A

out = {}


def client(nick):
    c = A.socketio.test_client(A.app)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': nick})
    pid = next(e['args'][0]['player_id'] for e in c.get_received() if e['name'] == 'register_response')
    return c, pid


def create(nick, **extra):
    """Each room by its own creator (one table at a time per player)."""
    c, _ = client(nick)
    data = {'title': nick, 'small_blind': 10, 'big_blind': 20, 'max_players': 4, 'initial_chips': 1000,
            'game_mode': 'blinds', 'variant': 'short_deck'}
    data.update(extra)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('create_table', data)
    evs = c.get_received()
    made = next((e['args'][0] for e in evs if e['name'] == 'room_created' and e['args'][0].get('success')), None)
    err = next((e['args'][0].get('message') for e in evs if e['name'] == 'error'), None)
    return made['table_id'] if made else None, err


def order(tid):
    return A.tables[tid].variant.straight_beats_trips


tid_default, _ = create('SdDefault')
tid_false, _ = create('SdFalse', straight_beats_trips=False)
tid_true, _ = create('SdTrue', straight_beats_trips=True)
tid_bad, err_bad = create('SdBad', straight_beats_trips='yes')
out['created'] = {'default': order(tid_default) if tid_default else None,
                  'false': order(tid_false) if tid_false else None,
                  'true': order(tid_true) if tid_true else None,
                  'bad_refused': tid_bad is None and bool(err_bad)}

# what a seated player is sent: the table state carries the order (the hand-analysis panel reads it)
state = A.tables[tid_false].get_table_state()
v = state.get('variant')
out['state_carries_order'] = isinstance(v, dict) and v.get('straight_beats_trips') is False

# lobby list carries it too, so the lobby can show which order a room plays
with contextlib.redirect_stdout(io.StringIO()):
    listed = A.app.test_client().get('/api/tables').get_json()
rows = listed.get('tables') if isinstance(listed, dict) else listed
by_id = {r['id']: r for r in (rows or [])}
out['lobby'] = {k: by_id.get(t, {}).get('straight_beats_trips') for k, t in
                (('false', tid_false), ('true', tid_true))}

# restart: rebuild each room from its stored row
out['restored'] = {k: A.table_from_db_row(A.db.get_table(t)).variant.straight_beats_trips
                   for k, t in (('default', tid_default), ('false', tid_false), ('true', tid_true))}

# a room stored before the option existed keeps the order it was played with (trips > straight)
legacy_id = A.db.create_table(title='legacy', created_by='x', small_blind=10, big_blind=20, max_players=4,
                              initial_chips=1000, variant='short_deck')
out['legacy_restored'] = A.table_from_db_row(A.db.get_table(legacy_id)).variant.straight_beats_trips

print('RESULT ' + json.dumps(out))
sys.stdout.flush()
os._exit(0)
