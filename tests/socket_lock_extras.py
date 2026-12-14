"""WS7 review findings that need app.py imported (run in a temp cwd; prints 'RESULT {...}').

1. Maintenance deletes a room only if, under the lock it deletes with, the room still has no human: a human who
   sits down between maintenance's check and its delete keeps the room. The join is injected at the second lock
   acquisition for that room, i.e. between the two passes.
2. The lock resolver for start_hand/add_bot picks the room this socket is in when the player briefly has a seat in
   two rooms (the old room is listed first).
4. Made-up table ids sent by a client do not create locks.
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

with contextlib.redirect_stdout(io.StringIO()):
    import app as A
import table_locks
from flask import request
from poker_engine import Player, Table, Bot, BotLevel

out = {}
try:
    with contextlib.redirect_stdout(io.StringIO()):
        # --- 1: maintenance check-then-delete ---
        class RecordingDict(dict):
            deleted_with_humans = []

            def __delitem__(self, key):
                t = self.get(key)
                if t is not None and any(not p.is_bot for p in t.players):
                    RecordingDict.deleted_with_humans.append(key)
                super().__delitem__(key)

        A.tables = RecordingDict(A.tables)
        for tid in ('joinme', 'botsonly'):
            t = Table(tid, tid, 10, 20, max_players=6, initial_chips=1000)
            t.add_player(Bot(f'b_{tid}', f'B_{tid}', 1000, BotLevel.BEGINNER))
            A.tables[tid] = t
        real_lock = A.table_lock
        seen = {}
        fired = []

        def hooked(tid):
            seen[tid] = seen.get(tid, 0) + 1
            if tid == 'joinme' and seen[tid] == 2 and 'joinme' in A.tables:
                A.tables['joinme'].add_player(Player('h_join', 'Joiner', 1000))     # a join between the passes
                fired.append(tid)
            return real_lock(tid)
        A.table_lock = hooked
        try:
            A.cleanup_empty_tables()
        finally:
            A.table_lock = real_lock
        out['cleanup'] = {'join_injected': fired == ['joinme'],
                          'deleted_with_humans': RecordingDict.deleted_with_humans,
                          'joined_room_kept': 'joinme' in A.tables,
                          'bots_only_room_removed': 'botsonly' not in A.tables}

        # --- 2: resolver prefers the socket's current room ---
        p = Player('h_two', 'TwoSeats', 1000)
        old_t, new_t = (Table(x, x, 10, 20, max_players=6, initial_chips=1000) for x in ('old_room', 'new_room'))
        old_t.add_player(p)
        new_t.add_player(p)
        A.tables['old_room'], A.tables['new_room'] = old_t, new_t       # old room first in the dict
        with A.app.test_request_context('/'):
            request.sid = 'sid_two'
            A.player_sessions['sid_two'] = {'player_id': p.id, 'nickname': p.nickname, 'timestamp': time.time()}
            A.session_tables['sid_two'] = 'new_room'
            out['seat_resolver'] = A._seat_table_id()

        # --- 4: no locks for made-up ids ---
        c = A.socketio.test_client(A.app)
        sid = [e for e in c.get_received() if e['name'] == 'connected'][0]['args'][0]['session_id']
        A.player_sessions[sid] = {'player_id': 'h_fake', 'nickname': 'Faker', 'timestamp': time.time()}
        before = len(table_locks._locks)
        for i in range(30):
            c.emit('join_table', {'table_id': f'no-such-room-{i}'})
            c.emit('get_table_state', {'table_id': f'no-such-state-{i}'})
            c.emit('vote_next_round', {'table_id': f'no-such-vote-{i}'})
        out['locks_added_by_fake_ids'] = len(table_locks._locks) - before
        c.disconnect()
except Exception:
    import traceback
    out['exception'] = traceback.format_exc()[-2000:]
print('RESULT ' + json.dumps(out, ensure_ascii=False), file=sys.__stdout__, flush=True)
