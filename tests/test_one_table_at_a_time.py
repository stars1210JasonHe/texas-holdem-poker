"""A player sits at one table at a time (review finding #12).
One Player object per user is shared by every table it joins; before, nothing stopped a player from creating or
joining a second table, so chips, cards and status were shared between the two.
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
        c.get_received()
        return c

    def create(c, title):
        with contextlib.redirect_stdout(io.StringIO()):
            c.emit('create_table', {'title': title, 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
                                    'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'beginner': 1}})
        ok = [e['args'][0]['table_id'] for e in c.get_received()
              if e['name'] == 'room_created' and e['args'][0].get('success')]
        return ok[0] if ok else None

    me, other = client('OneMe'), client('OneOther')
    a = create(me, 'A')
    c_tid = create(other, 'C')
    out = {'first_create': a is not None, 'second_create': create(me, 'B') is not None}
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('join_table', {'table_id': c_tid})
    out['join_other'] = any(e['name'] == 'table_joined' and e['args'][0].get('success') for e in me.get_received())
    with contextlib.redirect_stdout(io.StringIO()):
        me.emit('leave_table')
    me.get_received()
    out['create_after_leaving'] = create(me, 'D') is not None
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
    assert out == {'first_create': True, 'second_create': False, 'join_other': False,
                   'create_after_leaving': True}, out
