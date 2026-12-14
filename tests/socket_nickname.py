"""Registers nicknames through the Socket.IO test client (the path the lobby and table pages use) and reports,
for each, whether the server accepted it. Run in a temp cwd (app.py opens SQLite by relative path).

usage: python tests/socket_nickname.py   -> prints 'RESULT {...}'
"""
import contextlib, io, json, os, sys, time

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault('POKER_ASYNC_MODE', 'threading')
_real_sleep = time.sleep
time.sleep = lambda s: _real_sleep(min(s, 0.02))
with contextlib.redirect_stdout(io.StringIO()):
    import app as A

CASES = {
    'plain': 'Alice',
    'chinese': '小明_01',
    'img_onerror': '<img src=x onerror=alert(1)>',
    'quote': 'a"b',
    'too_long': 'x' * 21,
}

out = {}
for name, nick in CASES.items():
    c = A.socketio.test_client(A.app)
    with contextlib.redirect_stdout(io.StringIO()):
        c.emit('register_player', {'nickname': nick})
    ev = c.get_received()
    ok = [e['args'][0] for e in ev if e['name'] == 'register_response' and e['args'][0].get('success')]
    errors = [e['args'][0].get('message') for e in ev if e['name'] == 'error']
    out[name] = {'accepted': bool(ok), 'errors': errors}
    c.disconnect()
print('RESULT ' + json.dumps(out, ensure_ascii=False))
