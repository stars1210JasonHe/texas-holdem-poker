"""Browser: the action buttons and the raise box follow the engine's legal actions.

The legal actions are computed by the real engine (Table.legal_actions) for three spots and put into the page's
contract state, then the page's own showActionButtons / showRaiseInput run on them:
- facing an incomplete all-in raise after having acted: only fold and call, so no raise and no all-in button;
- a short stack facing a raise it cannot complete: the raise box's minimum and placeholder are the whole stack
  (the engine's raise min), not the table's min_raise_to, which the stack cannot reach;
- a normal open raise: raise and all-in shown, minimum = the engine's raise min (control).
On the commit before the fix the first two spots fail (buttons shown; minimum = min_raise_to).
Headless Chromium with --mute-audio; server and browser are closed/killed at the end. SKIP_BROWSER=1 skips it.
"""
import contextlib
import io
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import pytest

if os.environ.get('SKIP_BROWSER') == '1':
    pytest.skip('SKIP_BROWSER=1', allow_module_level=True)
playwright = pytest.importorskip('playwright.sync_api')

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
from poker_engine.table import Table                      # noqa: E402
from poker_engine.player import Player, PlayerAction as A  # noqa: E402


def _free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


PORT = int(os.environ['BROWSER_PORT_RAISE']) if os.environ.get('BROWSER_PORT_RAISE') else _free_port()
BASE = f'http://127.0.0.1:{PORT}'
quiet = lambda: contextlib.redirect_stdout(io.StringIO())  # noqa: E731


def _spot(stacks, actions):
    """Play the given actions from a fresh hand; return (legal actions, the player to act, table)."""
    t = Table('t', 't', 10, 20, max_players=9, initial_chips=1000)
    ps = []
    for i, c in enumerate(stacks):
        p = Player(f'p{i}', f'P{i}', 1000)
        with quiet():
            t.add_player(p)
        p.chips = c
        ps.append(p)
    with quiet():
        t.start_new_hand()
        for a, amt in actions:
            p = t.get_current_player()
            r = t.process_player_action(p.id, a, amt)
            assert r['success'], r
    p = t.get_current_player()
    return t.legal_actions(p), p, t


def _wait_http(url, timeout=30):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status == 200:
                    return True
        except Exception:
            time.sleep(0.3)
    return False


def _kill_tree(proc):
    if proc.poll() is None:
        if os.name == 'nt':
            subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'], capture_output=True)
        else:
            proc.kill()
    proc.wait(timeout=10)


# put the engine's spot into the page's state as the contract carries it, then run the page's own handlers
INJECT_JS = '''([legal, me, tableBet, minRaiseTo, callAmount]) => {
  const s = currentTableState;
  const mine = s.players.find(p => p.id === myPlayerId);
  mine.chips = me.chips; mine.current_bet = me.current_bet; mine.status = 'playing';
  s.current_bet = tableBet; s.min_raise_to = minRaiseTo;
  s.state.to_act = myPlayerId; s.state.legal_actions = legal;
  showActionButtons(false, callAmount);
  const vis = id => !document.getElementById(id).classList.contains('hidden');
  const out = {raise: vis('raiseBtn'), bet: vis('betBtn'), allin: vis('allinBtn'), call: vis('callBtn'),
               fold: vis('foldBtn')};
  if (out.raise) {
    showRaiseInput();
    const box = document.getElementById('betAmount');
    out.min = box.min; out.placeholder = box.placeholder; out.value = box.value;
    hideBetInput();
  }
  return out;
}'''

SPOTS = {
    # P0 raises to 60, P1 calls, P2 (70) shoves: +10 is not a full raise; P0 has acted
    'incomplete': ([1000, 1000, 70], [(A.RAISE, 60), (A.CALL, 0), (A.ALL_IN, 0)]),
    # P2 (BB, 50 left in front of a raise to 60: 70 total) can only go all in for less: raise min = 70
    'short': ([1000, 1000, 70], [(A.RAISE, 60), (A.CALL, 0)]),
    # control: P0 first to act preflop, a normal raise is open
    'open': ([1000, 1000, 1000], []),
}


def test_raise_controls_follow_legal_actions(tmp_path):
    spots = {}
    for name, (stacks, actions) in SPOTS.items():
        legal, p, t = _spot(stacks, actions)
        spots[name] = (legal, {'chips': p.chips, 'current_bet': p.current_bet}, t.current_bet, t.min_raise_to(),
                       max(0, t.current_bet - p.current_bet))
    # the engine side of each spot, so a change there shows up here first
    assert [a['type'] for a in spots['incomplete'][0]] == ['fold', 'call'], spots['incomplete'][0]
    short_raise = next(a for a in spots['short'][0] if a['type'] == 'raise')
    assert short_raise['min'] == 70 and spots['short'][3] > 70, spots['short']
    assert any(a['type'] == 'raise' for a in spots['open'][0]), spots['open'][0]

    env = dict(os.environ, POKER_ASYNC_MODE='threading', POKER_PORT=str(PORT), POKER_HOST='127.0.0.1',
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    env.pop('POKER_DEBUG', None)
    with socket.socket() as s:
        s.settimeout(1)
        assert s.connect_ex(('127.0.0.1', PORT)) != 0, f'port {PORT} already in use'
    cwd = tempfile.mkdtemp(prefix='poker-raise-')
    log = open(os.path.join(cwd, 'server.log'), 'w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, os.path.join(REPO, 'app.py')], cwd=cwd, env=env,
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    browser = None
    seen = {}
    try:
        assert _wait_http(BASE + '/'), 'server did not come up'
        assert server.poll() is None, 'our server exited: the answer came from another process'
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=['--mute-audio'])
            page = browser.new_page()
            page.on('dialog', lambda d: d.dismiss())
            page.goto(BASE + '/')
            page.fill('#nickname', 'raise_controls')
            page.click('#joinBtn')
            page.wait_for_url('**/lobby', timeout=15000)
            page.click('#createTableBtn')
            page.fill('#tableTitle', 'raise_controls_room')
            page.click('.bot-increase[data-level="beginner"]')
            page.click('#createTableForm button[type="submit"]')
            page.wait_for_url('**/table/**', timeout=15000)
            page.wait_for_function('typeof currentTableState !== "undefined" && currentTableState !== null'
                                   ' && currentTableState.state && currentTableState.state.schema_version === 1'
                                   ' && currentTableState.players.some(p => p.id === myPlayerId)', timeout=15000)
            for name, args in spots.items():
                seen[name] = page.evaluate(INJECT_JS, list(args))
            browser.close()
            browser = None
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception as e:
            print(f'browser.close failed: {e}')
        finally:
            _kill_tree(server)
        log.close()

    print(f'\nspots {spots}\nseen {seen}')
    inc, short, opn = seen['incomplete'], seen['short'], seen['open']
    assert inc['call'] and inc['fold'] and not inc['raise'] and not inc['allin'], inc
    assert short['raise'] and short['min'] == '70' and '70' in short['placeholder'], short
    opn_min = next(a for a in spots['open'][0] if a['type'] == 'raise')['min']
    assert opn['raise'] and opn['allin'] and opn['min'] == str(opn_min), opn
