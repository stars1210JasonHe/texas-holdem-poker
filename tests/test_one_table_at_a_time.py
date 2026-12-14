"""A player sits at one table at a time (review finding #12; second round F3).
One Player object per user is shared by every table it joins; before, nothing stopped a player from creating or
joining a second table, so chips, cards and status were shared between the two.
Second round: refusing outright locked out players whose old seat was abandoned (back button, lobby re-register
within the 30 s grace period). Now an abandoned seat is left automatically; only a player live in a hand there (or
with chips in a running tournament) is refused.
Third round: the old seat is given up only once the new seat exists (a create or join that fails at any step,
including the database write, keeps it), the socket.io room is left too, and SHOWDOWN counts as an unsettled hand.
Joining builds a fresh Player object per table, so a second table cannot overwrite the first table's hand state.
"""
import json, os, subprocess, sys, textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)

SCRIPT = textwrap.dedent('''
    import contextlib, io, json, os, sys, time
    sys.path.insert(0, REPO)
    os.environ.setdefault('POKER_ASYNC_MODE', 'threading')
    _s = time.sleep; time.sleep = lambda s: _s(min(s, 0.02) if s < 10 else s)
    with contextlib.redirect_stdout(io.StringIO()):
        import app as A

    def client(nick):
        c = A.socketio.test_client(A.app)
        with contextlib.redirect_stdout(io.StringIO()):
            c.emit('register_player', {'nickname': nick})
        ev = c.get_received()
        return c, next(e['args'][0]['player_id'] for e in ev if e['name'] == 'register_response')

    def create(c, title, **kw):
        req = dict({'title': title, 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
                    'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'beginner': 1}}, **kw)
        with contextlib.redirect_stdout(io.StringIO()):
            c.emit('create_table', req)
        ok = [e['args'][0]['table_id'] for e in c.get_received()
              if e['name'] == 'room_created' and e['args'][0].get('success')]
        return ok[0] if ok else None

    (me, me_id), (other, _), (third, _) = client('OneMe'), client('OneOther'), client('OneThird')
    a = create(me, 'A')
    c_tid = create(other, 'C')
    full_tid = create(third, 'Full', max_players=2)   # creator + 1 bot = full
    out = {'first_create': a is not None}
    # live in a hand at A (the human's turn): creating or joining elsewhere is refused
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('start_hand')
    ta = A.tables[a]
    for _ in range(300):
        _s(0.02); me.get_received()
        cur = ta.get_current_player()
        if ta.hand_in_progress() and cur is not None and not cur.is_bot:
            break
    out['live_hand_at_A'] = ta.hand_in_progress()
    out['create_while_live'] = create(me, 'B') is not None
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('join_table', {'table_id': c_tid})
    out['join_while_live'] = any(e['name'] == 'table_joined' and e['args'][0].get('success')
                                 for e in me.get_received())
    out['still_at_A'] = ta.get_player(me_id) is not None
    # showdown: the pot is not awarded yet, so the player is still live there
    ta.game_stage = A.GameStage.SHOWDOWN
    out['create_in_showdown'] = create(me, 'S') is not None
    # abandoned seat, but the new request fails validation: the old seat must survive
    ta.game_stage = A.GameStage.FINISHED
    out['bad_create'] = create(me, 'Bad', initial_chips=-5) is not None
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('join_table', {'table_id': full_tid})
    out['join_full'] = any(e['name'] == 'table_joined' and e['args'][0].get('success')
                           for e in me.get_received())
    # memory says room C has space, the database says it is full (ghost rows): the join fails at the database
    # write, after every in-memory check passed, and the old seat must still be there
    with A.db.get_connection() as conn:
        for i in (2, 3):
            conn.execute('INSERT INTO table_players (table_id, player_id, position, chips, joined_at) '
                         'VALUES (?, ?, ?, ?, ?)', (c_tid, 'ghost%d' % i, i, 0, time.time()))
        conn.commit()
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('join_table', {'table_id': c_tid})
    out['join_db_full'] = any(e['name'] == 'table_joined' and e['args'][0].get('success')
                              for e in me.get_received())
    out['still_at_A_after_failures'] = ta.get_player(me_id) is not None
    # abandoned seat (hand over, the player went back to the lobby without pressing leave): left automatically
    ta.game_stage = A.GameStage.FINISHED
    d = create(me, 'D')
    out['create_after_abandon'] = d is not None
    out['left_A_automatically'] = ta.get_player(me_id) is None
    out['seated_at_D'] = d is not None and A.tables[d].get_player(me_id) is not None
    # the socket.io room of A was left too: a broadcast to A no longer reaches this client
    me.get_received()
    A.socketio.emit('probe_room_a', {}, room=a)
    out['still_hears_A'] = any(e['name'] == 'probe_room_a' for e in me.get_received())
    # a player who folded in an unsettled hand at E1 joins E2: E1's player object must not be taken over
    (four, _), (five, _) = client('OneFour'), client('OneFive')
    e1, e2 = create(four, 'E1'), create(five, 'E2')
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('join_table', {'table_id': e1})
    me.get_received()
    t1 = A.tables[e1]
    p1 = t1.get_player(me_id)
    t1.game_stage = A.GameStage.FLOP
    p1.status = A.PlayerStatus.FOLDED
    p1.chips = 1500
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('join_table', {'table_id': e2})
    out['join_e2'] = any(e['name'] == 'table_joined' and e['args'][0].get('success') for e in me.get_received())
    p2 = A.tables[e2].get_player(me_id)
    out['e1_object_still_folded'] = p1.status == A.PlayerStatus.FOLDED
    out['e2_separate_object'] = p2 is not None and p2 is not p1
    out['e2_chips'] = p2.chips if p2 else None
    print('RESULT ' + json.dumps(out), flush=True)
    os._exit(0)
''')


def test_one_table_at_a_time(tmp_path):
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, '-c', 'REPO = %r\n' % REPO + SCRIPT], cwd=str(tmp_path), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[len('RESULT '):])
    assert out == {'first_create': True, 'live_hand_at_A': True, 'create_while_live': False,
                   'join_while_live': False, 'still_at_A': True, 'create_in_showdown': False,
                   'bad_create': False, 'join_full': False, 'join_db_full': False,
                   'still_at_A_after_failures': True,
                   'create_after_abandon': True, 'left_A_automatically': True, 'seated_at_D': True,
                   'still_hears_A': False, 'join_e2': True, 'e1_object_still_folded': True,
                   'e2_separate_object': True, 'e2_chips': 1000}, out
