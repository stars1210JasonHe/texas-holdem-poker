"""Browser smoke, Pot-Limit Omaha: create a PLO room through the lobby UI, add a bot, play one hand to the end.

Asserts: the table header says PLO; 4 hole cards render for the human; at the first decision point the bet/raise
input's max (and the slider's) equals the pot-limit max, recomputed here from the displayed state as
min(current bet + pot + amount to call, my stack + my bet) and also equal to the server's max_raise_to; the hand
finishes; at the showdown every shown player has 4 hole cards rendered (the human only checks/calls, so the bot
never faces a bet and the hand always reaches a showdown).
Headless Chromium with --mute-audio; the server (POKER_ASYNC_MODE=threading, port BROWSER_PORT_PLO, default 8893)
runs from a temp dir so its SQLite files stay out of the repo; browser and server are closed/killed at the end,
pass or fail. SKIP_BROWSER=1 skips it. Needs network for the CDN scripts (socket.io, tailwind) the templates load.
"""
import os
import re
import subprocess
import sys
import time
import urllib.request

import pytest

if os.environ.get('SKIP_BROWSER') == '1':
    pytest.skip('SKIP_BROWSER=1', allow_module_level=True)
playwright = pytest.importorskip('playwright.sync_api')

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
def _free_port():
    """A port nobody listens on now (a fixed port collided with another checkout's test run on this machine)."""
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


PORT = int(os.environ['BROWSER_PORT_PLO']) if os.environ.get('BROWSER_PORT_PLO') else _free_port()
BASE = f'http://127.0.0.1:{PORT}'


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


def _assert_port_free(port):
    """A server already listening here (e.g. left over from an earlier run) would answer instead of ours and the
    test would check the wrong code: refuse to start."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        assert s.connect_ex(('127.0.0.1', port)) != 0, f'port {port} already in use: a stale server would answer'



def _ranks(page, selector):
    texts = page.eval_on_selector_all(f'{selector} > div', 'els => els.map(e => e.innerText)')
    return [m.group(1) for m in (re.match(r'\s*(10|[2-9JQKA])', t) for t in texts) if m]


# the showdown modal: one block per shown player, each with its hole cards rendered as min-w-[35px] tiles
SHOWDOWN_JS = '''() => {
  const tiles = el => el.querySelectorAll('[class*="min-w-[35px]"]').length;
  const blocks = [...document.querySelectorAll('.fixed .space-y-4 > div.bg-gray-700')];
  return blocks.map(tiles);
}'''

# the bet input as rendered, plus the state it was rendered from
DECISION_JS = '''() => {
  const s = currentTableState;
  const me = s.players.find(p => p.id === myPlayerId);
  return {input_max: document.getElementById('betAmount').max,
          slider_max: document.getElementById('betSlider').max,
          server_max: s.max_raise_to, pot: s.pot, current_bet: s.current_bet,
          my_bet: me.current_bet, my_chips: me.chips,
          allin_label: document.querySelector('#allinBtn span').textContent};
}'''


def test_plo_room_plays_a_hand_in_the_browser(tmp_path):
    env = dict(os.environ, POKER_ASYNC_MODE='threading', POKER_PORT=str(PORT), POKER_HOST='127.0.0.1',
               POKER_ALLOW_WERKZEUG='1',   # the server's stdin is not a terminal here
               PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    env.pop('POKER_DEBUG', None)
    _assert_port_free(PORT)
    log = open(tmp_path / 'server.log', 'w', encoding='utf-8')
    server = subprocess.Popen([sys.executable, os.path.join(REPO, 'app.py')], cwd=str(tmp_path), env=env,
                              stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT)
    browser = None
    seen_hole, decision, showdown = [], None, []
    try:
        assert _wait_http(BASE + '/'), 'server did not come up'
        assert server.poll() is None, 'our server exited: the answer came from another process'
        with playwright.sync_playwright() as p:
            browser = p.chromium.launch(headless=True, args=['--mute-audio'])
            page = browser.new_page()
            page.on('dialog', lambda d: d.dismiss())
            page.goto(BASE + '/')
            page.fill('#nickname', 'plo_smoke')
            page.click('#joinBtn')
            page.wait_for_url('**/lobby', timeout=15000)

            page.click('#createTableBtn')
            page.fill('#tableTitle', 'plo_smoke_room')
            page.click('label:has(#variantPlo)')
            assert page.is_hidden('#gameModeSection')
            page.click('.bot-increase[data-level="intermediate"]')      # add one bot
            page.click('#createTableForm button[type="submit"]')
            page.wait_for_url('**/table/**', timeout=15000)

            page.wait_for_function('typeof currentTableState !== "undefined" && currentTableState !== null',
                                   timeout=15000)
            assert page.evaluate('currentTableState.variant.name') == 'plo'
            assert page.evaluate('currentTableState.variant.betting') == 'pot_limit'
            header = page.inner_text('#gameModeInfo')
            assert 'Omaha' in header or '奥马哈' in header, header
            assert page.evaluate('currentTableState.players.filter(p => p.is_bot).length') == 1

            page.wait_for_selector('#startHandBtn:not(.hidden)', timeout=15000)
            page.click('#startHandBtn')
            page.wait_for_function('document.querySelectorAll("#myCards > div").length > 0', timeout=15000)
            seen_hole = _ranks(page, '#myCards')
            assert len(seen_hole) == 4, seen_hole
            hand_no = page.evaluate('currentTableState.hand_number')

            deadline = time.time() + 150
            finished = False
            state = None
            while time.time() < deadline:
                state = page.evaluate('[currentTableState.game_stage, currentTableState.hand_number]')
                if state[1] == hand_no and state[0] in ('finished', 'showdown', 'waiting'):
                    finished = True
                    break
                if page.is_visible('#actionButtons'):
                    if decision is None:
                        for btn in ('#raiseBtn', '#betBtn'):
                            if page.is_visible(btn):
                                page.click(btn)
                                decision = page.evaluate(DECISION_JS)
                                page.click('#cancelBetBtn')
                                break
                    for btn in ('#checkBtn', '#callBtn'):
                        if page.is_visible(btn):
                            page.click(btn)
                            break
                time.sleep(0.4)
            assert finished, f'hand did not finish; last state {state}'
            page.wait_for_function(f'({SHOWDOWN_JS})().length > 0', timeout=15000)
            showdown = page.evaluate(SHOWDOWN_JS)
            browser.close()
            browser = None
    finally:
        try:
            if browser is not None:
                browser.close()
        except Exception as e:   # e.g. 'Event loop is closed' after a failed assertion: still kill the server
            print(f'browser.close failed: {e}')
        finally:
            _kill_tree(server)
        log.close()

    print(f'\nhole ranks {seen_hole}; first decision {decision}; showdown tiles per player {showdown}')
    assert decision is not None, 'never reached a bet/raise decision'
    cb, my_bet = decision['current_bet'], decision['my_bet']
    expected = min(cb + decision['pot'] + (cb - my_bet), decision['my_chips'] + my_bet)
    assert int(decision['input_max']) == expected, decision
    assert int(decision['slider_max']) == expected, decision
    assert decision['server_max'] == expected, decision
    assert len(showdown) == 2 and all(n == 4 for n in showdown), showdown
