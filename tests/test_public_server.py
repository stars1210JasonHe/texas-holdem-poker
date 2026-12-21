"""Settings for a server open to the internet: POKER_MAX_TABLES caps open tables, POKER_TRUSTED_PROXIES makes the rate
limits count the player's address instead of the proxy's. Both are off by default."""
import json, os, subprocess, sys, textwrap

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SCRIPT = textwrap.dedent('''
    import contextlib, io, json, os, sys, time
    sys.path.insert(0, REPO)
    _s = time.sleep; time.sleep = lambda s: _s(min(s, 0.02) if s < 10 else s)
    with contextlib.redirect_stdout(io.StringIO()):
        import app as A
    import auth
    clients, made = [], []

    def create(i):
        c = A.socketio.test_client(A.app)
        clients.append(c)
        with contextlib.redirect_stdout(io.StringIO()):
            c.emit('register_player', {'nickname': 'Cap%d' % i})
            c.get_received()
            c.emit('create_table', {'title': 'cap', 'small_blind': 10, 'big_blind': 20, 'max_players': 2,
                                    'initial_chips': 1000, 'game_mode': 'blinds'})
        return any(e['name'] == 'room_created' and e['args'][0].get('success') for e in c.get_received())

    made = [create(i) for i in range(3)]
    with contextlib.redirect_stdout(io.StringIO()):
        clients[0].emit('leave_table')
        A.cleanup_empty_tables()
    made.append(create(3))                  # a seat in the cap is free again once a table has closed
    ips = []
    for xff in (None, '9.9.9.9', '6.6.6.6, 9.9.9.9'):
        with A.app.test_request_context('/', headers={'X-Forwarded-For': xff} if xff else {},
                                        environ_base={'REMOTE_ADDR': '127.0.0.1'}):
            ips.append(auth.client_ip())
    print('RESULT ' + json.dumps({'made': made, 'ips': ips}), flush=True)
    os._exit(0)
''')


def _run(tmp_path, **settings):
    env = dict(os.environ, PYTHONUTF8='1', POKER_ASYNC_MODE='threading')
    for k in ('POKER_MAX_TABLES', 'POKER_TRUSTED_PROXIES'):
        env.pop(k, None)
    env.update(settings)
    r = subprocess.run([sys.executable, '-c', 'REPO = %r\n' % REPO + SCRIPT], cwd=str(tmp_path), env=env,
                       capture_output=True, encoding='utf-8', errors='replace', timeout=300)
    line = next((l for l in r.stdout.splitlines() if l.startswith('RESULT ')), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(line[len('RESULT '):])


@pytest.mark.parametrize('settings,made,ips', [
    ({}, [True] * 4, ['127.0.0.1'] * 3),
    ({'POKER_MAX_TABLES': '2', 'POKER_TRUSTED_PROXIES': '1'}, [True, True, False, True],
     ['127.0.0.1', '9.9.9.9', '9.9.9.9']),          # the entry the client wrote itself (6.6.6.6) is not believed
])
def test_public_settings(tmp_path, settings, made, ips):
    assert _run(tmp_path, **settings) == {'made': made, 'ips': ips}
