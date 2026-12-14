"""create_table bounds initial_chips (review finding #11) and /api/game_history clamps limit (#13).
Before: initial_chips was unchecked, so a huge value overflowed SQLite at the end-of-hand checkpoint and hung the
table; a negative history limit meant "no limit" in SQLite.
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
    out = {}
    for name, chips in (('normal', 1000), ('huge', 10 ** 30), ('below_bb', 5)):
        c = A.socketio.test_client(A.app)
        with contextlib.redirect_stdout(io.StringIO()):
            c.emit('register_player', {'nickname': 'Cb' + name})
            c.get_received()
            c.emit('create_table', {'title': 'cb', 'small_blind': 10, 'big_blind': 20, 'max_players': 2,
                                    'initial_chips': chips, 'game_mode': 'blinds', 'bots': {'beginner': 1}})
        ev = c.get_received()
        out[name] = any(e['name'] == 'room_created' and e['args'][0].get('success') for e in ev)
        c.disconnect()
    print('RESULT ' + json.dumps(out), flush=True)
    os._exit(0)
''')


def test_initial_chips_bounded(tmp_path):
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, '-c', 'REPO = %r\n' % REPO + SCRIPT], cwd=str(tmp_path), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[len('RESULT '):])
    assert out == {'normal': True, 'huge': False, 'below_bb': False}, out


def test_history_limit_clamped():
    src = open(os.path.join(REPO, 'app.py'), encoding='utf-8').read()
    lines = src.splitlines()
    reads = [i for i, l in enumerate(lines) if "request.args.get('limit'" in l]
    assert reads, 'no limit parameter found'
    for i in reads:
        assert 'limit = max(1,' in lines[i + 1], (i + 1, lines[i + 1])
