"""/api/win_probability only answers for a human seated at the table (review finding #10).
Before: any player_id was accepted, so in a practice room a bot's id returned the equity of the bot's hidden
hole cards. Since WS5 the player is the session's: another id (a bot's, a made-up one) is 403 before any table
lookup. Runs app.py in-process with Flask's test client in a temp cwd (app.py opens SQLite by relative path).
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
    web = A.app.test_client()          # the human's browser: a session cookie (WS5), its socket carries it
    with contextlib.redirect_stdout(io.StringIO()):
        tok = web.get('/api/me').get_json()['csrf']
        web.post('/api/join', json={'nickname': 'WpHuman'}, headers={'X-CSRF-Token': tok})
        tok = web.get('/api/me').get_json()['csrf']
    c = A.socketio.test_client(A.app, flask_test_client=web)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': 'WpHuman'})
    me = next(e['args'][0]['player_id'] for e in c.get_received() if e['name'] == 'register_response')
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('create_table', {'title': 'wp', 'small_blind': 10, 'big_blind': 20, 'max_players': 2,
                                'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'beginner': 1}})
    tid = next(e['args'][0]['table_id'] for e in c.get_received()
               if e['name'] == 'room_created' and e['args'][0].get('success'))
    t = A.tables[tid]
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('start_hand')
    for _ in range(200):
        _s(0.02); c.get_received()
        if t.hand_in_progress(): break
    bot = next(p.id for p in t.players if p.is_bot)
    out = {}
    for name, pid in (('human', me), ('bot', bot), ('stranger', 'nope')):
        with contextlib.redirect_stdout(io.StringIO()):
            r = web.post('/api/win_probability', json={'table_id': tid, 'player_id': pid},
                         headers={'X-CSRF-Token': tok})
        out[name] = r.status_code
    print('RESULT ' + json.dumps(out), flush=True)
    os._exit(0)
''')


def test_win_probability_refuses_bot_and_stranger(tmp_path):
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, '-c', 'REPO = %r\n' % REPO + SCRIPT], cwd=str(tmp_path), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[len('RESULT '):])
    assert out['human'] == 200, out
    assert out['bot'] == 403 and out['stranger'] == 403, out
