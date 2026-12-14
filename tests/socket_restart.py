"""Tournament room across a server restart, driven through the Socket.IO test client (the browser's events).

Not a pytest file: tests/test_tournament_restart.py runs each phase in its own subprocess with the SAME temp cwd,
so the second process is a real restart (fresh interpreter, fresh `import app`, empty in-memory state) against
the SQLite file the first one wrote.

usage:
  python tests/socket_restart.py play <seed>                  -> plays until level >= 2 and someone busted, starts
                                                                 the next hand, then exits abruptly mid-hand
  python tests/socket_restart.py reload lobby <table_id> <nick>  -> lobby list first (reload site 1), then rejoin
  python tests/socket_restart.py reload join <table_id> <nick>   -> rejoin directly (reload site 2), then play one hand
  python tests/socket_restart.py corrupt   -> a cash room and a tournament room whose stored state is unreadable,
                                              reloaded in-process after clearing the in-memory rooms
Prints one JSON line 'RESULT {...}'.
"""
import contextlib, io, json, os, random, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02))   # bot "thinking" delays, shortened

with contextlib.redirect_stdout(io.StringIO()):
    import app as A
import page_session   # what the page does before its socket: /api/join sets the session cookie

STACK = 300
HANDS_PER_LEVEL = 2
SCHEDULE = '10/20, 25/50, 50/100, 100/200, 150/300, 200/400'
out = {'argv': sys.argv[1:], 'errors': []}


def drain(c, sink=None):
    sink = [] if sink is None else sink
    for ev in c.get_received():
        sink.append(ev)
        if ev['name'] == 'error':
            out['errors'].append(ev['args'][0].get('message'))
    return sink


def act_passively(c, table, me):
    cur = table.get_current_player()
    if cur is not None and cur.id == me and table.game_stage.value not in ('finished', 'waiting'):
        act = 'call' if table.current_bet > cur.current_bet else 'check'
        c.emit('player_action', {'action': act, 'amount': 0})


def snapshot(table):
    t = table.tournament
    return {
        'tournament': t.to_dict() if t is not None else None,
        'entrants': [e['id'] for e in t.entrants] if t is not None else None,
        'bust_ids': [b['id'] for b in t.bust_order] if t is not None else None,
        'chips': {p.id: p.chips for p in table.players},
        'status': {p.id: p.status.value for p in table.players},
        'seats': {p.id: pos for pos, p in table.seats.items() if p is not None},
        'bots': {p.id: p.is_bot for p in table.players},
        'dealer_id': table.dealer_id,
        'stage': table.game_stage.value,
        'small_blind': table.small_blind,
        'big_blind': table.big_blind,
    }


def register(c, nick):
    c.emit('register_player', {'nickname': nick})
    ev = drain(c)
    return next(e['args'][0]['player_id'] for e in ev if e['name'] == 'register_response')


def play(seed):
    random.seed(seed)
    nick = f'RestartTester{seed}'
    with contextlib.redirect_stdout(io.StringIO()):
        web, c = page_session.enter(A, nick)
    out['cookie'] = page_session.cookie_of(web)   # the browser keeps it across the restart
    me = register(c, nick)
    req = {'title': 'restart room', 'max_players': 4, 'initial_chips': STACK, 'game_mode': 'blinds',
           'tournament': True, 'hands_per_level': HANDS_PER_LEVEL, 'blind_schedule': SCHEDULE,
           'bots': {'beginner': 3}}
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('create_table', req)
    ev = drain(c)
    created = [e['args'][0] for e in ev if e['name'] == 'room_created' and e['args'][0].get('success')]
    if not created:
        out['created'] = False
        return
    tid = created[0]['table_id']
    table = A.tables[tid]
    out.update(created=True, table_id=tid, nickname=nick, me=me)
    deadline = time.time() + 240
    at_hand_end = None
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('start_hand')
        while time.time() < deadline:
            _real_sleep(0.02)
            for e in drain(c):
                if e['name'] == 'game_over':
                    out['game_over_before_preconditions'] = True
                    return
                if e['name'] == 'show_next_round_vote':
                    t = table.tournament
                    alive = len(t.entrants) - len(t.bust_order)
                    if (at_hand_end is None and t.hands_played > HANDS_PER_LEVEL and t.bust_order
                            and alive >= 2 and not t.finished):
                        at_hand_end = snapshot(table)
                        out['db_row_at_hand_end'] = A.db.get_table(tid)
                    c.emit('vote_next_round', {'table_id': tid})
            if at_hand_end is not None and table.game_stage.value not in ('waiting', 'finished'):
                break   # the next hand is being played: exit now, mid-hand
            act_passively(c, table, me)
    out['at_hand_end'] = at_hand_end
    out['at_exit'] = snapshot(table)
    out['hands_played_at_exit'] = table.tournament.hands_played


