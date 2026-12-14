"""The EXPERT level is selectable where the other levels are: room creation (bots config), add_bot, and the pages.

Runs the app in a subprocess (socket.io test client, threading mode), like tests/test_create_table_bounds.py.
"""
import json, os, re, subprocess, sys, textwrap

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
    c = A.socketio.test_client(A.app)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': 'Expw'})
        c.get_received()
        c.emit('create_table', {'title': 'ex', 'small_blind': 10, 'big_blind': 20, 'max_players': 4,
                                'initial_chips': 1000, 'game_mode': 'blinds', 'bots': {'expert': 1}})
    ev = c.get_received()
    created = [e['args'][0] for e in ev if e['name'] == 'room_created']
    out['created'] = bool(created and created[0].get('success'))
    if out['created']:
        t = A.tables[created[0]['table_id']]
        out['levels_after_create'] = sorted(p.bot_level.value for p in t.players if p.is_bot)
        with contextlib.redirect_stdout(io.StringIO()):
            c.emit('add_bot', {'level': 'expert'})
            time.sleep(0.5)
        out['levels_after_add'] = sorted(p.bot_level.value for p in t.players if p.is_bot)
        out['generic_names'] = [p.nickname for p in t.players if p.is_bot and p.nickname.startswith('机器人')]
    c.disconnect()
    print('RESULT ' + json.dumps(out), flush=True)
    os._exit(0)
''')


def test_expert_selectable_via_sockets(tmp_path):
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    r = subprocess.run([sys.executable, '-c', 'REPO = %r\n' % REPO + SCRIPT], cwd=str(tmp_path), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    out = json.loads(line[len('RESULT '):])
    assert out == {'created': True, 'levels_after_create': ['expert'],
                   'levels_after_add': ['expert', 'expert'], 'generic_names': []}, out


def test_pages_offer_expert():
    lobby = open(os.path.join(REPO, 'templates', 'lobby.html'), encoding='utf-8').read()
    table = open(os.path.join(REPO, 'templates', 'table.html'), encoding='utf-8').read()
    i18n = open(os.path.join(REPO, 'static', 'js', 'i18n.js'), encoding='utf-8').read()
    for level in ('beginner', 'intermediate', 'advanced', 'god', 'expert'):
        assert f'class="bot-count text-white font-mono w-6 sm:w-8 text-center text-sm" data-level="{level}"' in lobby
        assert re.search(r"\{ value: '%s', name: " % level, table)
    assert "'expert'" in lobby.split('function adjustBotsToLimit')[1].split('}')[0]
    assert "'expert': '专家'" in table
    assert "'专家机器人': 'Expert Bot'" in i18n
