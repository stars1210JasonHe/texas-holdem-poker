"""A human leaves a running tournament, driven through the Socket.IO test client (two human clients).

Not a pytest file: tests/test_tournament_leave.py runs it in a subprocess whose cwd is a temp dir (app.py opens its
SQLite files by relative path).

usage: python tests/socket_leave.py <scenario>
  two_humans        A and B, no bots; after hand 1 B clicks Leave            -> A alone: tournament must finish
  two_humans_disc   same, but B's connection drops and is not restored        -> POKER_ABSENT_TOURNAMENT decides (WS6):
                    eliminate = removed after the grace, tournament finishes; blind_off = B keeps the seat, away
  with_bot          A, B and one bot; after hand 1 B clicks Leave             -> 2 left: tournament must go on
  mid_hand          A and B, no bots; B clicks Leave while hand 1 is running  -> reported, see the test
Prints one JSON line 'RESULT {...}'.
"""
import contextlib, io, json, os, random, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')

_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02))   # bot delays and the 30 s disconnect grace, shortened

with contextlib.redirect_stdout(io.StringIO()):
    import app as A

scenario = sys.argv[1]
out = {'scenario': scenario, 'errors': []}
random.seed(1)


def drain(c, who, sink):
    for ev in c.get_received():
        sink.append(ev)
        if ev['name'] == 'error':
            out['errors'].append((who, ev['args'][0].get('message')))
    return sink


def register(c, nick):
    c.emit('register_player', {'nickname': nick})
    return next(e['args'][0]['player_id'] for e in c.get_received() if e['name'] == 'register_response')


def act(clients, table):
    cur = table.get_current_player()
    if cur is None or table.game_stage.value in ('finished', 'waiting'):
        return
    for c, pid in clients:
        if cur.id == pid:
            c.emit('player_action', {'action': 'call' if table.current_bet > cur.current_bet else 'check',
                                     'amount': 0})


def run():
    a, b = A.socketio.test_client(A.app), A.socketio.test_client(A.app)
    ida, idb = register(a, 'LA_' + scenario), register(b, 'LB_' + scenario)   # nicknames are 1-20 chars
    req = {'title': 'leave room', 'max_players': 3, 'initial_chips': 500, 'game_mode': 'blinds',
           'tournament': True, 'hands_per_level': 10, 'small_blind': 10, 'big_blind': 20,
           'bots': {'beginner': 1} if scenario == 'with_bot' else {}}
    ev_a, ev_b = [], []
    with contextlib.redirect_stdout(io.StringIO()):
        a.emit('create_table', req)
        tid = next(e['args'][0]['table_id'] for e in a.get_received() if e['name'] == 'room_created')
        b.emit('join_table', {'table_id': tid})
    table = A.tables[tid]
    out['seated'] = len(table.players)
    clients = [(a, ida), (b, idb)]
    with contextlib.redirect_stdout(io.StringIO()):
        a.emit('start_hand')
        deadline = time.time() + 60
        left = False
        while time.time() < deadline:
            _real_sleep(0.02)
            drain(a, 'A', ev_a)
            if b.is_connected():
                drain(b, 'B', ev_b)
            if scenario == 'mid_hand' and not left and table.game_stage.value not in ('waiting', 'finished'):
                out['stage_when_leaving'] = table.game_stage.value
                b.emit('leave_table')
                clients = [(a, ida)]
                left = True
                leave_t = time.time()
            if scenario != 'mid_hand' and not left and any(e['name'] == 'hand_ended' for e in ev_a):
                out['hand1_bust_order'] = list(table.tournament.bust_order)
                if scenario == 'two_humans_disc':
                    b.disconnect()
                else:
                    b.emit('leave_table')
                clients = [(a, ida)]
                left = True
                leave_t = time.time()
            if left and time.time() - leave_t > 2.0:
                break
            act(clients, table)
    t = table.tournament
    out['in_memory'] = A.tables.get(tid) is table
    out['tournament'] = t.to_dict()
    out['winner'] = t.winner
    out['bust_ids'] = [x['id'] for x in t.bust_order]
    out['ids'] = {'A': ida, 'B': idb}
    out['a_events'] = [e['name'] for e in ev_a]
    go = [e['args'][0] for e in ev_a if e['name'] == 'game_over']
    out['game_over'] = go[0] if go else None
    out['stage'] = table.game_stage.value
    out['b_seated'] = table.get_player(idb) is not None
    out['away_ids'] = sorted(getattr(table, 'away_ids', ()) or ())
    out['b_status'] = table.get_player(idb).status.value if table.get_player(idb) else None
    row = A.db.get_table(tid)
    out['db_state'] = json.loads(row['tournament_state']) if row and row.get('tournament_state') else None
    if scenario == 'with_bot':
        # the tournament goes on: A and the bot can play the next hand
        with contextlib.redirect_stdout(io.StringIO()):
            a.get_received()
            a.emit('vote_next_round', {'table_id': tid})   # A is the only human left: A's vote starts it
            _real_sleep(0.2)
        out['next_hand_dealt'] = sorted(p.id for p in table.hand_players)
        out['next_hand_started'] = table.game_stage.value not in ('waiting',)
        out['bot_id'] = next(p.id for p in table.players if p.is_bot)


try:
    run()
except Exception:  # report, never a silent empty result
    import traceback
    out['exception'] = traceback.format_exc()
print('RESULT ' + json.dumps(out, ensure_ascii=False, default=str))
sys.stdout.flush()
os._exit(0)