def reload(mode, tid, nick, cookie):
    out['tables_in_memory_at_start'] = len(A.tables)
    if mode == 'lobby':
        with contextlib.redirect_stdout(io.StringIO()):
            r = A.app.test_client().get('/api/tables')
        rows = [t for t in r.get_json().get('tables', []) if t['id'] == tid]
        out['lobby_row'] = rows[0] if rows else None
    with contextlib.redirect_stdout(io.StringIO()):
        _, c = page_session.enter(A, nick, cookie)   # the same browser, reloaded after the restart
    me = register(c, nick)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('join_table', {'table_id': tid})
    ev = drain(c)
    joined = [e['args'][0] for e in ev if e['name'] == 'table_joined']
    out['joined'] = bool(joined and joined[0].get('success'))
    out['reconnected'] = bool(joined and joined[0].get('reconnected'))
    out['joined_state_tournament'] = joined[0]['table'].get('tournament') if joined else None
    table = A.tables.get(tid)
    if table is None:
        return
    out['after_reload'] = snapshot(table)
    if mode != 'join':
        return
    # play one more hand on the reloaded room
    hand = {}
    deadline = time.time() + 120
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('start_hand')
        while time.time() < deadline and 'ended' not in hand:
            _real_sleep(0.02)
            for e in drain(c):
                if e['name'] == 'hand_started' and 'started' not in hand:
                    hand['started'] = snapshot(table)
                    hand['dealt'] = [p.id for p in table.hand_players]
                if e['name'] == 'hand_ended':
                    hand['ended'] = snapshot(table)
            act_passively(c, table, me)
    out['next_hand'] = hand


def corrupt():
    ids = {}
    for name, extra in [('cash', {}), ('tour', {'tournament': True, 'hands_per_level': 2})]:
        with contextlib.redirect_stdout(io.StringIO()):
            _, c = page_session.enter(A, 'Corrupt_' + name)   # one creator per room: a player sits at one table at a time
        register(c, 'Corrupt_' + name)
        with contextlib.redirect_stdout(io.StringIO()):
            c.emit('create_table', dict({'title': name, 'max_players': 3, 'initial_chips': STACK,
                                         'bots': {'beginner': 1}}, **extra))
        ids[name] = next(e['args'][0]['table_id'] for e in drain(c) if e['name'] == 'room_created')
    with A.db.get_connection() as conn:
        conn.execute('UPDATE tables SET tournament_state = ? WHERE id = ?', ('{"version": 99}', ids['tour']))
        conn.commit()
    A.tables.clear()   # the in-memory state a restart loses
    with contextlib.redirect_stdout(io.StringIO()):
        r = A.app.test_client().get('/api/tables')
    body = r.get_json()
    out['lobby_status'] = r.status_code
    out['lobby_ids'] = [t['id'] for t in body.get('tables', [])]
    out['ids'] = ids
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('join_table', {'table_id': ids['tour']})
    ev = drain(c)
    out['join_tour_ok'] = any(e['name'] == 'table_joined' for e in ev)


try:
    if sys.argv[1] == 'corrupt':
        corrupt()
    elif sys.argv[1] == 'play':
        play(int(sys.argv[2]))
    else:
        reload(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])
except Exception:  # report, never a silent empty result
    import traceback
    out['exception'] = traceback.format_exc()
print('RESULT ' + json.dumps(out, ensure_ascii=False, default=str))
sys.stdout.flush()
os._exit(0)
